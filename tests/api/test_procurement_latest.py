import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server" / "src"))

from nora.modules.administration.admin_registry import AdminRegistryStore
from nora.modules.conversations.agent_engine import AgentEngine
from nora.modules.conversations.conversation_store import ConversationStore


class FakeGenaiTypes:
    @staticmethod
    def Content(**kwargs):
        return SimpleNamespace(**kwargs)

    @staticmethod
    def Part(**kwargs):
        return SimpleNamespace(**kwargs)

    @staticmethod
    def FunctionResponse(**kwargs):
        return SimpleNamespace(**kwargs)

    @staticmethod
    def FunctionDeclaration(**kwargs):
        return SimpleNamespace(**kwargs)

    @staticmethod
    def Tool(**kwargs):
        return SimpleNamespace(**kwargs)

    @staticmethod
    def GenerateContentConfig(**kwargs):
        return SimpleNamespace(**kwargs)


class ProcurementLatestAgentTests(unittest.TestCase):
    def test_document_output_resolves_internal_share_and_redacts_content(self):
        function_call = SimpleNamespace(
            name="create_analysis_document",
            args={
                "title": "Quarterly analysis",
                "content": "Sensitive report content",
                "shareWith": "Yusuf Akçakaya",
            },
        )
        tool_response = SimpleNamespace(
            candidates=[
                SimpleNamespace(
                    content=SimpleNamespace(
                        parts=[SimpleNamespace(function_call=function_call)]
                    )
                )
            ]
        )
        text_response = SimpleNamespace(
            candidates=[
                SimpleNamespace(
                    content=SimpleNamespace(
                        parts=[
                            SimpleNamespace(
                                text="Doküman hazır: https://drive.example/doc",
                                function_call=None,
                            )
                        ]
                    )
                )
            ]
        )
        google_package = ModuleType("google")
        google_package.__path__ = []
        genai_module = ModuleType("google.genai")
        genai_module.Client = Mock(return_value=object())
        genai_module.types = FakeGenaiTypes
        google_package.genai = genai_module

        with tempfile.TemporaryDirectory() as temp_dir:
            agent = AgentEngine()
            agent.api_key = "test-key"
            agent.audit = Mock()
            agent.conversation_store = ConversationStore(
                Path(temp_dir) / "conversation.sqlite3"
            )
            agent._available_model_names = AsyncMock(return_value=set())
            agent._generate_content = Mock(side_effect=[tool_response, text_response])

            with (
                patch.dict(
                    sys.modules,
                    {"google": google_package, "google.genai": genai_module},
                ),
                patch(
                    "nora.modules.conversations.agent_engine.resolve_recipient",
                    return_value={
                        "status": "resolved",
                        "displayName": "Yusuf Akçakaya",
                        "email": "yusufakcakaya@dafneconstruction.com",
                    },
                ),
                patch(
                    "nora.modules.conversations.agent_engine.gas.call",
                    new_callable=AsyncMock,
                    return_value={
                        "type": "document",
                        "url": "https://drive.example/doc",
                        "access": "shared_with_requested_contact",
                    },
                ) as gas_call,
            ):
                result = asyncio.run(
                    agent.chat("Raporu oluştur ve Yusuf ile paylaş", "browser-session")
                )

        gas_call.assert_awaited_once_with(
            "create_analysis_document",
            {
                "title": "Quarterly analysis",
                "content": "Sensitive report content",
                "shareWith": "yusufakcakaya@dafneconstruction.com",
            },
        )
        self.assertIn("https://drive.example/doc", result["answer"])
        tool_audit = next(
            call for call in agent.audit.call_args_list if call.args[0] == "tool_call"
        )
        self.assertEqual(tool_audit.args[1]["args"], {"redacted": True})

    def test_latest_purchase_question_calls_deterministic_source_tool(self):
        function_call = SimpleNamespace(
            name="procurement_get_latest",
            args={
                "spreadsheetId": (
                    "1PJ0UcbxTalVAm7J3cQIBn65QglJH3gWdw6VexiEDgoU"
                )
            },
        )
        tool_response = SimpleNamespace(
            candidates=[
                SimpleNamespace(
                    content=SimpleNamespace(
                        parts=[SimpleNamespace(function_call=function_call)]
                    )
                )
            ]
        )
        text_response = SimpleNamespace(
            candidates=[
                SimpleNamespace(
                    content=SimpleNamespace(
                        parts=[
                            SimpleNamespace(
                                text="Son kayıt ST-M0098, tutar 4.500 LYD.",
                                function_call=None,
                            )
                        ]
                    )
                )
            ]
        )
        google_package = ModuleType("google")
        google_package.__path__ = []
        genai_module = ModuleType("google.genai")
        genai_module.Client = Mock(return_value=object())
        genai_module.types = FakeGenaiTypes
        google_package.genai = genai_module

        with tempfile.TemporaryDirectory() as temp_dir:
            agent = AgentEngine()
            agent.api_key = "test-key"
            agent.audit = Mock()
            agent.admin_registry = AdminRegistryStore(
                Path(temp_dir) / "admin_registry.sqlite3"
            )
            agent.admin_registry.register_sheet(
                "1PJ0UcbxTalVAm7J3cQIBn65QglJH3gWdw6VexiEDgoU",
                "Satın Alma POG",
                "Merkez ofis satın alma tablosu.",
            )
            agent.conversation_store = ConversationStore(
                Path(temp_dir) / "conversation.sqlite3"
            )
            agent._available_model_names = AsyncMock(return_value=set())
            agent._generate_content = Mock(
                side_effect=[tool_response, text_response]
            )

            with (
                patch.dict(
                    sys.modules,
                    {"google": google_package, "google.genai": genai_module},
                ),
                patch(
                    "nora.modules.conversations.agent_engine.gas.call",
                    new_callable=AsyncMock,
                    return_value={
                        "asOfDate": "2026-11-27",
                        "latestByDateType": {
                            "request": {
                                "latest": {
                                    "date": "2026-12-11",
                                    "isFutureDate": True,
                                    "records": [
                                        {
                                            "requestNo": "ST-M0098",
                                            "item": "BRİKET - ADET",
                                            "amountExcludingVat": 4500,
                                            "currency": "LYD",
                                        }
                                    ],
                                }
                            },
                            "delivery": {"latest": None, "latestNotFuture": None},
                            "invoice": {"latest": None, "latestNotFuture": None},
                        },
                    },
                ) as gas_call,
            ):
                result = asyncio.run(
                    agent.chat("En son alım ne, kaç para?", "browser-session")
                )

        gas_call.assert_awaited_once_with(
            "procurement_get_latest",
            {
                "spreadsheetId": (
                    "1PJ0UcbxTalVAm7J3cQIBn65QglJH3gWdw6VexiEDgoU"
                ),
                "approvedSpreadsheetIds": [
                    "1PJ0UcbxTalVAm7J3cQIBn65QglJH3gWdw6VexiEDgoU"
                ],
            },
        )
        self.assertIn("ST-M0098", result["answer"])

    def test_latest_attendance_date_uses_aggregate_date_summary_tool(self):
        spreadsheet_id = "abcdefghijklmnopqrstuvwx1234567890"
        function_call = SimpleNamespace(
            name="sheet_get_date_summary",
            args={
                "spreadsheetId": spreadsheet_id,
                "sheetName": "IdariKadro",
                "mode": "date_headers",
                "headerRow": 1,
                "dataStartRow": 2,
                "dateHeaderStartColumn": 13,
            },
        )
        tool_response = SimpleNamespace(
            candidates=[
                SimpleNamespace(
                    content=SimpleNamespace(
                        parts=[SimpleNamespace(function_call=function_call)]
                    )
                )
            ]
        )
        text_response = SimpleNamespace(
            candidates=[
                SimpleNamespace(
                    content=SimpleNamespace(
                        parts=[
                            SimpleNamespace(
                                text="Son dolu puantaj tarih kolonu 20 Kasım 2026.",
                                function_call=None,
                            )
                        ]
                    )
                )
            ]
        )
        google_package = ModuleType("google")
        google_package.__path__ = []
        genai_module = ModuleType("google.genai")
        genai_module.Client = Mock(return_value=object())
        genai_module.types = FakeGenaiTypes
        google_package.genai = genai_module

        with tempfile.TemporaryDirectory() as temp_dir:
            agent = AgentEngine()
            agent.api_key = "test-key"
            agent.audit = Mock()
            agent.admin_registry = AdminRegistryStore(
                Path(temp_dir) / "admin_registry.sqlite3"
            )
            agent.admin_registry.register_sheet(
                spreadsheet_id,
                "PROJE1PUANTAJ TEST",
                "Puantaj test verileri",
                business_unit="Puantaj",
                tabs=[{
                    "name": "IdariKadro",
                    "rows": 741,
                    "columns": 473,
                }],
            )
            agent.conversation_store = ConversationStore(
                Path(temp_dir) / "conversation.sqlite3"
            )
            agent._available_model_names = AsyncMock(return_value=set())
            agent._generate_content = Mock(
                side_effect=[tool_response, text_response]
            )

            with (
                patch.dict(
                    sys.modules,
                    {"google": google_package, "google.genai": genai_module},
                ),
                patch(
                    "nora.modules.conversations.agent_engine.gas.call",
                    new_callable=AsyncMock,
                    return_value={
                        "mode": "date_headers",
                        "latestDateHeader": "2026-12-05",
                        "latestPopulatedDate": "2026-11-20",
                        "nonEmptyCellsOnLatestPopulatedDate": 1,
                    },
                ) as gas_call,
            ):
                result = asyncio.run(
                    agent.chat(
                        "Puantaj verisinin son tarihini bul",
                        "attendance-date-session",
                        admin_user=True,
                    )
                )

        gas_call.assert_awaited_once_with(
            "sheet_get_date_summary",
            {
                **function_call.args,
                "approvedSpreadsheetIds": [spreadsheet_id],
            },
        )
        declarations = (
            agent._generate_content.call_args_list[0]
            .args[2]
            .tools[0]
            .function_declarations
        )
        self.assertIn(
            "sheet_get_date_summary",
            [declaration.name for declaration in declarations],
        )
        self.assertIn("20 Kasım 2026", result["answer"])


if __name__ == "__main__":
    unittest.main()
