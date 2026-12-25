import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "server" / "src"))

from nora.modules.planning.conflict_register import REGISTER_PATH, binding_decisions, prompt_block  # noqa: E402


class ConflictRegisterTests(unittest.TestCase):
    def test_only_binding_section_bullets_are_read(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "c.md"
            path.write_text("## Giriş\n- değil\n## Bağlayıcı kararlar\nmetin\n- karar bir\n- karar iki\n"
                            "## Açık çakışmalar\n- değil\n", encoding="utf-8")
            self.assertEqual(binding_decisions(path), ["karar bir", "karar iki"])
            self.assertIn("(2) karar iki", prompt_block(path))
            self.assertEqual(prompt_block(Path(folder) / "yok.md"), "")

    def test_repository_register_is_readable_and_has_no_personal_data(self):
        decisions = binding_decisions(REGISTER_PATH)
        self.assertGreaterEqual(len(decisions), 10)
        for decision in decisions:
            self.assertNotRegex(decision, r"[\w.+-]+@[\w-]+\.\w+")
            self.assertIsNone(re.search(r"\b[1-9]\d{10}\b", decision))


if __name__ == "__main__":
    unittest.main()
