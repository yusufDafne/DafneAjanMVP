import random
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))

from autonomous_jobs import (
    DataQualityMonitorStore,
    ProactiveDataQualityMonitor,
    detect_procurement_data_quality_findings,
    next_daytime_check,
)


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


class DataQualityMonitorTests(unittest.IsolatedAsyncioTestCase):
    async def test_finds_only_nonzero_invalid_or_future_date_counts(self):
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
        with self.assertRaisesRegex(ValueError, "invalid result"):
            detect_procurement_data_quality_findings({})

    async def test_alert_is_deduplicated_until_issue_resolves(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = DataQualityMonitorStore(
                Path(temporary) / "monitor.sqlite3",
                rng=random.Random(1),
            )
            gas = type("Gas", (), {})()
            gas.call = AsyncMock(
                side_effect=[report(future=1), report(future=1), report(), report(future=1)]
            )
            notify = AsyncMock(return_value={"sent": True})
            monitor = ProactiveDataQualityMonitor(gas, notify, store)

            first = await monitor.run_once()
            repeated = await monitor.run_once()
            await monitor.run_once()
            after_resolution = await monitor.run_once()

            self.assertEqual(first["findingCount"], 1)
            self.assertEqual(repeated["notification"]["reason"], "no_new_findings")
            self.assertEqual(after_resolution["findingCount"], 1)
            self.assertEqual(notify.await_count, 2)
            self.assertEqual(
                notify.await_args.args,
                ("data_quality_review", "PROCUREMENT_DATA"),
            )

    async def test_due_check_claim_is_atomic_and_persistent(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = DataQualityMonitorStore(
                Path(temporary) / "monitor.sqlite3",
                rng=random.Random(2),
            )
            due_at = store.next_check_at()

            self.assertTrue(store.claim_due_check(due_at + 1, due_at + 3600))
            self.assertFalse(store.claim_due_check(due_at + 2, due_at + 7200))
            self.assertEqual(store.next_check_at(), due_at + 3600)

    async def test_next_check_is_scheduled_during_daylight_hours(self):
        now = datetime(
            2026,
            11,
            27,
            17,
            0,
            tzinfo=timezone.utc,
        )

        next_check = next_daytime_check(random.Random(3), now)

        self.assertEqual(next_check.hour, 9)
        self.assertGreater(next_check.date(), now.date())


if __name__ == "__main__":
    unittest.main()
