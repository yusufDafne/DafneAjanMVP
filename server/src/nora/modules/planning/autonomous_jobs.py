import asyncio
import logging
import re
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Awaitable, Callable

from nora.modules.planning.development_backlog import DevelopmentIdeaStore
from nora.platform.config import WORKSPACE_DIR
from nora.platform.operation_log import OPERATION_CONTEXT, OperationEventStore


LOGGER = logging.getLogger(__name__)
NIGHTLY_REVIEW_HOUR = 19
NIGHTLY_REVIEW_MINUTE = 0
NIGHT_MODE_END_HOUR = 7
NIGHTLY_MAX_ATTEMPTS = 2
NIGHTLY_RETRY_DELAY_SECONDS = 60


class NightlyImprovementWorker:
    def __init__(
        self,
        idea_store: DevelopmentIdeaStore,
        reviewer: Callable[[list[dict]], Awaitable[dict]],
        notify_completion: Callable[..., Awaitable[dict]] | None = None,
        plans_dir: Path | None = None,
        review_dir: Path | None = None,
        nightly_maintenance: Callable[[], Awaitable[dict]] | None = None,
        operation_store: OperationEventStore | None = None,
    ):
        self.idea_store = idea_store
        self.reviewer = reviewer
        self.notify_completion = notify_completion
        self.plans_dir = plans_dir or WORKSPACE_DIR / "agentic_plans"
        self.review_dir = review_dir or WORKSPACE_DIR / "agentic_reviews"
        self.nightly_maintenance = nightly_maintenance
        self.operation_store = operation_store
        self._stop_event = asyncio.Event()
        self._last_nightly_maintenance_date: str | None = None
        self.running = False

    async def run_once(self, run_date: str | None = None) -> dict:
        current = datetime.now().astimezone()
        if run_date:
            date_key = run_date
        else:
            date_key = _night_session_date(current).isoformat()
        maintenance_result = await self._run_nightly_maintenance(date_key)
        existing = self.idea_store.review_for_date(date_key)
        if existing and existing["status"] in {"COMPLETED", "SKIPPED"}:
            return {
                "status": "already_reviewed",
                "runDate": date_key,
                "nightlyMaintenance": maintenance_result,
            }
        if (
            existing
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
            report = "İncelenecek açık geliştirme fikri bulunmadığı için bu oturum atlandı."
            self.idea_store.record_review(
                date_key,
                "SKIPPED",
                report,
            )
            review_path = self._write_review_packet(
                date_key,
                "SKIPPED",
                [],
                report,
                None,
                None,
            )
            return {
                "status": "skipped",
                "runDate": date_key,
                "reviewReport": str(review_path) if review_path else None,
                "nightlyMaintenance": maintenance_result,
            }

        run_id = f"nightly-{uuid.uuid4().hex}"
        started_attempts = int(existing.get("attempt_count") or 0) if existing else 0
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
                review_path = self._write_review_packet(
                    date_key, status, ideas, report, model_name, plan_path
                )
                notification = None
                notification_status = "not_requested"
                if status == "COMPLETED" and self.notify_completion:
                    try:
                        notification = await self.notify_completion(
                            "nightly_review_complete",
                            "Ajan",
                            details=self._notification_details(
                                date_key, status, report, review_path, plan_path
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
                    "reviewReport": str(review_path),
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

                review_path = self._write_review_packet(
                    date_key, "FAILED", ideas, failure_report, None, None
                )
                notification = None
                notification_status = "not_requested"
                if self.notify_completion:
                    try:
                        notification = await self.notify_completion(
                            "nightly_review_failed",
                            "Ajan",
                            details=self._notification_details(
                                date_key, "FAILED", failure_report, review_path, None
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
                    "reviewReport": str(review_path) if review_path else None,
                    "notification": notification,
                    "nightlyMaintenance": maintenance_result,
                }
            finally:
                OPERATION_CONTEXT.reset(context_token)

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

    def _write_review_packet(
        self,
        run_date: str,
        status: str,
        ideas: list[dict],
        report: str,
        model_name: str | None,
        plan_path: Path | None,
    ) -> Path | None:
        ideas_text = (
            "".join(
                f"- {idea['title']} (`{idea['source']}`)\n"
                for idea in ideas
            )
            or "- Açık fikir yok.\n"
        )
        plan_text = f"`{plan_path.name}`" if plan_path else "Plan oluşturulmadı."
        content = (
            f"# Geliştirme değerlendirmesi — {run_date}\n\n"
            f"- Durum: **{status}**\n"
            f"- Model: {model_name or 'kullanılamadı'}\n"
            f"- Agentic plan: {plan_text}\n\n"
            "## İncelenen fikirler\n"
            f"{ideas_text}\n"
            "## Değerlendirme\n"
            f"{report.strip()[:8000]}\n\n"
            "## İnceleme sınırı\n"
            "Bu kayıt ve varsa plan üst akıl incelemesi içindir. Bu worker "
            "kaynak kodunu değiştirmez, komut çalıştırmaz, commit/push veya "
            "GAS dağıtımı yapmaz.\n"
        )
        try:
            self.review_dir.mkdir(parents=True, exist_ok=True)
            path = self.review_dir / f"{run_date}-review.md"
            temporary_path = path.with_suffix(".md.tmp")
            temporary_path.write_text(content, encoding="utf-8")
            temporary_path.replace(path)
            return path
        except OSError:
            LOGGER.exception("Could not write nightly review packet")
            return None

    @staticmethod
    def _notification_details(
        run_date: str,
        status: str,
        report: str,
        review_path: Path | None,
        plan_path: Path | None,
    ) -> str:
        return (
            f"Tarih: {run_date}\n"
            f"Durum: {status}\n"
            f"Özet: {report.strip()[:900]}\n"
            f"İnceleme dosyası: {review_path.name if review_path else 'yazılamadı'}\n"
            f"Agentic plan: {plan_path.name if plan_path else 'yok'}\n"
            "Kaynak kod değişikliği, commit, push veya deploy yapılmadı."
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
                if _is_night_mode(current):
                    session_date = _night_session_date(current).isoformat()
                    existing = self.idea_store.review_for_date(session_date)
                    retryable = (
                        existing
                        and existing["status"] == "FAILED"
                        and not existing.get("terminal_at")
                        and int(existing.get("attempt_count") or 0) < NIGHTLY_MAX_ATTEMPTS
                    )
                    if not existing or retryable:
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
