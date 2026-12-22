import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server" / "src"))

from nora.modules.conversations.sensitive_mask import mask_sensitive, mask_text


class SensitiveMaskTests(unittest.TestCase):
    def test_valid_identifiers_are_masked_and_lookalikes_are_kept(self):
        # 10000000146 geçerli sağlama toplamlı örnek TCKN; 12345678901 geçersiz.
        text, count = mask_text("TC 10000000146, kod 12345678901, tel 0532 123 45 67, +90 212 555 12 34")
        self.assertEqual(count, 3)
        self.assertIn("[gizli:TCKN]", text)
        self.assertIn("12345678901", text)
        self.assertEqual(text.count("[gizli:telefon]"), 2)
        iban, n = mask_text("IBAN: TR33 0006 1005 1978 6457 8413 26 ve TR00 0000 0000 0000 0000 0000 00")
        self.assertEqual(n, 1)
        self.assertIn("[gizli:IBAN]", iban)
        self.assertIn("TR00 0000", iban)

    def test_nested_results_numbers_and_amounts(self):
        result, count = mask_sensitive({
            "rows": [{"values": ["Ali", 10000000146, 15250.75, "2026-12-22", 2052]}],
            "matchedRows": 1,
            "total": 12345678901.5,
        })
        self.assertEqual(count, 1)
        self.assertEqual(result["rows"][0]["values"], ["Ali", "[gizli:TCKN]", 15250.75, "2026-12-22", 2052])
        self.assertEqual(result["matchedRows"], 1)
