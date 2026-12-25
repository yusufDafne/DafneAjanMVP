import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "server" / "src"))

from nora.modules.mail.letter_quality import review_letter  # noqa: E402

# 2026-12-25 16:54'te giden e-posta (isteği tarif eden görev notu).
BAD_SUBJECT = "sistemyedekleme@gmail.com Adresine E-Posta Gönderimi Hakkında"
BAD_BODY = """<table>
  <tr><td><b>Alıcı</b></td><td>sistemyedekleme@gmail.com</td></tr>
  <tr><td><b>Konu/Açıklama</b></td><td>Kendini tanıtma ve sistem yedekleme ile iletişim</td></tr>
  <tr><td><b>Açıklama</b></td><td>Yusuf Akçakaya, sistemyedekleme@gmail.com adresine kendini tanıtan ve bu adres üzerinden de iletişime geçebileceğini belirten bir e-posta gönderilmesini talep etmiştir.</td></tr>
</table>"""


class LetterQualityTests(unittest.TestCase):
    def test_task_note_email_is_stopped_with_reasons(self):
        problems = review_letter(BAD_SUBJECT, BAD_BODY)
        self.assertEqual(len(problems), 4)
        self.assertTrue(any("alan:değer" in p for p in problems))
        self.assertTrue(any("üçüncü şahıs" in p for p in problems))

    def test_personal_introduction_letter_passes(self):
        body = ("<p>Merhaba Yusuf Bey,</p><p>Ben Nora, Dafne Mühendislik'in dijital asistanıyım. Proje "
                "raporları, puantaj ve satın alma verileri konusunda size yardımcı olabilirim.</p>"
                "<p>Bana sistemyedekleme@gmail.com adresinden de yazabilirsiniz.</p><p>İyi çalışmalar dilerim.</p>")
        self.assertEqual(review_letter("Merhaba, ben Nora", body), [])
        self.assertEqual(review_letter("Merhaba", "Merhaba Yusuf Bey,\n\nBen Nora; size kasa ve puantaj "
                                                  "konularında yardımcı olabilirim."), [])

    def test_real_data_table_with_header_passes(self):
        body = ("<p>Merhaba Yusuf Bey, bu ayın kasa özetini aşağıda paylaşıyorum.</p>"
                "<table><tr><th>Para birimi</th><th>Net</th></tr>"
                "<tr><td>LYD</td><td>-246.403,59</td></tr><tr><td>USD</td><td>40.875,00</td></tr></table>")
        self.assertEqual(review_letter("Aralık kasa özeti", body), [])
        # Başlıksız ama değerleri sayı olan iki sütunlu tablo da veridir.
        numeric = ("<p>Merhaba, kasa durumunu iletiyorum; ayrıntı aşağıda.</p>"
                   "<table><tr><td>LYD</td><td>120,5</td></tr><tr><td>USD</td><td>40</td></tr></table>")
        self.assertEqual(review_letter("Kasa durumu", numeric), [])


if __name__ == "__main__":
    unittest.main()
