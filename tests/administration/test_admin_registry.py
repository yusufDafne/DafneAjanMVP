import asyncio
import sys
import tempfile
import unittest
import sqlite3
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server" / "src"))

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
            tabs=[{"name": "Data", "rows": 10, "columns": 5}],
        )

        self.assertEqual(sheet["accessScope"], "all_users")
        self.assertEqual(
            self.store.get_sheet(spreadsheet_id)["spreadsheetId"],
            spreadsheet_id,
        )
        self.assertTrue(self.store.remove_sheet(spreadsheet_id))
        self.assertIsNone(self.store.get_sheet(spreadsheet_id))
        self.assertIsNone(self.store.cached_sheet_metadata(spreadsheet_id))

    def test_sheet_info_can_be_corrected_and_cleared(self):
        sid = "abcdefghijklmnopqrstuvwx1234567890"
        self.store.register_sheet(
            sid, "Tablo", "Yanlış açıklama", business_unit="Eski", owner_name="A"
        )
        self.store.update_sheet_info(sid, "Doğru açıklama", "Satın alma", "", "")
        sheet = self.store.get_sheet(sid)
        self.assertEqual(sheet["description"], "Doğru açıklama")
        self.assertEqual(sheet["businessUnit"], "Satın alma")
        self.assertEqual(self.store.sheet_owner(sid)["ownerName"], "")
        with self.assertRaises(ValueError):
            self.store.update_sheet_info("z" * 30, "x")

    def test_admin_notes_make_source_and_tab_searchable(self):
        from nora.modules.monitoring.knowledge_notes import KnowledgeStore

        sid = "abcdefghijklmnopqrstuvwx1234567890"
        self.store.register_sheet(
            sid, "Kitap1", "Genel dosya",
            tabs=[{"name": "Sayfa2", "rows": 5, "columns": 3, "headers": ["A"]}],
        )
        self.assertEqual(self.store.search_sheets("puantaj"), [])
        KnowledgeStore(self.store.db_path).add_hint(
            sid, "puantaj verilerinin tutulduğu sayfa", tab="Sayfa2"
        )
        found = self.store.search_sheets("puantaj")
        self.assertEqual(found[0]["spreadsheetId"], sid)
        self.assertEqual([t["name"] for t in found[0]["tabs"]], ["Sayfa2"])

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

    def test_sheets_can_be_paginated_for_full_indexing(self):
        for index in range(5):
            self.store.register_sheet(
                f"sheet-identifier-{index:012d}",
                f"Sheet {index}",
                "Test",
            )

        page = self.store.list_sheets(limit=2, offset=2)

        self.assertEqual(
            [sheet["displayName"] for sheet in page],
            ["Sheet 2", "Sheet 3"],
        )

    def test_invalid_sheet_id_and_empty_plan_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "Spreadsheet ID"):
            self.store.register_sheet("short", "Test", "Amaç")
        with self.assertRaisesRegex(ValueError, "Plan başlığı"):
            self.store.assign_plan("", "Amaç", "Kapsam", ["Ölçüt"])

    def test_registered_attendance_sheet_is_readable_for_public_user(self):
        spreadsheet_id = "abcdefghijklmnopqrstuvwx1234567890"
        self.store.register_sheet(
            spreadsheet_id,
            "Puantaj ana veri",
            "Kayıtlı puantaj kaynağı",
            business_unit="Puantaj",
        )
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

    def test_user_requested_email_sanitizes_and_sends_to_internal_recipient(self):
        import asyncio

        engine = AgentEngine.__new__(AgentEngine)
        engine.audit = Mock()

        with patch(
            "nora.modules.conversations.agent_engine.gas.call",
            new_callable=AsyncMock,
            return_value={"sent": True},
        ) as send:
            result = asyncio.run(engine.send_user_requested_email(
                "yusufakcakaya@dafneconstruction.com",
                "Önemli bilgi",
                "Erişim adresi 192.168.1.54 olarak biliniyor.",
            ))

        self.assertEqual(result, {"sent": True})
        self.assertNotIn("192.168.1.54", send.await_args.args[1]["body"])
        self.assertIn(
            "[gizli erişim bilgisi]",
            send.await_args.args[1]["body"],
        )
        engine.audit.assert_called_once_with(
            "gmail_send",
            {
                "to": "yusufakcakaya@dafneconstruction.com",
                "subject": "Önemli bilgi",
            },
        )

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
            maintenance_prompt = engine.load_system_instruction(
                public_user=False,
                self_patch_enabled=True,
            )

        self.assertIn("Özel plan başlığı", admin_prompt)
        self.assertNotIn(spreadsheet_id, admin_prompt)
        self.assertNotIn("Özel plan başlığı", public_prompt)
        self.assertNotIn(spreadsheet_id, public_prompt)
        self.assertIn("find_registered_sources aracını kullan", public_prompt)
        self.assertIn("SQLite kayıt defterinde", public_prompt)
        self.assertIn("bitişik/camelCase yazımı", public_prompt)
        self.assertIn("önceki kaynak, tarih ve toplamı", public_prompt)
        self.assertIn("Yönetici Bakım Modunda Davranış Yaması", maintenance_prompt)
        self.assertNotIn("Yönetici Bakım Modunda Davranış Yaması", admin_prompt)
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

    def test_registered_sources_search_generic_tab_names_and_avoid_test_sources(self):
        test_id = "abcdefghijklmnopqrstuvwx1234567890"
        production_id = "zyxwvutsrqponmlkjihgfedcba987654"
        self.store.register_sheet(
            test_id,
            "PROJE1PUANTAJ TEST",
            "Puantaj test verileri",
            business_unit="Puantaj",
            tabs=[{"name": "Puantaj", "rows": 100, "columns": 8}],
        )
        self.store.register_sheet(
            production_id,
            "Puantaj ana veri",
            "Güncel personel ve puantaj verileri",
            business_unit="Operasyon",
            tabs=[{"name": "IdariKadro", "rows": 300, "columns": 24}],
        )

        tab_results = self.store.search_sheets("İdari Kadro")
        production_results = self.store.search_sheets("puantaj")

        self.assertEqual(
            [sheet["spreadsheetId"] for sheet in tab_results],
            [production_id],
        )
        self.assertEqual(tab_results[0]["tabs"][0]["name"], "IdariKadro")
        self.assertEqual(
            production_results[0]["spreadsheetId"],
            production_id,
        )
        self.assertEqual(
            self.store.search_sheets("puantaj test")[0]["spreadsheetId"],
            test_id,
        )
        self.assertEqual(
            self.store.cached_sheet_metadata(production_id)["tabs"][0]["name"],
            "IdariKadro",
        )

    def test_registered_sources_can_be_found_by_indexed_headers(self):
        spreadsheet_id = "abcdefghijklmnopqrstuvwx1234567890"
        self.store.register_sheet(
            spreadsheet_id,
            "Operasyon kayıtları",
            "Operasyon verisi",
            tabs=[{
                "name": "Kayıtlar",
                "rows": 100,
                "columns": 3,
                "headers": ["Fatura No", "Tutar", "Tarih"],
                "headersTruncated": False,
            }],
        )

        results = self.store.search_sheets("fatura tutar")

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["spreadsheetId"], spreadsheet_id)
        self.assertEqual(
            results[0]["tabs"][0]["headers"],
            ["Fatura No", "Tutar", "Tarih"],
        )

    def test_cached_metadata_preserves_attendance_matrix_layout(self):
        spreadsheet_id = "abcdefghijklmnopqrstuvwx1234567890"
        self.store.register_sheet(spreadsheet_id, "Puantaj ana veri", "Puantaj")
        layout = {
            "kind": "attendance_matrix",
            "headerRow": 1,
            "dataStartRow": 2,
            "dateHeaderStartColumn": 13,
            "dateHeaderStartColumnLetter": "M",
            "employeeDataRows": 99,
            "headersContainOnlyStaticColumns": True,
        }

        cached = self.store.cache_sheet_metadata(
            spreadsheet_id,
            [{
                "name": "IdariKadro",
                "rows": 100,
                "columns": 120,
                "matrixLayout": layout,
            }],
        )

        self.assertEqual(cached["tabs"][0]["matrixLayout"], layout)

    def test_importrange_origin_is_cached_and_named_when_registered(self):
        copy_id = "abcdefghijklmnopqrstuvwx1234567890"
        origin_id = "zyxwvutsrqponmlkjihgfedcba0987654321"
        self.store.register_sheet(copy_id, "DB_INTERIMPAYMENTS", "Hakediş")
        self.store.register_sheet(origin_id, "DB_TO_FINANCE", "Finans")
        imported = {
            "cell": "A1",
            "sourceId": origin_id,
            "range": "financedata!A:Z",
            "filtered": True,
            "wrappers": ["QUERY"],
            "scope": "whole_tab",
        }

        cached = self.store.cache_sheet_metadata(copy_id, [
            {"name": "financedata", "rows": 10, "columns": 5, "importedFrom": imported},
            {"name": "bozuk", "rows": 10, "columns": 5, "importedFrom": {"cell": "=QUERY(", "sourceId": 1}},
            {"name": "29.08.2026 ", "rows": 10, "columns": 5},
        ])

        self.assertEqual(cached["tabs"][0]["importedFrom"], imported)
        # GAS getSheetByName tam ad ister; sondaki boşluk kırpılırsa sekme okunamaz.
        self.assertEqual(cached["tabs"][2]["name"], "29.08.2026 ")
        self.assertNotIn("importedFrom", cached["tabs"][1])
        named = AgentEngine._with_import_origin(Mock(admin_registry=self.store), cached["tabs"][0])
        self.assertEqual(named["importedFrom"]["sourceRegisteredAs"], "DB_TO_FINANCE")
        self.assertIn("kopyalanır", named["importedFrom"]["meaning"])
        unregistered = {**cached["tabs"][0], "importedFrom": {**imported, "sourceId": "q" * 30}}
        self.assertIsNone(
            AgentEngine._with_import_origin(Mock(admin_registry=self.store), unregistered)["importedFrom"]["sourceRegisteredAs"]
        )

    def test_puantaj_source_search_includes_discovered_matrix_tabs(self):
        spreadsheet_id = "abcdefghijklmnopqrstuvwx1234567890"
        matrix_layout = {
            "kind": "attendance_matrix",
            "headerRow": 1,
            "dataStartRow": 2,
            "dateHeaderStartColumn": 13,
        }
        self.store.register_sheet(
            spreadsheet_id,
            "Puantaj ana veri",
            "Puantaj",
            business_unit="Puantaj",
            tabs=[
                {"name": "PUANTAJ", "rows": 30000, "columns": 18},
                {
                    "name": "IdariKadro",
                    "rows": 400,
                    "columns": 499,
                    "matrixLayout": matrix_layout,
                },
                {
                    "name": "Mesai_Puantaj",
                    "rows": 342,
                    "columns": 226,
                    "matrixLayout": matrix_layout,
                },
            ],
        )

        source = self.store.search_sheets("Puantaj ana veri")[0]
        tab_names = {tab["name"] for tab in source["tabs"]}

        self.assertIn("PUANTAJ", tab_names)
        self.assertIn("IdariKadro", tab_names)
        self.assertIn("Mesai_Puantaj", tab_names)

    def test_invalid_tab_metadata_does_not_register_a_source(self):
        spreadsheet_id = "abcdefghijklmnopqrstuvwx1234567890"

        with self.assertRaisesRegex(ValueError, "boyutları geçersiz"):
            self.store.register_sheet(
                spreadsheet_id,
                "Kaynak",
                "Amaç",
                tabs=[{"name": "Data", "rows": 0, "columns": 2}],
            )

        self.assertIsNone(self.store.get_sheet(spreadsheet_id))

    def test_source_discovery_uses_cached_metadata_without_gas_refresh(self):
        spreadsheet_id = "abcdefghijklmnopqrstuvwx1234567890"
        self.store.register_sheet(
            spreadsheet_id,
            "Libya personel kayıtları",
            "Güncel personel ve puantaj verileri",
            tabs=[{"name": "IdariKadro", "rows": 10, "columns": 4}],
        )
        engine = AgentEngine.__new__(AgentEngine)
        engine.admin_registry = self.store

        with patch(
            "nora.modules.conversations.agent_engine.gas.call",
            new=AsyncMock(),
        ) as gas_call:
            sources = engine.discover_registered_sources("İdari Kadro")

        self.assertEqual(sources[0]["metadataStatus"], "cached")
        self.assertEqual(sources[0]["tabs"][0]["rows"], 10)
        gas_call.assert_not_awaited()

    def test_source_search_without_metadata_does_not_refresh_other_sources(self):
        spreadsheet_id = "abcdefghijklmnopqrstuvwx1234567890"
        self.store.register_sheet(
            spreadsheet_id,
            "Puantaj ana veri",
            "Kaynak puantaj çalışma kitabı",
            business_unit="Puantaj",
        )
        engine = AgentEngine.__new__(AgentEngine)
        engine.admin_registry = self.store

        with patch(
            "nora.modules.conversations.agent_engine.gas.call",
            new=AsyncMock(),
        ) as gas_call:
            sources = engine.discover_registered_sources("Puantaj")

        self.assertEqual(len(sources), 1)
        self.assertEqual(sources[0]["metadataStatus"], "not_indexed")
        self.assertEqual(sources[0]["tabs"], [])
        gas_call.assert_not_awaited()

    def test_source_search_miss_does_not_scan_unrelated_registered_sources(self):
        self.store.register_sheet(
            "abcdefghijklmnopqrstuvwx1234567890",
            "Puantaj ana veri",
            "Kaynak puantaj çalışma kitabı",
            business_unit="Puantaj",
        )
        self.store.register_sheet(
            "bcdefghijklmnopqrstuvwxy1234567890",
            "Satın Alma POG",
            "Satın alma verileri",
            business_unit="Satın Alma",
        )
        engine = AgentEngine.__new__(AgentEngine)
        engine.admin_registry = self.store

        with patch(
            "nora.modules.conversations.agent_engine.gas.call",
            new=AsyncMock(),
        ) as gas_call:
            sources = engine.discover_registered_sources("qzxvbnmunmatched")

        self.assertEqual(sources, [])
        gas_call.assert_not_awaited()

    def test_metadata_query_uses_cached_discovery_without_gas(self):
        spreadsheet_id = "abcdefghijklmnopqrstuvwx1234567890"
        tabs = [{"name": "IdariKadro", "rows": 100, "columns": 120}]
        self.store.register_sheet(
            spreadsheet_id,
            "Puantaj ana veri",
            "Puantaj",
            tabs=tabs,
        )
        engine = AgentEngine.__new__(AgentEngine)
        engine.admin_registry = self.store

        async def run_query():
            with patch(
                "nora.modules.conversations.agent_engine.gas.call",
                new=AsyncMock(),
            ) as gas_call:
                result = await engine._get_registered_sheet_metadata(
                    {"spreadsheetId": spreadsheet_id},
                    force_refresh=False,
                )
            return result, gas_call

        result, gas_call = asyncio.run(run_query())

        self.assertEqual(result, tabs)
        gas_call.assert_not_awaited()

    def test_metadata_query_requires_explicit_refresh_when_not_indexed(self):
        spreadsheet_id = "abcdefghijklmnopqrstuvwx1234567890"
        self.store.register_sheet(spreadsheet_id, "Puantaj ana veri", "Puantaj")
        engine = AgentEngine.__new__(AgentEngine)
        engine.admin_registry = self.store

        async def run_query():
            with patch(
                "nora.modules.conversations.agent_engine.gas.call",
                new=AsyncMock(),
            ) as gas_call:
                result = await engine._get_registered_sheet_metadata(
                    {"spreadsheetId": spreadsheet_id},
                    force_refresh=False,
                )
            return result, gas_call

        result, gas_call = asyncio.run(run_query())

        self.assertEqual(result["error"], "metadata_not_indexed")
        gas_call.assert_not_awaited()

    def test_explicit_metadata_refresh_updates_cached_matrix_layout(self):
        spreadsheet_id = "abcdefghijklmnopqrstuvwx1234567890"
        self.store.register_sheet(spreadsheet_id, "Puantaj ana veri", "Puantaj")
        tabs = [{
            "name": "IdariKadro",
            "rows": 100,
            "columns": 120,
            "matrixLayout": {
                "kind": "attendance_matrix",
                "headerRow": 1,
                "dataStartRow": 2,
                "dateHeaderStartColumn": 13,
                "dateHeaderStartColumnLetter": "M",
                "employeeDataRows": 99,
                "headersContainOnlyStaticColumns": True,
            },
        }]
        engine = AgentEngine.__new__(AgentEngine)
        engine.admin_registry = self.store

        async def run_refresh():
            with patch(
                "nora.modules.conversations.agent_engine.gas.call",
                new=AsyncMock(return_value=tabs),
            ) as gas_call:
                result = await engine._get_registered_sheet_metadata(
                    {
                        "spreadsheetId": spreadsheet_id,
                        "approvedSpreadsheetIds": [spreadsheet_id],
                    },
                    force_refresh=True,
                )
            return result, gas_call

        result, gas_call = asyncio.run(run_refresh())

        gas_call.assert_awaited_once()
        self.assertEqual(
            self.store.cached_sheet_metadata(spreadsheet_id)["tabs"][0]["matrixLayout"],
            result[0]["matrixLayout"],
        )

    def test_agent_context_is_bounded_to_relevant_registered_tabs(self):
        context = {
            "displayName": "Operations",
            "description": "Approved workbook",
            "tabs": [{"name": "Operations"}, {"name": "Lookups"}],
            "tabProfiles": [
                {
                    "name": "Operations",
                    "contextText": "Hours: tür=number, boş=%0.0, hata=%1.0.",
                },
                {
                    "name": "Lookups",
                    "contextText": "Status: tür=text, boş=%0.0, hata=%0.0.",
                },
                {
                    "name": "Removed",
                    "contextText": "Stale profile must not be attached.",
                },
            ],
        }

        result = AgentEngine._bounded_sheet_agent_context(
            context,
            [{"name": "Operations"}, {"name": "Lookups"}],
            "hours",
        )

        self.assertEqual(result["profiledTabs"], 2)
        self.assertEqual([tab["name"] for tab in result["tabs"]], [
            "Operations",
            "Lookups",
        ])
        self.assertIn("Hours: tür=number", result["tabs"][0]["context"])
        self.assertNotIn("Removed", str(result))
        self.assertFalse(result["contentStored"])

    def test_admin_feedback_capabilities_activate_without_agent_proposals(self):
        store = AgentCapabilityStore(
            Path(self.temp_dir.name) / "capabilities.sqlite3"
        )
        admin_proposal = store.propose(
            "Tablo kaynağını doğrula",
            "data-analysis",
            "Her veri sorusunda kaynak ve sekme adını doğrula.",
            source="admin-feedback",
        )
        agent_proposal = store.propose(
            "Başka öğrenme",
            "data-analysis",
            "Bir genel kural.",
            source="agent",
        )

        self.assertEqual(store.activate_admin_feedback_proposals(), 1)
        self.assertTrue(
            any(
                item["id"] == admin_proposal["id"]
                for item in store.list_capabilities(status="ACTIVE")
            )
        )
        self.assertEqual(
            next(
                item
                for item in store.list_capabilities(status="PROPOSED")
                if item["id"] == agent_proposal["id"]
            )["status"],
            "PROPOSED",
        )


if __name__ == "__main__":
    unittest.main()
