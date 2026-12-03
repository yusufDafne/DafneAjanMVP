import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server" / "src"))

from nora.modules.monitoring.drive_inventory import DriveInventoryStore


class DriveInventoryStoreTests(unittest.TestCase):
    def test_latest_completed_summary_ignores_newer_incomplete_runs(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = DriveInventoryStore(Path(temporary) / "nora.sqlite3")
            store.start_or_resume("completed-run")
            store.complete("completed-run")
            store.start_or_resume("running-run")

            summary = store.latest_completed_summary()

        self.assertEqual(summary["runId"], "completed-run")
        self.assertEqual(summary["status"], "COMPLETED")

    def test_latest_completed_summary_is_idle_without_completed_runs(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = DriveInventoryStore(Path(temporary) / "nora.sqlite3")
            store.start_or_resume("running-run")

            summary = store.latest_completed_summary()

        self.assertEqual(summary, {"status": "idle"})


if __name__ == "__main__":
    unittest.main()
