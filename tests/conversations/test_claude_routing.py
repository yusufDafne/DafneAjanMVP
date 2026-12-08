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

    def test_tool_proposal_is_returned_as_is_from_whichever_model_answered(self):
        for model in ("gemini-3.1-flash-lite", "claude-haiku-5-5", "claude-sonnet-5-5"):
            with self.subTest(model=model):
                agent = AgentEngine.__new__(AgentEngine)
                agent.model_router = Mock()
                agent.model_router.has_enabled_claude_models = False
                agent.model_router.generate_content.return_value = (
                    SimpleNamespace(candidates=[SimpleNamespace(content=Content(
                        role="model",
                        parts=[Part(function_call=FunctionCall(
                            name="find_registered_sources",
                            args={"query": "satın alma"},
                            id="call-1",
                        ))],
                    ))]),
                    model,
                )
                agent.active_model_name = None
                agent.last_trace = []
                agent.audit = Mock()

                response = agent._generate_content(
                    client=None,
                    contents=[Content(role="user", parts=[Part(text="Selam")])],
                    config=object(),
                    complexity="simple",
                )

                agent.model_router.generate_content.assert_called_once()
                self.assertEqual(agent.active_model_name, model)
                self.assertIsNotNone(
                    response.candidates[0].content.parts[0].function_call
                )



if __name__ == "__main__":
    unittest.main()
