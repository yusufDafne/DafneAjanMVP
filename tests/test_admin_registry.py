import sys
import tempfile
import unittest
import sqlite3
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server" / "src"))

from nora.modules.administration.admin_registry import AdminRegistryStore
from nora.modules.conversations.agent_engine import AgentEngine
from nora.modules.conversations.capability_store import AgentCapabilityStore


class AdminRegistryStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.store = AdminRegistryStore(
            Path(self.temp_dir.name) / "admin_registry.sqlite3"
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_assigned_plans_are_persistent_and_can_be_completed(self):
        plan = self.store.assign_plan(
            "Raporlama akışını iyileştir",
            "Günlük veri kontrolünü daha anlaşılır kıl.",
            "Yalnızca rapor biçimini ve ilgili testleri değiştir.",
            ["Mevcut API yanıtı korunur", "Yeni davranış test edilir"],
        )

        self.assertEqual(self.store.open_plans()[0]["id"], plan["id"])
        self.assertEqual(
            self.store.complete_plan(plan["id"])["status"],
            "DONE",
        )
        self.assertEqual(self.store.open_plans(), [])

    def test_registered_sheets_are_shared_read_sources_and_removable(self):
        spreadsheet_id = "abcdefghijklmnopqrstuvwx1234567890"
        sheet = self.store.register_sheet(
            spreadsheet_id,
            "Satın alma verisi",
            "Satın alma analizleri için kaynak.",
        )

        self.assertEqual(sheet["accessScope"], "all_users")
        self.assertEqual(
            self.store.get_sheet(spreadsheet_id)["spreadsheetId"],
            spreadsheet_id,
        )
        self.assertTrue(self.store.remove_sheet(spreadsheet_id))
        self.assertIsNone(self.store.get_sheet(spreadsheet_id))

    def test_registered_sheet_supports_long_auto_detected_names(self):
        spreadsheet_id = "abcdefghijklmnopqrstuvwx1234567890"
        detected_name = "Shared workbook " + ("operations " * 15)

        sheet = self.store.register_sheet(
            spreadsheet_id,
            detected_name,
            "Admin-inceleme kaynağı.",
        )

        self.assertEqual(sheet["displayName"], detected_name.strip())

    def test_sheets_can_be_listed_newest_first_with_a_small_limit(self):
        with patch(
            "nora.modules.administration.admin_registry.time.time",
            side_effect=range(100, 106),
        ):
            for index in range(6):
                self.store.register_sheet(
                    f"sheet-identifier-{index:012d}",
                    f"Sheet {index}",
                    "Test",
                )

        recent = self.store.list_sheets(limit=5, newest_first=True)

        self.assertEqual(
            [sheet["displayName"] for sheet in recent],
            ["Sheet 5", "Sheet 4", "Sheet 3", "Sheet 2", "Sheet 1"],
        )

    def test_invalid_sheet_id_and_empty_plan_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "Spreadsheet ID"):
            self.store.register_sheet("short", "Test", "Amaç")
        with self.assertRaisesRegex(ValueError, "Plan başlığı"):
            self.store.assign_plan("", "Amaç", "Kapsam", ["Ölçüt"])

    def test_registered_sheet_read_is_allowed_and_passes_single_approved_id(self):
        spreadsheet_id = "abcdefghijklmnopqrstuvwx1234567890"
        self.store.register_sheet(spreadsheet_id, "Kaynak", "Amaç")
        engine = AgentEngine.__new__(AgentEngine)
        engine.admin_registry = self.store
        engine.capability_store = AgentCapabilityStore(
            Path(self.temp_dir.name) / "admin_registry.sqlite3"
        )

        approved_args = {
            "spreadsheetId": spreadsheet_id,
            "approvedSpreadsheetIds": [spreadsheet_id],
        }
        self.assertEqual(
            engine._authorized_sheet_call_args(
                {"spreadsheetId": spreadsheet_id},
                public_user=True,
            ),
            approved_args,
        )
        self.assertEqual(
            engine._authorized_sheet_call_args(
                {"spreadsheetId": spreadsheet_id},
                public_user=False,
            ),
            approved_args,
        )
        self.assertIsNone(
            engine._authorized_sheet_call_args(
                {"spreadsheetId": spreadsheet_id},
                public_user=True,
                allow_registered_for_public=False,
            )
        )

    def test_pending_email_sanitizes_admin_access_details_before_persistence(self):
        engine = AgentEngine.__new__(AgentEngine)
        engine.pending_emails = {}

        draft = engine.create_pending_email(
            "yusufakcakaya@dafneconstruction.com",
            "Önemli bilgi",
            "Erişim adresi 192.168.1.54 olarak biliniyor.",
        )

        self.assertNotIn("192.168.1.54", draft["body"])
        self.assertIn("[gizli erişim bilgisi]", draft["body"])
        stored = next(iter(engine.pending_emails.values()))
        self.assertEqual(stored["body"], draft["body"])

    def test_source_catalog_is_dynamic_and_plans_are_admin_only(self):
        spreadsheet_id = "abcdefghijklmnopqrstuvwx1234567890"
        self.store.assign_plan(
            "Özel plan başlığı",
            "Amaç",
            "Kapsam",
            ["Kabul ölçütü"],
        )
        self.store.register_sheet(spreadsheet_id, "Özel kaynak", "Kaynak amacı")
        engine = AgentEngine.__new__(AgentEngine)
        engine.admin_registry = self.store
        engine.capability_store = AgentCapabilityStore(
            Path(self.temp_dir.name) / "admin_registry.sqlite3"
        )
        empty_profile = {"status": "not_found"}
        test_root = Path(self.temp_dir.name) / "empty-root"

        with (
            patch("nora.modules.conversations.agent_engine.WORKSPACE_DIR", test_root / "workspace"),
            patch("nora.modules.conversations.agent_engine.DIRECTIVES_DIR", test_root / "directives"),
            patch(
                "nora.modules.conversations.agent_engine.load_agent_identity",
                return_value={
                    "displayName": "Nora",
                    "role": "Ajan",
                    "persona": "Açık",
                },
            ),
            patch(
                "nora.modules.conversations.agent_engine.get_contact_profile",
                return_value=empty_profile,
            ),
        ):
            admin_prompt = engine.load_system_instruction(public_user=False)
            public_prompt = engine.load_system_instruction(public_user=True)

        self.assertIn("Özel plan başlığı", admin_prompt)
        self.assertNotIn(spreadsheet_id, admin_prompt)
        self.assertNotIn("Özel plan başlığı", public_prompt)
        self.assertNotIn(spreadsheet_id, public_prompt)
        self.assertIn("find_registered_sources aracını kullan", public_prompt)
        self.assertIn("SQLite kayıt defterinde", public_prompt)
        self.assertNotIn("KASA_LBY_SHAHAT", admin_prompt + public_prompt)
        self.assertNotIn("PROCUREMENT_DATA", admin_prompt + public_prompt)
        self.assertNotIn("192.168.1.54", admin_prompt + public_prompt)

    def test_sheet_access_history_detects_direct_database_removal(self):
        spreadsheet_id = "abcdefghijklmnopqrstuvwx1234567890"
        self.store.register_sheet(
            spreadsheet_id,
            "Operasyon kaynağı",
            "Operasyon analizi",
            owner_name="Ayşe Demir",
            owner_email="ayse.demir@dafneconstruction.com",
        )

        granted = self.store.check_sheet_access(spreadsheet_id)
        self.assertEqual(granted["status"], "granted")

        direct_connection = sqlite3.connect(
            Path(self.temp_dir.name) / "admin_registry.sqlite3"
        )
        try:
            with direct_connection:
                direct_connection.execute(
                    "DELETE FROM spreadsheet_sources WHERE spreadsheet_id = ?",
                    (spreadsheet_id,),
                )
        finally:
            direct_connection.close()

        revoked = self.store.check_sheet_access(spreadsheet_id)
        self.assertEqual(revoked["status"], "revoked")
        self.assertEqual(revoked["sheet"]["ownerEmail"], "ayse.demir@dafneconstruction.com")
        self.assertEqual(self.store.revoked_sheets()[0]["spreadsheetId"], spreadsheet_id)

    def test_sheet_resolution_is_generic_by_id_or_registered_name(self):
        spreadsheet_id = "abcdefghijklmnopqrstuvwx1234567890"
        self.store.register_sheet(
            spreadsheet_id,
            "Genel Operasyon Kaynağı",
            "Dinamik veri kaynağı",
        )

        self.assertEqual(
            self.store.resolve_sheet("Genel Operasyon Kaynağı")["spreadsheetId"],
            spreadsheet_id,
        )
        self.assertEqual(
            self.store.resolve_sheet(spreadsheet_id)["displayName"],
            "Genel Operasyon Kaynağı",
        )

    def test_registered_sources_can_be_searched_by_name_purpose_and_unit(self):
        matching_id = "abcdefghijklmnopqrstuvwx1234567890"
        self.store.register_sheet(
            matching_id,
            "PROJE1PUANTAJ TEST",
            "SGH-120 puantaj test şablonu",
            business_unit="Puantaj",
        )
        self.store.register_sheet(
            "zyxwvutsrqponmlkjihgfedcba987654",
            "Satın Alma",
            "Tedarik analizleri",
            business_unit="Satın Alma",
        )

        results = self.store.search_sheets("puantaj test")
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["spreadsheetId"], matching_id)
        self.assertEqual(results[0]["businessUnit"], "Puantaj")
        localized_results = self.store.search_sheets("SATIN ALMA")
        self.assertEqual(len(localized_results), 1)
        self.assertEqual(
            localized_results[0]["businessUnit"],
            "Satın Alma",
        )
        self.assertEqual(self.store.count_sheets(), 2)
        with self.assertRaisesRegex(ValueError, "sorgu gereklidir"):
            self.store.search_sheets(" ")
        with self.assertRaisesRegex(ValueError, "tam sayı"):
            self.store.search_sheets("Puantaj", limit="not-an-integer")


if __name__ == "__main__":
    unittest.main()
