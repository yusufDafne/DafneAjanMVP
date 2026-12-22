import asyncio
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server" / "src"))

from nora.modules.administration.admin_registry import AdminRegistryStore
from nora.modules.monitoring import autonomous_discovery
from nora.modules.monitoring.autonomous_discovery import (
    AutonomousSheetDiscoveryWorker,
    _profile_plan,
    local_discovery_recommendation,
    _snapshot_from_csv,
    _validate_tab_metadata,
)
from nora.modules.monitoring.sheet_discovery import (
    DEFAULT_SCAN_INTERVAL_SECONDS,
    MIN_SCAN_INTERVAL_SECONDS,
    SheetDiscoveryStore,
)
from nora.modules.monitoring.source_context_index import SheetContextIndex


SPREADSHEET_ID = "abcdefghijklmnopqrstuvwx1234567890"


def day_headers(count):
    start = date(2026, 1, 1)
    return [(start + timedelta(days=i)).strftime("%d.%m.%Y") for i in range(count)]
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
    def test_local_discovery_recommendation_uses_coverage_and_note_freshness(self):
        strong_coverage = local_discovery_recommendation({
            "knownTabs": 10,
            "profileCoveragePercent": 100,
            "aiNoteCoveragePercent": 100,
            "expectedAiNotes": 20,
            "dueAiNotes": 0,
            "averageAiConfidence": 0.9,
        }, "next_manual")
        weak_coverage = local_discovery_recommendation({
            "knownTabs": 10,
            "profileCoveragePercent": 30,
            "aiNoteCoveragePercent": 25,
            "expectedAiNotes": 20,
            "dueAiNotes": 10,
        }, "nightly")

        self.assertEqual(strong_coverage["recommendedLevel"], "low")
        self.assertEqual(weak_coverage["recommendedLevel"], "high")

    def test_incomplete_headers_are_context_work_not_admin_correction(self):
        recommendation = local_discovery_recommendation({
            "knownTabs": 4,
            "profileCoveragePercent": 100,
            "aiNoteCoveragePercent": 100,
            "expectedAiNotes": 4,
            "dueAiNotes": 0,
            "incompleteHeaderTabs": 2,
        }, "next_manual")

        self.assertEqual(recommendation["recommendedLevel"], "low")
        self.assertTrue(
            any("belirsizliğiyle not et" in area
                for area in recommendation["focusAreas"])
        )
        self.assertFalse(
            any("yöneticiyle kontrol et" in area
                for area in recommendation["focusAreas"])
        )

    def test_tab_metadata_validates_and_preserves_visibility_and_protection(self):
        tabs = _validate_tab_metadata([{
            "name": "Hidden",
            "sheetId": "17",
            "isHidden": True,
            "protectionCount": 2,
            "rows": 100,
            "columns": 10,
            "dataRows": 4,
            "dataColumns": 2,
        }])

        self.assertTrue(tabs[0]["isHidden"])
        self.assertEqual(tabs[0]["protectionCount"], 2)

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
        self.store.defer_source_scan(
            SPREADSHEET_ID,
            3600,
            now=1000 + DEFAULT_SCAN_INTERVAL_SECONDS + 1,
        )
        self.assertEqual(
            self.store.source_state(SPREADSHEET_ID)["next_scan_at"],
            min(
                unchanged["nextScanAt"],
                1000 + DEFAULT_SCAN_INTERVAL_SECONDS + 1 + 3600,
            ),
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
            context_index=SheetContextIndex(self.db_path),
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
        context_profile = self.worker.context_index.save_tab_profile(
            SPREADSHEET_ID,
            tabs[0],
            {
                "sampledRows": 2,
                "blankRows": 0,
                "blankRate": 0,
                "columnsTruncated": False,
                "headersComplete": True,
                "columns": [
                    {
                        "index": 1,
                        "header": "Date",
                        "typeCounts": {"text": 2},
                        "inferredType": "text",
                        "emptyRate": 0,
                        "errorRate": 0,
                        "mixedTypes": False,
                    },
                    {
                        "index": 2,
                        "header": "Hours",
                        "typeCounts": {"number": 2},
                        "inferredType": "number",
                        "emptyRate": 0,
                        "errorRate": 0,
                        "mixedTypes": False,
                    },
                ],
            },
        )
        self.worker.context_index.save_source_context(
            SPREADSHEET_ID,
            "Generic workbook",
            "Allowlisted test source",
            [{
                **tabs[0],
                "contextText": context_profile["contextText"],
                "profileStatus": "complete",
            }],
            MODIFIED_AT,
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

    async def test_nightly_scan_builds_context_for_newly_changed_source(self):
        modified_at = "2026-12-01T00:00:00.000Z"
        tabs = [{
            "name": "Operations",
            "sheetId": "58",
            "rows": 100,
            "columns": 20,
            "dataRows": 3,
            "dataColumns": 2,
            "modifiedAt": modified_at,
        }]
        profile_batch = {
            "sheetName": "Operations",
            "startRow": 2,
            "rowCount": 2,
            "blankRows": 0,
            "dataColumns": 2,
            "columnsTruncated": False,
            "columns": [
                {
                    "index": 1,
                    "header": "Item",
                    "emptyCount": 0,
                    "errorCount": 0,
                    "typeCounts": {
                        "text": 2,
                        "number": 0,
                        "date": 0,
                        "boolean": 0,
                        "error": 0,
                    },
                },
                {
                    "index": 2,
                    "header": "Hours",
                    "emptyCount": 0,
                    "errorCount": 0,
                    "typeCounts": {
                        "text": 0,
                        "number": 2,
                        "date": 0,
                        "boolean": 0,
                        "error": 0,
                    },
                },
            ],
        }

        async def gas_call(action, params):
            if action == "sheet_get_metadata":
                return tabs
            if action == "sheet_export_csv":
                return "Item,Hours\nA,8\nB,7\n"
            if action == "sheet_profile_batch":
                return profile_batch
            raise AssertionError(f"Unexpected GAS action: {action}")

        self.gas.call.side_effect = gas_call
        source = self.store.claim_next_source()

        result = await self.worker._scan_source(source, "2026-12-01")

        self.assertEqual(result["scanned"], 1)
        self.assertEqual(result["profiledTabs"], 1)
        context = self.worker.context_index.get_source_context(SPREADSHEET_ID)
        self.assertIsNotNone(context)
        self.assertIn("Item: tür=text", context["tabProfiles"][0]["contextText"])
        self.assertEqual(
            [call.args[0] for call in self.gas.call.await_args_list],
            [
                "sheet_get_metadata",
                "sheet_export_csv",
                "sheet_profile_batch",
            ],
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

    async def test_nightly_reuses_one_saved_ai_intensity_per_run_date(self):
        recommendation = {
            "status": "completed",
            "recommendedLevel": "high",
            "reason": "Not kapsamı düşük.",
            "nextReviewDays": 7,
            "focusAreas": ["Eksik AI notları"],
        }
        recommender = AsyncMock(return_value=recommendation)
        self.worker.strategy_recommender = recommender
        self.worker.reviewer_enabled = True
        self.worker.local_usage_snapshot = lambda: {
            "source": "anthropic_local_usage",
            "models": [],
        }
        with patch.object(
            self.store,
            "claim_next_source",
            return_value=None,
        ):
            first = await self.worker.run_once(run_date="2026-12-01")
            second = await self.worker.run_once(run_date="2026-12-01")

        self.assertEqual(first["aiIntensity"], "high")
        self.assertEqual(second["aiIntensity"], "high")
        self.assertEqual(recommender.await_count, 1)
        self.assertEqual(
            self.worker.context_index.get_discovery_strategy(
                "nightly",
                "2026-12-01",
            )["decisionSource"],
            "ai",
        )

    async def test_nightly_records_inaccessible_tab_and_reviews_source_context(self):
        tab = {
            "name": "Restricted",
            "sheetId": "77",
            "rows": 100,
            "columns": 10,
            "dataRows": 3,
            "dataColumns": 1,
            "isHidden": True,
            "protectionCount": 1,
            "modifiedAt": MODIFIED_AT,
        }
        self.gas.call.side_effect = [
            [tab],
            RuntimeError("You do not have permission to access this tab"),
        ]
        source_note = {
            "name": "Generic workbook",
            "purpose": "Kayıtlı kaynak",
            "note": "Sekme metadata bilgisi var, profil erişimi yok.",
            "keyFields": [],
            "caveats": ["Erişim hatasının nedeni kesin değil."],
            "priority": "review",
            "confidence": 0.6,
            "reviewAfterDays": 14,
            "contextCharBudget": 500,
        }
        self.worker.context_reviewer = AsyncMock(return_value={
            "sourceNote": source_note,
            "tabs": [],
            "model": "test-model",
            "estimatedTokens": 250,
            "actualTokens": 200,
        })
        self.worker.reviewer_enabled = True
        source = self.store.claim_next_source()

        result = await self.worker._scan_source(source, "2026-12-01")

        context = self.worker.context_index.get_source_context(SPREADSHEET_ID)
        self.assertEqual(result["failed"], 1)
        self.assertEqual(result["aiReviewedSources"], 1)
        self.assertEqual(
            context["accessObservations"][0]["accessStatus"],
            "inaccessible",
        )
        self.assertEqual(context["accessObservations"][0]["visibility"], "hidden")
        self.worker.context_reviewer.assert_awaited_once()

    async def test_admin_template_index_refreshes_all_tab_metadata_without_llm(self):
        tabs = [{
            "name": "Operations",
            "sheetId": "58",
            "rows": 100,
            "columns": 20,
            "dataRows": 3,
            "dataColumns": 2,
            "headers": ["Invoice Number", "Total"],
            "headersTruncated": False,
            "modifiedAt": MODIFIED_AT,
        }]
        profile_batch = {
            "sheetName": "Operations",
            "startRow": 2,
            "rowCount": 2,
            "blankRows": 0,
            "dataColumns": 2,
            "columnsTruncated": False,
            "columns": [
                {
                    "index": 1,
                    "header": "Invoice Number",
                    "emptyCount": 0,
                    "errorCount": 0,
                    "typeCounts": {
                        "text": 2,
                        "number": 0,
                        "date": 0,
                        "boolean": 0,
                        "error": 0,
                    },
                },
                {
                    "index": 2,
                    "header": "Total",
                    "emptyCount": 0,
                    "errorCount": 0,
                    "typeCounts": {
                        "text": 0,
                        "number": 2,
                        "date": 0,
                        "boolean": 0,
                        "error": 0,
                    },
                },
            ],
        }
        self.gas.call.side_effect = [tabs, profile_batch]

        job = await self.worker.run_template_index_job()

        indexed_tabs = self.registry.cached_sheet_metadata(
            SPREADSHEET_ID
        )["tabs"]
        self.assertEqual(job["status"], "completed")
        self.assertEqual(job["indexedSources"], 1)
        self.assertEqual(job["claudeRequests"], 0)
        self.assertEqual(job["estimatedTokens"], 0)
        self.assertEqual(job["profiledTabs"], 1)
        self.assertEqual(job["profiledColumns"], 2)
        self.assertEqual(job["profiledRows"], 2)
        self.assertEqual(indexed_tabs[0]["headers"], ["Invoice Number", "Total"])
        self.assertEqual(
            self.gas.call.await_args_list[0].args,
            ("sheet_get_metadata", {"spreadsheetId": SPREADSHEET_ID}),
        )
        self.assertEqual(
            self.gas.call.await_args_list[1].args,
            (
                "sheet_profile_batch",
                {
                    "spreadsheetId": SPREADSHEET_ID,
                    "sheetName": "Operations",
                    "startRow": 2,
                    "rowCount": 2,
                    "startColumn": 1,
                    "columnCount": 2,
                },
            ),
        )
        self.reviewer.assert_not_awaited()

    async def test_admin_template_index_records_profile_mismatch(self):
        tab = {
            "name": "Operations",
            "sheetId": "58",
            "rows": 100,
            "columns": 20,
            "dataRows": 3,
            "dataColumns": 1,
        }
        self.worker.context_index.save_tab_profile(
            SPREADSHEET_ID,
            tab,
            {
                "sampledRows": 2,
                "blankRows": 0,
                "blankRate": 0,
                "columnsTruncated": False,
                "headersComplete": True,
                "columns": [{
                    "index": 1,
                    "header": "Status",
                    "typeCounts": {"text": 2},
                    "inferredType": "text",
                    "emptyRate": 0,
                    "errorRate": 0,
                    "mixedTypes": False,
                }],
            },
        )
        current_batch = {
            "sheetName": "Operations",
            "startRow": 2,
            "rowCount": 2,
            "blankRows": 0,
            "dataColumns": 1,
            "columnsTruncated": False,
            "columns": [{
                "index": 1,
                "header": "Status",
                "emptyCount": 0,
                "errorCount": 1,
                "typeCounts": {
                    "text": 1,
                    "number": 0,
                    "date": 0,
                    "boolean": 0,
                    "error": 1,
                },
            }],
        }
        self.gas.call.side_effect = [[tab], current_batch]
        recorded = []
        self.worker.record_context_mismatch = recorded.append

        job = await self.worker.run_template_index_job()

        self.assertEqual(job["contextChanges"], 1)
        self.assertEqual(len(recorded), 1)
        self.assertIn(
            "error_rate_increased",
            recorded[0]["mismatch"]["changes"],
        )

    async def test_admin_template_index_waits_and_resumes_after_api_quota(self):
        tabs = [{
            "name": "Operations",
            "sheetId": "58",
            "rows": 100,
            "columns": 20,
            "dataRows": 3,
            "dataColumns": 2,
            "headers": ["Invoice Number", "Total"],
        }]
        profile_batch = {
            "sheetName": "Operations",
            "startRow": 2,
            "rowCount": 2,
            "blankRows": 0,
            "dataColumns": 2,
            "columnsTruncated": False,
            "columns": [
                {
                    "index": 1,
                    "header": "Invoice Number",
                    "emptyCount": 0,
                    "errorCount": 0,
                    "typeCounts": {
                        "text": 2,
                        "number": 0,
                        "date": 0,
                        "boolean": 0,
                        "error": 0,
                    },
                },
                {
                    "index": 2,
                    "header": "Total",
                    "emptyCount": 0,
                    "errorCount": 0,
                    "typeCounts": {
                        "text": 0,
                        "number": 2,
                        "date": 0,
                        "boolean": 0,
                        "error": 0,
                    },
                },
            ],
        }
        self.gas.call.side_effect = [
            RuntimeError("HTTP 429: quota exceeded"),
            tabs,
            profile_batch,
        ]
        with patch.object(
            self.worker,
            "_wait_for_index_retry",
            new=AsyncMock(return_value=True),
        ) as wait_for_retry:
            await self.worker.request_template_index()
            await self.worker._template_index_task

        job = self.worker.status()["templateIndexJob"]
        self.assertEqual(wait_for_retry.await_args.args, (60,))
        self.assertEqual(job["status"], "completed")
        self.assertEqual(job["retryCount"], 1)
        self.assertEqual(job["gasRequests"], 3)
        self.assertEqual(job["indexedSources"], 1)
        self.assertEqual(job["failedSources"], 0)
        self.assertEqual(self.gas.call.await_count, 3)

    async def test_verified_finding_creates_deduplicated_plan_and_notification(self):
        self.worker.reviewer_enabled = True
        self.worker.notify_finding = AsyncMock(return_value={"sent": True})
        self.worker.reviewer = AsyncMock(return_value={
            "status": "COMPLETED",
            "finding": {
                "category": "data_quality",
                "severity": "warning",
                "title": "İleri tarihli fatura kaydını doğrula",
                "summary": "Fatura grubunda ileri tarihli kayıt bulundu.",
                "rationale": "İleri tarihli fatura bakiye raporlarını etkileyebilir.",
                "boundedScope": "Yalnızca ilgili sekmenin fatura tarihlerini incele.",
                "acceptanceCriteria": ["İleri tarihli satır doğrulanır."],
            },
        })

        async def specialized(_source, _change, summary, _cache):
            # Başlık kanıtı tek başına yetmez; kanıt kapısını özel rapor sayımı geçirir.
            return {**summary, "specializedReport": {"result": {"fatura": {"futureDateRecordCount": 1}}}}

        self.worker._include_specialized_report = specialized
        tabs = [{
            "name": "Operations",
            "sheetId": "58",
            "rows": 100,
            "columns": 20,
            "dataRows": 3,
            "dataColumns": 2,
            "modifiedAt": MODIFIED_AT,
        }]
        profile_batch = {
            "sheetName": "Operations",
            "startRow": 2,
            "rowCount": 2,
            "blankRows": 0,
            "dataColumns": 2,
            "columnsTruncated": False,
            "columns": [
                {
                    "index": 1,
                    "header": "Name",
                    "emptyCount": 0,
                    "errorCount": 0,
                    "typeCounts": {
                        "text": 2,
                        "number": 0,
                        "date": 0,
                        "boolean": 0,
                        "error": 0,
                    },
                },
                {
                    "index": 2,
                    "header": "Hours",
                    "emptyCount": 0,
                    "errorCount": 0,
                    "typeCounts": {
                        "text": 2,
                        "number": 0,
                        "date": 0,
                        "boolean": 0,
                        "error": 0,
                    },
                },
            ],
        }

        async def gas_call(action, params):
            if action == "sheet_get_metadata":
                return tabs
            if action == "sheet_export_csv":
                return "Name,,Hours\nAli,5,8\n"
            if action == "sheet_profile_batch":
                return profile_batch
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

    def test_header_only_evidence_is_not_a_finding_but_extreme_layout_is_interpreted(self):
        from nora.modules.monitoring.autonomous_discovery import _finding_supported, layout_interpretation

        finding = {"category": "data_quality"}
        header_change = {"duplicateHeaderCount": 4, "blankHeaderCount": 9, "columnCount": 20}
        self.assertFalse(_finding_supported(finding, header_change, {}))
        self.assertIsNone(layout_interpretation({"columnCount": 20, "blankHeaderCount": 3}))
        self.assertIsNone(layout_interpretation({"columnCount": 6, "blankHeaderCount": 6}))
        note = layout_interpretation({
            "sheetName": "İlerleme", "columnCount": 20, "rowCount": 10,
            "blankHeaderCount": 8, "duplicateHeaderCount": 3, "blankCellCount": 150,
        })
        self.assertTrue(note["likelyReportScreen"])
        self.assertEqual(note["blankCellRate"], 0.75)
        self.assertIn("hata değildir", note["hint"])

    def test_claimed_event_carries_attempts_for_the_retry_path(self):
        with closing(sqlite3.connect(self.store.db_path)) as connection, connection:
            connection.execute(
                "INSERT INTO sheet_discovery_events (event_id, spreadsheet_id, sheet_key, sheet_name, "
                "change_json, status, attempts, next_attempt_at, created_at, updated_at) "
                "VALUES ('e1', 's', 'k', 'n', '{}', 'PENDING', 2, 0, 0, 0)"
            )
        event = self.store.claim_pending_event(now=10)
        self.assertEqual(event["attempts"], 3)

    def fake_gas(self, modified_at=MODIFIED_AT, data_rows=30601, data_columns=2,
                 headers=None, filled_days=None):
        """Metadata + şerit/blok destekli profil çağrılarını cevaplar; çağrılar self.calls'ta.

        headers: mutlak sütun başlıkları; filled_days: sonrasındaki tarih sütunları boş.
        """
        self.calls = []
        names = headers or ["Ad", "Saat"][:data_columns]

        async def call(action, params):
            self.calls.append((action, params))
            if action == "sheet_get_metadata":
                return [{
                    "name": "PUANTAJ", "sheetId": "7", "rows": data_rows,
                    "columns": data_columns, "dataRows": data_rows,
                    "dataColumns": data_columns, "modifiedAt": modified_at,
                    "headers": names[:100],
                }]
            rows = (
                min(params["rowCount"], data_rows - params["startRow"] + 1)
                if data_rows > 1 else 0
            )
            columns = []
            for column in range(
                params["startColumn"], params["startColumn"] + params["columnCount"]
            ):
                empty = rows if (filled_days is not None and column > filled_days) else 0
                columns.append({
                    "index": column, "header": names[column - 1], "emptyCount": empty,
                    "errorCount": 0, "typeCounts": {"text": rows - empty} if rows - empty else {},
                })
            return {
                "sheetName": "PUANTAJ", "startRow": params["startRow"],
                "startColumn": params["startColumn"],
                "columnCount": params["columnCount"], "rowCount": rows,
                "blankRows": 0, "dataColumns": data_columns,
                "columnsTruncated": False, "columns": columns,
            }

        self.gas.call.side_effect = call

    def tab_context_text(self):
        with closing(sqlite3.connect(self.db_path)) as connection:
            return connection.execute(
                "SELECT context_text FROM sheet_tab_profiles WHERE spreadsheet_id = ?",
                (SPREADSHEET_ID,),
            ).fetchone()[0]

    def profile_calls(self):
        return [c for c in self.calls if c[0] == "sheet_profile_batch"]

    async def test_second_admin_index_skips_unchanged_source_and_full_refresh_does_not(self):
        self.fake_gas(data_rows=5)
        first = await self.worker.run_template_index_job()
        self.assertEqual((first["skippedSources"], len(self.profile_calls())), (0, 1))

        second = await self.worker.run_template_index_job()
        self.assertEqual(second["skippedSources"], 1)
        self.assertEqual(second["skippedTabs"], 1)
        self.assertEqual(second["skipReason"], "unchanged_since_last_profile")
        self.assertEqual(len(self.profile_calls()), 1)  # yeni profil isteği yok
        self.assertEqual(second["discoveryMetrics"]["run"]["profileCoveragePercent"], 100)

        full = await self.worker.run_template_index_job(full_refresh=True)
        self.assertEqual((full["skippedSources"], len(self.profile_calls())), (0, 2))

    async def test_changed_file_time_is_profiled_again(self):
        self.fake_gas(data_rows=5)
        await self.worker.run_template_index_job()
        self.fake_gas(modified_at="2026-12-02T00:00:00.000Z", data_rows=5)
        changed = await self.worker.run_template_index_job()
        self.assertEqual((changed["skippedSources"], len(self.profile_calls())), (0, 1))

    async def test_large_batches_cut_requests_with_same_profile(self):
        results = {}
        for rows in (500, 2500):
            with patch.object(autonomous_discovery, "PROFILE_BATCH_ROWS", rows):
                self.fake_gas()
                job = await self.worker.run_template_index_job(full_refresh=True)
                results[rows] = (len(self.profile_calls()), job["profiledRows"])
                self.assertEqual(job["status"], "completed")
        self.assertEqual(results[500][1], results[2500][1])  # aynı veriden aynı sonuç
        self.assertEqual(results[500][0], 62)
        self.assertGreaterEqual(results[500][0] / results[2500][0], 4)

    def test_profile_plan_respects_cell_budget_for_wide_and_long_tabs(self):
        with patch.object(autonomous_discovery, "PROFILE_BATCH_ROWS", 2500):
            rows, strips = _profile_plan(30601, 18)  # uzun-dar: yalnızca satır blokları
            self.assertEqual((len(rows), strips), (13, [(1, 18)]))
            rows, strips = _profile_plan(351, 1000)  # geniş matris: sütun şeritleri
            self.assertEqual(rows, [(2, 350)])
            self.assertEqual(strips, [(1, 714), (715, 286)])
            for (_, r_count) in rows:
                for (_, c_count) in strips:
                    self.assertLessEqual(r_count * c_count, 250_000)
            rows, strips = _profile_plan(1, 5000)  # yalnızca başlık satırı, sütun üst sınırı
            self.assertEqual(rows, [(2, 1)])
            self.assertEqual(sum(count for _, count in strips), 2000)

    async def test_wide_matrix_is_profiled_beyond_100_columns_with_date_series(self):
        static = [f"Alan{i}" for i in range(1, 13)]
        days = day_headers(988)
        self.fake_gas(data_rows=351, data_columns=1000, headers=static + days, filled_days=312)
        job = await self.worker.run_template_index_job()

        self.assertEqual(job["status"], "completed")
        self.assertEqual(len(self.profile_calls()), 2)  # 350 satır x 1000 sütun, 2 şerit
        tab_context = self.tab_context_text()
        self.assertIn("988 günlük tarih serisi", tab_context)
        self.assertIn("son dolu gün=", tab_context)
        stored = self.registry.cached_sheet_metadata(SPREADSHEET_ID)["tabs"][0]
        self.assertEqual(len(stored["headers"]), 100)  # GAS metadata başlıkları korunur

        # değişmemiş geniş sekme ikinci keşifte atlanır
        calls_before = len(self.profile_calls())
        again = await self.worker.run_template_index_job()
        self.assertEqual(again["skippedSources"], 1)
        self.assertEqual(len(self.profile_calls()), calls_before)

    async def test_row_growth_reads_only_new_rows_and_matches_full_profile(self):
        later = "2026-12-02T00:00:00.000Z"
        with patch.object(autonomous_discovery, "PROFILE_BATCH_ROWS", 2500):
            self.fake_gas(data_rows=5001)
            await self.worker.run_template_index_job()
            self.assertEqual(len(self.profile_calls()), 2)

            self.fake_gas(modified_at=later, data_rows=5601)
            job = await self.worker.run_template_index_job()
            calls = self.profile_calls()
            self.assertEqual([(c[1]["startRow"], c[1]["rowCount"]) for c in calls], [(5002, 600)])
            self.assertEqual((job["incrementalTabs"], job["fullTabs"]), (1, 0))
            incremental_text = self.tab_context_text()
            self.assertIn("Profil çıkarılan satır: 5600", incremental_text)
            self.assertIn("Son büyüme yönü: rows (+600 satır, +0 sütun)", incremental_text)

            self.fake_gas(modified_at="2026-12-03T00:00:00.000Z", data_rows=5601)
            full = await self.worker.run_template_index_job(full_refresh=True)
            self.assertEqual((full["incrementalTabs"], full["fullTabs"]), (0, 1))
            self.assertEqual(self.tab_context_text(), incremental_text)  # aynı sonuç

    async def test_incremental_falls_back_to_full_read_when_unsafe(self):
        with patch.object(autonomous_discovery, "PROFILE_BATCH_ROWS", 2500):
            self.fake_gas(data_rows=5001)
            await self.worker.run_template_index_job()
            # başlık değişti
            self.fake_gas(modified_at="2026-12-02T00:00:00.000Z", data_rows=5601,
                          headers=["Ad", "Mesai"])
            job = await self.worker.run_template_index_job()
            self.assertEqual((job["incrementalTabs"], job["fullTabs"]), (0, 1))
            # son tam okuma çok eski
            self.fake_gas(modified_at="2026-12-03T00:00:00.000Z", data_rows=5701,
                          headers=["Ad", "Mesai"])
            with patch.object(autonomous_discovery, "FULL_REFRESH_AFTER_SECONDS", -1):
                job = await self.worker.run_template_index_job()
            self.assertEqual((job["incrementalTabs"], job["fullTabs"]), (0, 1))

    async def test_matrix_with_date_series_is_never_read_incrementally(self):
        static = [f"Alan{i}" for i in range(1, 13)]
        names = static + day_headers(88)
        self.fake_gas(data_rows=51, data_columns=100, headers=names, filled_days=50)
        await self.worker.run_template_index_job()
        self.fake_gas(modified_at="2026-12-02T00:00:00.000Z", data_rows=61, data_columns=100,
                      headers=names, filled_days=60)
        job = await self.worker.run_template_index_job()
        self.assertEqual((job["incrementalTabs"], job["fullTabs"]), (0, 1))

    async def test_strips_and_single_call_give_same_profile(self):
        static = [f"Alan{i}" for i in range(1, 13)]
        days = day_headers(88)
        profiles = []
        for budget in (250_000, 3_000):  # 3.000 hücre: dar şeritler, çok çağrı
            with patch.object(autonomous_discovery, "PROFILE_BATCH_MAX_CELLS", budget):
                self.fake_gas(data_rows=201, data_columns=100, headers=static + days, filled_days=50)
                await self.worker.run_template_index_job(full_refresh=True)
            profiles.append((self.tab_context_text(), len(self.profile_calls())))
        self.assertEqual(profiles[0][0], profiles[1][0])
        self.assertGreater(profiles[1][1], profiles[0][1])


if __name__ == "__main__":
    unittest.main()
