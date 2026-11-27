import random
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))

from system_monitor import (
    DISCOVERY_MAX_INTERVAL,
    DISCOVERY_MIN_INTERVAL,
    HEADER_INTERVAL,
    ProactiveDataQualityMonitor,
    SCOPE_MAX_INTERVAL,
    SystemMonitorStore,
    next_daytime_timestamp,
)


class SystemMonitorTests(unittest.IsolatedAsyncioTestCase):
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
                            "name": "Operations",
                            "modifiedAt": "2026-11-27T10:00:00Z",
                            "approvedRootSource": False,
                        }
                    ],
                    {
                        "spreadsheetId": "book-1",
                        "spreadsheetName": "Operations",
                        "approvedRootSource": False,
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
            self.assertEqual(status["scopeCount"], 2)
            self.assertEqual(status["unvisitedScopeCount"], 1)

    async def test_header_changes_are_detected_only_when_header_scan_is_due(self):
        with tempfile.TemporaryDirectory() as temporary:
            now = time.time() + 100
            store = SystemMonitorStore(Path(temporary) / "monitor.sqlite3")
            store.sync_workbooks(
                [{"spreadsheetId": "book", "name": "Operations"}],
                now,
            )
            store.mark_inventory(now)
            store.record_workbook_inventory(
                "book",
                "Operations",
                False,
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
                [{"spreadsheetId": "book", "name": "Operations"}],
                now,
            )
            store.mark_inventory(now)
            store.record_workbook_inventory(
                "book",
                "Operations",
                False,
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
                [{"spreadsheetId": "book", "name": "Operations"}],
                now,
            )
            store.mark_inventory(now)
            store.record_workbook_inventory(
                "book",
                "Operations",
                False,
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
                        {"spreadsheetId": "book-a", "name": "A"},
                        {"spreadsheetId": "book-b", "name": "B"},
                    ],
                    {
                        "spreadsheetId": "book-a",
                        "spreadsheetName": "A",
                        "approvedRootSource": False,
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
                        "spreadsheetName": "B",
                        "approvedRootSource": False,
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
            self.assertEqual(second_discovery["spreadsheet"], "B")
            self.assertEqual(gas.call.await_count, 3)

    async def test_stale_discovery_delay_is_clamped_after_monitor_upgrade(self):
        with tempfile.TemporaryDirectory() as temporary:
            store_path = Path(temporary) / "monitor.sqlite3"
            now = time.time() - 120
            store = SystemMonitorStore(store_path)
            store.sync_workbooks(
                [
                    {"spreadsheetId": "book-a", "name": "A"},
                    {"spreadsheetId": "book-b", "name": "B"},
                ],
                now,
            )
            store.mark_inventory(now)
            store.record_workbook_inventory(
                "book-a",
                "A",
                False,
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
                [{"spreadsheetId": "book", "name": "Operations"}],
                now,
            )
            store.mark_inventory(now)
            store.record_workbook_inventory(
                "book",
                "Operations",
                False,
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
