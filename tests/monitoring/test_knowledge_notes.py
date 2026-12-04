import sqlite3
import sys
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server" / "src"))

from nora.modules.monitoring.knowledge_notes import (
    RELATIONSHIP_KIND,
    KnowledgeStore,
)

SOURCE = "A" * 24


class KnowledgeStoreTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.db = Path(self.temporary.name) / "nora.sqlite3"
        self.store = KnowledgeStore(self.db)

    def tearDown(self):
        self.temporary.cleanup()

    def execute(self, sql, *params):
        with closing(sqlite3.connect(self.db)) as connection:
            with connection:
                connection.execute(sql, params)

    def make_tables(self):
        for table in (
            "spreadsheet_sources", "sheet_tab_profiles",
            "sheet_column_profiles", "sheet_ai_context_notes",
        ):
            self.execute(f"CREATE TABLE IF NOT EXISTS {table} (spreadsheet_id TEXT)")

    def test_hints_are_newest_first_bounded_and_supersede_chain_is_kept(self):
        self.store.add_hint(SOURCE, "  Önce   Puantaj sekmesine bak " + "x" * 900, tab="Puantaj")
        self.store.add_hint(SOURCE, "İkinci ipucu")
        hints = self.store.hint_texts(SOURCE)
        self.assertEqual(hints[0]["text"], "İkinci ipucu")
        self.assertEqual(len(hints[1]["text"]), 600)
        self.assertEqual(hints[1]["tab"], "Puantaj")
        notes = self.store.list_notes(subject_id=SOURCE, kind="hint")
        self.assertEqual(notes[0]["supersedes_id"], notes[1]["id"])
        with self.assertRaises(ValueError):
            self.store.add_hint(SOURCE, "   ")

    def test_depth_is_derived_from_existing_tables(self):
        self.make_tables()
        self.assertEqual(self.store.source_depth(SOURCE), -1)
        for expected, table in enumerate(
            ("spreadsheet_sources", "sheet_tab_profiles",
             "sheet_column_profiles", "sheet_ai_context_notes")
        ):
            self.execute(f"INSERT INTO {table} VALUES (?)", SOURCE)
            self.assertEqual(self.store.source_depth(SOURCE), expected)
        self.store.add_note("source", SOURCE, RELATIONSHIP_KIND, {"summary": "x"}, "ai", depth=4)
        self.assertEqual(self.store.source_depth(SOURCE), 4)

    def test_next_deepen_target_picks_level3_then_stale_or_hinted_level4(self):
        self.make_tables()
        other = "B" * 24
        for source in (SOURCE, other):
            for table in ("spreadsheet_sources", "sheet_tab_profiles",
                          "sheet_column_profiles", "sheet_ai_context_notes"):
                self.execute(f"INSERT INTO {table} VALUES (?)", source)
        self.assertEqual(self.store.next_deepen_target([SOURCE, other]), SOURCE)
        for source in (SOURCE, other):
            self.store.add_note("source", source, RELATIONSHIP_KIND, {}, "ai", depth=4)
        self.assertIsNone(self.store.next_deepen_target([SOURCE, other]))
        time.sleep(0.01)
        self.store.add_hint(other, "yeni bilgi")
        self.assertEqual(self.store.next_deepen_target([SOURCE, other]), other)


if __name__ == "__main__":
    unittest.main()
