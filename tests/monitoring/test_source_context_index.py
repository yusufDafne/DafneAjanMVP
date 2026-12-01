import json
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server" / "src"))

from nora.modules.monitoring.drive_inventory import (
    DriveInventoryStore,
    DriveInventoryWorker,
)
from nora.modules.monitoring.autonomous_discovery import (
    AutonomousSheetDiscoveryWorker,
)
from nora.modules.monitoring.source_context_index import (
    SheetContextIndex,
    aggregate_profile_batches,
)


SPREADSHEET_ID = "abcdefghijklmnopqrstuvwx1234567890"


class SheetContextIndexTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "nora.sqlite3"
        self.index = SheetContextIndex(self.db_path)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_aggregate_profile_batches_merges_without_retaining_cell_values(self):
        tab = {"dataRows": 502, "dataColumns": 2}
        batches = [
            {
                "rowCount": 500,
                "blankRows": 50,
                "dataColumns": 2,
                "columns": [
                    {
                        "index": 1,
                        "header": "Amount",
                        "emptyCount": 100,
                        "errorCount": 0,
                        "typeCounts": {
                            "text": 0,
                            "number": 400,
                            "date": 0,
                            "boolean": 0,
                            "error": 0,
                        },
                    },
                    {
                        "index": 2,
                        "header": "Status",
                        "emptyCount": 50,
                        "errorCount": 0,
                        "typeCounts": {
                            "text": 450,
                            "number": 0,
                            "date": 0,
                            "boolean": 0,
                            "error": 0,
                        },
                    },
                ],
            },
            {
                "rowCount": 1,
                "blankRows": 0,
                "dataColumns": 2,
                "columns": [
                    {
                        "index": 1,
                        "header": "Amount",
                        "emptyCount": 1,
                        "errorCount": 0,
                        "typeCounts": {
                            "text": 0,
                            "number": 0,
                            "date": 0,
                            "boolean": 0,
                            "error": 0,
                        },
                    },
                    {
                        "index": 2,
                        "header": "Status",
                        "emptyCount": 0,
                        "errorCount": 0,
                        "typeCounts": {
                            "text": 1,
                            "number": 0,
                            "date": 0,
                            "boolean": 0,
                            "error": 0,
                        },
                    },
                ],
            },
        ]

        profile = aggregate_profile_batches(tab, batches)

        self.assertEqual(profile["sampledRows"], 501)
        self.assertEqual(profile["blankRows"], 50)
        self.assertEqual(profile["columns"][0]["inferredType"], "number")
        self.assertAlmostEqual(profile["columns"][0]["emptyRate"], 101 / 501)
        self.assertEqual(profile["columns"][1]["inferredType"], "text")
        self.assertTrue(profile["headersComplete"])
        self.assertNotIn("sensitive-cell-value", json.dumps(profile))

    def test_saves_column_context_and_deduplicates_profile_findings(self):
        tab = {"sheetId": "42", "name": "Data"}
        first_profile = {
            "sampledRows": 100,
            "blankRows": 0,
            "blankRate": 0,
            "columnsTruncated": False,
            "headersComplete": True,
            "columns": [{
                "index": 1,
                "header": "Amount",
                "typeCounts": {"number": 100},
                "inferredType": "number",
                "emptyRate": 0,
                "errorRate": 0,
                "mixedTypes": False,
            }],
        }
        changed_profile = {
            **first_profile,
            "columns": [{
                "index": 1,
                "header": "Amount",
                "typeCounts": {"number": 80, "error": 20},
                "inferredType": "number",
                "emptyRate": 0,
                "errorRate": 0.2,
                "mixedTypes": False,
            }],
        }

        self.index.save_tab_profile(SPREADSHEET_ID, tab, first_profile)
        result = self.index.save_tab_profile(
            SPREADSHEET_ID,
            tab,
            changed_profile,
        )
        self.index.save_tab_profile(SPREADSHEET_ID, tab, changed_profile)
        self.index.save_source_context(
            SPREADSHEET_ID,
            "Operations",
            "Approved operations workbook",
            [{
                **tab,
                "profileStatus": "complete",
                "contextText": result["contextText"],
            }],
            "2026-01-01T00:00:00Z",
        )

        self.assertTrue(result["changed"])
        self.assertIn("error_rate_increased", result["mismatches"][0]["changes"])
        context = self.index.get_source_context(SPREADSHEET_ID)
        self.assertIn("Amount: tür=number", context["tabProfiles"][0]["contextText"])
        self.assertFalse(context["contentStored"])
        with closing(sqlite3.connect(self.db_path)) as connection, connection:
            finding_count = connection.execute(
                "SELECT COUNT(*) FROM sheet_context_findings"
            ).fetchone()[0]
            stored_profile = connection.execute(
                "SELECT profile_json FROM sheet_tab_profiles"
            ).fetchone()[0]
        self.assertEqual(finding_count, 1)
        self.assertNotIn("sensitive-cell-value", stored_profile)

    def test_rejects_incomplete_profile_coverage(self):
        with self.assertRaisesRegex(ValueError, "Profil kapsamı eksik"):
            aggregate_profile_batches(
                {"dataRows": 3, "dataColumns": 1},
                [{
                    "rowCount": 1,
                    "blankRows": 0,
                    "columns": [{
                        "index": 1,
                        "header": "Code",
                        "emptyCount": 0,
                        "errorCount": 0,
                        "typeCounts": {
                            "text": 1,
                            "number": 0,
                            "date": 0,
                            "boolean": 0,
                            "error": 0,
                        },
                    }],
                }],
            )

    def test_blank_or_truncated_headers_are_marked_incomplete(self):
        profile = aggregate_profile_batches(
            {"dataRows": 1, "dataColumns": 1},
            [{
                "rowCount": 0,
                "blankRows": 0,
                "columns": [{
                    "index": 1,
                    "header": "",
                    "emptyCount": 0,
                    "errorCount": 0,
                    "typeCounts": {
                        "text": 0,
                        "number": 0,
                        "date": 0,
                        "boolean": 0,
                        "error": 0,
                    },
                }],
            }],
        )

        self.assertFalse(profile["headersComplete"])

    def test_ai_notes_are_bounded_fingerprinted_and_staled_on_profile_change(self):
        tab = {"sheetId": "42", "name": "Data"}
        first_profile = {
            "sampledRows": 100,
            "blankRows": 2,
            "blankRate": 0.02,
            "columnsTruncated": False,
            "headersComplete": True,
            "columns": [{
                "index": 1,
                "header": "Amount",
                "typeCounts": {"number": 100},
                "inferredType": "number",
                "emptyRate": 0,
                "errorRate": 0,
                "mixedTypes": False,
            }],
        }
        stored = self.index.save_tab_profile(
            SPREADSHEET_ID,
            tab,
            first_profile,
        )
        self.index.save_source_context(
            SPREADSHEET_ID,
            "Operations",
            "Approved operations workbook",
            [{
                **tab,
                "profileStatus": "complete",
                "contextText": stored["contextText"],
            }],
            "2026-01-01T00:00:00Z",
        )
        evidence = self.index.ai_review_evidence(SPREADSHEET_ID)

        self.assertTrue(evidence["due"])
        self.assertNotIn("sensitive-cell-value", json.dumps(evidence))
        source_note = {
            "name": "Operations",
            "purpose": "Operasyon kayıtları",
            "note": "Kaynakta işlem verileri bulunabilir.",
            "keyFields": [],
            "caveats": [],
            "priority": "review",
            "confidence": 0.8,
            "reviewAfterDays": 14,
            "contextCharBudget": 500,
        }
        tab_note = {
            **source_note,
            "name": "Data",
            "purpose": "Tutarları içerir",
            "keyFields": ["Amount"],
            "columnNotes": [{
                "header": "Amount",
                "note": "Tutarsal değerleri içerir.",
                "priority": "low",
            }],
        }
        self.index.save_ai_context_notes(
            SPREADSHEET_ID,
            evidence["sourceFingerprint"],
            source_note,
            [tab_note],
            "test-model",
        )

        saved = self.index.get_source_context(SPREADSHEET_ID)
        self.assertEqual(saved["aiNote"]["purpose"], "Operasyon kayıtları")
        self.assertEqual(saved["tabProfiles"][0]["aiNote"]["keyFields"], ["Amount"])
        self.assertEqual(
            saved["tabProfiles"][0]["aiNote"]["columnNotes"][0]["header"],
            "Amount",
        )
        self.assertFalse(self.index.ai_review_evidence(SPREADSHEET_ID)["due"])

        changed_profile = {
            **first_profile,
            "columns": [{
                **first_profile["columns"][0],
                "typeCounts": {"number": 80, "error": 20},
                "errorRate": 0.2,
            }],
        }
        changed = self.index.save_tab_profile(
            SPREADSHEET_ID,
            tab,
            changed_profile,
        )
        self.index.save_source_context(
            SPREADSHEET_ID,
            "Operations",
            "Approved operations workbook",
            [{
                **tab,
                "profileStatus": "complete",
                "contextText": changed["contextText"],
            }],
            "2026-01-01T00:00:00Z",
        )
        self.assertTrue(self.index.ai_review_evidence(SPREADSHEET_ID)["due"])
        self.assertIsNone(
            self.index.get_source_context(SPREADSHEET_ID)["tabProfiles"][0][
                "aiNote"
            ]
        )

    def test_ai_note_rejects_unprofiled_key_field(self):
        tab = {"sheetId": "42", "name": "Data"}
        stored = self.index.save_tab_profile(
            SPREADSHEET_ID,
            tab,
            {
                "sampledRows": 1,
                "blankRows": 0,
                "blankRate": 0,
                "columnsTruncated": False,
                "headersComplete": True,
                "columns": [{
                    "index": 1,
                    "header": "Amount",
                    "typeCounts": {"number": 1},
                    "inferredType": "number",
                    "emptyRate": 0,
                    "errorRate": 0,
                    "mixedTypes": False,
                }],
            },
        )
        self.index.save_source_context(
            SPREADSHEET_ID,
            "Operations",
            "",
            [{
                **tab,
                "profileStatus": "complete",
                "contextText": stored["contextText"],
            }],
            None,
        )
        evidence = self.index.ai_review_evidence(SPREADSHEET_ID)
        bad_tab_note = {
            "name": "Data",
            "purpose": "Amounts",
            "note": "Contains values",
            "keyFields": ["Unprofiled"],
            "caveats": [],
            "priority": "low",
            "confidence": 0.7,
            "reviewAfterDays": 30,
            "contextCharBudget": 500,
        }
        with self.assertRaisesRegex(ValueError, "kolon başlıklarında"):
            self.index.save_ai_context_notes(
                SPREADSHEET_ID,
                evidence["sourceFingerprint"],
                None,
                [bad_tab_note],
                "test-model",
            )

    def test_ai_review_excludes_profiles_for_removed_tabs(self):
        profile = {
            "sampledRows": 1,
            "blankRows": 0,
            "blankRate": 0,
            "columnsTruncated": False,
            "headersComplete": True,
            "columns": [{
                "index": 1,
                "header": "Amount",
                "typeCounts": {"number": 1},
                "inferredType": "number",
                "emptyRate": 0,
                "errorRate": 0,
                "mixedTypes": False,
            }],
        }
        current_tab = {"sheetId": "42", "name": "Data"}
        removed_tab = {"sheetId": "99", "name": "Removed"}
        current = self.index.save_tab_profile(
            SPREADSHEET_ID,
            current_tab,
            profile,
        )
        self.index.save_tab_profile(SPREADSHEET_ID, removed_tab, profile)
        self.index.save_source_context(
            SPREADSHEET_ID,
            "Operations",
            "",
            [{
                **current_tab,
                "profileStatus": "complete",
                "contextText": current["contextText"],
            }],
            None,
        )

        evidence = self.index.ai_review_evidence(SPREADSHEET_ID)
        context = self.index.get_source_context(SPREADSHEET_ID)
        self.assertEqual(
            [tab["name"] for tab in evidence["evidence"]["tabs"]],
            ["Data"],
        )
        self.assertEqual([tab["name"] for tab in context["tabProfiles"]], ["Data"])


class AutonomousDiscoveryAiTests(unittest.IsolatedAsyncioTestCase):
    async def test_reviews_only_compact_profile_and_skips_current_notes(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        index = SheetContextIndex(Path(temp_dir.name) / "nora.sqlite3")
        tab = {"sheetId": "42", "name": "Data"}
        profile = {
            "sampledRows": 2,
            "blankRows": 0,
            "blankRate": 0,
            "columnsTruncated": False,
            "headersComplete": True,
            "columns": [{
                "index": 1,
                "header": "Amount",
                "typeCounts": {"number": 2},
                "inferredType": "number",
                "emptyRate": 0,
                "errorRate": 0,
                "mixedTypes": False,
            }],
        }
        stored = index.save_tab_profile(SPREADSHEET_ID, tab, profile)
        index.save_source_context(
            SPREADSHEET_ID,
            "Operations",
            "Approved operations workbook",
            [{
                **tab,
                "profileStatus": "complete",
                "contextText": stored["contextText"],
            }],
            None,
        )

        calls = []

        async def context_reviewer(evidence):
            calls.append(evidence)
            source_note = {
                "name": "Operations",
                "purpose": "Operations source",
                "note": "Contains an amount column.",
                "keyFields": [],
                "caveats": [],
                "priority": "low",
                "confidence": 0.8,
                "reviewAfterDays": 30,
                "contextCharBudget": 500,
            }
            return {
                "sourceNote": source_note,
                "tabs": [{
                    **source_note,
                    "name": "Data",
                    "keyFields": ["Amount"],
                }],
                "model": "test-model",
            }

        worker = AutonomousSheetDiscoveryWorker(
            gas_client=None,
            registry=None,
            store=None,
            reviewer=None,
            context_reviewer=context_reviewer,
            reviewer_enabled=True,
            context_index=index,
        )
        job = {
            "aiReviewEnabled": True,
            "aiReviewSkippedSources": 0,
            "aiReviewFailures": 0,
            "aiReviewStatus": "queued",
            "jobId": "job-1",
            "geminiRequests": 0,
            "estimatedTokens": 0,
            "status": "running",
            "retryCount": 0,
            "aiQuotaWaitSeconds": 0,
            "retryAt": None,
            "lastErrorType": None,
            "aiQuotaNotified": False,
            "aiReviewedTabs": 0,
            "aiReviewSources": 0,
            "aiSourceNotesStored": 0,
        }
        source = {
            "spreadsheetId": SPREADSHEET_ID,
            "displayName": "Operations",
        }

        await worker._review_source_context(job, source)
        self.assertEqual(job["aiReviewSources"], 1)
        self.assertEqual(job["aiReviewedTabs"], 1)
        self.assertEqual(job["geminiRequests"], 1)
        self.assertNotIn("sensitive-cell-value", json.dumps(calls))

        await worker._review_source_context(job, source)
        self.assertEqual(job["aiReviewSkippedSources"], 1)
        self.assertEqual(len(calls), 1)


class DriveInventoryWorkerTests(unittest.IsolatedAsyncioTestCase):
    async def test_paginates_shared_drive_list_and_scans_each_drive(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        store = DriveInventoryStore(Path(temp_dir.name) / "nora.sqlite3")

        class FakeGas:
            def __init__(self):
                self.shared_page = 0
                self.scopes = []

            async def call(self, action, params):
                if action == "drive_list_shared_drives":
                    self.shared_page += 1
                    if self.shared_page == 1:
                        return {
                            "drives": [{"id": "drive-1", "name": "Shared One"}],
                            "nextPageToken": "shared-next",
                        }
                    if params.get("pageToken") != "shared-next":
                        raise AssertionError("Expected persisted Shared Drive token")
                    return {
                        "drives": [{"id": "drive-2", "name": "Shared Two"}],
                        "nextPageToken": None,
                    }
                if action != "drive_inventory_page":
                    raise AssertionError(f"Unexpected GAS action: {action}")
                self.scopes.append((params["scopeType"], params.get("driveId")))
                return {
                    "files": [],
                    "nextPageToken": None,
                    "incompleteSearch": False,
                }

        gas = FakeGas()
        result = await DriveInventoryWorker(gas, store).run("shared-run")

        self.assertEqual(result["status"], "COMPLETED")
        self.assertEqual(result["sharedDrives"], 2)
        self.assertEqual(result["pagesScanned"], 3)
        self.assertEqual(
            gas.scopes,
            [
                ("user", None),
                ("shared_drive", "drive-1"),
                ("shared_drive", "drive-2"),
            ],
        )

    async def test_persists_metadata_pages_without_indexing_file_contents(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        db_path = Path(temp_dir.name) / "nora.sqlite3"

        class FakeGas:
            def __init__(self):
                self.user_page = 0

            async def call(self, action, params):
                if action == "drive_list_shared_drives":
                    return {"drives": [], "nextPageToken": None}
                if action != "drive_inventory_page":
                    raise AssertionError(f"Unexpected GAS action: {action}")
                self.user_page += 1
                if self.user_page == 1:
                    return {
                        "files": [{
                            "id": "file-1",
                            "name": "Operations",
                            "mimeType": "application/vnd.google-apps.spreadsheet",
                            "modifiedTime": "2026-01-01T00:00:00Z",
                            "parents": ["folder-1"],
                            "size": "123",
                        }],
                        "nextPageToken": "next",
                        "incompleteSearch": False,
                    }
                self.assert_resume_token(params)
                return {
                    "files": [{
                        "id": "file-2",
                        "name": "Policy",
                        "mimeType": "application/pdf",
                        "parents": [],
                    }],
                    "nextPageToken": None,
                    "incompleteSearch": False,
                }

            @staticmethod
            def assert_resume_token(params):
                if params.get("pageToken") != "next":
                    raise AssertionError("Expected persisted Drive page token")

        store = DriveInventoryStore(db_path)
        worker = DriveInventoryWorker(FakeGas(), store, page_size=10)
        result = await worker.run("run-1")

        self.assertEqual(result["status"], "COMPLETED")
        self.assertEqual(result["pagesScanned"], 2)
        self.assertEqual(result["filesSeen"], 2)
        with closing(sqlite3.connect(db_path)) as connection, connection:
            rows = connection.execute(
                "SELECT file_id, context_json, context_text, present "
                "FROM drive_inventory_files ORDER BY file_id"
            ).fetchall()
        self.assertEqual([row[0] for row in rows], ["file-1", "file-2"])
        self.assertTrue(all('"contentIndexed": false' in row[1] for row in rows))
        self.assertTrue(all("içeriği" in row[2] for row in rows))
        self.assertTrue(all(row[3] == 1 for row in rows))

        class IncompleteGas:
            async def call(self, action, params):
                if action == "drive_list_shared_drives":
                    return {"drives": [], "nextPageToken": None}
                return {
                    "files": [],
                    "nextPageToken": None,
                    "incompleteSearch": True,
                }

        incomplete = await DriveInventoryWorker(
            IncompleteGas(),
            store,
        ).run("run-2")
        self.assertEqual(incomplete["status"], "COMPLETED_WITH_GAPS")
        with closing(sqlite3.connect(db_path)) as connection:
            present_flags = connection.execute(
                "SELECT present FROM drive_inventory_files"
            ).fetchall()
        self.assertEqual(present_flags, [(1,), (1,)])

        class EmptyGas:
            async def call(self, action, params):
                if action == "drive_list_shared_drives":
                    return {"drives": [], "nextPageToken": None}
                return {
                    "files": [],
                    "nextPageToken": None,
                    "incompleteSearch": False,
                }

        await DriveInventoryWorker(EmptyGas(), store).run("run-3")
        with closing(sqlite3.connect(db_path)) as connection:
            present_flags = connection.execute(
                "SELECT present FROM drive_inventory_files"
            ).fetchall()
        self.assertEqual(present_flags, [(0,), (0,)])


if __name__ == "__main__":
    unittest.main()
