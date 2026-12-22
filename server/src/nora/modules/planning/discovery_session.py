"""Bakım/gece penceresinde sürekli keşif + fikir üretimi için kuyruk zamanlayıcı.

Yalnızca iş kuyruğa ekler; işleri `WorkWorker` (Gemini-only) çalıştırır.
Her karar `agent_runs` defterine yazılır (neden atlandı / ne eklendi).
"""
import asyncio
import logging
import time
import uuid
from datetime import datetime
from typing import Callable

from nora.platform.ai_exchange_log import AgentRunLedger
from nora.platform.queue.work_queue import WorkQueue

LOGGER = logging.getLogger(__name__)
TICK_SECONDS = 60
IDEA_GAP_SECONDS = 3600  # günlük sınır geceye yayılır (300 sn'de bir saatte tükeniyordu)
INDEX_GAP_SECONDS = 2 * 60 * 60
MAX_IDEAS_PER_DAY = 12
MAX_INDEX_JOBS_PER_DAY = 4
DEEPEN_GAP_SECONDS = 30 * 60
MAX_DEEPEN_JOBS_PER_DAY = 6
MAX_QUALITY_JOBS_PER_DAY = 4
MAX_ANALYSIS_JOBS_PER_DAY = 4
AUDIT_START_HOUR = 1  # proje denetimi gece 01:00 sonrası, günde bir kez (AI yok, Gemini gerekmez)


class DiscoverySessionScheduler:
    def __init__(
        self,
        queue: WorkQueue,
        maintenance_status: Callable[[], dict],
        gemini_available: Callable[[], bool],
        ledger: AgentRunLedger | None = None,
    ):
        self.queue = queue
        self.maintenance_status = maintenance_status
        self.gemini_available = gemini_available
        self.ledger = ledger or AgentRunLedger(queue.db_path)
        self._stop_event = asyncio.Event()
        self._last_skip: tuple[str, str] | None = None
        self.running = False

    def tick(self, now: float | None = None) -> dict:
        current = time.time() if now is None else now
        day_start = datetime.fromtimestamp(current).astimezone().replace(
            hour=0, minute=0, second=0, microsecond=0
        ).timestamp()
        today = datetime.fromtimestamp(current).astimezone().date().isoformat()
        status = self.maintenance_status()
        enqueued: list[str] = []
        skipped: dict[str, str] = {}

        if not self.gemini_available():
            skipped["session"] = "gemini_disabled"
        else:
            if not status.get("ideaEnabled"):
                skipped["idea_generation"] = "idea_mode_off"
            elif self.queue.latest_active("idea_generation"):
                skipped["idea_generation"] = "already_active"
            elif self.queue.count_since("idea_generation", day_start) >= MAX_IDEAS_PER_DAY:
                skipped["idea_generation"] = "daily_cap"
            elif self._too_soon("idea_generation", current, IDEA_GAP_SECONDS):
                skipped["idea_generation"] = "gap"
            else:
                self.queue.enqueue(
                    "idea_generation", {"run_date": today}, priority=5,
                    max_attempts=2,
                    idempotency_key=f"session-idea:{today}:{uuid.uuid4().hex}",
                )
                enqueued.append("idea_generation")

            if not status.get("discoveryEnabled"):
                skipped["sheet_template_index"] = "discovery_mode_off"
            elif self.queue.latest_active("sheet_template_index"):
                skipped["sheet_template_index"] = "already_active"
            elif self.queue.count_since("sheet_template_index", day_start) >= MAX_INDEX_JOBS_PER_DAY:
                skipped["sheet_template_index"] = "daily_cap"
            elif self._too_soon("sheet_template_index", current, INDEX_GAP_SECONDS):
                skipped["sheet_template_index"] = "gap"
            else:
                self.queue.enqueue(
                    "sheet_template_index",
                    {"aiReview": True, "aiIntensity": "medium"},
                    priority=8, max_attempts=2,
                    idempotency_key=f"session-index:{today}:{uuid.uuid4().hex}",
                )
                enqueued.append("sheet_template_index")

            if not status.get("discoveryEnabled"):
                skipped["knowledge_deepen"] = "discovery_mode_off"
            elif self.queue.latest_active("knowledge_deepen"):
                skipped["knowledge_deepen"] = "already_active"
            elif self.queue.count_since("knowledge_deepen", day_start) >= MAX_DEEPEN_JOBS_PER_DAY:
                skipped["knowledge_deepen"] = "daily_cap"
            elif self._too_soon("knowledge_deepen", current, DEEPEN_GAP_SECONDS):
                skipped["knowledge_deepen"] = "gap"
            else:
                self.queue.enqueue(
                    "knowledge_deepen", {}, priority=9, max_attempts=2,
                    idempotency_key=f"session-deepen:{today}:{uuid.uuid4().hex}",
                )
                enqueued.append("knowledge_deepen")

            for follow_up, cap, key in (
                ("knowledge_quality", MAX_QUALITY_JOBS_PER_DAY, "quality"),
                ("knowledge_analysis", MAX_ANALYSIS_JOBS_PER_DAY, "analysis"),
            ):
                skipped_reason = self._followup_skip_reason(follow_up, cap, status, day_start)
                if skipped_reason:
                    skipped[follow_up] = skipped_reason
                else:
                    self.queue.enqueue(
                        follow_up, {}, priority=10, max_attempts=2,
                        idempotency_key=f"session-{key}:{today}:{uuid.uuid4().hex}",
                    )
                    enqueued.append(follow_up)

        audit_skip = self._audit_skip_reason(status, current, day_start)
        if audit_skip:
            skipped["report_audit"] = audit_skip
        else:
            self.queue.enqueue(
                "report_audit", {"run_date": today}, priority=7, max_attempts=2,
                idempotency_key=f"session-audit:{today}",
            )
            enqueued.append("report_audit")

        self._record(enqueued, skipped)
        return {"enqueued": enqueued, "skipped": skipped}

    def _audit_skip_reason(self, status: dict, current: float, day_start: float) -> str | None:
        if not status.get("discoveryEnabled"):
            return "discovery_mode_off"
        if self.queue.latest_active("report_audit"):
            return "already_active"
        if self.queue.count_since("report_audit", day_start) >= 1:
            return "gap"
        if datetime.fromtimestamp(current).astimezone().hour < AUDIT_START_HOUR:
            return "gap"
        return None

    def _followup_skip_reason(
        self, kind: str, cap: int, status: dict, day_start: float
    ) -> str | None:
        """Kalite/analiz seansı keşfin son aşamasıdır: son keşif başarıyla bitmiş ve yeni olmalı."""
        if not status.get("discoveryEnabled"):
            return "discovery_mode_off"
        if any(self.queue.latest_active(k) for k in (
            kind, "sheet_template_index", "knowledge_deepen",
        )):
            return "already_active"
        if self.queue.count_since(kind, day_start) >= cap:
            return "daily_cap"
        discovery = self.queue.latest("sheet_template_index")
        if not discovery or discovery["status"] != "completed":
            return "discovery_not_completed"
        latest = self.queue.latest(kind)
        if latest and latest["createdAt"] >= discovery["updatedAt"]:
            return "gap"
        return None

    def _too_soon(self, kind: str, current: float, gap: float) -> bool:
        latest = self.queue.latest(kind)
        return bool(latest and current - latest["createdAt"] < gap)

    def _record(self, enqueued: list[str], skipped: dict[str, str]) -> None:
        if enqueued:
            run_id = self.ledger.start("session_tick", "session")
            self.ledger.finish(run_id, "ran", detail={"enqueued": enqueued})
            self._last_skip = None
            return
        # Gap/already_active sıradan durumlar; yalnızca sebep değişince yaz.
        # idea_mode_off/discovery_mode_off pencere dışı demektir, gürültü yapmasın.
        quiet = {
            "gap", "already_active", "idea_mode_off", "discovery_mode_off",
            "discovery_not_completed",
        }
        meaningful = {k: v for k, v in skipped.items() if v not in quiet}
        key = ("skipped", repr(sorted(meaningful.items())))
        if meaningful and key != self._last_skip:
            run_id = self.ledger.start("session_tick", "session")
            reason = next(iter(meaningful.values()))
            self.ledger.finish(
                run_id, "skipped", skip_reason=reason, detail={"skipped": meaningful}
            )
            self._last_skip = key
        elif not meaningful:
            self._last_skip = None

    async def run(self) -> None:
        self.running = True
        try:
            while not self._stop_event.is_set():
                try:
                    self.tick()
                except Exception:
                    LOGGER.exception("Discovery session tick failed")
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=TICK_SECONDS)
                except asyncio.TimeoutError:
                    pass
        finally:
            self.running = False

    async def stop(self) -> None:
        self._stop_event.set()
