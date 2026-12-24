import asyncio
import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server" / "src"))

from nora.adapters.google_apps_script.mcp_bridge import GasClient
from nora.modules.administration.admin_registry import AdminRegistryStore
from nora.modules.monitoring.knowledge_notes import KnowledgeStore
from nora.modules.reports import audit_session
from nora.modules.reports.audit_session import audit_fact_lines, run_audit_session
from nora.modules.reports.project_sources import (
    REGISTRY_UNIT,
    ProjectSourceStore,
    sync_from_registry,
    verify_and_register,
    write_access_note,
)
from nora.modules.reports.report_checks import (
    ReportCheckStore,
    delta,
    evaluate,
    fill_template,
    required_roles,
)
from nora.modules.reports.report_tools import handle_report_tool
from nora.platform.operation_log import OperationEventStore

IDS = {
    "registry": "R" * 30,
    "proc": "P" * 30,
    "talep": "T" * 30,
    "kasa": "K" * 30,
    "stock": "S" * 30,
    "puantaj": "M" * 30,
    "test": "X" * 30,
    "closed": "C" * 30,
}


class FakeGas:
    """Yalnızca IDS içindeki (closed hariç) dosyaları açan, eylem sonuçlarını sırayla dönen sahte GAS."""

    def __init__(self, results=None):
        self.calls = []
        self.results = results or {}

    async def call(self, action, params):
        self.calls.append((action, params))
        if action == "sheet_inspect_by_id":
            sid = params["spreadsheetId"]
            if sid == IDS["closed"]:
                raise RuntimeError("Erişim yok")
            return {"spreadsheetId": sid, "spreadsheetName": f"Dosya {sid[0]}", "tabs": [{"name": "Data", "rows": 10, "columns": 5}]}
        if action == "projects_registry_read":
            return {"projects": [{
                "projectName": "LIBYA SAHAT", "status": "Aktif", "satinalmaSSID": IDS["proc"],
                "talepSSID": IDS["talep"], "kasaSSID": IDS["kasa"], "stokHareketSSID": IDS["stock"],
                "puantajSSID": IDS["puantaj"], "izinSSID": IDS["closed"],
            }]}
        value = self.results.get(action)
        return value(params) if callable(value) else (value or {})


class ReportsTestCase(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        db = Path(self.temporary.name) / "nora.sqlite3"
        self.registry = AdminRegistryStore(db)
        self.sources = ProjectSourceStore(db)
        self.checks = ReportCheckStore(db)
        self.knowledge = KnowledgeStore(db)
        self.note_path = Path(self.temporary.name) / "ErisimBekleyenSSID.md"
        note_patch = patch("nora.modules.reports.project_sources.ACCESS_NOTE_PATH", self.note_path)
        note_patch.start()
        self.addCleanup(note_patch.stop)

    def sync(self, gas):
        self.registry.register_sheet(IDS["registry"], "Projects", "Kayıt defteri", business_unit=REGISTRY_UNIT)
        return asyncio.run(sync_from_registry(gas, self.registry, self.sources))


class ProjectSourceTests(ReportsTestCase):
    def test_registry_sync_registers_accessible_and_notes_inaccessible(self):
        summary = self.sync(FakeGas())
        self.assertEqual((summary["accessible"], summary["inaccessible"]), (5, 1))
        self.assertEqual(self.registry.get_sheet(IDS["proc"])["businessUnit"], "Proje/satinalma")
        self.assertIsNone(self.registry.get_sheet(IDS["closed"]))
        note = self.note_path.read_text(encoding="utf-8")
        self.assertIn("LIBYA SAHAT", note)
        self.assertIn("İzin", note)
        # Puantaj birimi "Puantaj" olmadığı için tekil puantaj kaynağı seçimi bozulmaz.
        self.assertNotEqual(self.registry.get_sheet(IDS["puantaj"])["businessUnit"].casefold(), "puantaj")

    def test_existing_registration_keeps_operator_metadata(self):
        self.registry.register_sheet(IDS["puantaj"], "Puantaj ana veri", "Operatör açıklaması", business_unit="Puantaj")
        gas = FakeGas()
        self.sync(gas)
        self.assertEqual(self.registry.get_sheet(IDS["puantaj"])["businessUnit"], "Puantaj")
        self.assertNotIn(("sheet_inspect_by_id", IDS["puantaj"]),
                         [(a, p.get("spreadsheetId")) for a, p in gas.calls])

    def test_fuzzy_project_match_prefers_production_over_test(self):
        self.sync(FakeGas())
        asyncio.run(verify_and_register(FakeGas(), self.registry, self.sources, {
            "project": "LIBYA SAHAT", "role": "satinalma", "spreadsheetId": IDS["test"], "isTest": True,
        }))
        self.assertEqual(self.sources.match_project("Libya Shahat"), "LIBYA SAHAT")
        self.assertEqual(self.sources.resolve("libya şahat", "satinalma"), IDS["proc"])
        self.assertIsNone(self.sources.resolve("Isparta", "satinalma"))
        self.assertEqual([p["project"] for p in self.sources.projects()], ["LIBYA SAHAT"])
        self.assertIn("test kopyası", self.registry.get_sheet(IDS["test"])["description"])
        self.assertEqual(self.registry.get_sheet(IDS["test"])["sourceKind"], "test")

    def test_recheck_registers_a_source_once_access_is_granted_even_without_registry(self):
        self.sync(FakeGas())
        self.assertFalse(next(r for r in self.sources.rows() if r["spreadsheetId"] == IDS["closed"])["accessible"])

        class GrantedGas(FakeGas):
            async def call(self, action, params):
                if action == "sheet_access_check":
                    self.calls.append((action, params))
                    return [{"spreadsheetId": sid, "accessible": True, "name": "İzin"} for sid in params["spreadsheetIds"]]
                if action == "sheet_inspect_by_id" and params["spreadsheetId"] == IDS["closed"]:
                    return {"spreadsheetId": IDS["closed"], "spreadsheetName": "İzin", "tabs": []}
                if action == "projects_registry_read":
                    raise RuntimeError("kayıt defteri erişilemez")
                return await super().call(action, params)

        gas = GrantedGas()
        summary = asyncio.run(sync_from_registry(gas, self.registry, self.sources))

        self.assertEqual(summary["recheck"], {"checked": 1, "opened": 1, "stillClosed": 0})
        self.assertEqual([p["spreadsheetIds"] for a, p in gas.calls if a == "sheet_access_check"], [[IDS["closed"]]])
        self.assertIsNotNone(self.registry.get_sheet(IDS["closed"]))
        self.assertFalse(self.note_path.exists())  # erişim bekleyen kalmadı

    def test_recheck_keeps_closed_source_with_gas_reason(self):
        self.sync(FakeGas())

        class ClosedGas(FakeGas):
            async def call(self, action, params):
                if action == "sheet_access_check":
                    return [{"spreadsheetId": sid, "accessible": False, "errorKind": "no_permission"}
                            for sid in params["spreadsheetIds"]]
                return await super().call(action, params)

        summary = asyncio.run(sync_from_registry(ClosedGas(), self.registry, self.sources))
        self.assertEqual(summary["recheck"]["stillClosed"], 1)
        row = next(r for r in self.sources.rows() if r["spreadsheetId"] == IDS["closed"])
        self.assertIn("no_permission", row["note"])
        # Operatörün doğruladığı açıklama gece kontrolünde ezilmez.
        verified = "Doğrulandı (2026-12-23): dosya var; GAS hesabıyla paylaşılmamış"
        self.sources.upsert(row["project"], row["role"], row["spreadsheetId"], origin=row["origin"],
                            accessible=False, is_test=row["isTest"], status=row["status"], note=verified)
        asyncio.run(sync_from_registry(ClosedGas(), self.registry, self.sources))
        row = next(r for r in self.sources.rows() if r["spreadsheetId"] == IDS["closed"])
        self.assertEqual(row["note"], verified)

    def test_access_note_is_removed_when_everything_is_accessible(self):
        self.note_path.write_text("eski", encoding="utf-8")
        self.assertEqual(write_access_note(self.sources, self.note_path), 0)
        self.assertFalse(self.note_path.exists())


class CheckCatalogTests(ReportsTestCase):
    def test_seed_checks_are_enabled_and_templates_resolve(self):
        ids = {c["id"] for c in self.checks.list(only_enabled=True)}
        self.assertIn("negative_stock", ids)
        check = self.checks.get("negative_stock")
        self.assertEqual(required_roles(check["params"]), {"satinalma", "stokHareket"})
        filled = fill_template(check["params"], project="LIBYA SAHAT",
                               sources={"satinalma": "p", "stokHareket": "s"})
        self.assertEqual([s["spreadsheetId"] for s in filled["sources"]], ["p", "s"])
        self.assertEqual(filled["sources"][1]["signRules"][0]["equals"], "LIBYA SAHAT")

    def test_ai_proposal_is_disabled_and_cannot_overwrite(self):
        proposal = {
            "id": "unapproved_invoices", "title": "Faturasız teslimat", "description": "Fatura tarihi boş",
            "action": "sheet_table_query", "params": {"spreadsheetId": "{role:satinalma}", "sheetName": "Data_Proc"},
            "rule": {"type": "count_gt", "threshold": 0},
        }
        saved = self.checks.save(proposal, origin="ai", enabled=False)
        self.assertFalse(saved["enabled"])
        with self.assertRaises(ValueError):
            self.checks.save({**proposal, "id": "negative_stock"}, origin="ai", enabled=False)
        with self.assertRaises(ValueError):
            self.checks.save({**proposal, "id": "x_no_role", "params": {"spreadsheetId": "abc"}}, origin="admin")

    def test_admin_edit_survives_reseed_and_bumps_version(self):
        check = self.checks.get("pending_material_requests")
        edited = self.checks.save({**check, "params": {**check["params"], "limit": 10}}, origin="admin")
        self.assertEqual(edited["version"], check["version"] + 1)
        ReportCheckStore(self.checks.db_path)  # yeniden tohumlama admin düzenlemesini ezmez
        self.assertEqual(self.checks.get("pending_material_requests")["params"]["limit"], 10)

    def test_evaluate_gap_and_delta(self):
        check = self.checks.get("overtime_entry_gap")
        finding = evaluate(check, {"lastFilledDate": "2026-12-16"}, today=date(2026, 12, 21))
        self.assertEqual((finding["count"], finding["anomaly"]), (4, True))
        query = self.checks.get("pending_material_requests")
        old = evaluate(query, {"matchedRows": 1, "rows": [{"row": 4, "values": ["T-1"]}]})
        new = evaluate(query, {"matchedRows": 2, "rows": [{"row": 4, "values": ["T-1"]}, {"row": 9, "values": ["T-7"]}]})
        change = delta({"count": old["count"], "keys": old["keys"]}, new)
        self.assertEqual((change["newKeys"], change["worsened"]), (["T-7"], True))
        self.assertFalse(delta({"count": 2, "keys": new["keys"]}, new)["worsened"])


class AuditSessionTests(ReportsTestCase):
    def results(self, pending_rows):
        return {
            "sheet_table_query": lambda p: (
                {"matchedRows": len(pending_rows), "rows": pending_rows, "lastDataRow": 40}
                if p.get("sheetName") == "Onay_listesi" else {"matchedRows": 0, "rows": [], "lastDataRow": 12}
            ),
            "sheet_table_match": {"count": 0, "items": []},
            "sheet_table_balance": {"count": 1, "items": [{"key": "Çimento", "net": -8, "positive": 12, "negative": -20}]},
            "sheet_matrix_summary": {"lastFilledDate": date.today().isoformat()},
        }

    def run_session(self, gas, reminders):
        self.registry.register_sheet(IDS["registry"], "Projects", "Kayıt defteri", business_unit=REGISTRY_UNIT)
        with patch.object(audit_session, "find_contact_for_interests",
                          return_value={"status": "resolved", "matched": True,
                                        "contact": {"email": "depo@dafneconstruction.com"}}):
            return asyncio.run(run_audit_session(gas, self.registry, self.knowledge, reminders,
                                                 sources=self.sources, checks=self.checks))

    def test_first_run_alerts_admin_then_unchanged_run_is_silent(self):
        reminders = SimpleNamespace(items=[])
        reminders.enqueue = lambda *args: reminders.items.append(args)
        rows = [{"row": 4, "values": ["T-1", "2026-12-01"], "link": "https://x"}]
        first = self.run_session(FakeGas(self.results(rows)), reminders)
        self.assertEqual(first["alerts"], 2)  # bekleyen talep + negatif stok
        self.assertEqual(first["mailsQueued"], 1)  # kişi bildirimi kapalı: yalnızca admin özeti
        run_at, key, recipient, subject, body = reminders.items[0]
        self.assertEqual(recipient, "yusufakcakaya@dafneconstruction.com")
        self.assertIn("Çimento", body)
        self.assertIn("T-1", body)
        cursor = self.knowledge.list_notes(subject_id="project:LIBYA SAHAT", kind="cursor:new_cash_movements")
        self.assertEqual(cursor[0]["payload"]["row"], 12)

        second = self.run_session(FakeGas(self.results(rows)), reminders)
        self.assertEqual((second["alerts"], second["mailsQueued"]), (0, 0))
        lines = audit_fact_lines(self.knowledge)
        self.assertTrue(any("Onay bekleyen" in line and "ANOMALİ" in line for line in lines))

    def test_notify_contacts_is_only_a_suggestion_in_admin_digest(self):
        # Kök 07: tahmini ilgiliye gönderim yok; öneri admin özetine yazılır, alıcılar abonelikten gelir.
        self.checks.set_flags("negative_stock", notify_contacts=True)
        reminders = SimpleNamespace(items=[])
        reminders.enqueue = lambda *args: reminders.items.append(args)
        self.run_session(FakeGas(self.results([])), reminders)
        recipients = sorted(item[2] for item in reminders.items)
        self.assertEqual(recipients, ["yusufakcakaya@dafneconstruction.com"])
        self.assertIn("depo@dafneconstruction.com (abone değil; öneri)", reminders.items[0][4])

    def test_subscriber_gets_one_digest(self):
        from nora.modules.notifications.subscriptions import SubscriptionStore
        SubscriptionStore(self.registry.db_path).subscribe("ali@dafneconstruction.com", "negative_stock")
        reminders = SimpleNamespace(items=[])
        reminders.enqueue = lambda *args: reminders.items.append(args)
        self.run_session(FakeGas(self.results([])), reminders)
        recipients = sorted(item[2] for item in reminders.items)
        self.assertEqual(recipients, ["ali@dafneconstruction.com", "yusufakcakaya@dafneconstruction.com"])

    def test_chat_check_run_does_not_touch_memory(self):
        self.sync(FakeGas())
        gas = FakeGas(self.results([{"row": 4, "values": ["T-1"]}]))
        result = asyncio.run(handle_report_tool(
            "report_run_check", {"checkId": "pending_material_requests", "project": "Libya Shahat"},
            gas=gas, sources=self.sources, checks=self.checks, knowledge=self.knowledge,
        ))
        self.assertEqual(result["results"][0]["count"], 1)
        self.assertEqual(self.knowledge.list_notes(subject_id="project:LIBYA SAHAT"), [])

    def test_query_tool_resolves_project_role_and_reports_unknown(self):
        self.sync(FakeGas())
        gas = FakeGas({"sheet_table_query": {"matchedRows": 3}})
        result = asyncio.run(handle_report_tool(
            "report_table_query", {"project": "LIBYA SAHAT", "role": "satinalma", "sheetName": "Data_Proc"},
            gas=gas, sources=self.sources, checks=self.checks, knowledge=self.knowledge,
        ))
        self.assertEqual(result, {"matchedRows": 3})
        self.assertEqual(gas.calls[-1][1], {"sheetName": "Data_Proc", "spreadsheetId": IDS["proc"]})
        missing = asyncio.run(handle_report_tool(
            "report_table_query", {"project": "LIBYA SAHAT", "role": "izin", "sheetName": "İzinler"},
            gas=gas, sources=self.sources, checks=self.checks, knowledge=self.knowledge,
        ))
        self.assertIn("erişilemiyor", missing["error"])


class FakeResponse:
    status_code = 200

    def __init__(self, payload):
        self.payload = payload
        self.text = json.dumps(payload)

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


class FakeAsyncClient:
    def __init__(self):
        self.request = None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def post(self, url, *, json):
        self.request = json
        return FakeResponse({"version": 1, "requestId": json["requestId"], "status": "ok", "body": {}, "error": None})


class MultiSourceAllowlistTests(ReportsTestCase):
    def call(self, params):
        client = FakeAsyncClient()
        with (
            patch("nora.adapters.google_apps_script.mcp_bridge.GAS_WEBAPP_URL", "https://gas.example/exec"),
            patch("nora.adapters.google_apps_script.mcp_bridge.GAS_SECRET_KEY", "secret"),
            patch("nora.adapters.google_apps_script.mcp_bridge.GAS_LOG_SECRET_KEY", ""),
            patch("nora.adapters.google_apps_script.mcp_bridge.httpx.AsyncClient", return_value=client),
            patch("nora.adapters.google_apps_script.mcp_bridge.AdminRegistryStore", return_value=self.registry),
        ):
            store = OperationEventStore(Path(self.temporary.name) / "ops.sqlite3")
            asyncio.run(GasClient(store).call("sheet_table_match", params))
        return client.request

    def test_match_requires_every_nested_source_registered(self):
        self.registry.register_sheet(IDS["proc"], "Satın alma", "Test")
        params = {"left": {"spreadsheetId": IDS["proc"]}, "right": {"spreadsheetId": IDS["kasa"]}}
        with self.assertRaises(ValueError):
            self.call(params)
        self.registry.register_sheet(IDS["kasa"], "Kasa", "Test")
        request = self.call(params)
        self.assertEqual(request["action"], "sheets.table.match")
        self.assertEqual(request["params"]["approvedSpreadsheetIds"], sorted([IDS["proc"], IDS["kasa"]]))


if __name__ == "__main__":
    unittest.main()


class AuditMailTableTests(unittest.TestCase):
    def test_today_placeholder_and_future_invoice_seed(self):
        filled = fill_template(
            {"filters": [{"column": "FATURA TARİHİ", "op": "gt", "value": "{today}"}]},
            project="P", sources={}, today=date(2026, 12, 22),
        )
        self.assertEqual(filled["filters"][0]["value"], "2026-12-22")
        self.assertEqual(
            fill_template("{today-30}", project="P", sources={}, today=date(2026, 12, 22)), "2026-11-22")
        with tempfile.TemporaryDirectory() as temporary:
            check = ReportCheckStore(Path(temporary) / "db.sqlite3").get("future_dated_invoices")
        self.assertTrue(check["enabled"])
        self.assertEqual(required_roles(check), {"satinalma"})

    def test_alert_markdown_is_a_headed_table_with_links_and_new_marks(self):
        alert = {
            "project": "LIBYA", "title": "Eksik/fazla teslimat", "count": 12,
            "delta": {"previousCount": 11, "newKeys": ["P-3 | Kum | Acme"]},
            "extra": {"columns": ["TALEP NO", "ENVANTER", "FİRMA", "TALEP"]},
            "top": [
                {"row": 4, "values": ["P-3", "Kum", "Acme", 8], "link": "https://docs.google.com/x#gid=1&range=B4"},
                {"row": 5, "values": ["P-1", "DAFNE | PERSONEL", "Beta", 2]},
            ],
        }
        markdown = audit_session._alert_markdown([alert])
        self.assertIn("| TALEP NO | ENVANTER | FİRMA | TALEP | Hücre | Durum |", markdown)
        self.assertIn("| P-3 | Kum | Acme | 8 | [aç](https://docs.google.com/x#gid=1&range=B4) | yeni |", markdown)
        self.assertIn("DAFNE / PERSONEL", markdown)  # hücredeki '|' tabloyu bölmez
        self.assertIn("_İlk 2 satır gösterildi._", markdown)
        balance = dict(alert, top=[{"key": "Çimento", "net": -8.0, "positive": 2.0, "negative": 10.0}],
                       delta={"previousCount": None, "newKeys": ["Çimento"]})
        self.assertIn("| Çimento | -8 | 2 | 10 | yeni |", audit_session._alert_markdown([balance]))


class SourceAccessStatusTests(ReportsTestCase):
    def test_lists_waiting_sources_hides_ids_from_public_and_live_checks_only_for_admin(self):
        from nora.modules.reports.access_status import source_access_status

        self.sync(FakeGas())
        gas = FakeGas({"sheet_access_check": lambda p: [
            {"spreadsheetId": sid, "accessible": sid != IDS["closed"], "errorKind": None} for sid in p["spreadsheetIds"]
        ]})
        admin = asyncio.run(source_access_status(gas=gas, registry=self.registry, sources=self.sources,
                                                 admin=True, live=True))
        public = asyncio.run(source_access_status(gas=gas, registry=self.registry, sources=self.sources,
                                                  admin=False, live=True))

        waiting = admin["projectSourcesWaitingForAccess"]
        self.assertEqual([(w["project"], w["spreadsheetId"]) for w in waiting], [("LIBYA SAHAT", IDS["closed"])])
        self.assertIn(IDS["closed"], [c["spreadsheetId"] for c in admin["liveCheck"]])
        self.assertEqual(len([a for a, _ in gas.calls if a == "sheet_access_check"]), 1)  # public canlı çağırmaz
        self.assertNotIn(IDS["closed"], json.dumps(public))
        self.assertIn("yöneticiye", public["liveCheck"])
        self.assertEqual(public["projectSourcesWaitingForAccess"][0]["project"], "LIBYA SAHAT")
