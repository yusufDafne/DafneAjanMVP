import random
import sqlite3
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server" / "src"))

from nora.modules.administration.admin_registry import AdminRegistryStore
from nora.modules.monitoring.system_monitor import (
    DISCOVERY_MAX_INTERVAL,
    DISCOVERY_MIN_INTERVAL,
    HEADER_INTERVAL,
    ProactiveDataQualityMonitor,
    SCOPE_MIN_INTERVAL,
    SCOPE_MAX_INTERVAL,
    SystemMonitorStore,
    next_daytime_timestamp,
)


class SystemMonitorTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        registry_dir = tempfile.TemporaryDirectory()
        self.addCleanup(registry_dir.cleanup)
        registry = AdminRegistryStore(Path(registry_dir.name) / "registry.sqlite3")
        registry_patch = patch(
            "nora.modules.monitoring.system_monitor.AdminRegistryStore",
            return_value=registry,
        )
        registry_patch.start()
        self.addCleanup(registry_patch.stop)

    async def test_daytime_schedule_skips_lunch_and_enforces_office_hours(self):
        now = datetime.now().astimezone()
        cases = (
            (now.replace(hour=7, minute=59, second=0, microsecond=0), 8, 0),
            (now.replace(hour=12, minute=20, second=0, microsecond=0), 13, 0),
            (now.replace(hour=13, minute=0, second=0, microsecond=0), 13, 0),
        )
        for current, expected_hour, expected_minute in cases:
            result = datetime.fromtimestamp(
                next_daytime_timestamp(current.timestamp())
            ).astimezone()
            self.assertEqual(
                (result.hour, result.minute),
                (expected_hour, expected_minute),
            )

        after_hours = now.replace(hour=18, minute=1, second=0, microsecond=0)
        next_day = datetime.fromtimestamp(
            next_daytime_timestamp(after_hours.timestamp())
        ).astimezone()
        self.assertEqual(next_day.date(), (after_hours + timedelta(days=1)).date())
        self.assertEqual((next_day.hour, next_day.minute), (8, 0))
        self.assertEqual(SCOPE_MIN_INTERVAL, 0)
        self.assertEqual(SCOPE_MAX_INTERVAL, 30 * 60)

    async def test_inventory_removes_old_drive_names_and_only_checks_root_sources(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "monitor.sqlite3"
            connection = sqlite3.connect(path)
            try:
                connection.execute(
                    """
                    CREATE TABLE monitor_file_names (
                        name TEXT PRIMARY KEY,
                        active INTEGER NOT NULL,
                        last_seen_at REAL NOT NULL
                    )
                    """
                )
                connection.execute(
                    "INSERT INTO monitor_file_names VALUES (?, 1, ?)",
                    ("Old shared document", time.time()),
                )
                connection.commit()
            finally:
                connection.close()

            store = SystemMonitorStore(path)
            now = time.time()
            connection = sqlite3.connect(path)
            try:
                old_inventory = connection.execute(
                    """
                    SELECT 1 FROM sqlite_master
                    WHERE type = 'table' AND name = 'monitor_file_names'
                    """
                ).fetchone()
            finally:
                connection.close()

            self.assertIsNone(old_inventory)
            gas = type("Gas", (), {})()
            gas.call = AsyncMock(return_value=[{
                "spreadsheetId": "root-book",
                "name": "Malzeme Talep POG",
                "approvedRootSource": True,
            }])
            monitor = ProactiveDataQualityMonitor(gas, AsyncMock(), store)

            result = await monitor.run_once(now)

            self.assertEqual(result, {"status": "inventory", "spreadsheetCount": 1})
            gas.call.assert_awaited_once_with("monitor_list_spreadsheets")
            self.assertNotIn("fileNameCount", store.status(now))

    async def test_nonapproved_workbook_inventory_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = SystemMonitorStore(Path(temporary) / "monitor.sqlite3")

            with self.assertRaisesRegex(ValueError, "approved scope"):
                store.sync_workbooks(
                    [{
                        "spreadsheetId": "outside-book",
                        "name": "Other Spreadsheet",
                        "approvedRootSource": False,
                    }],
                    100,
                )

    async def test_monitor_upgrade_purges_stored_metadata_for_other_workbooks(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "monitor.sqlite3"
            SystemMonitorStore(path)
            connection = sqlite3.connect(path)
            try:
                connection.execute(
                    """
                    INSERT INTO monitor_workbooks (
                        spreadsheet_id, name, approved_root_source,
                        active, next_inventory_at
                    ) VALUES ('outside-id', 'Other Spreadsheet', 0, 1, 0)
                    """
                )
                connection.execute(
                    """
                    INSERT INTO monitor_scopes (
                        scope_id, spreadsheet_id, spreadsheet_name, sheet_id,
                        sheet_name, approved_root_source, active, next_check_at
                    ) VALUES (
                        'outside-id:1', 'outside-id', 'Other Spreadsheet',
                        '1', 'Private Tab', 0, 1, 0
                    )
                    """
                )
                connection.execute(
                    """
                    INSERT INTO monitor_findings (
                        fingerprint, scope_id, category, detail_json,
                        active, first_seen_at, last_seen_at
                    ) VALUES (
                        'outside-finding', 'outside-id:1', 'test', '{}', 1, 0, 0
                    )
                    """
                )
                connection.commit()
            finally:
                connection.close()

            SystemMonitorStore(path)

            connection = sqlite3.connect(path)
            try:
                self.assertEqual(
                    connection.execute(
                        "SELECT COUNT(*) FROM monitor_workbooks"
                    ).fetchone()[0],
                    0,
                )
                self.assertEqual(
                    connection.execute(
                        "SELECT COUNT(*) FROM monitor_scopes"
                    ).fetchone()[0],
                    0,
                )
                self.assertEqual(
                    connection.execute(
                        "SELECT COUNT(*) FROM monitor_findings"
                    ).fetchone()[0],
                    0,
                )
            finally:
                connection.close()

    async def test_discovers_then_checks_one_scope_at_a_time(self):
        with tempfile.TemporaryDirectory() as temporary:
            now = time.time() + 100
            store = SystemMonitorStore(
                Path(temporary) / "monitor.sqlite3",
                rng=random.Random(3),
            )
            gas = type("Gas", (), {})()
            gas.call = AsyncMock(
                side_effect=[
                    [
                        {
                            "spreadsheetId": "book-1",
                            "name": "Malzeme Talep POG",
                            "modifiedAt": "2026-11-27T10:00:00Z",
                            "approvedRootSource": True,
                        }
                    ],
                    {
                        "spreadsheetId": "book-1",
                        "spreadsheetName": "Malzeme Talep POG",
                        "approvedRootSource": True,
                        "sheets": [
                            {
                                "sheetId": "1",
                                "name": "Queue",
                                "rowCount": 20,
                                "columnCount": 3,
                            },
                            {
                                "sheetId": "2",
                                "name": "Archive",
                                "rowCount": 100,
                                "columnCount": 4,
                            },
                        ],
                    },
                    {
                        "spreadsheetId": "book-1",
                        "sheetId": "1",
                        "rowCount": 20,
                        "columnCount": 3,
                        "modifiedAt": "2026-11-27T10:00:00Z",
                        "headers": ["Id", "Status", "Date"],
                    },
                ]
            )
            notify = AsyncMock(return_value={"sent": True})
            monitor = ProactiveDataQualityMonitor(gas, notify, store)

            self.assertEqual(
                (await monitor.run_once(now))["status"],
                "inventory",
            )
            self.assertEqual(
                (await monitor.run_once(now + 1))["status"],
                "scope_discovery",
            )
            result = await monitor.run_once(now + 2)

            self.assertEqual(result["status"], "checked")
            self.assertEqual(result["scope"], "book-1:1")
            self.assertTrue(result["headersChecked"])
            self.assertEqual(gas.call.await_count, 3)
            self.assertEqual(notify.await_count, 0)
            status = store.status(now + 2)
            self.assertEqual(status["spreadsheetCount"], 1)
            self.assertEqual(status["scopeCount"], 2)
            self.assertEqual(status["unvisitedScopeCount"], 1)

    async def test_header_changes_are_detected_only_when_header_scan_is_due(self):
        with tempfile.TemporaryDirectory() as temporary:
            now = time.time() + 100
            store = SystemMonitorStore(Path(temporary) / "monitor.sqlite3")
            store.sync_workbooks(
                [{
                    "spreadsheetId": "book",
                    "name": "Malzeme Talep POG",
                    "approvedRootSource": True,
                }],
                now,
            )
            store.mark_inventory(now)
            store.record_workbook_inventory(
                "book",
                "Malzeme Talep POG",
                True,
                [{"sheetId": "4", "name": "Items", "rowCount": 4, "columnCount": 2}],
                now,
            )
            scope = store.next_due_scope(now)
            self.assertIsNotNone(scope)
            store.record_scope_check(
                scope,
                {
                    "rowCount": 4,
                    "columnCount": 2,
                    "headers": ["Item", "Count"],
                },
                [],
                now,
            )
            self.assertFalse(store.headers_due(scope["scope_id"], now + 1))
            self.assertTrue(
                store.headers_due(
                    scope["scope_id"],
                    now + HEADER_INTERVAL + 1,
                )
            )

            pending = store.record_scope_check(
                scope,
                {
                    "rowCount": 4,
                    "columnCount": 2,
                    "headers": ["Item", "Quantity"],
                },
                [],
                now + HEADER_INTERVAL + 1,
            )

            self.assertEqual(len(pending), 1)
            self.assertEqual(
                pending[0]["category"],
                "header_structure_changed",
            )

    async def test_unvisited_scope_is_selected_before_previously_checked_scope(self):
        with tempfile.TemporaryDirectory() as temporary:
            now = time.time() + 100
            store = SystemMonitorStore(
                Path(temporary) / "monitor.sqlite3",
                rng=random.Random(1),
            )
            store.sync_workbooks(
                [{
                    "spreadsheetId": "book",
                    "name": "Malzeme Talep POG",
                    "approvedRootSource": True,
                }],
                now,
            )
            store.mark_inventory(now)
            store.record_workbook_inventory(
                "book",
                "Malzeme Talep POG",
                True,
                [
                    {"sheetId": "1", "name": "First", "rowCount": 1, "columnCount": 1},
                    {"sheetId": "2", "name": "Second", "rowCount": 1, "columnCount": 1},
                ],
                now,
            )
            first = store.next_due_scope(now)
            store.record_scope_check(
                first,
                {"rowCount": 1, "columnCount": 1},
                [],
                now,
            )

            next_scope = store.next_due_scope(now + SCOPE_MAX_INTERVAL + 1)

            self.assertEqual(next_scope["scope_id"], "book:2")

    async def test_row_growth_shortens_the_scope_check_interval(self):
        with tempfile.TemporaryDirectory() as temporary:
            now = time.time() + 100
            store_path = Path(temporary) / "monitor.sqlite3"
            store = SystemMonitorStore(store_path)
            store.sync_workbooks(
                [{
                    "spreadsheetId": "book",
                    "name": "Malzeme Talep POG",
                    "approvedRootSource": True,
                }],
                now,
            )
            store.mark_inventory(now)
            store.record_workbook_inventory(
                "book",
                "Malzeme Talep POG",
                True,
                [{"sheetId": "4", "name": "Items", "rowCount": 10, "columnCount": 2}],
                now,
            )
            scope = store.next_due_scope(now)
            store.record_scope_check(
                scope,
                {"rowCount": 10, "columnCount": 2},
                [],
                now,
            )
            store.record_scope_check(
                scope,
                {"rowCount": 30, "columnCount": 2},
                [],
                now + 4 * 60 * 60,
            )

            connection = sqlite3.connect(store_path)
            try:
                next_check_at = connection.execute(
                    "SELECT next_check_at FROM monitor_scopes WHERE scope_id = ?",
                    ("book:4",),
                ).fetchone()[0]
            finally:
                connection.close()

            self.assertEqual(
                next_check_at,
                next_daytime_timestamp(now + 5 * 60 * 60),
            )

    async def test_pending_workbook_discovery_precedes_sheet_scanning(self):
        with tempfile.TemporaryDirectory() as temporary:
            now = time.time() + 100
            store = SystemMonitorStore(
                Path(temporary) / "monitor.sqlite3",
                rng=random.Random(3),
            )
            gas = type("Gas", (), {})()
            gas.call = AsyncMock(
                side_effect=[
                    [
                        {
                            "spreadsheetId": "book-a",
                            "name": "Malzeme Talep POG",
                            "approvedRootSource": True,
                        },
                        {
                            "spreadsheetId": "book-b",
                            "name": "Satın Alma POG",
                            "approvedRootSource": True,
                        },
                    ],
                    {
                        "spreadsheetId": "book-a",
                        "spreadsheetName": "Malzeme Talep POG",
                        "approvedRootSource": True,
                        "sheets": [
                            {
                                "sheetId": "1",
                                "name": "Items",
                                "rowCount": 1,
                                "columnCount": 1,
                            }
                        ],
                    },
                    {
                        "spreadsheetId": "book-b",
                        "spreadsheetName": "Satın Alma POG",
                        "approvedRootSource": True,
                        "sheets": [],
                    },
                ]
            )
            monitor = ProactiveDataQualityMonitor(gas, AsyncMock(), store)

            await monitor.run_once(now)
            await monitor.run_once(now + 1)
            waiting = await monitor.run_once(now + 2)
            second_discovery = await monitor.run_once(
                now + DISCOVERY_MAX_INTERVAL + 2
            )

            self.assertEqual(waiting["status"], "discovery_wait")
            self.assertEqual(second_discovery["status"], "scope_discovery")
            self.assertEqual(second_discovery["spreadsheet"], "Satın Alma POG")
            self.assertEqual(gas.call.await_count, 3)

    async def test_stale_discovery_delay_is_clamped_after_monitor_upgrade(self):
        with tempfile.TemporaryDirectory() as temporary:
            store_path = Path(temporary) / "monitor.sqlite3"
            now = time.time() - 120
            store = SystemMonitorStore(store_path)
            store.sync_workbooks(
                [
                    {
                        "spreadsheetId": "book-a",
                        "name": "Malzeme Talep POG",
                        "approvedRootSource": True,
                    },
                    {
                        "spreadsheetId": "book-b",
                        "name": "Satın Alma POG",
                        "approvedRootSource": True,
                    },
                ],
                now,
            )
            store.mark_inventory(now)
            store.record_workbook_inventory(
                "book-a",
                "Malzeme Talep POG",
                True,
                [],
                now,
            )
            connection = sqlite3.connect(store_path)
            try:
                connection.execute(
                    "UPDATE monitor_state SET next_discovery_at = ? WHERE id = 1",
                    (time.time() + 10 * 60,),
                )
                connection.commit()
            finally:
                connection.close()

            SystemMonitorStore(store_path, rng=random.Random(1))

            connection = sqlite3.connect(store_path)
            try:
                next_discovery = connection.execute(
                    "SELECT next_discovery_at FROM monitor_state WHERE id = 1"
                ).fetchone()[0]
            finally:
                connection.close()
            current = time.time()
            self.assertGreaterEqual(
                next_discovery,
                current + DISCOVERY_MIN_INTERVAL - 1,
            )
            self.assertLessEqual(
                next_discovery,
                current + DISCOVERY_MAX_INTERVAL + 1,
            )

    async def test_file_update_shortens_check_interval_without_row_growth(self):
        with tempfile.TemporaryDirectory() as temporary:
            now = time.time() + 100
            store_path = Path(temporary) / "monitor.sqlite3"
            store = SystemMonitorStore(store_path)
            store.sync_workbooks(
                [{
                    "spreadsheetId": "book",
                    "name": "Malzeme Talep POG",
                    "approvedRootSource": True,
                }],
                now,
            )
            store.mark_inventory(now)
            store.record_workbook_inventory(
                "book",
                "Malzeme Talep POG",
                True,
                [{"sheetId": "4", "name": "Items", "rowCount": 10, "columnCount": 2}],
                now,
            )
            scope = store.next_due_scope(now)
            store.record_scope_check(
                scope,
                {
                    "rowCount": 10,
                    "columnCount": 2,
                    "modifiedAt": "2026-11-27T10:00:00Z",
                },
                [],
                now,
            )
            store.record_scope_check(
                scope,
                {
                    "rowCount": 10,
                    "columnCount": 2,
                    "modifiedAt": "2026-11-27T11:00:00Z",
                },
                [],
                now + 4 * 60 * 60,
            )

            connection = sqlite3.connect(store_path)
            try:
                next_check_at = connection.execute(
                    "SELECT next_check_at FROM monitor_scopes WHERE scope_id = ?",
                    ("book:4",),
                ).fetchone()[0]
            finally:
                connection.close()

            self.assertEqual(
                next_check_at,
                next_daytime_timestamp(now + 6 * 60 * 60),
            )


if __name__ == "__main__":
    unittest.main()
