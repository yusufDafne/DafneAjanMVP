import asyncio
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, PropertyMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server" / "src"))

from fastapi.testclient import TestClient

import nora.api.app as main
from nora.modules.administration.admin_registry import AdminRegistryStore
from nora.modules.conversations.agent_engine import AgentEngine
from nora.modules.conversations.conversation_store import ConversationStore
from nora.modules.conversations.table_briefings import (
    BRIEFING_PROMPT,
    TOPICS,
    TableBriefingStore,
    briefing_declarations,
    export_markdown,
    handle_briefing_tool,
    welcome_payload,
)

STOCK_ID = "abcdefghijklmnopqrstuvwx1234567890"
CASH_ID = "zyxwvutsrqponmlkjihgfedcba0987654321"


def make_stores(temp_dir):
    registry = AdminRegistryStore(Path(temp_dir) / "registry.sqlite3")
    registry.register_sheet(
        STOCK_ID, "WHOUSE_STOCKS", "Depo stokları", tabs=[
            {"name": "db_stock_track", "rows": 12455, "columns": 15},
            {"name": "Depo Özet", "rows": 3193, "columns": 12},
        ],
    )
    registry.register_sheet(CASH_ID, "KASA_LBY_SHAHAT", "Proje kasası", tabs=[
        {"name": "Data_Cash", "rows": 9690, "columns": 19},
    ])
    return registry, TableBriefingStore(Path(temp_dir) / "briefings.sqlite3")


def call(tool, args, registry, store, *, email_mode=False):
    return handle_briefing_tool(
        tool, args, store=store, registry=registry,
        session_id="s1", memory_key="ip-sha256:abc", email_mode=email_mode,
    )


class StoreAndToolTests(unittest.TestCase):
    def test_record_resolves_registered_table_and_reports_missing_topics(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            registry, store = make_stores(temp_dir)
            result = call("record_table_briefing", {
                "table": "whouse_stocks", "tab": "db_stock_track", "topic": "purpose",
                "text": "Depo giriş-çıkış hareketleri burada tutulur.", "reporter": "Ayşe, Depo",
            }, registry, store)

            self.assertEqual(result["status"], "saved")
            self.assertTrue(result["registered"])
            self.assertEqual(result["table"], "WHOUSE_STOCKS")
            self.assertEqual(result["tabs"], ["db_stock_track", "Depo Özet"])
            self.assertEqual(result["covered"], {"purpose": 1})
            self.assertNotIn("purpose", result["missingTopics"])
            self.assertIn("primary_tabs", result["missingTopics"])
            row = store.list()[0]
            self.assertEqual(row["spreadsheet_id"], STOCK_ID)
            self.assertEqual(row["reporter"], "Ayşe, Depo")
            self.assertEqual(row["reporter_key"], "ip-sha256:abc")

    def test_unregistered_table_is_still_recorded_by_label(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            registry, store = make_stores(temp_dir)
            first = call("record_table_briefing", {
                "table": "Şantiye Listesi", "topic": "usage", "text": "Haftalık güncellenir.",
            }, registry, store)
            second = call("table_briefing_status", {"table": "şantiye listesi"}, registry, store)

            self.assertFalse(first["registered"])
            self.assertIsNone(store.list()[0]["spreadsheet_id"])
            self.assertEqual(second["covered"], {"usage": 1})
            self.assertIn("WHOUSE_STOCKS", second["registeredTables"])

    def test_ambiguous_partial_and_invalid_input_never_write(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            registry, store = make_stores(temp_dir)
            registry.register_sheet(
                "qwertyuiopasdfghjklzxcvbnm1234", "WHOUSE_STOCKS_ESKI", "Eski depo", tabs=[],
            )
            ambiguous = call("table_briefing_status", {"table": "stocks"}, registry, store)
            bad_topic = call("record_table_briefing", {
                "table": "KASA_LBY_SHAHAT", "topic": "yanlis", "text": "x",
            }, registry, store)
            empty = call("record_table_briefing", {
                "table": "KASA_LBY_SHAHAT", "topic": "purpose", "text": "  ",
            }, registry, store)

            self.assertEqual(sorted(ambiguous["candidates"]), ["WHOUSE_STOCKS", "WHOUSE_STOCKS_ESKI"])
            self.assertIn("error", bad_topic)
            self.assertIn("error", empty)
            self.assertEqual(store.list(), [])

    def test_email_mode_is_refused_and_long_text_is_bounded(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            registry, store = make_stores(temp_dir)
            refused = call("record_table_briefing", {
                "table": "KASA_LBY_SHAHAT", "topic": "purpose", "text": "x",
            }, registry, store, email_mode=True)
            call("record_table_briefing", {
                "table": "KASA_LBY_SHAHAT", "topic": "purpose", "text": "a" * 5000,
            }, registry, store)

            self.assertIn("error", refused)
            self.assertEqual(len(store.list()), 1)
            self.assertEqual(len(store.list()[0]["text"]), 1500)

    def test_welcome_lists_least_briefed_tables_first_without_ids(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            registry, store = make_stores(temp_dir)
            call("record_table_briefing", {
                "table": "WHOUSE_STOCKS", "topic": "purpose", "text": "Depo.",
            }, registry, store)
            payload = welcome_payload(registry, store)

            self.assertEqual([t["name"] for t in payload["tables"]], ["KASA_LBY_SHAHAT", "WHOUSE_STOCKS"])
            self.assertEqual(payload["tables"][1]["briefings"], 1)
            self.assertTrue(payload["directives"])
            self.assertNotIn(STOCK_ID, str(payload))

    def test_export_groups_by_table_and_topic_and_lists_gaps(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            registry, store = make_stores(temp_dir)
            self.assertIn("Henüz kayıt yok", export_markdown(store, registry))
            registry.update_sheet_info(STOCK_ID, "Depo stokları", "Depo", "Şenol Tepe", "senoltepe@dafneconstruction.com")
            call("record_table_briefing", {
                "table": "WHOUSE_STOCKS", "tab": "Depo Özet", "topic": "exceptions",
                "text": "Ocak'ta sayım nedeniyle hareket yok.\nİkinci satır.", "reporter": "Ayşe",
            }, registry, store)
            text = export_markdown(store, registry)

            self.assertIn("## WHOUSE_STOCKS", text)
            self.assertIn(f"ID {STOCK_ID}", text)
            self.assertIn("Sorumlu (kayıt defteri): Şenol Tepe", text)
            self.assertIn("### İstisnalar", text)
            self.assertIn("- [Depo Özet] Ocak'ta sayım nedeniyle hareket yok.\n  İkinci satır. — Ayşe,", text)
            self.assertIn("Anlatılmamış konular: Birincil sayfalar", text)
            self.assertNotIn("### Birincil sayfalar", text)

    def test_declarations_and_prompt_cover_every_topic(self):
        from nora.adapters.claude.messages import types

        record = next(d for d in briefing_declarations(types) if d.name == "record_table_briefing")
        self.assertEqual(list(record.parameters["properties"]["topic"]["enum"]), list(TOPICS))
        for phrase in ("record_table_briefing", "table_briefing_status", "missingTopics",
                       "birincil", "istisna", "çalışma prensibi"):
            self.assertIn(phrase, BRIEFING_PROMPT)


class BriefingAgentTests(unittest.TestCase):
    def make_agent(self, temp_dir):
        agent = AgentEngine()
        agent.api_key = "test-key"
        agent.audit = Mock()
        agent.admin_registry, agent.table_briefings = make_stores(temp_dir)
        agent.conversation_store = ConversationStore(Path(temp_dir) / "conversation.sqlite3")
        return agent

    @staticmethod
    def tool_response(name, args):
        call_part = SimpleNamespace(name=name, args=args)
        return SimpleNamespace(candidates=[SimpleNamespace(
            content=SimpleNamespace(parts=[SimpleNamespace(function_call=call_part)])
        )])

    @staticmethod
    def text_response(text):
        return SimpleNamespace(candidates=[SimpleNamespace(content=SimpleNamespace(
            parts=[SimpleNamespace(text=text, function_call=None)]
        ))])

    def run_chat(self, agent, message, *, public_user=True):
        with patch.object(
            type(agent.model_router), "has_enabled_models",
            new_callable=PropertyMock, return_value=True,
        ):
            return asyncio.run(agent.chat(
                message, "briefing-session", memory_key="ip-sha256:xyz", public_user=public_user,
            ))

    def test_model_records_statement_and_the_ordinary_user_can_use_the_tools(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            agent = self.make_agent(temp_dir)
            agent._generate_content = Mock(side_effect=[
                self.tool_response("table_briefing_status", {"table": "KASA_LBY_SHAHAT"}),
                self.tool_response("record_table_briefing", {
                    "table": "KASA_LBY_SHAHAT", "tab": "Data_Cash", "topic": "primary_tabs",
                    "text": "En çok Data_Cash kullanılıyor.",
                }),
                self.text_response("Kaydettim. Bu sayfa ne işe yarıyor?"),
            ])
            result = self.run_chat(agent, "KASA_LBY_SHAHAT tablosunu tanıtmak istiyorum")

            rows = agent.table_briefings.list()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["spreadsheet_id"], CASH_ID)
            self.assertEqual(rows[0]["reporter_key"], "ip-sha256:xyz")
            self.assertEqual(rows[0]["session_id"], "briefing-session")
            self.assertIn("Kaydettim", result["answer"])
            self.assertEqual(agent._generate_content.call_count, 3)

    def test_finding_the_source_first_does_not_trigger_the_data_read_nudge(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            agent = self.make_agent(temp_dir)
            agent._generate_content = Mock(side_effect=[
                self.tool_response("find_registered_sources", {"query": "WHOUSE_STOCKS"}),
                self.tool_response("table_briefing_status", {"table": "WHOUSE_STOCKS"}),
                self.text_response("Hangi sayfaları en çok kullanıyorsunuz?"),
            ])
            result = self.run_chat(agent, "WHOUSE_STOCKS tablosunu tanıtmak istiyorum")

            self.assertEqual(agent._generate_content.call_count, 3)
            self.assertNotIn("no_data_read_retry", str(agent.last_trace))
            self.assertIn("sayfaları", result["answer"])

    def test_empty_source_search_does_not_trigger_the_data_read_nudge(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            agent = self.make_agent(temp_dir)
            agent._generate_content = Mock(side_effect=[
                self.tool_response("find_registered_sources", {"query": "erişimzzz"}),
                self.text_response("Bu adla kayıtlı kaynak bulamadım."),
            ])
            result = self.run_chat(agent, "erişemediğin e tablo var mı kontrol et")

            self.assertEqual(agent._generate_content.call_count, 2)
            self.assertNotIn("no_data_read_retry", str(agent.last_trace))
            self.assertIn("bulamadım", result["answer"])
            # Tur sinyali gece döngüsü için kaydedilir (ajanın kendi veritabanına).
            from nora.modules.conversations.turn_signals import TurnSignalStore
            health = TurnSignalStore(agent.admin_registry.db_path).summary(0)
            self.assertEqual(health["counts"].get("empty_source_search"), 1)

    def test_answer_echoing_the_control_message_falls_back_to_the_draft(self):
        # 2026-12-23 canlı vaka: model dürtmeyi kullanıcı talimatı sanıp "beklentilerinizi netleştirdiğiniz için" dedi.
        echo = (
            "Anladım. Soru bir veri değeri, tarih, kayıt veya toplam istiyorsa sonucu sonra "
            "iletmeyi vaat etmeden report_table_query, sheet_get_date_summary gibi araçlarla "
            "veriyi okuyup hesaplanmış sonucu yazacağım; okuyamıyorsam nedenini açıkça söyleyeceğim."
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            agent = self.make_agent(temp_dir)
            agent._generate_content = Mock(side_effect=[
                self.tool_response("find_registered_sources", {"query": "WHOUSE_STOCKS"}),
                self.text_response("WHOUSE_STOCKS depo stok kaynağıdır."),
                self.text_response(echo),
            ])
            result = self.run_chat(agent, "WHOUSE_STOCKS ne işe yarar?")

            control = agent._generate_content.call_args_list[2].args[1][-1].parts[0].text
            self.assertTrue(control.startswith("[Otomatik sistem kontrolü"))
            self.assertIn('Kullanıcının sorusu: "WHOUSE_STOCKS ne işe yarar?"', control)
            self.assertIn("control_echo", str(agent.last_trace))
            self.assertEqual(result["answer"].split("\n\n⚠️")[0], "WHOUSE_STOCKS depo stok kaynağıdır.")

    def test_values_invented_without_a_tool_call_are_nudged_then_flagged(self):
        # 2026-12-22 canlı vaka: araç çağrılmadan "data_interim'i inceledim" + uydurma tarih/tutar.
        invented = "Son hakediş 15.12.2026 tarihinde, 450.000 TL."
        with tempfile.TemporaryDirectory() as temp_dir:
            agent = self.make_agent(temp_dir)
            agent._generate_content = Mock(side_effect=[
                self.text_response(invented), self.text_response(invented),
            ])
            result = self.run_chat(agent, "bu ay en son kimin hakedişini yapmışız?")

            self.assertEqual(agent._generate_content.call_count, 2)
            self.assertIn("ungrounded_values_retry", str(agent.last_trace))
            self.assertIn("Doğrulanmadı", result["answer"])
            self.assertIn("450.000", result["answer"].split("Doğrulanmadı")[1])

    def test_answer_check_runs_only_on_risky_turns(self):
        with tempfile.TemporaryDirectory() as temp_dir, patch.dict(os.environ, {"NORA_ANSWER_CHECK": "on"}):
            agent = self.make_agent(temp_dir)
            agent._generate_content = Mock(side_effect=[self.text_response("Merhaba, nasıl yardımcı olabilirim?")])
            self.run_chat(agent, "merhaba")
            self.assertEqual(agent._generate_content.call_count, 1)

    def test_shadow_answer_check_only_records_and_sends_no_cell_values(self):
        from nora.modules.conversations import answer_check
        trace = [{"step": "tool_result", "tool": "report_table_query", "error": False, "truncated": True}]
        payload = json.loads(answer_check.request_payload("en son ödeme?", "MUSTAQBEL", trace))
        self.assertEqual(payload["tools"], [{"tool": "report_table_query", "truncated": True, "ok": True}])
        self.assertFalse(payload["recoveredAfterError"])
        # 2026-12-25: ilk çağrı hata, sonraki başarılı → doğrulayıcı toparlanmayı görür
        recovered = [{"step": "tool_result", "tool": "report_table_query", "error": True},
                     {"step": "tool_result", "tool": "report_composite_query"}]
        payload = json.loads(answer_check.request_payload("dolar bakiyesi?", "40.875 USD", recovered))
        self.assertEqual(payload["tools"], [{"tool": "report_table_query", "error": True},
                                            {"tool": "report_composite_query", "ok": True}])
        self.assertTrue(payload["recoveredAfterError"])
        self.assertTrue(answer_check.is_risky(trace, nudged=False))
        self.assertFalse(answer_check.is_risky([{"step": "tool_result", "tool": "x"}], nudged=False))
        self.assertEqual(answer_check.parse_verdict('{"answersQuestion": false, "issue": "' + "x" * 300 + '"}')["issue"],
                         "x" * 160)
        self.assertIsNone(answer_check.parse_verdict("not json"))

    def test_failed_answer_check_corrects_once_or_warns(self):
        verdict = {"answersQuestion": False, "issue": "hakediş yerine mesai anlatıldı"}
        with tempfile.TemporaryDirectory() as temp_dir:
            for mode in ("on", "shadow"):
                with self.subTest(mode=mode), patch.dict(os.environ, {"NORA_ANSWER_CHECK": mode}):
                    agent = self.make_agent(temp_dir)
                    agent._generate_content = Mock(side_effect=[
                        self.tool_response("unknown_tool_for_test", {}),  # araç hatası → riskli tur
                        self.text_response("Mesai puantajında kişi var."),
                        SimpleNamespace(text=json.dumps(verdict), candidates=[]),
                        self.text_response("Bu ay hakediş kaydı görünmüyor."),
                    ])
                    result = self.run_chat(agent, "bu ay en son kimin hakedişini yapmışız?")
                    trace = str(agent.last_trace)
                    if mode == "on":
                        self.assertIn("answer_check_failed", trace)
                        control = agent._generate_content.call_args_list[3].args[1][-1].parts[0].text
                        self.assertIn("hakediş yerine mesai anlatıldı", control)
                        self.assertEqual(result["answer"], "Bu ay hakediş kaydı görünmüyor.")
                    else:
                        self.assertIn("answer_check_shadow", trace)
                        self.assertEqual(agent._generate_content.call_count, 3)
                        self.assertEqual(result["answer"], "Mesai puantajında kişi var.")

    def test_flagged_turn_escalates_to_the_complex_cell_model_when_enabled(self):
        invented = "Son hakediş 15.12.2026 tarihinde."
        for enabled, expected in ((True, "gemini-3.8-flash"), (False, None)):
            with self.subTest(enabled=enabled), tempfile.TemporaryDirectory() as temp_dir:
                agent = self.make_agent(temp_dir)
                agent.model_router.escalation_model = Mock(
                    side_effect=lambda current: expected if expected != current else None)
                agent._generate_content = Mock(side_effect=[
                    self.text_response(invented), self.text_response("Bu ay hakediş kaydını okuyamadım."),
                ])
                self.run_chat(agent, "bu ay en son kimin hakedişini yapmışız?")

                retry_model = agent._generate_content.call_args_list[1].kwargs.get("model_name")
                escalations = [s for s in agent.last_trace if s.get("step") == "model_escalated"]
                if enabled:
                    self.assertEqual(retry_model, "gemini-3.8-flash")
                    self.assertEqual(escalations[0]["reason"], "ungrounded_values_retry")
                else:
                    self.assertNotEqual(retry_model, "gemini-3.8-flash")
                    self.assertEqual(escalations, [])

    def test_statement_text_is_redacted_in_trace(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            agent = self.make_agent(temp_dir)
            agent._generate_content = Mock(side_effect=[
                self.tool_response("record_table_briefing", {
                    "table": "WHOUSE_STOCKS", "topic": "purpose", "text": "GİZLİ-CÜMLE",
                }),
                self.text_response("Kaydettim."),
            ])
            self.run_chat(agent, "anlatayım")

            self.assertNotIn("GİZLİ-CÜMLE", str(agent.last_trace))
            self.assertEqual(agent.table_briefings.list()[0]["text"], "GİZLİ-CÜMLE")


class BriefingApiTests(unittest.TestCase):
    def client_for(self, address):
        return TestClient(main.app, client=(address, 50000))

    def test_welcome_is_public_and_admin_exports_are_not(self):
        services = main.app.state.services
        with tempfile.TemporaryDirectory() as temp_dir:
            registry, store = make_stores(temp_dir)
            with (
                patch.object(services.agent, "admin_registry", registry),
                patch.object(services.agent, "table_briefings", store),
            ):
                call("record_table_briefing", {
                    "table": "WHOUSE_STOCKS", "topic": "purpose", "text": "Depo hareketleri.",
                }, registry, store)
                user = self.client_for("192.168.1.55")
                admin = self.client_for("192.168.1.54")

                welcome = user.get("/api/v1/briefing/welcome")
                self.assertEqual(welcome.status_code, 200)
                self.assertEqual(welcome.json()["tables"][0]["name"], "KASA_LBY_SHAHAT")
                self.assertNotIn(STOCK_ID, welcome.text)
                # Örnek sorular herkese; yönetici grubu ve ipuçları yalnızca admin'e.
                user_groups = [g["title"] for g in welcome.json()["suggestions"]]
                admin_welcome = admin.get("/api/v1/briefing/welcome").json()
                self.assertIn("Veri soruları", user_groups)
                self.assertNotIn("Yönetici", user_groups)
                self.assertNotIn("replay_chat_regressions", welcome.text)
                self.assertIn("Yönetici", [g["title"] for g in admin_welcome["suggestions"]])
                self.assertTrue(any("replay_chat_regressions" in tip for tip in admin_welcome["tips"]))

                for path in ("/api/v1/admin/briefings", "/api/v1/admin/briefings/export"):
                    self.assertEqual(user.get(path).status_code, 403)

                listing = admin.get(f"/api/v1/admin/briefings?spreadsheetId={STOCK_ID}")
                self.assertEqual(listing.status_code, 200)
                self.assertEqual(listing.json()["briefings"][0]["text"], "Depo hareketleri.")
                export = admin.get("/api/v1/admin/briefings/export")
                self.assertEqual(export.status_code, 200)
                self.assertTrue(export.headers["content-type"].startswith("text/plain"))
                self.assertIn("## WHOUSE_STOCKS", export.text)


if __name__ == "__main__":
    unittest.main()
