import asyncio
import logging
import math
import re
import time
import uuid
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Awaitable, Callable

from nora.modules.planning.development_backlog import DevelopmentIdeaStore
from nora.platform.config import WORKSPACE_DIR
from nora.platform.operation_log import OPERATION_CONTEXT, OperationEventStore
from nora.platform.ai_exchange_log import ledgered
from nora.platform.ai_preference import gemini_only


LOGGER = logging.getLogger(__name__)
NIGHTLY_REVIEW_HOUR = 19
NIGHTLY_REVIEW_MINUTE = 0
NIGHT_MODE_END_HOUR = 7
NIGHTLY_MAX_ATTEMPTS = 2
NIGHTLY_RETRY_DELAY_SECONDS = 60
IDEA_DISCOVERY_METRICS = (
    "registeredSources",
    "sourcesWithProfiles",
    "knownTabs",
    "profiledTabs",
    "accessibleTabs",
    "inaccessibleTabs",
    "hiddenTabs",
    "protectedTabs",
    # Başlık tamamlama metrikleri bilerek yok: başlık eksikliği hata değildir (operatör ilkesi).
    "profileCoveragePercent",
    "accessCoveragePercent",
    "currentAiNotes",
    "dueAiNotes",
)


CHAT_IDEA_SIGNALS = {
    "capability_gap", "empty_source_search", "control_echo", "ungrounded_flagged",
    "tool_error", "step_limit", "nudge_data_read", "unbacked_save_claim",
}


def build_idea_discovery_context(
    sheet_findings: list[dict],
    profile_findings: list[dict],
    metrics: dict,
    drive_summary: dict | None = None,
    gas_capabilities: dict | None = None,
    chat_signals: dict | None = None,
    tool_reviews: list[dict] | None = None,
) -> dict:
    sheet_categories = {"data_quality", "schema_change", "tab_removed", "other"}
    severities = {"info", "warning", "critical"}
    profile_categories = {"profile_mismatch", "other"}

    def aggregate(
        findings: list[dict],
        allowed_categories: set[str],
        *,
        with_severity: bool,
    ) -> tuple[int, Counter, Counter]:
        if not isinstance(findings, list):
            raise ValueError("Discovery findings must be a list")
        categories = Counter()
        category_severities = Counter()
        total = 0
        for finding in findings[:100]:
            if not isinstance(finding, dict):
                raise ValueError("Discovery finding must be an object")
            if finding.get("status") != "OPEN":
                continue
            raw_category = finding.get("category")
            category = (
                raw_category
                if isinstance(raw_category, str)
                and raw_category in allowed_categories
                else "other"
            )
            categories[category] += 1
            total += 1
            if with_severity:
                raw_severity = finding.get("severity")
                severity = (
                    raw_severity
                    if isinstance(raw_severity, str)
                    and raw_severity in severities
                    else "info"
                )
                category_severities[(category, severity)] += 1
        return total, categories, category_severities

    sheet_count, sheet_categories_count, sheet_category_severity = aggregate(
        sheet_findings,
        sheet_categories,
        with_severity=True,
    )
    profile_count, profile_categories_count, _ = aggregate(
        profile_findings,
        profile_categories,
        with_severity=False,
    )
    safe_metrics = {}
    if not isinstance(metrics, dict):
        raise ValueError("Discovery metrics must be an object")
    for key in IDEA_DISCOVERY_METRICS:
        value = metrics.get(key)
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or isinstance(value, float) and not math.isfinite(value)
        ):
            continue
        if key.endswith("Percent"):
            safe_metrics[key] = max(0, min(100, round(value)))
        else:
            safe_metrics[key] = max(0, int(value))

    signals = [
        {
            "id": f"sheet:{category}:{severity}",
            "count": count,
        }
        for (category, severity), count in sorted(sheet_category_severity.items())
        if count
    ]
    signals.extend(
        {
            "id": f"profile:{category}",
            "count": count,
        }
        for category, count in sorted(profile_categories_count.items())
        if count
    )
    drive_inventory = {"status": "unavailable"}
    if isinstance(drive_summary, dict):
        status = drive_summary.get("status")
        if isinstance(status, str) and status in {
            "COMPLETED",
            "COMPLETED_WITH_GAPS",
        }:
            drive_inventory = {
                "status": status,
                "filesSeen": _safe_count(drive_summary.get("filesSeen")),
                "pagesScanned": _safe_count(drive_summary.get("pagesScanned")),
                "sharedDrives": _safe_count(drive_summary.get("sharedDrives")),
                "incompleteScopes": _safe_count(
                    drive_summary.get("incompleteScopes")
                ),
            }
            if drive_inventory["incompleteScopes"] > 0:
                signals.append(
                    {
                        "id": "drive:inventory_gaps",
                        "count": drive_inventory["incompleteScopes"],
                    }
                )
        elif isinstance(status, str) and status in {"RUNNING", "FAILED"}:
            drive_inventory = {"status": status.lower()}
    gas = _gas_capability_context(gas_capabilities)
    # Bekleyen analiz sinyal değildir (keşiften sonra otomatik çalışır); yalnızca gerçek açık sinyaldir.
    if gas["coverage"]["largeTabsWithoutScript"]:
        signals.append({
            "id": "gas:large_tab_without_script",
            "count": gas["coverage"]["largeTabsWithoutScript"],
        })
    # Gün içinde karşılanamayan sohbet istekleri (operatör, 2026-12-23); kategori + sayı.
    chat = chat_signals if isinstance(chat_signals, dict) else {}
    for name, count in sorted((chat.get("counts") or {}).items()):
        if name in CHAT_IDEA_SIGNALS and _safe_count(count):
            signals.append({"id": f"chat:{name}", "count": _safe_count(count)})
    # Araç geliştirme takvimi (tool_cadence): vadesi gelen araç kendi sinyaliyle girer.
    reviews = [item for item in (tool_reviews or [])[:5] if isinstance(item, dict) and item.get("tool")]
    signals.extend({"id": f"tool:{item['tool']}", "count": max(1, _safe_count(item.get("errors")))}
                   for item in reviews)
    return {
        "toolReviews": [
            {key: item.get(key) for key in ("tool", "saturation", "intervalDays", "idleStreak", "uses", "errors")}
            for item in reviews
        ],
        "chatUnmetNeeds": [
            {"needLabel": str(item.get("needLabel") or "")[:80], "signals": list(item.get("signals") or [])[:6]}
            for item in (chat.get("unmetNeeds") or [])[:10]
            if isinstance(item, dict)
        ],
        "sheetFindings": {
            "openCount": sheet_count,
            "byCategory": dict(sorted(sheet_categories_count.items())),
        },
        "profileFindings": {
            "openCount": profile_count,
            "byCategory": dict(sorted(profile_categories_count.items())),
        },
        "signals": signals,
        "availableDiscoverySignals": [signal["id"] for signal in signals],
        "metrics": safe_metrics,
        "driveInventory": drive_inventory,
        "gasCapabilities": gas,
        "containsSourceContent": False,
    }


def _gas_capability_context(summary: dict | None) -> dict:
    """GAS analiz betiklerinin kataloğu ve kapsam sayıları; kaynak adı/kimliği/kodu içermez."""
    from nora.modules.monitoring.analysis_scripts import SCRIPT_CATALOG

    coverage = summary if isinstance(summary, dict) else {}
    return {
        "analysisScripts": [
            {"name": name, "measures": measures} for name, measures in SCRIPT_CATALOG.items()
        ],
        "coverage": {
            field: _safe_count(coverage.get(field))
            for field in ("eligibleTabs", "analyzedTabs", "pendingTabs", "largeTabsWithoutScript")
        },
    }


def _chat_health_table(health: dict | None) -> str:
    """Gece bildirimi için sohbet sağlığı tablosu (yalnızca sayı, sinyal ve maskeli etiket)."""
    if not isinstance(health, dict) or not health.get("turns"):
        return ""
    lines = [
        "",
        "Sohbet sağlığı (son 24 saat)" + (" — KRİTİK" if health.get("critical") else "") + ":",
        "",
        "| Sinyal | Tur |",
        "|---|---|",
        f"| Toplam tur | {health['turns']} |",
        f"| Sinyalli tur | {health.get('turnsWithSignals', 0)} |",
        f"| Toplam token | {health.get('totalTokens', 0)} |",
        f"| Ortanca süre (ms) | {health.get('medianDurationMs') or '-'} |",
    ]
    lines += [f"| {name} | {count} |" for name, count in sorted((health.get("counts") or {}).items())]
    worst = health.get("worstTurns") or []
    if worst:
        lines += ["", "| En sorunlu turlar | Sinyaller |", "|---|---|"]
        lines += [
            f"| {str(item.get('needLabel') or '').replace('|', '/')} | {', '.join(item.get('signals') or [])} |"
            for item in worst
        ]
    return "\n".join(lines) + "\n\n"


def _overdue_notes_section(notes: list[dict] | None) -> str:
    """Gözden geçirme vadesi geçmiş admin notları (Plan 06); yalnızca not id ve sekme, metin yok."""
    if not notes:
        return ""
    lines = ["", f"Gözden geçirilecek admin notları ({len(notes)}):"]
    lines += [f"- not {item['noteId']}" + (f" · sekme {item['tab']}" if item.get("tab") else "")
              for item in notes[:20]]
    return "\n".join(lines) + "\n\n"


def _safe_count(value: object) -> int:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or isinstance(value, float) and not math.isfinite(value)
    ):
        return 0
    return max(0, min(1_000_000_000, int(value)))


# Fikir başlıklarında her yerde geçen, ayırt etmeyen kelimeler (benzerlik ölçümünden çıkarılır).
GENERIC_TITLE_WORDS = {
    "analiz", "analizi", "analizcisi", "analizörü", "modülü", "modül", "betiği", "betik", "aracı",
    "tabanlı", "için", "veri", "tablo", "profil", "sütun", "bazlı", "genişletmesi", "mekanizması",
    "çapraz", "kapsamlı", "entegrasyonu", "tespit", "sistemi", "hesaplayıcısı", "dedektörü",
}
NEAR_DUPLICATE_JACCARD = 0.4


def _title_tokens(title: str) -> set[str]:
    return {
        word for word in re.findall(r"\w+", title.casefold())
        if len(word) >= 4 and word not in GENERIC_TITLE_WORDS
    }


def _focus_tokens(title: str) -> set[str]:
    """Üretici başlıklarındaki tırnaklı odak ifadesi ('Büyük Sekme ve …'); temayı taşır."""
    return _title_tokens(" ".join(re.findall(r"'([^']+)'", title)))


def _jaccard(left: set[str], right: set[str]) -> float:
    union = left | right
    return len(left & right) / len(union) if union else 0.0


def _near_duplicate(title: str, others: list[str]) -> bool:
    """Birebir aynı, ayırt edici kelimelerde ya da odak ifadesinde yakın başlık tekrar sayılır."""
    normalized = " ".join(title.split()).casefold()
    tokens, focus = _title_tokens(title), _focus_tokens(title)
    for other in others:
        if normalized == " ".join(other.split()).casefold():
            return True
        other_tokens = _title_tokens(other)
        # kısa başlıkta tek ortak kelime tekrar sayılmasın
        if min(len(tokens), len(other_tokens)) >= 3 and _jaccard(tokens, other_tokens) >= NEAR_DUPLICATE_JACCARD:
            return True
        other_focus = _focus_tokens(other)
        if focus and other_focus and _jaccard(focus, other_focus) >= 0.5:
            return True
    return False


def _merged_member_titles(description: object) -> list[str]:
    """`-adet` küme dosyasındaki "Birleşen fikirler (N):" listesinin başlıkları."""
    if not isinstance(description, str) or "Birleşen fikirler" not in description:
        return []
    tail = description.split("Birleşen fikirler", 1)[1]
    return [m.strip() for m in re.findall(r"^- (.+)$", tail, re.MULTILINE)][:200]


def _safe_existing_title(title: object) -> bool:
    if not isinstance(title, str) or not title.strip() or len(title) > 200:
        return False
    return not (
        re.search(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", title)
        or re.search(r"https?://\S+", title, re.IGNORECASE)
        or re.search(r"\b\d{8,}\b", title)
    )


SIGNAL_MEMORY_DAYS = 7


def _recent_idea_signals(ideas: list[dict], now: float) -> set[str]:
    """Son SIGNAL_MEMORY_DAYS günde üretilmiş fikirlerin "Keşif dayanağı" sinyalleri."""
    cutoff = now - SIGNAL_MEMORY_DAYS * 86400
    used = set()
    for idea in ideas:
        if float(idea.get("created_at") or 0) < cutoff:
            continue
        section = str(idea.get("description") or "").split("## Keşif dayanağı", 1)
        if len(section) == 2:
            used.update(re.findall(r"^- `([^`]+)`", section[1].split("\n## ", 1)[0], re.MULTILINE))
    return used


def _generated_idea_description(candidate: dict) -> str:
    signals = candidate["discoverySignals"]
    signal_text = (
        "\n".join(f"- `{signal}`" for signal in signals)
        if signals
        else "Güncel keşifte kullanılabilir bulgu yok; öneri Nora'nın genel rolüne dayanıyor."
    )
    criteria = "\n".join(
        f"- {criterion}" for criterion in candidate["acceptanceCriteria"]
    )
    description = "\n\n".join(
        (
            candidate["description"].strip(),
            f"## Gerekçe\n\n{candidate['rationale'].strip()}",
            f"## Keşif dayanağı\n\n{signal_text}",
            f"## Beklenen fayda\n\n{candidate['expectedBenefit'].strip()}",
            f"## Sınırlı kapsam\n\n{candidate['boundedScope'].strip()}",
            f"## Kabul kriterleri\n\n{criteria}",
        )
    )
    if len(description) > 4000:
        raise ValueError("Generated idea details exceed the Markdown size limit")
    return description


class DevelopmentIdeaGenerationWorker:
    def __init__(
        self,
        idea_store: DevelopmentIdeaStore,
        generator: Callable[[list[str], dict], Awaitable[dict]],
        discovery_context_provider: Callable[[], dict] | None = None,
        learning_loop=None,
        tool_cadence=None,
    ):
        self.idea_store = idea_store
        self.generator = generator
        self.discovery_context_provider = discovery_context_provider
        self.learning_loop = learning_loop  # Kök 09: gece içi anlamsal tekrar önleme ve kök plan bağı
        self.tool_cadence = tool_cadence  # ToolCadenceStore: tool:<ad> fikri aracı verimli sayar

    async def run_once(self, run_date: str | None = None) -> dict:
        date_key = run_date or date.today().isoformat()
        ai_ideas = [
            idea
            for idea in self.idea_store.all_ideas(limit=500)  # en yeni önce
            if idea.get("source") == "ai-generated"
            and _safe_existing_title(idea.get("title"))
        ]
        existing_titles = [idea["title"] for idea in ai_ideas][:100]
        # Yakın tekrar kontrolü birleşik kümelerin üye başlıklarını da kapsar (prompt'a girmez).
        known_titles = [idea["title"] for idea in ai_ideas] + [
            member
            for idea in ai_ideas
            for member in _merged_member_titles(idea.get("description"))
        ]
        discovery_context = (
            self.discovery_context_provider()
            if self.discovery_context_provider is not None
            else build_idea_discovery_context([], [], {})
        )
        # Aynı keşif sinyalinden saatte bir yeni başlıkla aynı fikir çıkıyordu (2026-12-23: 7/7).
        used_signals = _recent_idea_signals(ai_ideas, time.time())
        available = set(discovery_context.get("availableDiscoverySignals") or [])
        if available and available <= used_signals:
            return {"status": "skipped", "run_date": date_key, "reason": "no_new_discovery_signals"}
        for _attempt in range(2):
            candidate = await self.generator(existing_titles, discovery_context)
            if not isinstance(candidate, dict):
                raise RuntimeError("Idea generator did not return an object")
            candidate_title = candidate.get("title")
            if not isinstance(candidate_title, str) or not candidate_title.strip():
                raise RuntimeError("Idea generator returned an empty title")
            signals = set(candidate.get("discoverySignals") or [])
            if _near_duplicate(candidate_title, known_titles + existing_titles) or (
                signals and signals <= used_signals
            ):
                existing_titles.insert(0, candidate_title)
                continue
            description = _generated_idea_description(candidate)
            if self.learning_loop is not None:
                existing = [{"title": idea["title"], "description": str(idea.get("description") or "")}
                            for idea in ai_ideas[:100]] + [
                    {"title": card["title"], "description": card["summary"]}
                    for card in self.learning_loop.cards(status=None, limit=200) if card["kind"] == "ai_idea"]
                recorded = self.learning_loop.record_ai_idea(candidate_title, description, existing)
                if recorded["duplicateOf"]:
                    return {"status": "skipped", "run_date": date_key, "reason": "semantic_duplicate",
                            "duplicateOf": recorded["duplicateOf"]}
                from nora.modules.planning.learning_loop import root_plan_for
                description = f"{description}\n\nBağlı kök plan: {root_plan_for(candidate_title + ' ' + description)}"
            model_name = candidate.get("model")
            if not isinstance(model_name, str) or not model_name.strip():
                raise RuntimeError("Idea generator did not return the selected model")
            idea = self.idea_store.add_idea(
                candidate_title,
                description,
                source="ai-generated",
                created_on=date_key,
                model_name=model_name,
            )
            if idea["created"]:
                if self.tool_cadence is not None:
                    self.tool_cadence.record_outcome(date_key, sorted(signals))
                return {
                    "status": "generated",
                    "run_date": date_key,
                    "idea_id": idea["id"],
                    "filename": idea["filename"],
                    "model": candidate.get("model"),
                }
            existing_titles.append(candidate["title"])
        raise RuntimeError(
            "Idea generator returned duplicates instead of a new Markdown idea"
        )


class NightlyImprovementWorker:
    def __init__(
        self,
        idea_store: DevelopmentIdeaStore,
        reviewer: Callable[[list[dict]], Awaitable[dict]],
        notify_completion: Callable[..., Awaitable[dict]] | None = None,
        plans_dir: Path | None = None,
        nightly_maintenance: Callable[[], Awaitable[dict]] | None = None,
        operation_store: OperationEventStore | None = None,
        idea_mode_active: Callable[[], bool] | None = None,
        discovery_completed: Callable[[str], bool] | None = None,
    ):
        self.idea_store = idea_store
        self.reviewer = reviewer
        self.notify_completion = notify_completion
        self.plans_dir = plans_dir or WORKSPACE_DIR / "agentic_plans"
        self.nightly_maintenance = nightly_maintenance
        self.operation_store = operation_store
        self.idea_mode_active = idea_mode_active or (lambda: _is_night_mode(datetime.now().astimezone()))
        self.discovery_completed = discovery_completed or (lambda _date: True)
        self._stop_event = asyncio.Event()
        self._last_nightly_maintenance_date: str | None = None
        self._empty_backlog_dates: set[str] = set()
        self.running = False

    @ledgered("nightly_review")
    @gemini_only
    async def run_once(
        self,
        run_date: str | None = None,
        *,
        force: bool = False,
    ) -> dict:
        current = datetime.now().astimezone()
        if run_date:
            date_key = run_date
        else:
            date_key = _night_session_date(current).isoformat()
        maintenance_result = await self._run_nightly_maintenance(date_key)
        existing = self.idea_store.review_for_date(date_key)
        if not force and existing and existing["status"] in {"COMPLETED", "SKIPPED"}:
            return {
                "status": "already_reviewed",
                "runDate": date_key,
                "nightlyMaintenance": maintenance_result,
            }
        if (
            not force
            and existing
            and existing["status"] == "FAILED"
            and (
                existing.get("terminal_at")
                or int(existing.get("attempt_count") or 0) >= NIGHTLY_MAX_ATTEMPTS
            )
        ):
            return {
                "status": "already_reviewed",
                "runDate": date_key,
                "nightlyMaintenance": maintenance_result,
            }

        ideas = self.idea_store.open_ideas()
        if not ideas:
            self._empty_backlog_dates.add(date_key)
            return {
                "status": "skipped",
                "runDate": date_key,
                "ideaCount": 0,
                "nightlyMaintenance": maintenance_result,
            }
        self._empty_backlog_dates.discard(date_key)

        run_id = f"nightly-{uuid.uuid4().hex}"
        started_attempts = (
            int(existing.get("attempt_count") or 0)
            if existing and not force
            else 0
        )
        operation_store = self.operation_store or OperationEventStore()

        for attempt in range(started_attempts + 1, NIGHTLY_MAX_ATTEMPTS + 1):
            started_at = time.time()
            operation_store.record(
                "nightly_review", "development_ideas", "started",
                mode="nightly", run_id=run_id, attempt_no=attempt,
            )
            context_token = OPERATION_CONTEXT.set((run_id, "nightly"))
            try:
                result = await self.reviewer(ideas)
                report = str(result.get("report", "")).strip()
                model_name = result.get("model")
                if not report:
                    raise RuntimeError("Nightly reviewer returned an empty report")
                status = result.get("status", "COMPLETED")
                if status not in {"COMPLETED", "SKIPPED"}:
                    raise ValueError("Nightly reviewer returned an invalid status")
                provider = (
                    "gemini" if str(model_name or "").startswith("gemini-")
                    else "anthropic" if model_name else None
                )
                plan_path = None
                if status == "COMPLETED" and result.get("agenticPlan") is not None:
                    plan_path = self._write_agentic_plan(
                        result["agenticPlan"],
                        date_key,
                    )
                self.idea_store.record_review(
                    date_key,
                    status,
                    report,
                    model_name,
                    [idea["id"] for idea in ideas] if status == "COMPLETED" else [],
                    attempt_count=attempt,
                    provider=provider,
                    terminal=True,
                )
                review_files = [
                    idea["filename"]
                    for idea in ideas
                ]
                notification = None
                notification_status = "not_requested"
                if status == "COMPLETED" and self.notify_completion:
                    try:
                        notification = await self.notify_completion(
                            "nightly_review_complete",
                            "Ajan",
                            details=self._notification_details(
                                date_key, status, report, review_files, plan_path,
                                (maintenance_result or {}).get("chatHealth"),
                                (maintenance_result or {}).get("overdueNotes"),
                                (maintenance_result or {}).get("mailQuotaRemaining"),
                                (maintenance_result or {}).get("rootSummary"),
                            ),
                        )
                        notification_status = "sent"
                    except Exception:
                        notification_status = "failed"
                        LOGGER.exception("Nightly completion notification failed")
                operation_store.record(
                    "nightly_review", "development_ideas", "succeeded",
                    duration_ms=max(0, int((time.time() - started_at) * 1000)),
                    mode="nightly", run_id=run_id, attempt_no=attempt,
                    provider=provider, model_name=model_name,
                    retry_decision="none",
                    notification_status=notification_status,
                    resource_id=f"nightly-review-{date_key}",
                )
                return {
                    "status": status.lower(),
                    "runDate": date_key,
                    "ideaCount": len(ideas) if status == "COMPLETED" else 0,
                    "model": model_name,
                    "provider": provider,
                    "agenticPlan": str(plan_path) if plan_path else None,
                    "reviewFiles": review_files,
                    "notification": notification,
                    "nightlyMaintenance": maintenance_result,
                }
            except Exception as error:
                LOGGER.exception("Nightly improvement review failed")
                error_type = type(error).__name__
                transient = _is_transient_nightly_error(error)
                retry_decision = (
                    "retry" if transient and attempt < NIGHTLY_MAX_ATTEMPTS
                    else "none"
                )
                terminal = retry_decision == "none"
                failure_report = f"Değerlendirme tamamlanamadı: {error_type}"
                self.idea_store.record_review(
                    date_key,
                    "FAILED",
                    failure_report,
                    idea_ids=[idea["id"] for idea in ideas],
                    attempt_count=attempt,
                    error_type=error_type,
                    terminal=terminal,
                )
                operation_store.record(
                    "nightly_review", "development_ideas", "failed",
                    duration_ms=max(0, int((time.time() - started_at) * 1000)),
                    error_type=error_type,
                    mode="nightly", run_id=run_id, attempt_no=attempt,
                    retry_decision=retry_decision,
                    resource_id=f"nightly-review-{date_key}",
                )
                if retry_decision == "retry":
                    await asyncio.sleep(NIGHTLY_RETRY_DELAY_SECONDS)
                    continue

                review_files = [
                    idea["filename"]
                    for idea in ideas
                ]
                notification = None
                notification_status = "not_requested"
                if self.notify_completion:
                    try:
                        notification = await self.notify_completion(
                            "nightly_review_failed",
                            "Ajan",
                            details=self._notification_details(
                                date_key, "FAILED", failure_report, review_files, None
                            ),
                        )
                        notification_status = "sent"
                    except Exception:
                        notification_status = "failed"
                        LOGGER.exception("Nightly failure notification failed")
                operation_store.record(
                    "nightly_review", "failure_notification",
                    "succeeded" if notification_status == "sent" else "failed",
                    mode="nightly", run_id=run_id, attempt_no=attempt,
                    retry_decision="none",
                    notification_status=notification_status,
                    resource_id=f"nightly-review-{date_key}",
                )
                return {
                    "status": "failed",
                    "runDate": date_key,
                    "attemptCount": attempt,
                    "errorType": error_type,
                    "reviewFiles": review_files,
                    "notification": notification,
                    "nightlyMaintenance": maintenance_result,
                }
            finally:
                OPERATION_CONTEXT.reset(context_token)

    @gemini_only
    async def _run_nightly_maintenance(self, run_date: str) -> dict | None:
        if (
            self.nightly_maintenance is None
            or self._last_nightly_maintenance_date == run_date
        ):
            return None
        self._last_nightly_maintenance_date = run_date
        try:
            return await self.nightly_maintenance()
        except Exception as error:
            LOGGER.exception("Nightly maintenance refresh failed")
            return {
                "status": "failed",
                "errorType": type(error).__name__,
            }

    @staticmethod
    def _notification_details(
        run_date: str,
        status: str,
        report: str,
        review_files: list[str],
        plan_path: Path | None,
        chat_health: dict | None = None,
        overdue_notes: list[dict] | None = None,
        mail_quota_remaining: int | None = None,
        root_summary: str | None = None,
    ) -> str:
        return (
            f"Tarih: {run_date}\n"
            f"Durum: {status}\n"
            f"Özet: {report.strip()[:900]}\n"
            "İnceleme dosyaları: "
            f"{', '.join(review_files) if review_files else 'yok'}\n"
            f"Agentic plan: {plan_path.name if plan_path else 'yok'}\n"
            + _chat_health_table(chat_health)
            + _overdue_notes_section(overdue_notes)
            + (f"E-posta kotası (GAS, günlük): kalan {mail_quota_remaining}\n\n"
               if mail_quota_remaining is not None else "")
            + (root_summary or "")
            + "Kaynak kod değişikliği, commit, push veya deploy yapılmadı."
        )

    def _write_agentic_plan(self, plan: dict, run_date: str) -> Path:
        if not isinstance(plan, dict):
            raise ValueError("Agentic plan must be an object")
        title = _bounded_plan_text(plan.get("title"), "title", 160)
        rationale = _bounded_plan_text(plan.get("rationale"), "rationale", 800)
        scope = _bounded_plan_text(plan.get("boundedScope"), "boundedScope", 1200)
        criteria = plan.get("acceptanceCriteria")
        if (
            not isinstance(criteria, list)
            or not 1 <= len(criteria) <= 8
        ):
            raise ValueError("Agentic plan needs one to eight acceptance criteria")
        criteria_text = [
            _bounded_plan_text(item, "acceptanceCriteria", 240)
            for item in criteria
        ]
        slug = re.sub(r"[^a-z0-9]+", "-", title.casefold()).strip("-")[:60]
        if not slug:
            slug = "agentic-plan"
        self.plans_dir.mkdir(parents=True, exist_ok=True)
        path = self.plans_dir / f"{run_date}-{slug}.md"
        content = (
            f"# {title}\n\n"
            f"**Tarih:** {run_date}\n\n"
            f"## Gerekçe\n{rationale}\n\n"
            f"## Sınırlı kapsam\n{scope}\n\n"
            "## Kabul ölçütleri\n"
            + "".join(f"- [ ] {item}\n" for item in criteria_text)
            + "\nBu plan uygulama yetkisi vermez; sonraki agentic oturumda "
            "operatör incelemesi ve doğrulama gerekir.\n"
        )
        path.write_text(content, encoding="utf-8")
        return path

    async def run(self) -> None:
        self.running = True
        try:
            while not self._stop_event.is_set():
                delay = self._seconds_until_next_run()
                current = datetime.now().astimezone()
                if bool(self.idea_mode_active()):
                    session_date = _night_session_date(current).isoformat()
                    if not self.discovery_completed(session_date):
                        try:
                            await asyncio.wait_for(
                                self._stop_event.wait(),
                                timeout=30,
                            )
                        except asyncio.TimeoutError:
                            pass
                        continue
                    existing = self.idea_store.review_for_date(session_date)
                    retryable = (
                        existing
                        and existing["status"] == "FAILED"
                        and not existing.get("terminal_at")
                        and int(existing.get("attempt_count") or 0) < NIGHTLY_MAX_ATTEMPTS
                    )
                    has_open_ideas = self.idea_store.open_count() > 0
                    if has_open_ideas:
                        self._empty_backlog_dates.discard(session_date)
                    if not existing or retryable:
                        if session_date not in self._empty_backlog_dates:
                            try:
                                await self.run_once(session_date)
                            except Exception:
                                LOGGER.exception("Nightly improvement worker failed")
                            continue
                    await self._run_nightly_maintenance(session_date)
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=delay)
                except asyncio.TimeoutError:
                    try:
                        await self.run_once()
                    except Exception:
                        LOGGER.exception("Nightly improvement worker failed")
        finally:
            self.running = False

    async def stop(self) -> None:
        self._stop_event.set()

    @staticmethod
    def _seconds_until_next_run(now: datetime | None = None) -> float:
        current = now or datetime.now().astimezone()
        scheduled = current.replace(
            hour=NIGHTLY_REVIEW_HOUR,
            minute=NIGHTLY_REVIEW_MINUTE,
            second=0,
            microsecond=0,
        )
        if current >= scheduled:
            scheduled += timedelta(days=1)
        return max(0.0, (scheduled - current).total_seconds())


def _is_night_mode(current: datetime) -> bool:
    return current.hour >= NIGHTLY_REVIEW_HOUR or current.hour < NIGHT_MODE_END_HOUR


def _is_transient_nightly_error(error: Exception) -> bool:
    name = type(error).__name__.casefold()
    if any(
        marker in name
        for marker in (
            "timeout",
            "transport",
            "connection",
            "network",
            "temporar",
        )
    ):
        return True
    code = getattr(error, "code", None)
    status = getattr(error, "status_code", None) or getattr(error, "status", None)
    normalized = code if isinstance(code, int) else status
    return normalized in {408, 429, 500, 502, 503, 504}


def _night_session_date(current: datetime):
    if current.hour < NIGHT_MODE_END_HOUR:
        return current.date() - timedelta(days=1)
    return current.date()


def _bounded_plan_text(value, field: str, limit: int) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
        raise ValueError(f"Agentic plan {field} must be a non-empty bounded string")
    return value.strip()


def detect_procurement_data_quality_findings(result: dict) -> list[dict]:
    groups = result.get("latestByDateType") if isinstance(result, dict) else None
    if not isinstance(groups, dict):
        raise ValueError("procurement_get_latest returned an invalid result")

    labels = {
        "request": "TALEP TARİHİ",
        "delivery": "İRSALİYE TARİHİ",
        "invoice": "FATURA TARİHİ",
    }
    findings = []
    for date_type, label in labels.items():
        group = groups.get(date_type)
        if not isinstance(group, dict) or group.get("available") is False:
            continue
        for field, category, issue in (
            ("futureDateRecordCount", "future_date", "gelecek_tarihli_kayit"),
            ("invalidDateCount", "invalid_date", "gecersiz_tarih"),
        ):
            count = group.get(field, 0)
            if isinstance(count, bool) or not isinstance(count, (int, float)):
                raise ValueError(f"{date_type}.{field} is not numeric")
            if count <= 0:
                continue
            findings.append(
                {
                    "fingerprint": f"{date_type}:{category}",
                    "category": category,
                    "detail": {
                        "dateColumn": label,
                        "issue": issue,
                        "count": int(count),
                    },
                }
            )
    return findings
