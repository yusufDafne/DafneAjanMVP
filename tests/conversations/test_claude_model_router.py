import sys
import sqlite3
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server" / "src"))

from nora.adapters.claude.messages import (
    Content,
    FunctionCall,
    FunctionResponse,
    GenerateContentConfig,
    Part,
)
from nora.adapters.claude.model_router import ClaudeModelRouter, classify_request
from nora.platform.auth.request_context import client_ip_context


HAIKU = {
    "id": "claude-haiku-5-5",
    "display_name": "Claude Haiku 5.5",
    "line": "haiku",
}
SONNET = {
    "id": "claude-sonnet-5-5",
    "display_name": "Claude Sonnet 5.5",
    "line": "sonnet",
}


class ClaudeModelRouterTests(unittest.TestCase):
    def make_router(self, db_path, **kwargs):
        return ClaudeModelRouter(db_path=db_path, **kwargs)

    def make_client(self, response=None):
        models = Mock()
        models.list.return_value = [
            SimpleNamespace(**HAIKU),
            SimpleNamespace(**SONNET),
        ]
        messages = Mock()
        messages.create.return_value = response or SimpleNamespace(
            content=[SimpleNamespace(type="text", text="Merhaba.")],
            usage=SimpleNamespace(input_tokens=12, output_tokens=8),
            stop_reason="end_turn",
        )
        return SimpleNamespace(models=models, messages=messages)

    def test_only_exact_low_risk_greetings_route_to_haiku(self):
        self.assertEqual(classify_request("Merhaba!"), "simple")
        self.assertEqual(classify_request("2 + 2 kaç eder?"), "simple")
        self.assertEqual(classify_request("API anahtarı ne demek?"), "simple")
        self.assertEqual(classify_request("Selam, raporu getir."), "standard")
        self.assertEqual(classify_request("Satın alma talebi gönder."), "standard")
        self.assertEqual(classify_request("Bu sonucu analiz et."), "complex")

    def test_model_selection_uses_haiku_for_simple_and_sonnet_otherwise(self):
        with tempfile.TemporaryDirectory() as temporary:
            router = self.make_router(Path(temporary) / "usage.sqlite3")
            client = self.make_client()

            self.assertEqual(router.select_model(client, "simple"), HAIKU["id"])
            self.assertEqual(router.select_model(client, "standard"), SONNET["id"])
            client.models.list.assert_called_once_with(
                limit=1000,
                lifecycle=["active"],
            )

    def test_model_selection_rejects_model_id_as_complexity(self):
        with tempfile.TemporaryDirectory() as temporary:
            router = self.make_router(Path(temporary) / "usage.sqlite3")
            client = self.make_client()

            with self.assertRaisesRegex(ValueError, "Unsupported request complexity"):
                router.select_model(client, "claude-haiku-5-5")

            client.models.list.assert_not_called()

    def test_simple_request_uses_sonnet_if_key_has_no_active_haiku(self):
        with tempfile.TemporaryDirectory() as temporary:
            router = self.make_router(
                Path(temporary) / "usage.sqlite3",
                haiku_model=" ",
                sonnet_model=" ",
            )
            client = self.make_client()
            client.models.list.return_value = [SimpleNamespace(**SONNET)]

            self.assertEqual(router.select_model(client, "simple"), SONNET["id"])

    def test_api_model_line_is_authoritative_over_model_name(self):
        with tempfile.TemporaryDirectory() as temporary:
            router = self.make_router(
                Path(temporary) / "usage.sqlite3",
                haiku_model=" ",
                sonnet_model=" ",
            )
            client = self.make_client()
            client.models.list.return_value = [
                SimpleNamespace(
                    id="claude-haiku-alias",
                    display_name="Claude model",
                    line="sonnet",
                )
            ]

            self.assertEqual(router.select_model(client, "standard"), "claude-haiku-alias")
            self.assertEqual(router.select_model(client, "simple"), "claude-haiku-alias")

    def test_generation_records_provider_reported_input_and_output_tokens(self):
        with tempfile.TemporaryDirectory() as temporary:
            router = self.make_router(Path(temporary) / "usage.sqlite3")
            client = self.make_client(SimpleNamespace(
                content=[
                    SimpleNamespace(type="text", text="Merhaba."),
                    SimpleNamespace(
                        type="tool_use",
                        id="toolu_123",
                        name="find_registered_sources",
                        input={"query": "satın alma"},
                    ),
                ],
                usage=SimpleNamespace(input_tokens=12, output_tokens=8),
                stop_reason="tool_use",
            ))
            context_token = client_ip_context.set("192.0.2.12")
            try:
                response, model = router.generate_content(
                    client=client,
                    contents=[Content("user", [Part(text="Merhaba")])],
                    config=GenerateContentConfig(max_output_tokens=300),
                    complexity="simple",
                )
            finally:
                client_ip_context.reset(context_token)

            self.assertEqual(model, HAIKU["id"])
            self.assertEqual(response.text, "Merhaba.")
            self.assertEqual(response.usage_metadata.input_tokens, 12)
            self.assertEqual(response.usage_metadata.output_tokens, 8)
            client.messages.create.assert_called_once()
            self.assertEqual(client.messages.create.call_args.kwargs["max_tokens"], 300)
            self.assertEqual(client.messages.create.call_args.kwargs["messages"], [
                {"role": "user", "content": [{"type": "text", "text": "Merhaba"}]}
            ])

            usage = router.usage_summary()
            self.assertEqual(usage["modelCalls"], 1)
            self.assertEqual(usage["inputTokens"], 12)
            self.assertEqual(usage["outputTokens"], 8)
            self.assertEqual(usage["tokens"], 20)
            self.assertEqual(usage["byModel"][0]["model"], HAIKU["id"])
            self.assertEqual(router.usage_by_client_ip()[0]["ip"], "192.0.2.12")
            with closing(sqlite3.connect(router.db_path)) as connection:
                response_content = connection.execute(
                    "SELECT response_content FROM model_calls"
                ).fetchone()[0]
            self.assertIn("Merhaba.", response_content)
            self.assertIn('"name":"find_registered_sources"', response_content)
            self.assertIn('"query":"satın alma"', response_content)
            self.assertNotIn("responseContent", router.recent_calls()[0])
            calls = router.recent_calls(include_response_content=True)
            self.assertEqual(calls[0]["responseContent"], response_content)
            with closing(sqlite3.connect(router.db_path)) as connection:
                exchange = connection.execute(
                    "SELECT provider, status, stop_reason, input_tokens, "
                    "request_json, response_json, prompt_hash FROM ai_exchanges"
                ).fetchone()
                blobs = connection.execute(
                    "SELECT COUNT(*) FROM prompt_blobs"
                ).fetchone()[0]
            self.assertEqual(exchange[:4], ("anthropic", "succeeded", "tool_use", 12))
            self.assertIn("Merhaba", exchange[4])
            self.assertEqual(exchange[5], response_content)
            self.assertEqual(blobs, 1)

    def test_usage_history_retains_model_calls_for_60_days(self):
        with tempfile.TemporaryDirectory() as temporary:
            db_path = Path(temporary) / "usage.sqlite3"
            router = self.make_router(db_path)
            now = time.time()
            with closing(sqlite3.connect(db_path)) as connection:
                connection.executemany(
                    """
                    INSERT INTO model_calls (
                        model_name, requested_at, estimated_tokens, actual_tokens,
                        client_ip, provider, input_tokens, output_tokens
                    ) VALUES (?, ?, 0, 1, NULL, 'anthropic', 1, 0)
                    """,
                    [
                        ("expired-call", now - 61 * 24 * 60 * 60),
                        ("retained-call", now - 59 * 24 * 60 * 60),
                    ],
                )
                connection.commit()

            router.record_usage(HAIKU["id"], 12, 8)

            with closing(sqlite3.connect(db_path)) as connection:
                model_names = connection.execute(
                    "SELECT model_name FROM model_calls ORDER BY model_name"
                ).fetchall()
            self.assertEqual(
                model_names,
                [(HAIKU["id"],), ("retained-call",)],
            )

    def test_recent_calls_lists_each_model_call_individually(self):
        with tempfile.TemporaryDirectory() as temporary:
            router = self.make_router(Path(temporary) / "usage.sqlite3")
            router.record_usage(HAIKU["id"], 12, 8)
            router.record_usage(SONNET["id"], 30, 10)

            calls = router.recent_calls(limit=50)

            self.assertEqual(len(calls), 2)
            self.assertEqual(calls[0]["model"], SONNET["id"])
            self.assertEqual(calls[0]["inputTokens"], 30)
            self.assertEqual(calls[0]["outputTokens"], 10)
            self.assertEqual(calls[0]["tokens"], 40)
            self.assertEqual(calls[1]["model"], HAIKU["id"])

    def test_usage_migration_keeps_legacy_rows_out_of_claude_totals(self):
        with tempfile.TemporaryDirectory() as temporary:
            db_path = Path(temporary) / "usage.sqlite3"
            with closing(sqlite3.connect(db_path)) as connection:
                connection.execute(
                    """
                    CREATE TABLE model_calls (
                        id INTEGER PRIMARY KEY,
                        model_name TEXT NOT NULL,
                        requested_at REAL NOT NULL,
                        estimated_tokens INTEGER NOT NULL,
                        actual_tokens INTEGER,
                        client_ip TEXT
                    )
                    """
                )
                connection.execute(
                    """
                    INSERT INTO model_calls (
                        id, model_name, requested_at, estimated_tokens,
                        actual_tokens, client_ip
                    ) VALUES (1, 'legacy-gemini', ?, 10, 8, NULL)
                    """,
                    (time.time(),),
                )
                connection.commit()

            router = self.make_router(db_path)
            router.record_usage(HAIKU["id"], 12, 8)

            with closing(sqlite3.connect(db_path)) as connection:
                legacy_provider = connection.execute(
                    "SELECT provider FROM model_calls WHERE id = 1"
                ).fetchone()[0]

            self.assertEqual(legacy_provider, "gemini")
            usage = router.usage_summary()
            self.assertEqual(usage["modelCalls"], 1)
            self.assertEqual(usage["inputTokens"], 12)
            self.assertEqual(usage["outputTokens"], 8)

    def test_tool_results_keep_matching_anthropic_tool_use_id(self):
        with tempfile.TemporaryDirectory() as temporary:
            router = self.make_router(Path(temporary) / "usage.sqlite3")
            contents = [
                Content("user", [Part(text="Kaynakları bul.")]),
                Content(
                    "model",
                    [
                        Part(
                            function_call=FunctionCall(
                                name="find_registered_sources",
                                args={"query": "satın alma"},
                                id="toolu_123",
                            )
                        )
                    ],
                ),
                Content(
                    "user",
                    [
                        Part(
                            function_response=FunctionResponse(
                                name="find_registered_sources",
                                response={"result": {"sources": []}},
                            )
                        )
                    ],
                ),
            ]

            messages = router._to_anthropic_messages(contents)

            self.assertEqual(messages[1]["role"], "assistant")
            self.assertEqual(messages[1]["content"][0]["id"], "toolu_123")
            self.assertEqual(messages[2]["content"][0]["tool_use_id"], "toolu_123")


if __name__ == "__main__":
    unittest.main()
