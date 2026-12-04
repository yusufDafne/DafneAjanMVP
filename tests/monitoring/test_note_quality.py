import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server" / "src"))

from nora.modules.administration.admin_registry import AdminRegistryStore
from nora.modules.monitoring.knowledge_notes import KnowledgeStore
from nora.modules.monitoring.note_quality import run_quality_session

SID = "abcdefghijklmnopqrstuvwx1234567890"


class NoteQualityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        db = Path(self.tmp.name) / "n.db"
        self.registry = AdminRegistryStore(db)
        self.knowledge = KnowledgeStore(db)
        self.registry.register_sheet(
            SID, "Kitap", 'Tablo "Tutar" sütunu içerir',
            tabs=[{"name": "Puantaj", "rows": 5, "columns": 2, "headers": ["Ad", "Saat"]}],
        )

    def tearDown(self):
        self.tmp.cleanup()

    def run_once(self):
        return run_quality_session(self.knowledge, self.registry, [SID])

    def test_flags_missing_tab_and_unknown_header_without_changing_notes(self):
        ghost = self.knowledge.add_hint(SID, "eski veri", tab="Silinmiş")
        result = self.run_once()
        self.assertEqual((result["new"], result["open"], result["aiCalls"]), (3 - 1, 2, 0))
        codes = {f["code"] for f in self.knowledge.open_findings(SID)}
        self.assertEqual(codes, {"missing_tab", "unknown_reference"})
        self.assertEqual(self.knowledge.hint_texts(SID)[0]["text"], "eski veri")
        self.assertIn("suspect", self.knowledge.hint_texts(SID)[0])
        self.assertEqual(self.run_once()["new"], 0)  # tekrar üretilmez
        self.assertTrue(ghost)

    def test_turkish_apostrophes_are_not_quotes(self):
        self.knowledge.add_hint(SID, "Ali'nin saati Puantaj'da, Ahmet'in de orada", tab="Puantaj")
        self.run_once()
        self.assertEqual([f["code"] for f in self.knowledge.open_findings(SID)], ["unknown_reference"])  # yalnızca açıklamadaki "Tutar"

    def test_valid_mark_sticks_and_edit_resolves_finding(self):
        note = self.knowledge.add_hint(SID, 'Önce "Maaş" sütununa bak', tab="Puantaj")
        self.run_once()
        finding = next(f for f in self.knowledge.open_findings(SID) if f["noteId"] == note)
        self.assertTrue(self.knowledge.mark_finding_valid(finding["id"]))
        result = self.run_once()
        self.assertEqual((result["new"], result["valid"]), (0, 1))
        self.knowledge.update_hint(note, 'Önce "Saat" sütununa bak')
        result = self.run_once()
        self.assertEqual(result["open"], 1)  # yalnızca açıklamadaki "Tutar"
        self.assertFalse([f for f in self.knowledge.open_findings(SID) if f["noteId"] == note])


if __name__ == "__main__":
    unittest.main()
