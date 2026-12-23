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

    def test_uppercase_column_with_near_header_is_flagged_with_suggestion(self):
        sid = "zyxwvutsrqponmlkjihgfedcba0987654321"
        self.registry.register_sheet(sid, "Hakediş", "Hakediş tablosu", tabs=[
            {"name": "29.08.2026 ", "rows": 5, "columns": 3, "headers": ["ŞİRKET (Seçimli)", "TUTAR", "ISPARTA"]}])
        wrong = self.knowledge.add_hint(sid, "Firma adı ŞİRKET sütunundadır; ISPARTA projesi", tab="29.08.2026")
        right = self.knowledge.add_hint(sid, "Firma adı ŞİRKET (Seçimli) sütunundadır; TUTAR USD", tab="29.08.2026")

        run_quality_session(self.knowledge, self.registry, [sid])

        findings = self.knowledge.open_findings(sid)
        mismatch = next(f for f in findings if f["noteId"] == wrong and f["code"] == "hint_mismatch")
        self.assertIn("'ŞİRKET' → 'ŞİRKET (Seçimli)'", mismatch["reason"])  # sondaki boşluklu sekme de eşleşti
        self.assertFalse([f for f in findings if f["noteId"] == right])  # USD: yakın başlık yok, bulgu değil

    def test_hints_carry_dates_and_overdue_notes_are_listed_without_text(self):
        import time as clock
        fresh = self.knowledge.add_hint(SID, "taze not", tab="Puantaj")
        short = self.knowledge.add_hint(SID, "kısa vadeli", tab="Puantaj", review_after_days=1)
        self.assertRegex(self.knowledge.hint_texts(SID)[0]["updatedAt"], r"^\d{4}-\d{2}-\d{2}$")

        soon = self.knowledge.overdue_hints(now=clock.time() + 2 * 86400)
        later = self.knowledge.overdue_hints(now=clock.time() + 91 * 86400)

        self.assertEqual([n["noteId"] for n in soon], [short])
        self.assertEqual({n["noteId"] for n in later}, {fresh, short})
        self.assertNotIn("taze", str(later))


if __name__ == "__main__":
    unittest.main()
