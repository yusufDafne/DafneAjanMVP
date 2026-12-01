import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server" / "src"))

from nora.modules.planning.email_capability_plans import EmailCapabilityPlanStore


class EmailCapabilityPlanStoreTests(unittest.TestCase):
    def test_saves_bounded_plan_without_email_addresses_or_secrets(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = EmailCapabilityPlanStore(Path(temporary))
            path = store.save(
                "message-123",
                {
                    "title": "Yeni rapor akışını destekleme",
                    "rationale": (
                        "Kullanıcı için rapor üretilemedi; api_key=secret-value "
                        "ve yusuf@example.com"
                    ),
                    "boundedScope": "Yalnızca izinli kaynaklarda rapor oluştur.",
                    "acceptanceCriteria": [
                        "Kaynak allowlist'i doğrulanmalı.",
                        "Rapor sonucu e-posta yanıtında özetlenmeli.",
                    ],
                },
            )

            content = path.read_text(encoding="utf-8")
            self.assertTrue(path.is_file())
            self.assertIn("Kabul ölçütleri", content)
            self.assertIn("api_key=[gizlendi]", content)
            self.assertIn("[e-posta adresi çıkarıldı]", content)
            self.assertNotIn("secret-value", content)
            self.assertNotIn("yusuf@example.com", content)
            self.assertIn("uygulama yetkisi vermez", content)

    def test_rejects_empty_or_unbounded_acceptance_criteria(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = EmailCapabilityPlanStore(Path(temporary))
            with self.assertRaisesRegex(ValueError, "one to eight criteria"):
                store.save(
                    "message-123",
                    {
                        "title": "Eksik yetenek",
                        "rationale": "Gerekçe.",
                        "boundedScope": "Sınırlı kapsam.",
                        "acceptanceCriteria": [],
                    },
                )
