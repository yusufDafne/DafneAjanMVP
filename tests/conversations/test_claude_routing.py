import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server" / "src"))

from nora.adapters.claude.messages import Content, FunctionCall, Part
from nora.modules.conversations.agent_engine import AgentEngine
from nora.modules.conversations.conversation_store import ConversationStore


class ClaudeRequestRoutingTests(unittest.TestCase):
    def test_chat_uses_gemini_without_an_anthropic_client(self):
        with tempfile.TemporaryDirectory() as temporary:
            agent = AgentEngine()
            agent.api_key = ""
            agent.conversation_store = ConversationStore(
                Path(temporary) / "conversations.sqlite3"
            )
            agent.model_router = Mock()
            agent.model_router.has_enabled_models = True
            agent.model_router.has_enabled_claude_models = False
            agent.model_router.model_provider.return_value = "gemini"
            agent.model_router.generate_content.return_value = (
                SimpleNamespace(candidates=[SimpleNamespace(content=Content(
                    role="model",
                    parts=[Part(text="Merhaba.")],
                ))]),
                "gemini-3.1-flash-lite",
            )
            agent.audit = Mock()

            with patch(
                "nora.modules.conversations.agent_engine.Anthropic"
            ) as anthropic_client:
                result = asyncio.run(agent.chat("Merhaba", "gemini-session"))

            anthropic_client.assert_not_called()
            self.assertEqual(result["answer"], "Merhaba.")
            self.assertIsNone(
                agent.model_router.generate_content.call_args.kwargs["client"]
            )

    def test_gemini_tool_proposal_is_not_executed_without_claude_review(self):
        agent = AgentEngine.__new__(AgentEngine)
        agent.model_router = Mock()
        agent.model_router.model_provider.return_value = "gemini"
        agent.model_router.has_enabled_claude_models = False
        agent.model_router.generate_content.return_value = (
            SimpleNamespace(candidates=[SimpleNamespace(content=Content(
                role="model",
                parts=[Part(function_call=FunctionCall(
                    name="find_registered_sources",
                    args={"query": "satın alma"},
                    id="gemini-call-1",
                ))],
            ))]),
            "gemini-2.5-flash",
        )

        with self.assertRaisesRegex(RuntimeError, "no Claude model is enabled"):
            agent._generate_content(
                client=None,
                contents=[Content(role="user", parts=[Part(text="Merhaba")])],
                config=object(),
                complexity="simple",
            )

        agent.model_router.generate_content.assert_called_once()

    def test_gemini_tool_proposal_is_escalated_to_claude_before_execution(self):
        agent = AgentEngine.__new__(AgentEngine)
        agent.model_router = Mock()
        agent.model_router.model_provider.return_value = "gemini"
        agent.model_router.generate_content.side_effect = [
            (
                SimpleNamespace(candidates=[SimpleNamespace(content=Content(
                    role="model",
                    parts=[Part(function_call=FunctionCall(
                        name="find_registered_sources",
                        args={"query": "satın alma"},
                        id="gemini-call-1",
                    ))],
                ))]),
                "gemini-2.5-flash",
            ),
            (
                SimpleNamespace(candidates=[SimpleNamespace(content=Content(
                    role="model",
                    parts=[Part(text="Claude yanıtı.")],
                ))]),
                "claude-sonnet-5-5",
            ),
        ]
        agent.active_model_name = None
        agent.last_trace = []
        agent.audit = Mock()

        response = agent._generate_content(
            client=object(),
            contents=[Content(role="user", parts=[Part(text="Merhaba")])],
            config=object(),
            complexity="simple",
        )

        self.assertEqual(agent.model_router.generate_content.call_count, 2)
        self.assertEqual(
            agent.model_router.generate_content.call_args_list[1].kwargs["complexity"],
            "standard",
        )
        self.assertEqual(agent.active_model_name, "claude-sonnet-5-5")
        self.assertEqual(response.candidates[0].content.parts[0].text, "Claude yanıtı.")

    def test_haiku_tool_proposal_is_retried_with_sonnet_before_execution(self):
        agent = AgentEngine.__new__(AgentEngine)
        agent.model_router = Mock()
        agent.model_router.model_family.return_value = "haiku"
        agent.model_router.generate_content.side_effect = [
            (
                SimpleNamespace(candidates=[
                    SimpleNamespace(content=Content(
                        role="model",
                        parts=[
                            Part(function_call=FunctionCall(
                                name="find_registered_sources",
                                args={"query": "satın alma"},
                                id="toolu_123",
                            ))
                        ],
                    ))
                ]),
                "claude-haiku-5-5",
            ),
            (
                SimpleNamespace(candidates=[
                    SimpleNamespace(content=Content(
                        role="model",
                        parts=[Part(text="Sonnet yanıtı.")],
                    ))
                ]),
                "claude-sonnet-5-5",
            ),
        ]
        agent.active_model_name = None
        agent.last_trace = []
        agent.audit = Mock()
        contents = [Content(role="user", parts=[Part(text="Selam, kaynakları bul.")])]

        response = agent._generate_content(
            client=object(),
            contents=contents,
            config=object(),
            complexity="simple",
        )

        self.assertEqual(agent.model_router.generate_content.call_count, 2)
        self.assertEqual(
            agent.model_router.generate_content.call_args_list[1].kwargs["complexity"],
            "standard",
        )
        self.assertEqual(agent.active_model_name, "claude-sonnet-5-5")
        self.assertEqual(response.candidates[0].content.parts[0].text, "Sonnet yanıtı.")

    def test_sonnet_tool_proposal_is_not_repeated_for_simple_request(self):
        agent = AgentEngine.__new__(AgentEngine)
        agent.model_router = Mock()
        agent.model_router.model_family.return_value = "sonnet"
        agent.model_router.generate_content.return_value = (
            SimpleNamespace(candidates=[SimpleNamespace(content=Content(
                role="model",
                parts=[Part(function_call=FunctionCall(
                    name="find_registered_sources",
                    args={"query": "satın alma"},
                    id="toolu_123",
                ))],
            ))]),
            "claude-sonnet-5-5",
        )
        agent.active_model_name = None
        agent.last_trace = []
        agent.audit = Mock()

        response = agent._generate_content(
            client=object(),
            contents=[Content(role="user", parts=[Part(text="Selam, kaynakları bul.")])],
            config=object(),
            complexity="simple",
        )

        agent.model_router.generate_content.assert_called_once()
        self.assertEqual(agent.active_model_name, "claude-sonnet-5-5")
        self.assertIsNotNone(response.candidates[0].content.parts[0].function_call)


if __name__ == "__main__":
    unittest.main()
