import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server" / "src"))

from nora.modules.planning.autonomous_jobs import (
    NightlyImprovementWorker,
    detect_procurement_data_quality_findings,
)
from nora.modules.planning.development_backlog import DevelopmentIdeaStore


def report(future=0, invalid=0):
    return {
        "latestByDateType": {
            "request": {
                "available": True,
                "futureDateRecordCount": future,
                "invalidDateCount": invalid,
            },
            "delivery": {
                "available": True,
                "futureDateRecordCount": 0,
                "invalidDateCount": 0,
            },
            "invoice": {
                "available": False,
                "futureDateRecordCount": 0,
                "invalidDateCount": 0,
            },
        }
    }


class ProcurementQualityFindingTests(unittest.TestCase):
    def test_finds_only_nonzero_invalid_or_future_date_counts(self):
        findings = detect_procurement_data_quality_findings(report(2, 1))

        self.assertEqual(
            {finding["fingerprint"] for finding in findings},
            {"request:future_date", "request:invalid_date"},
        )
        self.assertTrue(
            all(
                finding["detail"]["dateColumn"] == "TALEP TARİHİ"
                for finding in findings
            )
        )

    def test_rejects_an_invalid_quality_summary(self):
        with self.assertRaisesRegex(ValueError, "invalid result"):
            detect_procurement_data_quality_findings({})


class NightlyMaintenanceTests(unittest.IsolatedAsyncioTestCase):
    async def test_nightly_maintenance_runs_even_when_review_already_exists(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            idea_store = DevelopmentIdeaStore(root / "backlog.sqlite3")
            maintenance_calls = []

            async def review(ideas):
                return {"status": "SKIPPED", "report": "No changes needed"}

            async def maintenance():
                maintenance_calls.append(True)
                return {"activatedAdminFeedbackCount": 1}

            worker = NightlyImprovementWorker(
                idea_store,
                review,
                review_dir=root / "reviews",
                plans_dir=root / "plans",
                nightly_maintenance=maintenance,
            )

            first = await worker.run_once("2025-01-15")
            second = await worker.run_once("2025-01-15")

        self.assertEqual(len(maintenance_calls), 1)
        self.assertEqual(
            first["nightlyMaintenance"]["activatedAdminFeedbackCount"],
            1,
        )
        self.assertEqual(second["status"], "already_reviewed")


if __name__ == "__main__":
    unittest.main()
