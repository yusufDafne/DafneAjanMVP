import tempfile
import unittest
from pathlib import Path

from nora.modules.monitoring.knowledge_notes import KnowledgeStore


class HintEditTests(unittest.TestCase):
    def test_edit_updates_text_and_triggers_redeepen(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = KnowledgeStore(Path(tmp) / "k.db")
            note_id = store.add_hint("sheet1", "eski", tab="Puantaj")
            self.assertTrue(store.update_hint(note_id, "yeni not"))
            hint = store.hint_texts("sheet1")[0]
            self.assertEqual((hint["text"], hint["tab"]), ("yeni not", "Puantaj"))
            note = store.list_notes(subject_id="sheet1", kind="hint")[0]
            self.assertIsNotNone(note["updated_at"])
            self.assertFalse(store.update_hint(9999, "x"))


if __name__ == "__main__":
    unittest.main()
