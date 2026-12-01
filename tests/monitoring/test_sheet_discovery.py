import asyncio
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server" / "src"))

from nora.modules.administration.admin_registry import AdminRegistryStore
from nora.modules.monitoring.autonomous_discovery import (
    AutonomousSheetDiscoveryWorker,
    _snapshot_from_csv,
)
from nora.modules.monitoring.sheet_discovery import (
    DEFAULT_SCAN_INTERVAL_SECONDS,
    MIN_SCAN_INTERVAL_SECONDS,
    SheetDiscoveryStore,
)


SPREADSHEET_ID = "abcdefghijklmnopqrstuvwx1234567890"
MODIFIED_AT = "2026-11-30T00:00:00.000Z"


def create_snapshot(row_hash: str, content_hash: str, row_count: int = 1) -> dict:
    return {
        "sheetKey": "gid:42",
        "sheetId": "42",
        "sheetName": "Data",
        "rowCount": row_count,
        "columnCount": 2,
        "headers": ["Date", "Hours"],
        "blankCellCount": 0,
        "duplicateRowCount": 0,
        "duplicateHeaderCount": 0,
        "blankHeaderCount": 0,
        "schemaFingerprint": "a" * 64,
        "contentFingerprint": content_hash,
        "rowHashCounts": {row_hash: row_count},
    }


class SheetSnapshotTests(unittest.TestCase):
    def test_generic_csv_profile_hashes_rows_without_retaining_values(self):
        snapshot = _snapshot_from_csv(
            {
                "name": "IdariKadro",
                "sheetId": "58",
                "dataRows": 3,
                "dataColumns": 3,
            },
            "Ad,PUANTAJ,PUANTAJ,\nAli,5,5,\n,1,1,\nAli,5,5,\n",
        )

        self.assertEqual(snapshot["sheetKey"], "gid:58")
        self.assertEqual(snapshot["rowCount"], 3)
        self.assertEqual(snapshot["duplicateHeaderCount"], 1)
        self.assertEqual(snapshot["blankHeaderCount"], 1)
        self.assertEqual(snapshot["duplicateRowCount"], 1)
        self.assertNotIn("Ali", str(snapshot["rowHashCounts"]))

    def test_generic_csv_profile_summarizes_date_ranges(self):
        snapshot = _snapshot_from_csv(
            {
                "name": "Operations",
                "sheetId": "59",
                "dataRows": 3,
                "dataColumns": 2,
            },
            "Item,İşlem Tarihi\nA,2026-01-02\nB,03.04.2026\nC,not a date\n",
        )

        self.assertEqual(snapshot["dateRanges"], [{
            "column": "İşlem Tarihi",
            "minDate": "2026-01-02",
            "maxDate": "2026-04-03",
            "validValueCount": 2,
        }])


class SheetDiscoveryStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "nora.sqlite3"
        self.registry = AdminRegistryStore(self.db_path)
        self.store = SheetDiscoveryStore(self.db_path)
        self.registry.register_sheet(
            SPREADSHEET_ID,
            "Genel operasyon kaynağı",
            "Test kaynağı",
            business_unit="Operasyon",
            owner_name="Kaynak Sahibi",
            owner_email="owner@example.com",
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_incremental_diff_persists_event_and_adapts_scan_interval(self):
        first = self.store.claim_next_source(now=1000)
        baseline = self.store.record_scan(
            SPREADSHEET_ID,
            first["leaseOwner"],
            MODIFIED_AT,
            [create_snapshot("a" * 64, "b" * 64)],
            run_date="2026-11-30",
            now=1000,
        )

        self.assertEqual(baseline["status"], "changed")
        self.assertTrue(baseline["changes"][0]["baseline"])
        self.assertEqual(
            baseline["intervalSeconds"],
            DEFAULT_SCAN_INTERVAL_SECONDS,
        )
        baseline_event = self.store.claim_pending_event(now=1000)
        self.store.complete_event(
            baseline_event["event_id"],
            baseline_event["leaseOwner"],
        )

        second = self.store.claim_next_source(
            now=1000 + DEFAULT_SCAN_INTERVAL_SECONDS
        )
        changed = self.store.record_scan(
            SPREADSHEET_ID,
            second["leaseOwner"],
            "2026-12-01T00:00:00.000Z",
            [create_snapshot("c" * 64, "d" * 64)],
            run_date="2026-12-01",
            now=1000 + DEFAULT_SCAN_INTERVAL_SECONDS,
        )
        event = self.store.claim_pending_event(
            now=1000 + DEFAULT_SCAN_INTERVAL_SECONDS
        )

        self.assertEqual(changed["changes"][0]["addedRows"], 1)
        self.assertEqual(changed["changes"][0]["removedRows"], 1)
        self.assertEqual(
            changed["intervalSeconds"],
            DEFAULT_SCAN_INTERVAL_SECONDS // 2,
        )
        self.assertEqual(event["change"]["addedRows"], 1)
        self.assertEqual(event["change"]["removedRows"], 1)
        self.store.complete_event(event["event_id"], event["leaseOwner"])

    def test_ai_budget_is_persisted_and_limited(self):
        self.assertTrue(
            self.store.reserve_nightly_ai_call(
                "2026-11-30",
                1000,
                max_calls=1,
                max_tokens=2000,
            )
        )
        self.assertFalse(
            self.store.reserve_nightly_ai_call(
                "2026-11-30",
                100,
                max_calls=1,
                max_tokens=2000,
            )
        )
        self.assertEqual(
            self.store.nightly_usage("2026-11-30")["ai_calls"],
            1,
        )

    def test_interrupted_event_review_is_released_with_backoff(self):
        source = self.store.claim_next_source(now=1000)
        self.store.record_scan(
            SPREADSHEET_ID,
            source["leaseOwner"],
            MODIFIED_AT,
            [create_snapshot("a" * 64, "b" * 64)],
            now=1000,
        )
        event = self.store.claim_pending_event(now=1000)
        with patch(
            "nora.modules.monitoring.sheet_discovery.time.time",
            return_value=1000,
        ):
            self.store.release_event(event["event_id"], event["leaseOwner"])

        self.assertIsNone(self.store.claim_pending_event(now=1000 + 899))
        retried = self.store.claim_pending_event(now=1000 + 900)
        self.assertEqual(retried["event_id"], event["event_id"])

    def test_unchanged_scan_uses_backoff_and_source_count(self):
        source = self.store.claim_next_source(now=1000)
        self.store.record_scan(
            SPREADSHEET_ID,
            source["leaseOwner"],
            MODIFIED_AT,
            [create_snapshot("a" * 64, "b" * 64)],
            now=1000,
        )
        source = self.store.claim_next_source(
            now=1000 + DEFAULT_SCAN_INTERVAL_SECONDS
        )
        unchanged = self.store.record_unchanged_scan(
            SPREADSHEET_ID,
            source["leaseOwner"],
            MODIFIED_AT,
            run_date="2026-11-30",
            now=1000 + DEFAULT_SCAN_INTERVAL_SECONDS,
        )

        self.assertEqual(
            unchanged["intervalSeconds"],
            DEFAULT_SCAN_INTERVAL_SECONDS * 2,
        )
        self.assertEqual(
            self.store.nightly_usage("2026-11-30")["sources_scanned"],
            1,
        )
        self.assertGreaterEqual(
            unchanged["intervalSeconds"],
            MIN_SCAN_INTERVAL_SECONDS,
        )


class AutonomousDiscoveryWorkerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "nora.sqlite3"
        self.registry = AdminRegistryStore(self.db_path)
        self.store = SheetDiscoveryStore(self.db_path)
        self.registry.register_sheet(
            SPREADSHEET_ID,
            "Generic workbook",
            "Allowlisted test source",
        )
        self.gas = AsyncMock()
        self.reviewer = AsyncMock(return_value={"status": "SKIPPED", "finding": None})
        self.worker = AutonomousSheetDiscoveryWorker(
            self.gas,
            self.registry,
            self.store,
            self.reviewer,
            reviewer_enabled=False,
            plans_dir=Path(self.temp_dir.name) / "AgentPlans",
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    async def test_unchanged_file_metadata_skips_csv_export(self):
        tabs = [{
            "name": "Data",
            "sheetId": "42",
            "rows": 100,
            "columns": 20,
            "dataRows": 3,
            "dataColumns": 2,
            "modifiedAt": MODIFIED_AT,
        }]
        self.registry.cache_sheet_metadata(SPREADSHEET_ID, tabs)
        source = self.store.claim_next_source(now=1000)
        self.store.record_scan(
            SPREADSHEET_ID,
            source["leaseOwner"],
            MODIFIED_AT,
            [create_snapshot("a" * 64, "b" * 64)],
            now=1000,
        )
        self.gas.call.return_value = tabs

        result = await self.worker.run_once(
            run_date="2026-11-30",
            now=datetime.now().astimezone(),
        )

        self.assertEqual(result["scanned"], 1)
        self.assertEqual(self.gas.call.await_count, 1)
        self.gas.call.assert_awaited_once_with(
            "sheet_get_metadata",
            {"spreadsheetId": SPREADSHEET_ID},
        )

    async def test_remote_allowlist_removal_is_detected_before_gas_call(self):
        source = self.store.claim_next_source(now=1000)
        connection = sqlite3.connect(self.db_path)
        try:
            with connection:
                connection.execute(
                    "DELETE FROM spreadsheet_sources WHERE spreadsheet_id = ?",
                    (SPREADSHEET_ID,),
                )
        finally:
            connection.close()
        self.worker.notify_revocation = AsyncMock()

        result = await self.worker._scan_source(source, "2026-11-30")

        self.assertEqual(result["failed"], 1)
        self.gas.call.assert_not_awaited()
        self.worker.notify_revocation.assert_awaited_once()

    async def test_unplanned_source_deletion_is_reported_without_gas_access(self):
        connection = sqlite3.connect(self.db_path)
        try:
            with connection:
                connection.execute(
                    "DELETE FROM spreadsheet_sources WHERE spreadsheet_id = ?",
                    (SPREADSHEET_ID,),
                )
        finally:
            connection.close()
        self.worker.notify_revocation = AsyncMock()

        result = await self.worker.run_once(
            run_date="2026-11-30",
            now=datetime.now().astimezone(),
        )

        self.assertEqual(result["revokedAccessAlerts"], 1)
        self.gas.call.assert_not_awaited()
        self.worker.notify_revocation.assert_awaited_once()

    async def test_verified_finding_creates_deduplicated_plan_and_notification(self):
        self.worker.reviewer_enabled = True
        self.worker.notify_finding = AsyncMock(return_value={"sent": True})
        self.worker.reviewer = AsyncMock(return_value={
            "status": "COMPLETED",
            "finding": {
                "category": "data_quality",
                "severity": "warning",
                "title": "Başlık yapısını doğrula",
                "summary": "Sekmede boş başlıklar bulundu.",
                "rationale": "Boş başlıklar alan eşleştirmesini belirsiz kılıyor.",
                "boundedScope": "Yalnızca sekme başlıklarını ve eşlemeyi incele.",
                "acceptanceCriteria": ["Başlıklar benzersiz ve dolu olur."],
            },
        })
        tabs = [{
            "name": "Operations",
            "sheetId": "58",
            "rows": 100,
            "columns": 20,
            "dataRows": 3,
            "dataColumns": 2,
            "modifiedAt": MODIFIED_AT,
        }]

        async def gas_call(action, params):
            if action == "sheet_get_metadata":
                return tabs
            if action == "sheet_export_csv":
                return "Name,,Hours\nAli,5,8\n"
            raise AssertionError(f"Unexpected GAS action: {action}")

        self.gas.call.side_effect = gas_call
        result = await self.worker.run_once(
            run_date="2026-11-30",
            now=datetime.now().astimezone(),
        )

        plan_files = list(self.worker.plans_dir.glob("*.md"))
        findings = self.store.list_findings(limit=10)
        self.assertEqual(result["reviewedEvents"], 1)
        self.assertEqual(result["notificationsSent"], 1)
        self.assertEqual(len(plan_files), 1)
        self.assertEqual(len(findings), 1)
        self.assertIn("AgentPlans", findings[0]["plan_path"])
        self.worker.reviewer.assert_awaited_once()
        self.worker.notify_finding.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
