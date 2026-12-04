import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server" / "src"))

from nora.modules.administration.admin_registry import AdminRegistryStore
from nora.modules.monitoring import analysis_scripts
from nora.modules.monitoring.analysis_scripts import _plan, capability_coverage, run_analysis_session
from nora.modules.monitoring.knowledge_notes import KnowledgeStore
from nora.modules.monitoring.source_context_index import SheetContextIndex

SID = "abcdefghijklmnopqrstuvwx1234567890"
MODIFIED = "2026-12-04T00:00:00.000Z"
MATRIX_RESULT = {
    "script": "matrix_summary",
    "layout": {"dateCount": 487, "firstDate": "2025-09-01", "lastDate": "2026-12-31",
               "dateStartColumn": 13},
    "employeeRows": 350, "lastFilledDate": "2026-12-03", "emptyDaysBeforeLastFilled": 2,
}
LONG_RESULT = {
    "script": "long_table_summary", "rowsScanned": 30000, "columnsScanned": 2,
    "columns": [{"header": "Tarih", "dates": {"min": "2025-01-01", "max": "2026-12-01"}}],
}


def profile(columns):
    return {"columns": columns, "columnsTruncated": False}


class AnalysisScriptTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        db = Path(self.tmp.name) / "n.db"
        self.registry = AdminRegistryStore(db)
        self.knowledge = KnowledgeStore(db)
        self.context_index = SheetContextIndex(db)
        self.registry.register_sheet(SID, "Puantaj", "test", tabs=[])
        tabs = [
            {"name": "MATRIS", "sheetId": "1", "rows": 400, "columns": 500, "dataRows": 351,
             "dataColumns": 499, "modifiedAt": MODIFIED},
            {"name": "UZUN", "sheetId": "2", "rows": 40000, "columns": 5, "dataRows": 30001,
             "dataColumns": 2, "modifiedAt": MODIFIED},
            {"name": "KUCUK", "sheetId": "3", "rows": 10, "columns": 5, "dataRows": 5,
             "dataColumns": 2, "modifiedAt": MODIFIED},
        ]
        self.registry.cache_sheet_metadata(SID, tabs)
        series = {"firstColumn": 13, "lastColumn": 499, "count": 487}
        for tab, columns in (
            (tabs[0], [{"index": 1, "header": "Ad", "inferredType": "text"},
                       {"index": 2, "header": "tarih sütunları", "inferredType": "text",
                        "series": series}]),
            (tabs[1], [{"index": 1, "header": "Tarih", "inferredType": "date"},
                       {"index": 2, "header": "Tutar", "inferredType": "number"}]),
            (tabs[2], [{"index": 1, "header": "A", "inferredType": "text"}]),
        ):
            self.context_index.save_tab_profile(SID, tab, {
                "sampledRows": 1, "blankRows": 0, "blankRate": 0, "headersComplete": True,
                "columnsTruncated": False,
                "columns": [{"typeCounts": {"text": 1}, "emptyRate": 0, "errorRate": 0,
                             "mixedTypes": False, **c} for c in columns],
            })
        self.gas = AsyncMock()
        self.gas.call.side_effect = self.fake_call

    def tearDown(self):
        self.tmp.cleanup()

    async def fake_call(self, action, params):
        return MATRIX_RESULT if action == "sheet_matrix_summary" else LONG_RESULT

    def run_session(self):
        return run_analysis_session(
            self.gas, self.registry, self.context_index, self.knowledge, [SID]
        )

    def test_script_is_chosen_from_profile_not_sheet_name(self):
        tab = {"name": "ANY", "dataRows": 5000}
        matrix = profile([{"index": 1, "header": "x", "series": {"firstColumn": 13}}])
        self.assertEqual(_plan(tab, matrix), ("matrix_summary", {"sheetName": "ANY", "dateHeaderStartColumn": 13}))
        long = profile([{"index": 4, "header": "d", "inferredType": "date"}])
        self.assertEqual(_plan(tab, long), ("long_table_summary", {"sheetName": "ANY", "dateColumn": 4}))
        self.assertIsNone(_plan({"name": "ANY", "dataRows": 50}, long))  # küçük tablo
        self.assertIsNone(_plan(tab, None))  # profil yok

    async def test_runs_matching_scripts_writes_measured_facts_and_skips_unchanged(self):
        result = await self.run_session()
        self.assertEqual((result["analyzed"], result["calls"], result["failed"]), (2, 2, 0))
        actions = sorted(c.args[0] for c in self.gas.call.await_args_list)
        self.assertEqual(actions, ["sheet_long_table_summary", "sheet_matrix_summary"])
        facts = {f["script"]: f["fact"] for f in self.knowledge.analysis_facts(SID)}
        self.assertIn("son dolu gün 2026-12-03", facts["matrix_summary"])
        self.assertIn("30000 satır", facts["long_table_summary"])
        self.assertNotIn("Ad", str(facts))  # ham hücre/başlık değeri özetlere sızmaz

        self.gas.reset_mock()
        again = await self.run_session()  # dosya zamanı ve betik sürümü aynı
        self.assertEqual((again["analyzed"], again["skipped"], self.gas.call.await_count), (0, 2, 0))

        tabs = self.registry.cached_sheet_metadata(SID)["tabs"]
        tabs[0]["modifiedAt"] = "2026-12-05T00:00:00.000Z"
        self.registry.cache_sheet_metadata(SID, tabs)
        changed = await self.run_session()
        self.assertEqual((changed["analyzed"], self.gas.call.await_count), (1, 1))
        self.assertEqual(len(self.knowledge.analysis_facts(SID)), 2)  # sekme başına tek (en yeni) not

    async def test_capability_coverage_counts_pending_analyzed_and_uncovered_tabs(self):
        tabs = self.registry.cached_sheet_metadata(SID)["tabs"]
        tabs.append({"name": "PROFILSIZ", "sheetId": "4", "rows": 9000, "columns": 5,
                     "dataRows": 8000, "dataColumns": 3, "modifiedAt": MODIFIED})
        self.registry.cache_sheet_metadata(SID, tabs)

        def coverage():
            return capability_coverage(
                self.registry, self.context_index, self.knowledge, [SID]
            )

        self.assertEqual(coverage(), {
            "eligibleTabs": 2, "analyzedTabs": 0, "pendingTabs": 2, "largeTabsWithoutScript": 1,
        })
        await self.run_session()
        self.assertEqual(coverage(), {
            "eligibleTabs": 2, "analyzedTabs": 2, "pendingTabs": 0, "largeTabsWithoutScript": 1,
        })

    async def test_stops_after_consecutive_failures_and_records_no_note(self):
        self.gas.call.side_effect = RuntimeError("boom")
        result = await self.run_session()
        self.assertEqual((result["analyzed"], result["failed"]), (0, 2))
        self.assertEqual(self.knowledge.analysis_facts(SID), [])


if __name__ == "__main__":
    unittest.main()
