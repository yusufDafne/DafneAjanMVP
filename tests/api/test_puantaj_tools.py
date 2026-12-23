import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, PropertyMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server" / "src"))

from nora.modules.administration.admin_registry import AdminRegistryStore
from nora.modules.conversations.agent_engine import AgentEngine, blocked_matrix_read
from nora.modules.conversations.conversation_store import ConversationStore
from nora.modules.conversations.puantaj_tools import render_puantaj_answer

SPREADSHEET_ID = "abcdefghijklmnopqrstuvwx1234567890"
AGGREGATE_RESULT = {
    "measure": "overtime_hours",
    "sheetName": "Mesai_Puantaj",
    "periodResolved": {
        "from": "2026-11-01",
        "to": "2026-11-30",
        "dataThroughDate": "2026-12-02",
        "asOfDate": "2026-12-07",
    },
    "filtersApplied": {},
    "codes": [],
    "groupBy": "person",
    "metric": "sum",
    "totals": {"sum": 3307.5, "cells": 900, "people": 120},
    "groupCount": 120,
    "topTieCount": 1,
    "rows": [
        {"key": "Adam Osman Yousif Abdelsalam", "dfn": "DFN-9", "sum": 118, "cells": 27},
        {"key": "Mohammed Badr Mohammed Alsabr", "dfn": "DFN-8", "sum": 95, "cells": 28},
    ],
    "ignoredTextCells": 0,
    "warnings": [],
}


class PuantajRenderTests(unittest.TestCase):
    def test_person_ranking_is_rendered_from_the_result_only(self):
        text = render_puantaj_answer("puantaj_aggregate", AGGREGATE_RESULT)

        self.assertIn("01.11.2026 – 30.11.2026", text)
        self.assertIn("1. Adam Osman Yousif Abdelsalam (DFN-9): 118 saat (27 gün)", text)
        self.assertIn("Toplam: 3.307,5 saat, 120 kişi, 900 gün kaydı.", text)

    def test_empty_ambiguous_and_error_results(self):
        empty = {**AGGREGATE_RESULT, "rows": [], "warnings": ["Bu dönemde dolu gün yok."]}
        self.assertIn("kayıt bulunamadı", render_puantaj_answer("puantaj_aggregate", empty))
        self.assertIn("Not: Bu dönemde dolu gün yok.", render_puantaj_answer("puantaj_aggregate", empty))
        ambiguous = {"status": "ambiguous", "candidates": [{"name": "Ali Veli", "dfn": "DFN-1"}]}
        self.assertIn("- Ali Veli (DFN-1)", render_puantaj_answer("puantaj_person", ambiguous))
        self.assertIsNone(render_puantaj_answer("puantaj_aggregate", {"error": "x"}))
        self.assertIsNone(render_puantaj_answer("puantaj_describe", {"measures": []}))

    def test_wide_matrix_reads_are_blocked_but_header_peeks_pass(self):
        self.assertTrue(blocked_matrix_read({"sheetName": "Mesai_Puantaj", "rangeA1": "A1:HZ350"}))
        self.assertTrue(blocked_matrix_read({"sheetName": "IdariKadro", "rangeA1": "C:C"}))
        self.assertFalse(blocked_matrix_read({"sheetName": "Mesai_Puantaj", "rangeA1": "A1:L1"}))
        self.assertFalse(blocked_matrix_read({"sheetName": "PUANTAJ", "rangeA1": "A1:R5000"}))


class PuantajAgentTests(unittest.TestCase):
    def make_agent(self, temp_dir, *, name="Puantaj ana veri", description="Güncel puantaj kaynağı"):
        agent = AgentEngine()
        agent.api_key = "test-key"
        agent.audit = Mock()
        agent.admin_registry = AdminRegistryStore(Path(temp_dir) / "admin_registry.sqlite3")
        agent.admin_registry.register_sheet(
            SPREADSHEET_ID, name, description, business_unit="Puantaj",
            tabs=[{"name": "Mesai_Puantaj", "rows": 342, "columns": 234}],
        )
        agent.conversation_store = ConversationStore(Path(temp_dir) / "conversation.sqlite3")
        return agent

    def tool_response(self, name, args):
        call = SimpleNamespace(name=name, args=args)
        return SimpleNamespace(candidates=[SimpleNamespace(
            content=SimpleNamespace(parts=[SimpleNamespace(function_call=call)])
        )])

    def run_chat(self, agent, message="kasımda en çok mesai kim?"):
        with patch.object(
            type(agent.model_router), "has_enabled_models",
            new_callable=PropertyMock, return_value=True,
        ):
            return asyncio.run(agent.chat(message, "puantaj-session", admin_user=True))

    def text_response(self, text):
        return SimpleNamespace(candidates=[SimpleNamespace(content=SimpleNamespace(
            parts=[SimpleNamespace(text=text, function_call=None)]
        ))])

    def test_final_answer_is_the_template_not_the_models_text(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            agent = self.make_agent(temp_dir)
            args = {"measure": "overtime_hours", "period": "month:2026-11", "groupBy": "person"}
            agent._generate_content = Mock(side_effect=[
                self.tool_response("puantaj_aggregate", args),
                self.text_response("Tamam, en çok mesai Zahid Zaim 112 saat."),
            ])
            with patch(
                "nora.modules.conversations.agent_engine.gas.call",
                new_callable=AsyncMock, return_value=AGGREGATE_RESULT,
            ) as gas_call:
                result = self.run_chat(agent)

        gas_call.assert_awaited_once_with(
            "sheet_attendance_aggregate",
            {**args, "spreadsheetId": SPREADSHEET_ID, "approvedSpreadsheetIds": [SPREADSHEET_ID]},
        )
        self.assertIn("Adam Osman Yousif Abdelsalam (DFN-9): 118 saat", result["answer"])
        self.assertNotIn("Zahid Zaim", result["answer"])

    def test_number_free_model_comment_follows_the_template(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            agent = self.make_agent(temp_dir)
            args = {"measure": "overtime_hours", "period": "month:2026-11", "groupBy": "person"}
            comment = "Dönemin son günleri henüz girilmemiş olabilir; ay kapanınca tekrar bakın."
            agent._generate_content = Mock(side_effect=[
                self.tool_response("puantaj_aggregate", args),
                self.text_response(comment),
            ])
            with patch(
                "nora.modules.conversations.agent_engine.gas.call",
                new_callable=AsyncMock, return_value=AGGREGATE_RESULT,
            ):
                result = self.run_chat(agent)

        template, _, tail = result["answer"].partition(comment)
        self.assertIn("Adam Osman Yousif Abdelsalam (DFN-9): 118 saat", template)
        self.assertEqual(tail.split("\n\n⚠️")[0], "")  # yorum şablondan sonra gelir

    def test_model_can_chain_both_measures_and_both_templates_are_returned(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            agent = self.make_agent(temp_dir)
            days = {**AGGREGATE_RESULT, "measure": "attendance_days", "sheetName": "IdariKadro"}
            agent._generate_content = Mock(side_effect=[
                self.tool_response("puantaj_aggregate", {"measure": "attendance_days", "period": "this_month"}),
                self.tool_response("puantaj_aggregate", {"measure": "overtime_hours", "period": "this_month"}),
                self.text_response("Tamam"),
            ])
            with patch(
                "nora.modules.conversations.agent_engine.gas.call",
                new_callable=AsyncMock, side_effect=[days, AGGREGATE_RESULT],
            ):
                result = self.run_chat(agent, "bu ay toplam kaç puantaj, kaç saat mesai?")

        self.assertIn("Puantaj (IdariKadro)", result["answer"])
        self.assertIn("Mesai (Mesai_Puantaj)", result["answer"])
        function_response = agent._generate_content.call_args_list[1].args[1][-1].parts[0].function_response
        self.assertIn("sistemNotu", function_response.response["result"])

    def test_routing_rules_are_in_the_prompt_and_tool_descriptions(self):
        from nora.modules.conversations.puantaj_tools import PUANTAJ_PROMPT, puantaj_declarations
        from nora.adapters.claude.messages import types

        for phrase in ("'bugün' → today", "this_month seçme", "groupBy", "iki çağrı"):
            self.assertIn(phrase.split(" ")[0] if phrase == "groupBy" else phrase, PUANTAJ_PROMPT)
        aggregate = next(d for d in puantaj_declarations(types) if d.name == "puantaj_aggregate")
        self.assertIn("groupBy=person", aggregate.description)
        self.assertIn("Kişi sorusunda none seçme", aggregate.parameters["properties"]["groupBy"]["description"])

    def test_wide_matrix_read_never_reaches_gas(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            agent = self.make_agent(temp_dir)
            args = {"spreadsheetId": SPREADSHEET_ID, "sheetName": "Mesai_Puantaj", "rangeA1": "A1:HZ350"}
            final = SimpleNamespace(candidates=[SimpleNamespace(content=SimpleNamespace(
                parts=[SimpleNamespace(text="Puantaj araçlarını kullanacağım.", function_call=None)]
            ))])
            agent._generate_content = Mock(side_effect=[self.tool_response("sheet_read_range", args), final])
            with patch(
                "nora.modules.conversations.agent_engine.gas.call", new_callable=AsyncMock
            ) as gas_call:
                self.run_chat(agent)

        gas_call.assert_not_awaited()

    def test_test_sources_and_duplicates_are_not_used_as_puantaj_source(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            agent = self.make_agent(temp_dir)
            self.assertEqual(agent._puantaj_source_id(), SPREADSHEET_ID)
            agent.admin_registry.register_sheet(
                "zyxwvutsrqponmlkjihgfedcba0987654321", "Puantaj ikinci", "Puantaj kaynağı",
                business_unit="Puantaj", tabs=[{"name": "Mesai_Puantaj", "rows": 2, "columns": 20}],
            )
            self.assertIsNone(agent._puantaj_source_id())


if __name__ == "__main__":
    unittest.main()
