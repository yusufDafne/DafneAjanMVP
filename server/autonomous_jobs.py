import asyncio
import logging
from datetime import datetime, timedelta
from typing import Awaitable, Callable

from development_backlog import DevelopmentIdeaStore


LOGGER = logging.getLogger(__name__)
NIGHTLY_REVIEW_HOUR = 2
NIGHTLY_REVIEW_MINUTE = 30


class NightlyImprovementWorker:
    def __init__(
        self,
        idea_store: DevelopmentIdeaStore,
        reviewer: Callable[[list[dict]], Awaitable[dict]],
    ):
        self.idea_store = idea_store
        self.reviewer = reviewer
        self._stop_event = asyncio.Event()
        self.running = False

    async def run_once(self, run_date: str | None = None) -> dict:
        date_key = run_date or datetime.now().astimezone().date().isoformat()
        existing = self.idea_store.review_for_date(date_key)
        if existing and existing["status"] in {"COMPLETED", "SKIPPED"}:
            return {"status": "already_reviewed", "runDate": date_key}

        ideas = self.idea_store.open_ideas()
        if not ideas:
            self.idea_store.record_review(
                date_key,
                "SKIPPED",
                "İncelenecek açık geliştirme fikri bulunmadığı için bu oturum atlandı.",
            )
            return {"status": "skipped", "runDate": date_key}

        try:
            result = await self.reviewer(ideas)
            report = str(result.get("report", "")).strip()
            model_name = result.get("model")
            if not report:
                raise RuntimeError("Nightly reviewer returned an empty report")
            self.idea_store.record_review(
                date_key,
                "COMPLETED",
                report,
                model_name,
                [idea["id"] for idea in ideas],
            )
            return {
                "status": "completed",
                "runDate": date_key,
                "ideaCount": len(ideas),
                "model": model_name,
            }
        except Exception as error:
            LOGGER.exception("Nightly improvement review failed")
            self.idea_store.record_review(
                date_key,
                "FAILED",
                f"Değerlendirme tamamlanamadı: {type(error).__name__}",
                idea_ids=[idea["id"] for idea in ideas],
            )
            return {"status": "failed", "runDate": date_key}

    async def run(self) -> None:
        self.running = True
        try:
            while not self._stop_event.is_set():
                delay = self._seconds_until_next_run()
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
