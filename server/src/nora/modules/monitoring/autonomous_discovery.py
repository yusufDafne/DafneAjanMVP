import asyncio
import csv
import io
import itertools
import json
import logging
import os
import re
import time
import unicodedata
import uuid
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from typing import Awaitable, Callable

import httpx

from nora.modules.administration.admin_registry import AdminRegistryStore
from nora.modules.monitoring.sheet_discovery import (
    MAX_NIGHTLY_AI_CALLS,
    MAX_NIGHTLY_ESTIMATED_TOKENS,
    MAX_SNAPSHOT_CELLS,
    MAX_SNAPSHOT_CHARS,
    MAX_SNAPSHOT_ROWS,
    SheetDiscoveryStore,
    fingerprint,
)
from nora.modules.monitoring.source_context_index import (
    PROFILE_BATCH_MAX_ROWS,
    PROFILE_MAX_COLUMNS,
    merge_profile_increment,
    parse_profile_date,
    SheetContextIndex,
    aggregate_profile_batches,
)
from nora.modules.monitoring.index_retry import (
    DAILY_QUOTA_RETRY_SECONDS,
    index_rate_limit_delay as _index_rate_limit_delay,
)
from nora.modules.planning.autonomous_jobs import (
    NIGHTLY_REVIEW_HOUR,
    _is_night_mode,
    _night_session_date,
)
from nora.platform.config import PROJECT_ROOT
from nora.modules.monitoring.knowledge_notes import KnowledgeStore
from nora.platform.ai_exchange_log import ledgered
from nora.platform.operation_log import OperationEventStore
from nora.platform.ai_preference import gemini_only


LOGGER = logging.getLogger(__name__)
MAX_SOURCES_PER_NIGHT = 20
MAX_SCANS_PER_CYCLE = 3
MAX_EVENTS_PER_CYCLE = 10
MAX_TEMPLATE_AI_CALLS = MAX_NIGHTLY_AI_CALLS
MAX_TEMPLATE_AI_ESTIMATED_TOKENS = MAX_NIGHTLY_ESTIMATED_TOKENS
MAX_AI_EVIDENCE_CHARS_PER_CALL = 20_000
MAX_AI_SOURCE_TAB_CATALOG = 20
AI_REVIEW_LEVELS = {
    "low": {
        "maxCalls": 3,
        "maxEstimatedTokens": 15_000,
        "refreshMode": "due",
    },
    "medium": {
        "maxCalls": 6,
        "maxEstimatedTokens": 38_000,
        "refreshMode": "weak",
    },
    "high": {
        "maxCalls": 10,
        "maxEstimatedTokens": 50_000,
        "refreshMode": "all",
    },
}
# Ölçüm (2026-12-04): GAS çağrısı ≈3–5 sn sabit (openById) + hücre başına ≪1 ms; 2.500 satır
# × 18 sütun ≈ 11 sn. Çağrı boyutunu tek hücre bütçesi belirler (satır bloğu × sütun şeridi).
# GAS'taki PROFILE_BATCH_MAX_CELLS ile aynı kalmalı.
PROFILE_BATCH_ROWS = max(
    1, min(int(os.getenv("GAS_PROFILE_BATCH_ROWS", "2500")), PROFILE_BATCH_MAX_ROWS)
)
PROFILE_BATCH_MAX_CELLS = 250_000
# Artımlı (yalnızca yeni satır) okumadan sonra tam okumaya dönme süresi.
FULL_REFRESH_AFTER_SECONDS = 7 * 24 * 3600
IDLE_POLL_SECONDS = 300
ACTIVE_POLL_SECONDS = 60
PLAN_DIRECTORY = PROJECT_ROOT / "AgentPlans"


def local_discovery_recommendation(metrics: dict, purpose: str) -> dict:
    if purpose not in {"next_manual", "nightly"}:
        raise ValueError("Keşif önerisi amacı geçersiz")
    known_tabs = int(metrics.get("knownTabs", 0) or 0)
    profile_coverage = float(metrics.get("profileCoveragePercent", 0) or 0)
    note_coverage = float(metrics.get("aiNoteCoveragePercent", 0) or 0)
    due_notes = int(metrics.get("dueAiNotes", 0) or 0)
    expected_notes = int(metrics.get("expectedAiNotes", 0) or 0)
    confidence = metrics.get("averageAiConfidence")
    if known_tabs and (
        profile_coverage < 60
        or note_coverage < 55
        or due_notes > max(5, expected_notes * 0.25)
    ):
        level = "high"
    elif known_tabs and (
        profile_coverage < 90
        or note_coverage < 85
        or due_notes > 0
        or metrics.get("contextChanges", 0) > 0
        or (confidence is not None and confidence < 0.7)
    ):
        level = "medium"
    else:
        level = "low"
    focus_areas = []
    if metrics.get("incompleteHeaderTabs", 0):
        focus_areas.append(
            "Eksik başlıklı sekmelerin amacını belirsizliğiyle not et"
        )
    if metrics.get("inaccessibleTabs", 0):
        focus_areas.append("Erişilemeyen sekmelerin izinlerini doğrula")
    if due_notes:
        focus_areas.append("Vadesi gelen AI bağlam notlarını yenile")
    return {
        "status": "fallback",
        "recommendedLevel": level,
        "reason": (
            "Yerel kapsama ve not tazeliği ölçütleriyle belirlenen "
            f"{level} yoğunluk önerisi; canlı Google kotası doğrulanmadı."
        ),
        "nextReviewDays": 7 if level == "high" else 14 if level == "medium" else 30,
        "focusAreas": focus_areas[:5],
    }


def _normalize_header(value: object) -> str:
    text = unicodedata.normalize("NFKC", str(value or "")).casefold()
    text = text.replace("ı", "i")
    return " ".join(text.split())


_parse_profile_date = parse_profile_date


def _date_ranges(headers: list[str], rows: list[list[str]]) -> list[dict]:
    ranges = []
    for column, header in enumerate(headers):
        normalized = _normalize_header(header)
        if not any(token in normalized for token in ("date", "tarih", "time", "zaman")):
            continue
        parsed_dates = [
            parsed
            for row in rows
            if column < len(row)
            for parsed in [_parse_profile_date(row[column])]
            if parsed is not None
        ]
        if parsed_dates:
            ranges.append({
                "column": header,
                "minDate": min(parsed_dates),
                "maxDate": max(parsed_dates),
                "validValueCount": len(parsed_dates),
            })
    return ranges


PROCUREMENT_REQUIRED_HEADERS = {
    "TALEP NO",
    "ENVANTER",
    "BİRİM",
    "AÇIKLAMA",
    "TALEP MİKTARI",
    "TALEP DURUMU",
    "TEDARİK EDİLEN FİRMA",
    "BİRİM FİYAT",
    "PARA BİRİMİ",
    "TUTAR (KDV HARİÇ)",
    "TUTAR (KDV DAHİL)",
    "TESLİM ALINAN MİKTAR",
    "KALAN MİKTAR",
}
REPORT_CAPABILITY_CATALOG = (
    {
        "capability": "procurement_quality_summary",
        "action": "procurement_quality_summary",
        "requiredHeaders": frozenset(
            _normalize_header(value) for value in PROCUREMENT_REQUIRED_HEADERS
        ),
    },
)



def _log_discovery_failure(operation: str, error: Exception, source: dict) -> None:
    """Keşif hatasının nedenini operation_events'e yazar (kısa mesaj, içerik yok)."""
    try:
        OperationEventStore().record(
            "discovery",
            operation,
            "failed",
            error_type=type(error).__name__,
            resource_id=source.get("spreadsheetId") or source.get("spreadsheet_id"),
            metadata_json=json.dumps({"error_message": str(error)[:500]}),
        )
    except Exception:
        LOGGER.error("Could not persist discovery failure")


class AutonomousSheetDiscoveryWorker:
    def __init__(
        self,
        gas_client,
        registry: AdminRegistryStore,
        store: SheetDiscoveryStore,
        reviewer: Callable[[dict, dict], Awaitable[dict]],
        notify_finding: Callable[[str, str], Awaitable[dict]] | None = None,
        notify_revocation: Callable[[dict], Awaitable[None]] | None = None,
        context_reviewer: Callable[[dict], Awaitable[dict]] | None = None,
        notify_ai_quota: Callable[..., Awaitable[dict]] | None = None,
        *,
        maintenance_active: Callable[[], bool] | None = None,
        discovery_mode_active: Callable[[], bool] | None = None,
        reviewer_enabled: bool | Callable[[], bool] = True,
        plans_dir: Path | None = None,
        context_index: SheetContextIndex | None = None,
        record_context_mismatch: Callable[[dict], None] | None = None,
        strategy_recommender: Callable[..., Awaitable[dict]] | None = None,
        local_usage_snapshot: Callable[[], dict] | None = None,
    ):
        self.gas = gas_client
        self.registry = registry
        self.store = store
        self.reviewer = reviewer
        self.notify_finding = notify_finding
        self.notify_revocation = notify_revocation
        self.context_reviewer = context_reviewer
        self.notify_ai_quota = notify_ai_quota
        self.maintenance_active = maintenance_active or (lambda: False)
        self.discovery_mode_active = discovery_mode_active or (
            lambda: _is_night_mode(datetime.now().astimezone())
        )
        self.reviewer_enabled = reviewer_enabled
        self.plans_dir = plans_dir or PLAN_DIRECTORY
        self.context_index = context_index or SheetContextIndex()
        self.record_context_mismatch = record_context_mismatch
        self.strategy_recommender = strategy_recommender
        self.local_usage_snapshot = local_usage_snapshot
        self._stop_event = asyncio.Event()
        self._index_stop_event = asyncio.Event()
        self._activity_lock = asyncio.Lock()
        self._template_index_task: asyncio.Task | None = None
        self._template_index_job: dict | None = None
        self.running = False
        self.last_cycle: dict | None = None
        self.completed_run_dates: set[str] = set()

    def _reviewer_is_enabled(self) -> bool:
        if callable(self.reviewer_enabled):
            return self.reviewer_enabled()
        return self.reviewer_enabled

    @ledgered(
        "sheet_discovery",
        noteworthy=lambda result: bool(
            result.get("scanned") or result.get("reviewedEvents")
        ),
    )
    @gemini_only
    async def run_once(
        self,
        run_date: str | None = None,
        now: datetime | None = None,
    ) -> dict:
        async with self._activity_lock:
            return await self._run_cycle(run_date, now)

    async def _run_cycle(
        self,
        run_date: str | None,
        now: datetime | None,
    ) -> dict:
        current = now or datetime.now().astimezone()
        date_key = run_date or _night_session_date(current).isoformat()
        stored_strategy = self.context_index.get_discovery_strategy(
            "nightly",
            date_key,
        )
        if stored_strategy is None:
            strategy_metrics = self.context_index.discovery_metrics()
            strategy_metrics["localUsage"] = (
                self.local_usage_snapshot()
                if self.local_usage_snapshot is not None
                else {"source": "unavailable"}
            )
            strategy_estimated_tokens = max(
                1_800,
                (len(json.dumps(strategy_metrics, ensure_ascii=False)) + 2)
                // 3
                + 1_800,
            )
            has_sources = strategy_metrics.get("registeredSources", 0) > 0
            reserved = (
                self.store.reserve_nightly_ai_call(
                    date_key,
                    strategy_estimated_tokens,
                    max_calls=MAX_NIGHTLY_AI_CALLS,
                    max_tokens=MAX_NIGHTLY_ESTIMATED_TOKENS,
                )
                if (
                    has_sources
                    and self._reviewer_is_enabled()
                    and self.strategy_recommender is not None
                )
                else False
            )
            if reserved:
                try:
                    nightly_strategy = await self.strategy_recommender(
                        strategy_metrics,
                        purpose="nightly",
                        max_estimated_tokens=strategy_estimated_tokens,
                    )
                    decision_source = "ai"
                except Exception as error:
                    LOGGER.warning(
                        "Nightly discovery strategy uses local fallback for %s (%s)",
                        date_key,
                        type(error).__name__,
                    )
                    nightly_strategy = local_discovery_recommendation(
                        strategy_metrics,
                        "nightly",
                    )
                    nightly_strategy["fallbackErrorType"] = type(error).__name__
                    decision_source = "local_fallback"
            else:
                nightly_strategy = local_discovery_recommendation(
                    strategy_metrics,
                    "nightly",
                )
                if has_sources:
                    nightly_strategy["fallbackReason"] = (
                        "API devre dışı veya gecelik yerel bütçe yetersiz."
                    )
                decision_source = "local_fallback"
            stored_strategy = self.context_index.save_discovery_strategy(
                "nightly",
                date_key,
                nightly_strategy,
                strategy_metrics,
                decision_source,
            )
        nightly_ai_intensity = stored_strategy["strategy"]["recommendedLevel"]
        if nightly_ai_intensity not in AI_REVIEW_LEVELS:
            raise ValueError("Kaydedilmiş gece keşif stratejisi geçersiz")
        LOGGER.info(
            "Nightly discovery strategy for %s: intensity=%s source=%s; "
            "local quota estimates are non-authoritative",
            date_key,
            nightly_ai_intensity,
            stored_strategy["decisionSource"],
        )
        usage = self.store.nightly_usage(date_key)
        revoked_alerts = 0
        for sheet in self.registry.detect_removed_sheets():
            try:
                await self._notify_revocation(sheet)
                revoked_alerts += 1
            except Exception as error:
                LOGGER.error(
                    "Removed-source notification failed (%s)",
                    type(error).__name__,
                )
        remaining_scans = max(
            0,
            MAX_SOURCES_PER_NIGHT - int(usage["sources_scanned"]),
        )
        scan_limit = min(MAX_SCANS_PER_CYCLE, remaining_scans)
        scanned = 0
        changed = 0
        failed = 0
        context_profiled_tabs = 0
        context_changes = 0
        retry_after_seconds = None
        retry_reason = None
        ai_reviewed_sources = 0
        ai_reviewed_tabs = 0
        ai_review_failures = 0

        for _ in range(scan_limit):
            source = self.store.claim_next_source(now=current.timestamp())
            if source is None:
                break
            result = await self._scan_source(
                source,
                date_key,
                ai_intensity=nightly_ai_intensity,
            )
            scanned += result["scanned"]
            changed += result["changed"]
            failed += result["failed"]
            context_profiled_tabs += result.get("profiledTabs", 0)
            context_changes += result.get("contextChanges", 0)
            ai_reviewed_sources += result.get("aiReviewedSources", 0)
            ai_reviewed_tabs += result.get("aiReviewedTabs", 0)
            ai_review_failures += result.get("aiReviewFailures", 0)
            if result.get("retryAfterSeconds"):
                retry_after_seconds = result["retryAfterSeconds"]
                retry_reason = result.get("retryReason", "gas_rate_limit")
                break

        if retry_after_seconds:
            reviewed, review_failures = 0, 0
            review_pause_reason = retry_reason or "gas_rate_limit"
        else:
            reviewed, review_failures, review_pause_reason = (
                await self._review_pending_events(date_key)
            )
        notified = await self._notify_pending_findings()
        result = {
            "runDate": date_key,
            "aiIntensity": nightly_ai_intensity,
            "strategyRecommendation": stored_strategy["strategy"],
            "strategyDecisionSource": stored_strategy["decisionSource"],
            "scanned": scanned,
            "changed": changed,
            "failed": failed,
            "contextProfiledTabs": context_profiled_tabs,
            "contextChanges": context_changes,
            "aiReviewedSources": ai_reviewed_sources,
            "aiReviewedTabs": ai_reviewed_tabs,
            "aiReviewFailures": ai_review_failures,
            "reviewedEvents": reviewed,
            "reviewFailures": review_failures,
            "reviewPauseReason": review_pause_reason,
            "retryAfterSeconds": retry_after_seconds,
            "notificationsSent": notified,
            "revokedAccessAlerts": revoked_alerts,
            "maintenanceActive": bool(self.maintenance_active()),
            "usage": self.store.nightly_usage(date_key),
        }
        self.last_cycle = result
        self.completed_run_dates.add(date_key)
        LOGGER.info(
            "Autonomous discovery cycle complete: scanned=%d changed=%d "
            "failed=%d context_tabs=%d context_changes=%d reviewed=%d; "
            "AI calls=%d estimated tokens=%d",
            scanned,
            changed,
            failed,
            context_profiled_tabs,
            context_changes,
            reviewed,
            result["usage"]["ai_calls"],
            result["usage"]["estimated_tokens"],
        )
        return result

    async def request_template_index(
        self,
        ai_review: bool = True,
        ai_intensity: str = "medium",
        full_refresh: bool = False,
    ) -> dict:
        if ai_intensity not in AI_REVIEW_LEVELS:
            raise ValueError("AI keşif yoğunluğu low, medium veya high olmalıdır")
        if (
            self._template_index_task is not None
            and not self._template_index_task.done()
        ):
            return self._template_index_status()

        sources = []
        offset = 0
        while True:
            batch = self.registry.list_sheets(limit=100, offset=offset)
            if not batch:
                break
            sources.extend(batch)
            offset += len(batch)
            if len(batch) < 100:
                break

        now = datetime.now().astimezone().isoformat(timespec="seconds")
        policy = AI_REVIEW_LEVELS[ai_intensity]
        self._template_index_job = {
            "jobId": uuid.uuid4().hex,
            "status": "queued" if sources else "completed",
            "requestedAt": now,
            "startedAt": None,
            "completedAt": now if not sources else None,
            "totalSources": len(sources),
            "aiReviewEnabled": bool(ai_review),
            "aiIntensity": ai_intensity,
            "maxAiCalls": policy["maxCalls"],
            "maxEstimatedTokens": policy["maxEstimatedTokens"],
            "refreshMode": policy["refreshMode"],
            "fullRefresh": bool(full_refresh),
            "skippedSources": 0,
            "skippedTabs": 0,
            "skipReason": None,
            "incrementalTabs": 0,
            "fullTabs": 0,
            "processedSources": 0,
            "indexedSources": 0,
            "failedSources": 0,
            "currentSource": None,
            "gasRequests": 0,
            "claudeRequests": 0,
            "estimatedTokens": 0,
            "aiReviewSources": 0,
            "aiReviewedTabs": 0,
            "aiReviewFailures": 0,
            "aiReviewSkippedSources": 0,
            "aiSourceNotesStored": 0,
            "aiQuotaWaitSeconds": 0,
            "aiQuotaNotified": False,
            "aiReviewStatus": "queued" if ai_review else "disabled",
            "aiReviewOutcomes": [],
            "profiledTabs": 0,
            "profiledColumns": 0,
            "profiledRows": 0,
            "incompleteHeaderTabs": 0,
            "knownTabs": 0,
            "hiddenTabs": 0,
            "protectedTabs": 0,
            "inaccessibleTabs": 0,
            "unknownAccessTabs": 0,
            "headersCompleteTabs": 0,
            "contextChanges": 0,
            "contextIdeaFailures": 0,
            "retryCount": 0,
            "retryAt": None,
            "lastErrorType": None,
            "actualTokens": 0,
            "routerEstimatedTokens": 0,
        }
        if sources:
            self._index_stop_event.clear()
            job_id = self._template_index_job["jobId"]
            self._template_index_task = asyncio.create_task(
                self._run_template_index(job_id, sources),
                name=f"sheet-template-index-{job_id[:8]}",
            )
            LOGGER.info(
                "Admin template-index job %s queued: sources=%d; "
                "Claude calls=0; estimated tokens=0",
                job_id,
                len(sources),
            )
        else:
            LOGGER.info("Admin template-index request skipped: no registered sources")
        return self._template_index_status()

    @gemini_only
    async def run_template_index_job(
        self,
        ai_review: bool = True,
        ai_intensity: str = "medium",
        full_refresh: bool = False,
    ) -> dict:
        await self.request_template_index(
            ai_review=ai_review,
            ai_intensity=ai_intensity,
            full_refresh=full_refresh,
        )
        task = self._template_index_task
        if task is not None:
            await task
        return self._template_index_status()

    async def _run_template_index(
        self,
        job_id: str,
        sources: list[dict],
    ) -> None:
        job = self._template_index_job
        if job is None or job["jobId"] != job_id:
            return
        await self._activity_lock.acquire()
        job["status"] = "running"
        job["startedAt"] = datetime.now().astimezone().isoformat(timespec="seconds")
        LOGGER.info(
            "Admin template-index job %s started: %d registered spreadsheets",
            job_id,
            len(sources),
        )
        try:
            for index, source in enumerate(sources, start=1):
                if self._index_stop_event.is_set():
                    job["status"] = "paused"
                    break

                spreadsheet_id = source["spreadsheetId"]
                display_name = source["displayName"]
                job["currentSource"] = display_name
                LOGGER.info(
                    "Template-index job %s: source %d/%d (%s)",
                    job_id,
                    index,
                    len(sources),
                    display_name,
                )
                attempt = 0
                while True:
                    if self._index_stop_event.is_set():
                        job["status"] = "paused"
                        break
                    access = self.registry.check_sheet_access(spreadsheet_id)
                    if access.get("status") != "granted":
                        job["failedSources"] += 1
                        job["processedSources"] += 1
                        job["lastErrorType"] = "AccessNotGranted"
                        if access.get("status") == "revoked":
                            await self._notify_revocation(access.get("sheet") or {})
                        LOGGER.warning(
                            "Template-index job %s skipped %s: access not granted",
                            job_id,
                            display_name,
                        )
                        break

                    attempt += 1
                    job["gasRequests"] += 1
                    try:
                        cached = self.registry.cached_sheet_metadata(spreadsheet_id)
                        tabs = await self.gas.call(
                            "sheet_get_metadata",
                            {"spreadsheetId": spreadsheet_id},
                        )
                        tabs = _validate_tab_metadata(tabs)
                        job["knownTabs"] += len(tabs)
                        job["hiddenTabs"] += sum(
                            tab.get("isHidden") is True for tab in tabs
                        )
                        job["protectedTabs"] += sum(
                            (tab.get("protectionCount") or 0) > 0
                            for tab in tabs
                        )
                        skipped_context = (
                            None
                            if job["fullRefresh"]
                            else self._unchanged_context(spreadsheet_id, cached, tabs)
                        )
                        if skipped_context is not None:
                            job["skippedSources"] += 1
                            job["skippedTabs"] += len(tabs)
                            job["skipReason"] = "unchanged_since_last_profile"
                            statuses = [
                                t.get("profileStatus") for t in skipped_context["tabs"]
                            ]
                            job["headersCompleteTabs"] += statuses.count("complete")
                            job["incompleteHeaderTabs"] += statuses.count("partial")
                            LOGGER.info(
                                "Template-index job %s skipped %s: file time and tab "
                                "signature unchanged (tabs=%d)",
                                job_id, display_name, len(tabs),
                            )
                            profile_result = None
                        for tab in ([] if skipped_context is not None else tabs):
                            self.context_index.save_tab_access_observation(
                                spreadsheet_id,
                                tab,
                                "unknown",
                            )
                        if skipped_context is None:
                            self.registry.cache_sheet_metadata(spreadsheet_id, tabs)
                            profile_result = await self._profile_registered_tabs(
                                job,
                                source,
                                tabs,
                                {
                                    str(t.get("sheetId")): t
                                    for t in (cached or {}).get("tabs", [])
                                },
                            )
                            if profile_result is None:
                                break
                            self.context_index.save_source_context(
                                spreadsheet_id,
                                display_name,
                                str(source.get("description") or ""),
                                tabs,
                                _modified_at(tabs),
                            )
                            self.registry.cache_sheet_metadata(spreadsheet_id, tabs)
                        try:
                            await self._review_source_context(job, source)
                        except Exception as error:
                            _log_discovery_failure("ai_review", error, source)
                            job["aiReviewFailures"] += 1
                            job["aiReviewStatus"] = "completed_with_errors"
                            LOGGER.error(
                                "Template-index job %s AI context review failed "
                                "for %s (%s)",
                                job_id,
                                display_name,
                                type(error).__name__,
                            )
                        outcome = job.get("aiReviewStatus")
                        if outcome and outcome not in {
                            "queued",
                            "running",
                            "paused",
                        }:
                            job["aiReviewOutcomes"].append(outcome)
                    except Exception as error:
                        retry_delay = _index_rate_limit_delay(error, attempt)
                        if retry_delay is None:
                            _log_discovery_failure("source_index", error, source)
                            job["failedSources"] += 1
                            job["processedSources"] += 1
                            job["lastErrorType"] = type(error).__name__
                            LOGGER.error(
                                "Template-index job %s failed for %s (%s)",
                                job_id,
                                display_name,
                                type(error).__name__,
                            )
                            if _is_access_denied(error):
                                await self._notify_revocation(
                                    access.get("sheet") or {}
                                )
                            break

                        job["status"] = "paused"
                        job["retryCount"] += 1
                        job["retryAt"] = (
                            datetime.now().astimezone()
                            + timedelta(seconds=retry_delay)
                        ).isoformat(timespec="seconds")
                        job["lastErrorType"] = type(error).__name__
                        LOGGER.warning(
                            "Template-index job %s paused at %s for API quota "
                            "(attempt=%d, retry_in=%ds, retry_at=%s)",
                            job_id,
                            display_name,
                            attempt,
                            retry_delay,
                            job["retryAt"],
                        )
                        if await self._wait_for_index_retry(retry_delay):
                            job["status"] = "running"
                            job["retryAt"] = None
                            LOGGER.info(
                                "Template-index job %s resuming at %s",
                                job_id,
                                display_name,
                            )
                            continue
                        break

                    job["indexedSources"] += 1
                    job["processedSources"] += 1
                    job["lastErrorType"] = None
                    if profile_result is None:  # değişmediği için atlandı
                        break
                    LOGGER.info(
                        "Template-index job %s indexed %s: tabs=%d "
                        "profiled_columns=%d profiled_rows=%d context_changes=%d",
                        job_id,
                        display_name,
                        len(tabs),
                        profile_result["columns"],
                        profile_result["rows"],
                        profile_result["changes"],
                    )
                    for tab_index, tab in enumerate(tabs, start=1):
                        LOGGER.info(
                            "Template-index job %s: tab %d/%d (%s; "
                            "rows=%d columns=%d indexed_headers=%d)",
                            job_id,
                            tab_index,
                            len(tabs),
                            tab["name"],
                            tab.get("dataRows", 0),
                            tab.get("dataColumns", 0),
                            len(tab.get("headers", [])),
                        )
                    break

                if job["status"] == "paused":
                    break

            if job["status"] != "paused":
                covered_tabs = job["profiledTabs"] + job["skippedTabs"]
                job["unknownAccessTabs"] = max(
                    0,
                    job["knownTabs"]
                    - covered_tabs
                    - job["inaccessibleTabs"],
                )
                job["discoveryMetrics"] = {
                    "run": {
                        "registeredSources": job["totalSources"],
                        "knownTabs": job["knownTabs"],
                        "profiledTabs": job["profiledTabs"],
                        "skippedSources": job["skippedSources"],
                        "skippedTabs": job["skippedTabs"],
                        "skipReason": job["skipReason"],
                        "incrementalTabs": job["incrementalTabs"],
                        "fullTabs": job["fullTabs"],
                        "gasRequests": job["gasRequests"],
                        "inaccessibleTabs": job["inaccessibleTabs"],
                        "unknownAccessTabs": job["unknownAccessTabs"],
                        "hiddenTabs": job["hiddenTabs"],
                        "protectedTabs": job["protectedTabs"],
                        "headersCompleteTabs": job["headersCompleteTabs"],
                        "incompleteHeaderTabs": job["incompleteHeaderTabs"],
                        "profileCoveragePercent": round(
                            covered_tabs / job["knownTabs"] * 100
                        ) if job["knownTabs"] else 0,
                        "headerCompletenessPercent": round(
                            job["headersCompleteTabs"]
                            / covered_tabs
                            * 100
                        ) if covered_tabs else 0,
                        "contextChanges": job["contextChanges"],
                        "aiReviewFailures": job["aiReviewFailures"],
                        "claudeRequests": job["claudeRequests"],
                        "estimatedTokens": job["estimatedTokens"],
                        "routerEstimatedTokens": job["routerEstimatedTokens"],
                        "actualTokens": job["actualTokens"],
                    },
                    "memory": self.context_index.discovery_metrics(),
                }
                outcomes = set(job["aiReviewOutcomes"])
                if not job["aiReviewEnabled"]:
                    job["aiReviewStatus"] = "disabled"
                elif job["aiReviewFailures"]:
                    job["aiReviewStatus"] = "completed_with_errors"
                elif "budget_exhausted" in outcomes:
                    job["aiReviewStatus"] = "budget_exhausted"
                elif job["aiReviewSources"]:
                    job["aiReviewStatus"] = (
                        "completed_with_skips"
                        if outcomes.intersection({
                            "current",
                            "skipped_api_unavailable",
                            "skipped_no_profile",
                        })
                        else "completed"
                    )
                elif "current" in outcomes:
                    job["aiReviewStatus"] = "current"
                elif "skipped_api_unavailable" in outcomes:
                    job["aiReviewStatus"] = "skipped_api_unavailable"
                elif "skipped_no_profile" in outcomes:
                    job["aiReviewStatus"] = "skipped_no_profile"
                else:
                    job["aiReviewStatus"] = "not_run"
                # Eksik başlık hata değildir (operatör kararı, 2026-12-08; CAKISMALAR Ç7): durumu etkilemez.
                job["status"] = (
                    "completed_with_errors"
                    if (
                        job["failedSources"]
                        or job["inaccessibleTabs"]
                        or job["contextIdeaFailures"]
                        or job["aiReviewFailures"]
                    )
                    else "completed"
                )
                job["completedAt"] = datetime.now().astimezone().isoformat(
                    timespec="seconds"
                )
                job["currentSource"] = None
            LOGGER.info(
                "Admin template-index job %s %s: indexed=%d failed=%d "
                "processed=%d/%d GAS requests=%d profile_tabs=%d "
                "profile_columns=%d profile_rows=%d incomplete_headers=%d "
                "hidden_tabs=%d protected_tabs=%d inaccessible_tabs=%d "
                "context_changes=%d AI_sources=%d AI_tabs=%d "
                "AI_failures=%d Claude_requests=%d estimated_tokens=%d",
                job_id,
                job["status"],
                job["indexedSources"],
                job["failedSources"],
                job["processedSources"],
                job["totalSources"],
                job["gasRequests"],
                job["profiledTabs"],
                job["profiledColumns"],
                job["profiledRows"],
                job["incompleteHeaderTabs"],
                job["hiddenTabs"],
                job["protectedTabs"],
                job["inaccessibleTabs"],
                job["contextChanges"],
                job["aiReviewSources"],
                job["aiReviewedTabs"],
                job["aiReviewFailures"],
                job["claudeRequests"],
                job["estimatedTokens"],
            )
        except Exception as error:
            job["status"] = "failed"
            job["lastErrorType"] = type(error).__name__
            job["completedAt"] = datetime.now().astimezone().isoformat(
                timespec="seconds"
            )
            LOGGER.exception(
                "Admin template-index job %s stopped unexpectedly",
                job_id,
            )
        finally:
            if job["status"] != "paused":
                job["currentSource"] = None
            self._activity_lock.release()

    def _incremental_base(
        self, spreadsheet_id: str, tab: dict, previous: dict | None, full_refresh: bool
    ) -> tuple[dict, int] | None:
        """Yalnızca eklenen satırları okumak için (kayıtlı profil, ilk yeni satır) döndürür.

        Koşullar: aynı sütun sayısı ve başlıklar, satır sayısı arttı, kayıtlı profil o satır
        sayısına karşılık geliyor, tarih serisi yok ve son tam okuma yeterince yeni.
        shortcut: mevcut satırların sonradan düzenlenmesi görülmez; FULL_REFRESH_AFTER_SECONDS
        sonra veya `fullRefresh` ile tam okuma yapılır.
        """
        if full_refresh or previous is None or not tab["dataColumns"]:
            return None
        if (
            previous.get("dataColumns") != tab["dataColumns"]
            or previous.get("headers") != tab.get("headers")
            or not 0 < previous.get("dataRows", 0) < tab["dataRows"]
        ):
            return None
        old = self.context_index.get_tab_profile(
            spreadsheet_id, str(tab.get("sheetId") or tab.get("name"))
        )
        if (
            old is None
            or old.get("sampledRows") != previous["dataRows"] - 1
            or any(c.get("series") for c in old.get("columns", []))
            or time.time() - old.get("fullProfiledAt", 0) > FULL_REFRESH_AFTER_SECONDS
        ):
            return None
        return old, previous["dataRows"] + 1

    def _unchanged_context(
        self,
        spreadsheet_id: str,
        cached: dict | None,
        tabs: list[dict],
    ) -> dict | None:
        """Gece döngüsüyle aynı kural: dosya zamanı + sekme imzası aynı ve her dolu
        sekmenin profili kayıtlıysa mevcut bağlamı döndürür, aksi halde None.

        shortcut: Apps Script'te sekme düzeyinde değişim zamanı yok; imza satır/sütun
        sayısı ve başlıklara bakar, dosya zamanı aynıysa içerik değişmemiş sayılır.
        """
        modified_at = _modified_at(tabs)
        context = self.context_index.get_source_context(spreadsheet_id)
        if (
            cached is None
            or context is None
            or not modified_at
            or modified_at != context.get("modifiedAt")
            or _metadata_signature(cached.get("tabs", []))
            != _metadata_signature(tabs)
        ):
            return None
        profiled = {
            item.get("sheetId"): item.get("profileStatus")
            for item in context.get("tabs", [])
        }
        for tab in tabs:
            if tab["dataColumns"] and profiled.get(
                str(tab.get("sheetId") or tab.get("name"))
            ) not in {"complete", "partial"}:
                return None
        return context

    def _template_index_status(self) -> dict:
        if self._template_index_job is None:
            return {"status": "idle"}
        return dict(self._template_index_job)

    async def _wait_for_index_retry(self, delay_seconds: int) -> bool:
        try:
            await asyncio.wait_for(
                self._index_stop_event.wait(),
                timeout=delay_seconds,
            )
        except asyncio.TimeoutError:
            return True
        return False

    @staticmethod
    def _new_ai_review_job(
        job_id: str,
        *,
        enabled: bool,
        nightly_run_date: str | None = None,
        ai_intensity: str = "medium",
    ) -> dict:
        policy = AI_REVIEW_LEVELS[ai_intensity]
        return {
            "jobId": job_id,
            "aiReviewEnabled": enabled,
            "aiIntensity": ai_intensity,
            "maxAiCalls": policy["maxCalls"],
            "maxEstimatedTokens": policy["maxEstimatedTokens"],
            "refreshMode": policy["refreshMode"],
            "nightlyRunDate": nightly_run_date,
            "aiReviewSkippedSources": 0,
            "aiReviewFailures": 0,
            "aiReviewStatus": "queued" if enabled else "disabled",
            "claudeRequests": 0,
            "estimatedTokens": 0,
            "routerEstimatedTokens": 0,
            "actualTokens": 0,
            "inaccessibleTabs": 0,
            "headersCompleteTabs": 0,
            "status": "running",
            "retryCount": 0,
            "retryAt": None,
            "lastErrorType": None,
            "aiQuotaWaitSeconds": 0,
            "aiQuotaRetryAfterSeconds": None,
            "aiQuotaNotified": False,
            "aiReviewedTabs": 0,
            "aiReviewSources": 0,
            "aiSourceNotesStored": 0,
            "aiReviewOutcomes": [],
        }

    async def _run_nightly_ai_review(self, job: dict, source: dict) -> None:
        try:
            await self._review_source_context(job, source)
        except Exception as error:
            _log_discovery_failure("ai_review", error, source)
            job["aiReviewFailures"] += 1
            job["aiReviewStatus"] = "completed_with_errors"
            LOGGER.error(
                "Nightly AI context review failed for %s (%s)",
                source["displayName"],
                type(error).__name__,
            )

    async def _review_source_context(self, job: dict, source: dict) -> None:
        if not job["aiReviewEnabled"]:
            job["aiReviewSkippedSources"] += 1
            job["aiReviewStatus"] = "disabled"
            return
        if not self._reviewer_is_enabled() or self.context_reviewer is None:
            job["aiReviewSkippedSources"] += 1
            job["aiReviewStatus"] = "skipped_api_unavailable"
            LOGGER.info(
                "Template-index job %s skipped AI context review for %s: "
                "reviewer or API key unavailable",
                job["jobId"],
                source["displayName"],
            )
            return

        evidence = self.context_index.ai_review_evidence(source["spreadsheetId"])
        if evidence is None or (
            not evidence["evidence"]["tabs"]
            and not evidence["evidence"].get("accessObservations")
        ):
            job["aiReviewSkippedSources"] += 1
            job["aiReviewStatus"] = "skipped_no_profile"
            return
        note_quality = evidence.get("noteQuality", {})
        refresh_mode = job.get("refreshMode", "due")
        refresh_weak_notes = (
            refresh_mode == "weak"
            and note_quality.get("weakNotes", 0) > 0
        )
        force_refresh = refresh_mode == "all"
        if not evidence["due"] and not refresh_weak_notes and not force_refresh:
            job["aiReviewSkippedSources"] += 1
            job["aiReviewStatus"] = "current"
            LOGGER.info(
                "Template-index job %s reused current AI notes for %s",
                job["jobId"],
                source["displayName"],
            )
            return

        groups = []
        current_group = []
        source_evidence = evidence["evidence"]
        profiles_by_id = {
            tab["sheetId"]: tab
            for tab in source_evidence["tabs"]
        }
        source_access_catalog = source_evidence.get("accessObservations", [])
        source_tab_catalog = [
            {
                "name": observation["name"][:100],
                "sampledRows": profile.get("sampledRows", 0),
                "columnCount": len(profile.get("columns", [])),
                "headersComplete": profile.get("headersComplete", False),
                "columnsTruncated": profile.get("columnsTruncated", False),
                "visibility": observation.get("visibility", "unknown"),
                "protectionCount": observation.get("protectionCount"),
                "accessStatus": observation.get("accessStatus", "unknown"),
            }
            for observation in source_access_catalog[:MAX_AI_SOURCE_TAB_CATALOG]
            for profile in [
                profiles_by_id.get(observation.get("sheetId"), {})
            ]
        ]
        if not source_tab_catalog:
            source_tab_catalog = [
                {
                    "name": tab["name"][:100],
                    "sampledRows": tab["sampledRows"],
                    "columnCount": len(tab["columns"]),
                    "headersComplete": tab["headersComplete"],
                    "columnsTruncated": tab["columnsTruncated"],
                    "visibility": tab.get("visibility", "unknown"),
                    "protectionCount": tab.get("protectionCount"),
                    "accessStatus": tab.get("accessStatus", "unknown"),
                }
                for tab in source_evidence["tabs"][:MAX_AI_SOURCE_TAB_CATALOG]
            ]
        review_base = {
            "displayName": source_evidence["displayName"],
            "description": source_evidence["description"],
            "knownTabCount": source_evidence.get(
                "knownTabCount",
                len(source_evidence["tabs"]),
            ),
            "sourceTabCatalogTruncated": (
                source_evidence.get(
                    "knownTabCount",
                    len(source_evidence["tabs"]),
                ) > MAX_AI_SOURCE_TAB_CATALOG
            ),
            "sourceTabCatalog": source_tab_catalog,
            "accessObservations": source_access_catalog[:40],
            "adminHints": KnowledgeStore().hint_texts(source["spreadsheetId"]),
        }
        for tab in source_evidence["tabs"]:
            trial = current_group + [tab]
            trial_size = len(json.dumps(
                {**review_base, "tabs": trial},
                ensure_ascii=False,
            ))
            if current_group and trial_size > MAX_AI_EVIDENCE_CHARS_PER_CALL:
                groups.append(current_group)
                current_group = [tab]
            else:
                current_group = trial
            if len(json.dumps(current_group, ensure_ascii=False)) > (
                MAX_AI_EVIDENCE_CHARS_PER_CALL
            ):
                job["aiReviewFailures"] += 1
                job["aiReviewStatus"] = "failed_oversized_profile"
                LOGGER.error(
                    "Template-index job %s cannot review oversized profile %s/%s",
                    job["jobId"],
                    source["displayName"],
                    tab["name"],
                )
                return
        if current_group:
            groups.append(current_group)
        if not groups and source_access_catalog:
            groups.append([])

        source_note = None
        last_model_name = ""
        reviewed_tab_count = 0
        for group_index, group in enumerate(groups, start=1):
            safe_evidence = {**review_base, "tabs": group}
            serialized_size = len(json.dumps(safe_evidence, ensure_ascii=False))
            estimated_tokens = (serialized_size + 2) // 3 + 1800
            if (
                job["claudeRequests"] >= job["maxAiCalls"]
                or job["estimatedTokens"] + estimated_tokens
                > job["maxEstimatedTokens"]
            ):
                job["aiReviewSkippedSources"] += 1
                job["aiReviewStatus"] = "budget_exhausted"
                LOGGER.warning(
                    "Template-index job %s AI budget exhausted before %s "
                    "group %d/%d",
                    job["jobId"],
                    source["displayName"],
                    group_index,
                    len(groups),
                )
                return
            nightly_run_date = job.get("nightlyRunDate")
            if nightly_run_date and not self.store.reserve_nightly_ai_call(
                nightly_run_date,
                estimated_tokens,
                max_calls=job["maxAiCalls"],
                max_tokens=job["maxEstimatedTokens"],
            ):
                job["aiReviewSkippedSources"] += 1
                job["aiReviewStatus"] = "budget_exhausted"
                LOGGER.warning(
                    "Nightly discovery AI budget exhausted for %s",
                    source["displayName"],
                )
                return
            attempt = 0
            while True:
                if self._index_stop_event.is_set():
                    job["status"] = "paused"
                    job["aiReviewStatus"] = "paused"
                    return
                attempt += 1
                job["claudeRequests"] += 1
                job["estimatedTokens"] += estimated_tokens
                try:
                    review = await self.context_reviewer(safe_evidence)
                    if not isinstance(review, dict):
                        raise ValueError("AI context review is not an object")
                    if (
                        not isinstance(review.get("sourceNote"), dict)
                        or not isinstance(review.get("tabs"), list)
                    ):
                        raise ValueError("AI context review shape is invalid")
                    job["routerEstimatedTokens"] += int(
                        review.get("estimatedTokens") or 0
                    )
                    job["actualTokens"] += int(review.get("actualTokens") or 0)
                    if review["tabs"]:
                        self.context_index.save_ai_context_notes(
                            source["spreadsheetId"],
                            evidence["sourceFingerprint"],
                            None,
                            review["tabs"],
                            str(review.get("model") or ""),
                        )
                    source_note = review["sourceNote"]
                    last_model_name = str(review.get("model") or "")
                    reviewed_tab_count += len(group)  # grup işlendi; atlanan sekme sonraki turda
                    job["aiReviewedTabs"] += len(review["tabs"])
                    job["aiReviewStatus"] = "running"
                    LOGGER.info(
                        "Template-index job %s AI context reviewed %s "
                        "(group %d/%d, tabs=%d, model=%s)",
                        job["jobId"],
                        source["displayName"],
                        group_index,
                        len(groups),
                        len(group),
                        review.get("model", "unknown"),
                    )
                    break
                except Exception as error:
                    retry_delay = _index_rate_limit_delay(error, attempt)
                    if retry_delay is None:
                        _log_discovery_failure("ai_context_review", error, source)
                        job["aiReviewFailures"] += 1
                        job["aiReviewStatus"] = "completed_with_errors"
                        LOGGER.error(
                            "Template-index job %s AI context review failed "
                            "for %s (%s)",
                            job["jobId"],
                            source["displayName"],
                            type(error).__name__,
                        )
                        return

                    job["status"] = "paused"
                    job["retryCount"] += 1
                    job["aiQuotaWaitSeconds"] += retry_delay
                    job["retryAt"] = (
                        datetime.now().astimezone()
                        + timedelta(seconds=retry_delay)
                    ).isoformat(timespec="seconds")
                    job["lastErrorType"] = type(error).__name__
                    LOGGER.warning(
                        "Template-index job %s waiting for Anthropic rate limit "
                        "(source=%s, attempt=%d, wait=%ds, retry_at=%s)",
                        job["jobId"],
                        source["displayName"],
                        attempt,
                        retry_delay,
                        job["retryAt"],
                    )
                    if (
                        job["aiQuotaWaitSeconds"] >= 3600
                        and not job["aiQuotaNotified"]
                        and self.notify_ai_quota is not None
                    ):
                        try:
                            await self.notify_ai_quota("service_outage", "Claude")
                            job["aiQuotaNotified"] = True
                        except Exception as notify_error:
                            LOGGER.error(
                                "Could not notify upper mind about Claude rate limit "
                                "wait (%s)",
                                type(notify_error).__name__,
                            )
                    if nightly_run_date:
                        job["aiQuotaRetryAfterSeconds"] = retry_delay
                        job["aiReviewStatus"] = "quota_deferred"
                        return
                    if not await self._wait_for_index_retry(retry_delay):
                        job["aiReviewStatus"] = "paused"
                        return
                    job["status"] = "running"
                    job["retryAt"] = None
                    LOGGER.info(
                        "Template-index job %s resuming Claude review for %s",
                        job["jobId"],
                        source["displayName"],
                    )

        if source_note is None or reviewed_tab_count != len(source_evidence["tabs"]):
            return
        try:
            self.context_index.save_ai_context_notes(
                source["spreadsheetId"],
                evidence["sourceFingerprint"],
                source_note,
                [],
                last_model_name or "unknown",
            )
        except Exception as error:
            _log_discovery_failure("ai_source_note_save", error, source)
            job["aiReviewFailures"] += 1
            job["aiReviewStatus"] = "completed_with_errors"
            LOGGER.error(
                "Template-index job %s could not save source AI note for %s "
                "(%s)",
                job["jobId"],
                source["displayName"],
                type(error).__name__,
            )
            return
        job["aiReviewSources"] += 1
        job["aiSourceNotesStored"] += 1
        job["aiReviewStatus"] = "completed"

    async def _profile_registered_tabs(
        self,
        job: dict,
        source: dict,
        tabs: list[dict],
        previous_tabs: dict | None = None,
    ) -> dict | None:
        spreadsheet_id = source["spreadsheetId"]
        log_label = job.get("logLabel", "Template-index job")
        totals = {
            "tabs": 0,
            "columns": 0,
            "rows": 0,
            "changes": 0,
            "incompleteHeaders": 0,
            "headersComplete": 0,
            "inaccessibleTabs": 0,
        }
        for tab_index, tab in enumerate(tabs, start=1):
            base = self._incremental_base(
                spreadsheet_id, tab, (previous_tabs or {}).get(str(tab.get("sheetId"))),
                job.get("fullRefresh", False),
            )
            while True:
                first_row = base[1] if base else 2
                expected_rows = max(tab["dataRows"] - first_row + 1, 0)
                tab_unavailable = False
                if tab["dataColumns"] == 0:
                    batches = []
                else:
                    row_blocks, strips = _profile_plan(
                        tab["dataRows"], tab["dataColumns"], first_row
                    )
                    batches = []
                    for (start_row, requested_rows), (
                        start_column,
                        requested_columns,
                    ) in itertools.product(row_blocks, strips):
                        if self._index_stop_event.is_set():
                            job["status"] = "paused"
                            return None
                        params = {
                            "spreadsheetId": spreadsheet_id,
                            "sheetName": tab["name"],
                            "startRow": start_row,
                            "rowCount": requested_rows,
                            "startColumn": start_column,
                            "columnCount": requested_columns,
                        }
                        attempt = 0
                        while True:
                            if self._index_stop_event.is_set():
                                job["status"] = "paused"
                                return None
                            attempt += 1
                            job["gasRequests"] += 1
                            try:
                                call_started = time.monotonic()
                                batch = await self.gas.call(
                                    "sheet_profile_batch",
                                    params,
                                )
                                LOGGER.info(
                                    "%s %s: profile batch %s/%s rows=%d cols=%d "
                                    "round_trip=%.1fs gas_ms=%s",
                                    log_label,
                                    job["jobId"],
                                    source["displayName"],
                                    tab["name"],
                                    requested_rows,
                                    requested_columns,
                                    time.monotonic() - call_started,
                                    batch.get("timingMs") if isinstance(batch, dict) else None,
                                )
                                break
                            except Exception as error:
                                retry_delay = _index_rate_limit_delay(error, attempt)
                                if retry_delay is None:
                                    if not _is_tab_access_unavailable(error):
                                        raise
                                    tab_unavailable = True
                                    tab["accessStatus"] = "inaccessible"
                                    tab["accessErrorType"] = type(error).__name__
                                    tab["accessCauseHint"] = _access_cause_hint(
                                        tab,
                                        error,
                                    )
                                    self.context_index.save_tab_access_observation(
                                        spreadsheet_id,
                                        tab,
                                        "inaccessible",
                                        error_type=type(error).__name__,
                                        cause_hint=tab["accessCauseHint"],
                                    )
                                    job["inaccessibleTabs"] += 1
                                    job["lastErrorType"] = type(error).__name__
                                    LOGGER.warning(
                                        "%s %s could not profile tab %s "
                                        "(%s; cause=%s)",
                                        log_label,
                                        job["jobId"],
                                        tab["name"],
                                        type(error).__name__,
                                        tab["accessCauseHint"],
                                    )
                                    break
                                job["status"] = "paused"
                                job["retryCount"] += 1
                                job["retryAt"] = (
                                    datetime.now().astimezone()
                                    + timedelta(seconds=retry_delay)
                                ).isoformat(timespec="seconds")
                                job["lastErrorType"] = type(error).__name__
                                LOGGER.warning(
                                    "%s %s paused while profiling "
                                    "%s/%s at API quota "
                                    "(attempt=%d, retry_in=%ds, retry_at=%s)",
                                    log_label,
                                    job["jobId"],
                                    source["displayName"],
                                    tab["name"],
                                    attempt,
                                    retry_delay,
                                    job["retryAt"],
                                )
                                if not await self._wait_for_index_retry(retry_delay):
                                    return None
                                job["status"] = "running"
                                job["retryAt"] = None
                                LOGGER.info(
                                    "%s %s resuming profile "
                                    "%s/%s",
                                    log_label,
                                    job["jobId"],
                                    source["displayName"],
                                    tab["name"],
                                )
                        if tab_unavailable:
                            break
                        if (
                            not isinstance(batch, dict)
                            or batch.get("sheetName") != tab["name"]
                            or batch.get("startRow") != start_row
                            or batch.get("rowCount") != (
                                0 if expected_rows == 0 else requested_rows
                            )
                            or batch.get("dataColumns") != tab["dataColumns"]
                            or batch.get("startColumn", 1) != start_column
                            or batch.get("columnCount", len(batch.get("columns", [])))
                            != requested_columns
                        ):
                            raise ValueError("Invalid or stale Sheet profile batch")
                        batches.append(batch)
                    if tab_unavailable:
                        break

                if tab_unavailable:
                    break

                profile = aggregate_profile_batches(tab, batches, first_row)
                if base is not None:
                    merged = merge_profile_increment(base[0], profile)
                    if merged is None:  # yapı değişmiş: tam okumaya dön
                        base = None
                        continue
                    profile = merged
                break
            if tab_unavailable:
                tab["profileStatus"] = "inaccessible"
                totals["inaccessibleTabs"] += 1
                continue
            profile["fullProfiledAt"] = base[0]["fullProfiledAt"] if base else time.time()
            profile["growth"] = _growth(
                (previous_tabs or {}).get(str(tab.get("sheetId"))), tab,
                (base[0] if base else self.context_index.get_tab_profile(
                    spreadsheet_id, str(tab.get("sheetId") or tab.get("name"))
                ) or {}).get("growth"),
            )
            mode = "incrementalTabs" if base else "fullTabs"
            job[mode] = job.get(mode, 0) + 1
            tab["accessStatus"] = "accessible"
            tab["accessErrorType"] = ""
            tab["accessCauseHint"] = ""
            self.context_index.save_tab_access_observation(
                spreadsheet_id,
                tab,
                "accessible",
            )
            stored = self.context_index.save_tab_profile(
                spreadsheet_id,
                tab,
                profile,
            )
            clean_profile = stored["profile"]
            if not clean_profile["columnsTruncated"] and not any(
                column.get("series") for column in clean_profile["columns"]
            ):
                # Seri/kesme varsa GAS metadata başlıkları kalır; atlama imzası bozulmasın.
                tab["headers"] = [
                    column["header"]
                    for column in clean_profile["columns"]
                ]
            tab["headersTruncated"] = clean_profile["columnsTruncated"]
            tab["profileStatus"] = (
                "complete"
                if clean_profile["headersComplete"]
                else "partial"
            )
            tab["contextText"] = stored["contextText"]
            mismatches = stored["mismatches"]
            job["profiledTabs"] += 1
            job["profiledColumns"] += len(clean_profile["columns"])
            job["profiledRows"] += clean_profile["sampledRows"]
            if not clean_profile["headersComplete"]:
                job["incompleteHeaderTabs"] = (
                    job.get("incompleteHeaderTabs", 0) + 1
                )
            else:
                job["headersCompleteTabs"] += 1
            job["contextChanges"] += len(mismatches)
            totals["tabs"] += 1
            totals["columns"] += len(clean_profile["columns"])
            totals["rows"] += clean_profile["sampledRows"]
            totals["changes"] += len(mismatches)
            totals["incompleteHeaders"] += int(
                not clean_profile["headersComplete"]
            )
            totals["headersComplete"] += int(clean_profile["headersComplete"])
            LOGGER.info(
                "%s %s: tab %d/%d profiled (%s; "
                "rows=%d/%d columns=%d headers_complete=%s blank_rows=%d "
                "context_changes=%d)",
                log_label,
                job["jobId"],
                tab_index,
                len(tabs),
                tab["name"],
                clean_profile["sampledRows"],
                expected_rows,
                len(clean_profile["columns"]),
                clean_profile["headersComplete"],
                clean_profile["blankRows"],
                len(mismatches),
            )
            for mismatch in mismatches:
                if self.record_context_mismatch is None:
                    continue
                try:
                    self.record_context_mismatch({
                        "source": source,
                        "tab": tab,
                        "mismatch": mismatch,
                    })
                except Exception:
                    job["contextIdeaFailures"] += 1
                    LOGGER.exception(
                        "%s could not record a context improvement idea "
                        "(source=%s, tab=%s, column=%s)",
                        log_label,
                        source["displayName"],
                        tab["name"],
                        mismatch["columnIndex"],
                    )
        return totals

    async def _scan_source(
        self,
        source: dict,
        run_date: str,
        ai_intensity: str = "medium",
    ) -> dict:
        spreadsheet_id = source["spreadsheet_id"]
        lease_owner = source["leaseOwner"]
        ai_source = {
            "spreadsheetId": spreadsheet_id,
            "displayName": (
                source.get("display_name")
                or source.get("displayName")
                or spreadsheet_id
            ),
            "description": source.get("description") or "",
        }
        access = {}
        tabs = []
        current_tab = None
        try:
            cached = self.registry.cached_sheet_metadata(spreadsheet_id)
            access = self.registry.check_sheet_access(spreadsheet_id)
            if access.get("status") != "granted":
                if access.get("status") == "revoked":
                    await self._notify_revocation(access.get("sheet") or {})
                self.store.record_scan_failure(
                    spreadsheet_id,
                    lease_owner,
                    "AccessNotGranted",
                )
                return {"scanned": 0, "changed": 0, "failed": 1}
            metadata = await self.gas.call(
                "sheet_get_metadata",
                {"spreadsheetId": spreadsheet_id},
            )
            tabs = _validate_tab_metadata(metadata)
            modified_at = _modified_at(tabs)
            inventory_unchanged = (
                cached is not None
                and _metadata_signature(cached.get("tabs", []))
                == _metadata_signature(tabs)
            )
            state = self.store.source_state(spreadsheet_id)
            has_snapshots = bool(self.store.snapshot_names(spreadsheet_id))
            context = self.context_index.get_source_context(spreadsheet_id)
            context_stale = (
                context is None
                or bool(
                    modified_at
                    and modified_at != context.get("modifiedAt")
                )
            )
            if (
                state
                and state.get("last_scan_at") is not None
                and modified_at
                and modified_at == state.get("last_modified_at")
                and inventory_unchanged
                and has_snapshots
                and not context_stale
            ):
                self.registry.cache_sheet_metadata(spreadsheet_id, tabs)
                self.store.record_unchanged_scan(
                    spreadsheet_id,
                    lease_owner,
                    modified_at,
                    run_date=run_date,
                )
                ai_job = self._new_ai_review_job(
                    f"nightly-{uuid.uuid4().hex[:12]}",
                    enabled=True,
                    nightly_run_date=run_date,
                    ai_intensity=ai_intensity,
                )
                await self._run_nightly_ai_review(ai_job, ai_source)
                result = {
                    "scanned": 1,
                    "changed": 0,
                    "failed": 0,
                    "aiReviewedSources": ai_job["aiReviewSources"],
                    "aiReviewedTabs": ai_job["aiReviewedTabs"],
                    "aiReviewFailures": ai_job["aiReviewFailures"],
                }
                if ai_job["aiQuotaRetryAfterSeconds"]:
                    self.store.defer_source_scan(
                        spreadsheet_id,
                        ai_job["aiQuotaRetryAfterSeconds"],
                    )
                    result["retryAfterSeconds"] = ai_job[
                        "aiQuotaRetryAfterSeconds"
                    ]
                    result["retryReason"] = "claude_rate_limit"
                return result

            self.registry.cache_sheet_metadata(spreadsheet_id, tabs)
            for tab in tabs:
                self.context_index.save_tab_access_observation(
                    spreadsheet_id,
                    tab,
                    "unknown",
                )
            snapshots = []
            for tab in tabs:
                current_tab = tab
                rows = tab.get("dataRows", 0)
                columns = tab.get("dataColumns", 0)
                is_hidden = tab.get("isHidden")
                protection_count = tab.get("protectionCount")
                if (
                    rows > MAX_SNAPSHOT_ROWS
                    or rows * columns > MAX_SNAPSHOT_CELLS
                ):
                    raise ValueError("SnapshotLimitExceeded")
                access = self.registry.check_sheet_access(spreadsheet_id)
                if access.get("status") != "granted":
                    if access.get("status") == "revoked":
                        await self._notify_revocation(access.get("sheet") or {})
                    raise ValueError("AccessNotGranted")
                try:
                    csv_text = await self.gas.call(
                        "sheet_export_csv",
                        {
                            "spreadsheetId": spreadsheet_id,
                            "sheetName": tab["name"],
                            "maxCells": MAX_SNAPSHOT_CELLS,
                            "maxCharacters": MAX_SNAPSHOT_CHARS,
                        },
                    )
                except Exception as error:
                    if _is_tab_access_unavailable(error):
                        tab["accessStatus"] = "inaccessible"
                        tab["accessErrorType"] = type(error).__name__
                        tab["accessCauseHint"] = _access_cause_hint(tab, error)
                        self.context_index.save_tab_access_observation(
                            spreadsheet_id,
                            tab,
                            "inaccessible",
                            error_type=type(error).__name__,
                            cause_hint=tab["accessCauseHint"],
                        )
                    raise
                if (
                    not isinstance(csv_text, str)
                    or len(csv_text) > MAX_SNAPSHOT_CHARS
                ):
                    raise ValueError("InvalidCsvResponse")
                tab["accessStatus"] = "accessible"
                self.context_index.save_tab_access_observation(
                    spreadsheet_id,
                    tab,
                    "accessible",
                )
                snapshots.append(_snapshot_from_csv(tab, csv_text))

            recorded = self.store.record_scan(
                spreadsheet_id,
                lease_owner,
                modified_at,
                snapshots,
                run_date=run_date,
            )
            profile_result = {"tabs": 0, "columns": 0, "rows": 0, "changes": 0}
            if context_stale or recorded["changes"]:
                profile_job = {
                    **self._new_ai_review_job(
                        f"nightly-{uuid.uuid4().hex[:12]}",
                        enabled=True,
                        nightly_run_date=run_date,
                        ai_intensity=ai_intensity,
                    ),
                    "gasRequests": 0,
                    "profiledTabs": 0,
                    "profiledColumns": 0,
                    "profiledRows": 0,
                    "contextChanges": 0,
                    "contextIdeaFailures": 0,
                    "retryCount": 0,
                    "retryAt": None,
                    "lastErrorType": None,
                    "logLabel": "Nightly context refresh",
                }
                profile_result = await self._profile_registered_tabs(
                    profile_job,
                    ai_source,
                    tabs,
                )
                if profile_result is None:
                    raise RuntimeError("Nightly context refresh was interrupted")
                self.context_index.save_source_context(
                    spreadsheet_id,
                    ai_source["displayName"],
                    ai_source["description"],
                    tabs,
                    modified_at,
                )
                self.registry.cache_sheet_metadata(spreadsheet_id, tabs)
            else:
                profile_job = self._new_ai_review_job(
                    f"nightly-{uuid.uuid4().hex[:12]}",
                    enabled=True,
                    nightly_run_date=run_date,
                    ai_intensity=ai_intensity,
                )
            await self._run_nightly_ai_review(profile_job, ai_source)
            result = {
                "scanned": 1,
                "changed": int(bool(recorded["changes"])),
                "failed": 0,
                "profiledTabs": profile_result["tabs"],
                "contextChanges": profile_result["changes"],
                "aiReviewedSources": profile_job["aiReviewSources"],
                "aiReviewedTabs": profile_job["aiReviewedTabs"],
                "aiReviewFailures": profile_job["aiReviewFailures"],
            }
            if profile_job["aiQuotaRetryAfterSeconds"]:
                self.store.defer_source_scan(
                    spreadsheet_id,
                    profile_job["aiQuotaRetryAfterSeconds"],
                )
                result["retryAfterSeconds"] = profile_job[
                    "aiQuotaRetryAfterSeconds"
                ]
                result["retryReason"] = "claude_rate_limit"
            return result
        except Exception as error:
            retry_delay = _index_rate_limit_delay(error, 1)
            if retry_delay:
                LOGGER.warning(
                    "Discovery paused for API quota at source %s "
                    "(retry_in=%ds)",
                    source.get("display_name", spreadsheet_id),
                    retry_delay,
                )
            else:
                LOGGER.error(
                    "Allowlisted spreadsheet discovery scan failed (%s)",
                    type(error).__name__,
                )
            self.store.record_scan_failure(
                spreadsheet_id,
                lease_owner,
                type(error).__name__,
                retry_after_seconds=retry_delay,
            )
            ai_job = None
            if (
                current_tab is not None
                and _is_tab_access_unavailable(error)
            ):
                current_tab["accessStatus"] = "inaccessible"
                current_tab["accessErrorType"] = type(error).__name__
                current_tab["accessCauseHint"] = _access_cause_hint(
                    current_tab,
                    error,
                )
                self.context_index.save_tab_access_observation(
                    spreadsheet_id,
                    current_tab,
                    "inaccessible",
                    error_type=type(error).__name__,
                    cause_hint=current_tab["accessCauseHint"],
                )
                self.context_index.save_source_context(
                    spreadsheet_id,
                    ai_source["displayName"],
                    ai_source["description"],
                    tabs,
                    _modified_at(tabs),
                )
                ai_job = self._new_ai_review_job(
                    f"nightly-{uuid.uuid4().hex[:12]}",
                    enabled=True,
                    nightly_run_date=run_date,
                    ai_intensity=ai_intensity,
                )
                await self._run_nightly_ai_review(ai_job, ai_source)
            if _is_access_denied(error) and current_tab is None:
                await self._notify_revocation(access.get("sheet") or {})
            result = {
                "scanned": 0,
                "changed": 0,
                "failed": 1,
                "profiledTabs": 0,
                "contextChanges": 0,
            }
            if retry_delay:
                result["retryAfterSeconds"] = retry_delay
            if ai_job is not None:
                result.update({
                    "aiReviewedSources": ai_job["aiReviewSources"],
                    "aiReviewedTabs": ai_job["aiReviewedTabs"],
                    "aiReviewFailures": ai_job["aiReviewFailures"],
                    "aiReviewStatus": ai_job["aiReviewStatus"],
                })
            return result

    async def _review_pending_events(
        self,
        run_date: str,
    ) -> tuple[int, int, str | None]:
        if not self._reviewer_is_enabled():
            return 0, 0, None
        reviewed = 0
        failures = 0
        pause_reason = None
        report_cache = {}
        for _ in range(MAX_EVENTS_PER_CYCLE):
            event = self.store.claim_pending_event()
            if event is None:
                break
            event_id = event["event_id"]
            lease_owner = event["leaseOwner"]
            access = self.registry.check_sheet_access(event["spreadsheet_id"])
            if access.get("status") != "granted":
                if access.get("status") == "revoked":
                    await self._notify_revocation(access.get("sheet") or {})
                self.store.complete_event(event_id, lease_owner)
                continue

            source = access["sheet"]
            change = event["change"]
            self._record_layout_interpretation(event["spreadsheet_id"], change)
            summary = _review_summary(source, change)
            estimated_tokens = min(
                MAX_NIGHTLY_ESTIMATED_TOKENS,
                max(500, len(json.dumps(summary, ensure_ascii=False)) // 3 + 800),
            )
            if not self.store.reserve_nightly_ai_call(
                run_date,
                estimated_tokens,
                max_calls=MAX_NIGHTLY_AI_CALLS,
                max_tokens=MAX_NIGHTLY_ESTIMATED_TOKENS,
            ):
                self.store.release_event(
                    event_id,
                    lease_owner,
                    retry_after_seconds=DAILY_QUOTA_RETRY_SECONDS,
                )
                pause_reason = "nightly_ai_budget"
                usage = self.store.nightly_usage(run_date)
                LOGGER.warning(
                    "Discovery review paused at configured AI budget: "
                    "calls=%d/%d estimated_tokens=%d/%d; resumes next day",
                    usage["ai_calls"],
                    MAX_NIGHTLY_AI_CALLS,
                    usage["estimated_tokens"],
                    MAX_NIGHTLY_ESTIMATED_TOKENS,
                )
                break

            try:
                report = await self._include_specialized_report(
                    source,
                    change,
                    summary,
                    report_cache,
                )
                reviewed_result = await self.reviewer(source, report)
                if not isinstance(reviewed_result, dict):
                    raise ValueError("Discovery review result must be an object")
                review_status = reviewed_result.get("status")
                if review_status not in {"COMPLETED", "SKIPPED"}:
                    raise ValueError("Discovery review status is invalid")
                finding = reviewed_result.get("finding")
                if review_status == "SKIPPED" and finding is not None:
                    raise ValueError("Skipped discovery review cannot include a finding")
                if finding is not None and _finding_supported(
                    finding,
                    change,
                    report,
                ):
                    self._save_finding(event, source, change, finding)
                elif finding is not None:
                    LOGGER.warning(
                        "Discovery finding rejected by the evidence gate"
                    )
                self.store.complete_event(event_id, lease_owner)
                reviewed += 1
            except Exception as error:
                retry_delay = _index_rate_limit_delay(error, event["attempts"])
                self.store.release_event(
                    event_id,
                    lease_owner,
                    retry_after_seconds=retry_delay,
                )
                pause_reason = (
                    "claude_rate_limit" if retry_delay else "review_error"
                )
                LOGGER.warning(
                    "Discovery event review deferred (%s): retry_in=%s",
                    type(error).__name__,
                    retry_delay if retry_delay else "backoff",
                )
                failures += 1
                break
        return reviewed, failures, pause_reason

    async def _include_specialized_report(
        self,
        source: dict,
        change: dict,
        summary: dict,
        report_cache: dict,
    ) -> dict:
        if change.get("tabRemoved"):
            return summary
        headers = {
            _normalize_header(header)
            for header in change.get("headers", [])
            if isinstance(header, str)
        }
        capability = next(
            (
                item
                for item in REPORT_CAPABILITY_CATALOG
                if item["requiredHeaders"].issubset(headers)
            ),
            None,
        )
        if capability is None:
            return summary

        spreadsheet_id = source["spreadsheetId"]
        cache_key = (spreadsheet_id, capability["capability"])
        if cache_key in report_cache:
            return {
                **summary,
                "specializedReport": report_cache[cache_key],
            }
        access = self.registry.check_sheet_access(spreadsheet_id)
        if access.get("status") != "granted":
            if access.get("status") == "revoked":
                await self._notify_revocation(access.get("sheet") or {})
            raise ValueError("AccessNotGranted")
        try:
            report = await self.gas.call(
                capability["action"],
                {
                    "spreadsheetId": spreadsheet_id,
                    "sheetName": change["sheetName"],
                },
            )
        except (RuntimeError, ValueError, httpx.HTTPError) as error:
            LOGGER.error(
                "Applicable specialized report could not run (%s)",
                type(error).__name__,
            )
            if _is_access_denied(error):
                await self._notify_revocation(access.get("sheet") or {})
            result = {"status": "unavailable"}
            report_cache[cache_key] = result
            return {**summary, "specializedReport": result}
        result = {
            "capability": capability["capability"],
            "result": _safe_report_aggregate(report),
        }
        report_cache[cache_key] = result
        return {
            **summary,
            "specializedReport": result,
        }

    def _record_layout_interpretation(self, spreadsheet_id: str, change: dict) -> None:
        """Başlıkları absürt derecede zayıf sekmeyi rapor/form ekranı olarak hafızaya yorumlar (AI yok)."""
        payload = layout_interpretation(change)
        db_path = getattr(self.store, "db_path", None)
        if payload is None or db_path is None:
            return
        try:
            knowledge = KnowledgeStore(db_path)
            kind = LAYOUT_KIND_PREFIX + str(change.get("sheetKey") or change.get("sheetName"))
            latest = knowledge.list_notes(subject_id=spreadsheet_id, kind=kind, limit=1)
            if latest and latest[0]["payload"].get("signature") == payload["signature"]:
                return
            knowledge.add_note("tab", spreadsheet_id, kind, payload, "system")
        except Exception as error:  # yorum notu keşif incelemesini durdurmaz
            LOGGER.warning("Layout interpretation note skipped (%s)", type(error).__name__)

    def _save_finding(
        self,
        event: dict,
        source: dict,
        change: dict,
        finding: dict,
    ) -> None:
        validated = _validate_finding(finding)
        finding_id = fingerprint(
            f"{event['event_id']}:{validated['category']}"
        )
        evidence = {
            "eventId": event["event_id"],
            "baseline": bool(change.get("baseline")),
            "schemaChanged": bool(change.get("schemaChanged")),
            "contentChanged": bool(change.get("contentChanged")),
            "addedRows": int(change.get("addedRows", 0)),
            "removedRows": int(change.get("removedRows", 0)),
            "rowCount": int(change.get("rowCount", 0)),
            "columnCount": int(change.get("columnCount", 0)),
            "blankCellCount": int(change.get("blankCellCount", 0)),
            "duplicateRowCount": int(change.get("duplicateRowCount", 0)),
            "duplicateHeaderCount": int(change.get("duplicateHeaderCount", 0)),
            "blankHeaderCount": int(change.get("blankHeaderCount", 0)),
        }
        created = self.store.record_finding(
            finding_id,
            source["spreadsheetId"],
            change["sheetKey"],
            change["sheetName"],
            validated["category"],
            validated["severity"],
            validated["summary"],
            evidence,
        )
        if not created:
            return
        plan_path = self._write_plan(event["event_id"], source, change, validated)
        try:
            stored_path = str(plan_path.relative_to(PROJECT_ROOT))
        except ValueError:
            stored_path = str(plan_path)
        self.store.mark_finding_plan(
            finding_id,
            stored_path,
        )

    def _write_plan(
        self,
        event_id: str,
        source: dict,
        change: dict,
        finding: dict,
    ) -> Path:
        title = finding["title"]
        slug = re.sub(r"[^a-z0-9]+", "-", title.casefold()).strip("-")[:48]
        if not slug:
            slug = "kesif-bulgusu"
        path = self.plans_dir / f"{event_id[:12]}-{slug}.md"
        content = (
            f"# {title}\n\n"
            f"**Tarih:** {_night_session_date(datetime.now().astimezone()).isoformat()}\n\n"
            f"**Kaynak:** {_clean_text(source.get('displayName'), 120)}\n"
            f"**Sekme:** {_clean_text(change.get('sheetName'), 120)}\n\n"
            f"## Bulgu\n{finding['summary']}\n\n"
            f"## Gerekçe\n{finding['rationale']}\n\n"
            f"## Sınırlı kapsam\n{finding['boundedScope']}\n\n"
            "## Kabul ölçütleri\n"
            + "".join(
                f"- [ ] {criterion}\n"
                for criterion in finding["acceptanceCriteria"]
            )
            + "\nBu plan yalnızca öneridir; kendiliğinden kod değişikliği, "
            "e-posta gönderimi, commit veya dağıtım yetkisi vermez.\n"
        )
        self.plans_dir.mkdir(parents=True, exist_ok=True)
        temporary_path = path.with_suffix(".md.tmp")
        temporary_path.write_text(content, encoding="utf-8")
        temporary_path.replace(path)
        return path

    async def _notify_pending_findings(self) -> int:
        if self.notify_finding is None:
            return 0
        sent = 0
        for finding in self.store.pending_notifications(limit=5):
            result = await self.notify_finding(
                "data_quality_review",
                finding["business_unit"] or finding["display_name"],
            )
            if isinstance(result, dict) and result.get("sent") is True:
                self.store.mark_finding_notified(finding["fingerprint"])
                sent += 1
        return sent

    async def _notify_revocation(self, sheet: dict) -> None:
        if self.notify_revocation is not None:
            await self.notify_revocation(sheet)

    async def run(self) -> None:
        self.running = True
        LOGGER.info("Autonomous Sheet discovery worker started")
        try:
            while not self._stop_event.is_set():
                current = datetime.now().astimezone()
                if bool(self.discovery_mode_active()):
                    try:
                        result = await self.run_once()
                    except Exception as error:
                        LOGGER.error(
                            "Autonomous discovery cycle failed (%s)",
                            type(error).__name__,
                        )
                        result = {}
                    delay = result.get("retryAfterSeconds") or (
                        ACTIVE_POLL_SECONDS
                        if result.get("scanned") or result.get("reviewedEvents")
                        else IDLE_POLL_SECONDS
                    )
                else:
                    next_run = current.replace(
                        hour=NIGHTLY_REVIEW_HOUR,
                        minute=0,
                        second=0,
                        microsecond=0,
                    )
                    if current >= next_run:
                        next_run += timedelta(days=1)
                    delay = max(1, (next_run - current).total_seconds())
                try:
                    await asyncio.wait_for(
                        self._stop_event.wait(),
                        timeout=delay,
                    )
                except asyncio.TimeoutError:
                    pass
        finally:
            self.running = False
            LOGGER.info("Autonomous Sheet discovery worker stopped")

    async def stop(self) -> None:
        self._stop_event.set()
        self._index_stop_event.set()
        task = self._template_index_task
        if task is not None and task is not asyncio.current_task():
            await asyncio.gather(task, return_exceptions=True)

    def discovery_completed(self, run_date: str) -> bool:
        return run_date in self.completed_run_dates

    def status(self) -> dict:
        return {
            "workerRunning": self.running,
            "modeEnabled": bool(self.discovery_mode_active()),
            "lastCycle": self.last_cycle,
            "templateIndexJob": self._template_index_status(),
            **self.store.status(),
        }


def _growth(previous: dict | None, tab: dict, last: dict | None) -> dict | None:
    """Önceki ve şimdiki boyuttan büyüme yönü; değişim yoksa son bilinen kayıt korunur."""
    if previous is None:
        return last
    rows = max(0, tab["dataRows"] - previous.get("dataRows", 0))
    columns = max(0, tab["dataColumns"] - previous.get("dataColumns", 0))
    if not rows and not columns:
        return last
    return {
        "direction": "both" if rows and columns else "rows" if rows else "columns",
        "rowsAdded": rows,
        "columnsAdded": columns,
        "observedAt": time.time(),
    }


def _profile_plan(
    data_rows: int, data_columns: int, first_row: int = 2
) -> tuple[list, list]:
    """Hücre bütçesine sığan (satır bloğu, sütun şeridi) listeleri: [(başlangıç, adet)].

    Dar-uzun tabloda satır blokları, geniş matriste sütun şeritleri çıkar; ikisi de büyükse
    ikisi birden. Sütunlar PROFILE_MAX_COLUMNS'ta kesilir.
    """
    expected_rows = max(data_rows - first_row + 1, 0)
    columns = min(data_columns, PROFILE_MAX_COLUMNS)
    rows_per_call = min(PROFILE_BATCH_ROWS, max(expected_rows, 1))
    columns_per_call = max(1, min(columns, PROFILE_BATCH_MAX_CELLS // rows_per_call))
    row_blocks = (
        [(2, 1)]
        if expected_rows == 0
        else [
            (start, min(rows_per_call, data_rows - start + 1))
            for start in range(first_row, data_rows + 1, rows_per_call)
        ]
    )
    strips = [
        (start, min(columns_per_call, columns - start + 1))
        for start in range(1, columns + 1, columns_per_call)
    ]
    return row_blocks, strips


def _validate_tab_metadata(value: object) -> list[dict]:
    if not isinstance(value, list) or not value:
        raise ValueError("GAS returned invalid Sheet metadata")
    tabs = []
    seen = set()
    for tab in value:
        if not isinstance(tab, dict):
            raise ValueError("Sheet metadata entry is invalid")
        name = _clean_text(tab.get("name"), 200)
        if not name:
            raise ValueError("Sheet metadata is missing a tab name")
        sheet_id = tab.get("sheetId")
        if sheet_id is not None:
            sheet_id = _clean_text(sheet_id, 100)
        grid_rows = tab.get("rows")
        grid_columns = tab.get("columns")
        key = f"gid:{sheet_id}" if sheet_id else f"name:{_normalize_header(name)}"
        if key in seen:
            raise ValueError("Sheet metadata contains duplicate tab identities")
        seen.add(key)
        rows = tab.get("dataRows", 0)
        columns = tab.get("dataColumns", 0)
        is_hidden = tab.get("isHidden")
        protection_count = tab.get("protectionCount")
        if (
            isinstance(rows, bool)
            or not isinstance(rows, int)
            or rows < 0
            or isinstance(columns, bool)
            or not isinstance(columns, int)
            or columns < 0
            or isinstance(grid_rows, bool)
            or not isinstance(grid_rows, int)
            or grid_rows < 1
            or isinstance(grid_columns, bool)
            or not isinstance(grid_columns, int)
            or grid_columns < 1
        ):
            raise ValueError("Sheet metadata dimensions are invalid")
        if is_hidden is not None and not isinstance(is_hidden, bool):
            raise ValueError("Sheet hidden state is invalid")
        if protection_count is not None and (
            isinstance(protection_count, bool)
            or not isinstance(protection_count, int)
            or protection_count < 0
        ):
            raise ValueError("Sheet protection count is invalid")
        tabs.append({
            "name": name,
            "sheetId": sheet_id,
            "rows": grid_rows,
            "columns": grid_columns,
            "dataRows": rows,
            "dataColumns": columns,
            "modifiedAt": _clean_text(tab.get("modifiedAt"), 80) or None,
            "isHidden": is_hidden,
            "protectionCount": protection_count,
            "accessStatus": "unknown",
            "accessErrorType": "",
            "accessCauseHint": "",
        })
        if "headers" in tab:
            headers = tab["headers"]
            if (
                not isinstance(headers, list)
                or len(headers) > 100
                or any(not isinstance(header, str) for header in headers)
            ):
                raise ValueError("Sheet metadata headers are invalid")
            tabs[-1]["headers"] = [
                _clean_text(header, 200) for header in headers
            ]
        if "headersTruncated" in tab:
            headers_truncated = tab["headersTruncated"]
            if not isinstance(headers_truncated, bool):
                raise ValueError("Sheet metadata header truncation flag is invalid")
            tabs[-1]["headersTruncated"] = headers_truncated
    return tabs


def _metadata_signature(tabs: list[dict]) -> tuple:
    return tuple(
        sorted(
            (
                item.get("sheetId") or "",
                _normalize_header(item.get("name", "")),
                int(item.get("dataRows", 0)),
                int(item.get("dataColumns", 0)),
                item.get("isHidden"),
                item.get("protectionCount"),
                tuple(
                    _normalize_header(header)
                    for header in item.get("headers", [])
                ),
            )
            for item in tabs
        )
    )


def _modified_at(tabs: list[dict]) -> str | None:
    values = {item["modifiedAt"] for item in tabs if item.get("modifiedAt")}
    if len(values) > 1:
        raise ValueError("Sheet metadata has inconsistent modification times")
    return next(iter(values), None)


def _snapshot_from_csv(tab: dict, csv_text: str) -> dict:
    reader = csv.reader(io.StringIO(csv_text))
    parsed_rows = list(reader)
    if not parsed_rows:
        headers = []
        data_rows = []
        column_count = tab["dataColumns"]
    else:
        headers = [str(value).strip()[:160] for value in parsed_rows[0]]
        data_rows = [
            [str(value) for value in row]
            for row in parsed_rows[1:]
            if any(str(value).strip() for value in row)
        ]
        column_count = max(
            tab["dataColumns"],
            len(headers),
            max((len(row) for row in parsed_rows), default=0),
        )
    if len(data_rows) > MAX_SNAPSHOT_ROWS or len(data_rows) * column_count > MAX_SNAPSHOT_CELLS:
        raise ValueError("SnapshotLimitExceeded")

    row_hash_counts = Counter(
        fingerprint(json.dumps(row, ensure_ascii=False, separators=(",", ":")))
        for row in data_rows
    )
    normalized_headers = [_normalize_header(header) for header in headers]
    header_counts = Counter(header for header in normalized_headers if header)
    duplicate_header_count = sum(
        count - 1 for count in header_counts.values() if count > 1
    )
    blank_header_count = sum(not header for header in normalized_headers)
    schema_fingerprint = fingerprint(json.dumps(
        normalized_headers,
        ensure_ascii=False,
        separators=(",", ":"),
    ))
    return {
        "sheetKey": (
            f"gid:{tab['sheetId']}"
            if tab.get("sheetId")
            else f"name:{_normalize_header(tab['name'])}"
        ),
        "sheetId": tab.get("sheetId"),
        "sheetName": tab["name"],
        "rowCount": len(data_rows),
        "columnCount": column_count,
        "headers": headers[:200],
        "dateRanges": _date_ranges(headers, data_rows),
        "duplicateHeaderCount": duplicate_header_count,
        "blankHeaderCount": blank_header_count,
        "blankCellCount": sum(
            not str(value).strip()
            for row in data_rows
            for value in row
        ),
        "duplicateRowCount": len(data_rows) - len(row_hash_counts),
        "schemaFingerprint": schema_fingerprint,
        "contentFingerprint": fingerprint(csv_text),
        "rowHashCounts": dict(row_hash_counts),
    }


def _review_summary(source: dict, change: dict) -> dict:
    return {
        "source": {
            "displayName": _clean_text(source.get("displayName"), 120),
            "businessUnit": _clean_text(source.get("businessUnit"), 120),
        },
        "change": {
            key: change.get(key)
            for key in (
                "sheetName",
                "baseline",
                "tabRemoved",
                "schemaChanged",
                "contentChanged",
                "addedRows",
                "removedRows",
                "rowCount",
                "columnCount",
                "headers",
                "dateRanges",
                "blankCellCount",
                "duplicateRowCount",
                "duplicateHeaderCount",
                "blankHeaderCount",
                "previousFingerprint",
                "currentFingerprint",
            )
        },
    }


def _validate_finding(finding: object) -> dict:
    if not isinstance(finding, dict):
        raise ValueError("Discovery finding must be an object")
    category = finding.get("category")
    severity = finding.get("severity")
    if category not in {"data_quality", "schema_change", "tab_removed", "other"}:
        raise ValueError("Discovery finding category is invalid")
    if severity not in {"info", "warning", "critical"}:
        raise ValueError("Discovery finding severity is invalid")
    result = {
        "category": category,
        "severity": severity,
        "title": _clean_required(finding.get("title"), 160),
        "summary": _clean_required(finding.get("summary"), 1200),
        "rationale": _clean_required(finding.get("rationale"), 800),
        "boundedScope": _clean_required(finding.get("boundedScope"), 1200),
    }
    criteria = finding.get("acceptanceCriteria")
    if not isinstance(criteria, list) or not 1 <= len(criteria) <= 8:
        raise ValueError("Discovery plan must have one to eight criteria")
    result["acceptanceCriteria"] = [
        _clean_required(item, 240) for item in criteria
    ]
    return result


LAYOUT_KIND_PREFIX = "layout:"
LAYOUT_MIN_COLUMNS = 10
LAYOUT_WEAK_HEADER_RATE = 0.5


def layout_interpretation(change: dict) -> dict | None:
    """Boş+tekrarlı başlık sütunların yarısını aşıyorsa sekme muhtemelen rapor/form ekranıdır."""
    columns = int(change.get("columnCount") or 0)
    blank = int(change.get("blankHeaderCount") or 0)
    duplicate = int(change.get("duplicateHeaderCount") or 0)
    if columns < LAYOUT_MIN_COLUMNS or (blank + duplicate) / columns < LAYOUT_WEAK_HEADER_RATE:
        return None
    cells = columns * int(change.get("rowCount") or 0)
    blank_cell_rate = round(int(change.get("blankCellCount") or 0) / cells, 3) if cells else None
    return {
        "tab": str(change.get("sheetName") or "")[:100],
        "likelyReportScreen": True,
        "columnCount": columns,
        "blankHeaders": blank,
        "duplicateHeaders": duplicate,
        "blankCellRate": blank_cell_rate,
        "signature": f"{columns}:{blank}:{duplicate}",
        "hint": (
            "Başlıklar zayıf; sekme muhtemelen rapor/form ekranı. Sorguda başlık adı yerine "
            "sütun harfi ve hücre içeriği kullan; başlık eksikliği hata değildir."
        ),
        "interpretedAt": time.time(),
    }


def _finding_supported(finding: object, change: dict, report: dict) -> bool:
    if not isinstance(finding, dict):
        return False
    category = finding.get("category")
    if category == "tab_removed":
        return bool(change.get("tabRemoved"))
    if category == "schema_change":
        return bool(change.get("schemaChanged"))
    if category != "data_quality":
        return False
    # Operatör ilkesi (2026-12-08/22): başlık eksikliği/düzensizliği tek başına bulgu değildir;
    # e-tablolar rapor ekranı da içerir. Aşırı durum `layout_interpretation` notu olarak yorumlanır.
    specialized = report.get("specializedReport")
    result = specialized.get("result") if isinstance(specialized, dict) else None
    if not isinstance(result, dict):
        return False
    return any(
        isinstance(count, int) and count > 0
        for group in result.values()
        if isinstance(group, dict)
        for count in (
            group.get("futureDateRecordCount"),
            group.get("invalidDateCount"),
        )
    )


def _safe_report_aggregate(report: object) -> dict:
    if not isinstance(report, dict):
        raise ValueError("Specialized report returned an invalid object")
    groups = report.get("latestByDateType")
    if not isinstance(groups, dict):
        raise ValueError("Specialized report is missing aggregate groups")
    result = {}
    for name, group in groups.items():
        if not isinstance(group, dict):
            continue
        result[_clean_text(name, 60)] = {
            key: group.get(key)
            for key in (
                "available",
                "futureDateRecordCount",
                "invalidDateCount",
            )
            if isinstance(group.get(key), (bool, int))
        }
    return result


def _clean_text(value: object, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(value.replace("\x00", "").split())[:limit]


def _clean_required(value: object, limit: int) -> str:
    result = _clean_text(value, limit)
    if not result:
        raise ValueError("Discovery finding text is required")
    return result


def _is_access_denied(error: Exception) -> bool:
    message = str(error).casefold()
    return any(
        phrase in message
        for phrase in (
            "permission denied",
            "do not have permission",
            "does not have permission",
            "access denied",
            "not authorized",
            "unauthorized",
            "forbidden",
        )
    )


def _is_tab_access_unavailable(error: Exception) -> bool:
    message = str(error).casefold()
    return _is_access_denied(error) or any(
        phrase in message
        for phrase in (
            "tab not found",
            "sheet not found",
            "sekme bulunamadı",
            "sheet is not available",
        )
    )


def _access_cause_hint(tab: dict, error: Exception) -> str:
    message = str(error).casefold()
    causes = []
    if tab.get("isHidden") is True:
        causes.append("hidden")
    if (
        isinstance(tab.get("protectionCount"), int)
        and tab["protectionCount"] > 0
    ):
        causes.append("protected")
    if "permission" in message or "forbidden" in message or "access denied" in message:
        causes.append("permission")
    if causes:
        return "possible:" + ",".join(sorted(set(causes)))
    return "unknown"
