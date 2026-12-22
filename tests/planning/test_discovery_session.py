import sys
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server" / "src"))

from nora.modules.planning import discovery_session
from nora.modules.planning.discovery_session import (
    MAX_IDEAS_PER_DAY,
    DiscoverySessionScheduler,
)
from nora.platform.ai_exchange_log import AgentRunLedger
from nora.platform.queue.work_queue import WorkQueue


class DiscoverySessionSchedulerTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.db = Path(self.temporary.name) / "nora.sqlite3"
        self.queue = WorkQueue(self.db)
        self.status = {"ideaEnabled": True, "discoveryEnabled": True}
        self.gemini = True
        self.scheduler = DiscoverySessionScheduler(
            self.queue,
            lambda: self.status,
            lambda: self.gemini,
            AgentRunLedger(self.db),
        )

    def tearDown(self):
        self.temporary.cleanup()

    def complete_all(self):
        for kind in (
            "idea_generation", "sheet_template_index", "knowledge_deepen", "knowledge_quality",
            "knowledge_analysis", "report_audit",
        ):
            item = self.queue.latest_active(kind)
            if item:
                claimed = self.queue.claim_next("t", lease_seconds=60)
                while claimed:
                    self.queue.complete(claimed.id, "t", {"status": "completed"})
                    claimed = self.queue.claim_next("t", lease_seconds=60)

    def test_enqueues_both_jobs_then_waits_for_gap_and_active_items(self):
        base = time.time()
        first = self.scheduler.tick(now=base)
        self.assertEqual(
            sorted(k for k in first["enqueued"] if k != "report_audit"),
            ["idea_generation", "knowledge_deepen", "sheet_template_index"],
        )
        # Aktif iş varken tekrar eklemez.
        second = self.scheduler.tick(now=base + 10)
        self.assertEqual(second["enqueued"], [])
        self.assertEqual(second["skipped"]["idea_generation"], "already_active")
        # İş bitse bile aralık dolmadan eklemez.
        self.complete_all()
        third = self.scheduler.tick(now=base + 60)
        self.assertEqual(third["skipped"]["idea_generation"], "gap")
        fourth = self.scheduler.tick(now=base + discovery_session.IDEA_GAP_SECONDS + 100)
        self.assertIn("idea_generation", fourth["enqueued"])  # bir saatte derinleştirme de vadesini doldurur

    def test_modes_off_and_missing_gemini_enqueue_nothing(self):
        self.status = {"ideaEnabled": False, "discoveryEnabled": False}
        result = self.scheduler.tick(now=time.time())
        self.assertEqual(result["enqueued"], [])
        self.status = {"ideaEnabled": True, "discoveryEnabled": True}
        self.gemini = False
        # 00:30: gece denetimi henüz başlamaz, böylece yalnızca Gemini atlaması kaydedilir.
        night = datetime.now().astimezone().replace(hour=0, minute=30, second=0, microsecond=0).timestamp()
        result = self.scheduler.tick(now=night)
        self.assertEqual(result["skipped"]["session"], "gemini_disabled")
        runs = AgentRunLedger(self.db).recent(since_seconds=10**9)
        self.assertEqual(runs[0]["skip_reason"], "gemini_disabled")

    def test_daily_cap_limits_idea_jobs(self):
        for index in range(MAX_IDEAS_PER_DAY):
            self.queue.enqueue(
                "idea_generation", {"run_date": "x"},
                idempotency_key=f"k{index}",
            )
        self.complete_all()
        result = self.scheduler.tick(now=time.time() + 1000)
        self.assertEqual(result["skipped"]["idea_generation"], "daily_cap")


    def test_quality_runs_only_after_completed_discovery(self):
        base = time.time()
        first = self.scheduler.tick(now=base)  # keşif işleri aktifken kalite beklemeli
        self.assertEqual(first["skipped"]["knowledge_quality"], "already_active")
        self.complete_all()
        enqueued = self.scheduler.tick(now=base + 5)["enqueued"]
        self.assertIn("knowledge_quality", enqueued)
        self.assertIn("knowledge_analysis", enqueued)  # aynı keşfin ikinci son aşaması
        self.complete_all()
        again = self.scheduler.tick(now=base + 10)
        self.assertEqual(again["skipped"]["knowledge_quality"], "gap")
        self.assertEqual(again["skipped"]["knowledge_analysis"], "gap")

    def test_report_audit_runs_once_per_day_after_start_hour_without_gemini(self):
        self.gemini = False  # denetim deterministiktir; Gemini kapalıyken de çalışır
        night = datetime.now().astimezone().replace(hour=0, minute=30, second=0, microsecond=0).timestamp()
        self.assertEqual(self.scheduler.tick(now=night)["skipped"]["report_audit"], "gap")
        self.assertIn("report_audit", self.scheduler.tick(now=night + 2 * 3600)["enqueued"])
        self.complete_all()
        later = self.scheduler.tick(now=night + 3 * 3600)
        self.assertEqual(later["skipped"]["report_audit"], "gap")
        self.status = {"ideaEnabled": False, "discoveryEnabled": False}
        self.assertEqual(self.scheduler.tick(now=night + 4 * 3600)["skipped"]["report_audit"], "discovery_mode_off")


if __name__ == "__main__":
    unittest.main()
