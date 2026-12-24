import asyncio
import os
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, patch

from google.genai.errors import APIError

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server" / "src"))

from nora.adapters.claude.model_router import ClaudeModelRouter
from nora.adapters.claude.messages import (
    Content,
    FunctionCall,
    FunctionDeclaration,
    GenerateContentConfig,
    Part,
    Tool,
)
from nora.adapters.gemini.model_adapter import GeminiModelAdapter
from nora.adapters.provider_model_router import AIModelRouter
from nora.adapters.google_apps_script import mcp_bridge
from nora.modules.administration.ai_provider_settings import (
    AIProviderSettingsStore,
)
from nora.platform.config import load_settings


MODELS = [
    {
        "id": "claude-haiku-5-5",
        "displayName": "Claude Haiku 5.5",
        "line": "haiku",
    },
    {
        "id": "claude-sonnet-5-5",
        "displayName": "Claude Sonnet 5.5",
        "line": "sonnet",
    },
]


class AIModelRouterTests(unittest.TestCase):
    def make_router(self, db_path):
        claude = ClaudeModelRouter(db_path=db_path)
        claude.list_models = lambda client: MODELS
        gemini = Mock()
        settings_store = AIProviderSettingsStore(db_path)
        return AIModelRouter(claude, gemini, settings_store), claude, gemini, settings_store

    @staticmethod
    def patch_provider_keys(gemini_key="", model_ids=()):
        return patch(
            "nora.adapters.provider_model_router.settings",
            SimpleNamespace(
                anthropic_api_key="test-key",
                anthropic_model_ids=(
                    "claude-haiku-5-5",
                    "claude-sonnet-5-5",
                ),
                gemini_api_key=gemini_key,
                gemini_model_ids=model_ids,
            ),
        )

    def test_environment_allowlist_is_parsed_and_deduplicated(self):
        with patch.dict(
            os.environ,
            {
                "ANTHROPIC_ALLOWED_MODEL_IDS": (
                    " claude-haiku-5-5,claude-sonnet-5-5,claude-haiku-5-5 "
                ),
                "GEMINI_ALLOWED_MODEL_IDS": (
                    " gemini-4-hydrogen, gemini-3.8-flash,gemini-4-hydrogen "
                )
            },
        ):
            configured = load_settings()

        self.assertEqual(
            configured.gemini_model_ids,
            ("gemini-4-hydrogen", "gemini-3.8-flash"),
        )
        self.assertEqual(
            configured.anthropic_model_ids,
            ("claude-haiku-5-5", "claude-sonnet-5-5"),
        )

    def test_claude_catalog_is_limited_to_allowlisted_models(self):
        with tempfile.TemporaryDirectory() as temporary:
            router, _, _, _ = self.make_router(
                Path(temporary) / "providers.sqlite3"
            )
            with patch(
                "nora.adapters.provider_model_router.settings",
                SimpleNamespace(
                    anthropic_model_ids=("claude-haiku-5-5",),
                    anthropic_api_key="test-key",
                ),
            ):
                models = router._supported_claude_models(MODELS)

        self.assertEqual(
            models,
            [{
                "id": "claude-haiku-5-5",
                "displayName": "Claude Haiku 5.5",
                "family": "haiku",
            }],
        )

    def test_empty_claude_allowlist_exposes_no_models_or_availability(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "providers.sqlite3"
            router, _, _, store = self.make_router(path)
            store.save_claude_models(["claude-haiku-5-5"])

            with patch(
                "nora.adapters.provider_model_router.settings",
                SimpleNamespace(
                    anthropic_api_key="test-key",
                    anthropic_model_ids=(),
                    gemini_api_key="",
                    gemini_model_ids=(),
                ),
            ):
                self.assertFalse(router.has_enabled_claude_models)
                self.assertEqual(router._supported_claude_models(MODELS), [])

    def test_empty_gemini_allowlist_exposes_no_models(self):
        adapter = GeminiModelAdapter()
        adapter._client = Mock()

        with patch(
            "nora.adapters.gemini.model_adapter.settings",
            SimpleNamespace(gemini_model_ids=()),
        ):
            models = adapter.list_models()

        self.assertEqual(models, [])
        adapter._client.assert_not_called()

    def test_empty_gemini_allowlist_falls_back_to_enabled_claude_model(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "providers.sqlite3"
            router, claude, gemini, store = self.make_router(path)
            store.save_claude_models(["claude-haiku-5-5"])
            store.save_gemini_settings(True, ["gemini-2.5-flash"])
            expected = (SimpleNamespace(text="Claude response"), "claude-haiku-5-5")
            claude.generate_content = Mock(return_value=expected)

            with self.patch_provider_keys("test-gemini-key"):
                result = router.generate_content(
                    client=object(),
                    contents=[],
                    config=object(),
                    complexity="simple",
                )

            self.assertEqual(result, expected)
            gemini.generate_content.assert_not_called()

    def test_claude_model_listing_never_returns_non_allowlisted_models(self):
        client = SimpleNamespace(
            models=SimpleNamespace(list=Mock(return_value=[
                SimpleNamespace(
                    id="claude-haiku-5-5",
                    display_name="Claude Haiku 5.5",
                    line="haiku",
                ),
                SimpleNamespace(
                    id="claude-opus-5",
                    display_name="Claude Opus 5",
                    line="opus",
                ),
            ]))
        )
        anthropic_module = ModuleType("anthropic")
        anthropic_module.Anthropic = Mock(return_value=client)

        with (
            patch.object(
                mcp_bridge,
                "settings",
                SimpleNamespace(
                    anthropic_api_key="test-key",
                    anthropic_model_ids=("claude-haiku-5-5",),
                ),
            ),
            patch.dict(sys.modules, {"anthropic": anthropic_module}),
        ):
            models = asyncio.run(mcp_bridge.list_claude_models_impl())

        self.assertEqual(
            models,
            [{
                "id": "claude-haiku-5-5",
                "displayName": "Claude Haiku 5.5",
                "line": "haiku",
            }],
        )

    def test_gemini_catalog_only_offers_text_conversation_models(self):
        adapter = GeminiModelAdapter()
        adapter._client = Mock(return_value=SimpleNamespace(
            models=SimpleNamespace(list=Mock(return_value=[
                SimpleNamespace(
                    name="models/gemini-2.5-flash",
                    display_name="Gemini 2.5 Flash",
                    supported_actions=["generateContent"],
                ),
                SimpleNamespace(
                    name="models/gemini-2.5-flash-image",
                    display_name="Gemini 2.5 Flash Image",
                    supported_actions=["generateContent"],
                ),
                SimpleNamespace(
                    name="models/gemini-embedding-2",
                    display_name="Gemini Embedding",
                    supported_actions=["embedContent"],
                ),
            ])),
        ))

        with patch(
            "nora.adapters.gemini.model_adapter.settings",
            SimpleNamespace(gemini_model_ids=(
                "gemini-2.5-flash",
                "gemini-3.5-flash-lite",
            )),
        ):
            models = adapter.list_models()

        self.assertEqual(
            models,
            [{"id": "gemini-2.5-flash", "displayName": "Gemini 2.5 Flash"}],
        )

    def test_gemini_response_is_normalized_with_provider_usage(self):
        response = SimpleNamespace(
            candidates=[SimpleNamespace(
                content=SimpleNamespace(parts=[
                    SimpleNamespace(text="Merhaba."),
                    SimpleNamespace(function_call=SimpleNamespace(
                        name="lookup_source",
                        args={"query": "satın alma"},
                    )),
                ]),
                finish_reason="STOP",
            )],
            usage_metadata=SimpleNamespace(
                prompt_token_count=8,
                candidates_token_count=3,
                total_token_count=11,
            ),
        )
        client = SimpleNamespace(
            models=SimpleNamespace(
                generate_content=Mock(return_value=response),
            )
        )
        adapter = GeminiModelAdapter()
        adapter._client = Mock(return_value=client)

        normalized = adapter.generate_content(
            model_name="gemini-2.5-flash",
            contents=[Content("user", [Part(text="Selam")])],
            config=GenerateContentConfig(
                system_instruction="Nora",
                max_output_tokens=64,
            ),
        )

        client.models.generate_content.assert_called_once_with(
            model="gemini-2.5-flash",
            contents=[{"role": "user", "parts": [{"text": "Selam"}]}],
            config={
                "system_instruction": "Nora",
                "max_output_tokens": 64,
            },
        )
        self.assertEqual(normalized.text, "Merhaba.")
        self.assertEqual(normalized.usage_metadata.input_tokens, 8)
        self.assertEqual(normalized.usage_metadata.output_tokens, 3)
        self.assertEqual(normalized.usage_metadata.total_token_count, 11)
        self.assertIn('"text":"Merhaba."', normalized.response_content)
        self.assertIn('"name":"lookup_source"', normalized.response_content)
        self.assertIn('"query":"satın alma"', normalized.response_content)

    def test_gemini_function_call_keeps_thought_signature(self):
        from google.genai import types as genai_types

        call = Part(
            function_call=FunctionCall("find_registered_sources", {"q": "x"}, "id"),
            thought_signature=b"sig",
        )
        converted = GeminiModelAdapter._to_gemini_contents(
            [Content(role="model", parts=[call])]
        )
        self.assertEqual(converted[0]["parts"][0]["thought_signature"], b"sig")
        genai_types.Content.model_validate(converted[0])

    def test_gemini_config_forwards_tool_declarations(self):
        from google.genai import types as genai_types

        schema = {"type": "object", "properties": {"query": {"type": "string"}}}
        config = GenerateContentConfig(
            system_instruction="Nora",
            tools=[Tool([
                FunctionDeclaration("find_registered_sources", "Kaynak bul", schema),
                FunctionDeclaration("ping", "Boş şema", {}),
            ])],
        )

        values = GeminiModelAdapter._generation_config(config)

        self.assertEqual(values["tools"], [{"function_declarations": [
            {
                "name": "find_registered_sources",
                "description": "Kaynak bul",
                "parameters_json_schema": schema,
            },
            {"name": "ping", "description": "Boş şema"},
        ]}])
        # SDK'nın gerçekten kabul ettiği biçim olduğunu doğrula.
        parsed = genai_types.GenerateContentConfig(**values)
        self.assertEqual(
            parsed.tools[0].function_declarations[0].parameters_json_schema,
            schema,
        )

    @staticmethod
    def full_routing(models, primary=None):
        cell = {"models": models, "primary": primary or models[0]}
        return {
            period: {"simple": dict(cell), "complex": dict(cell)}
            for period in ("business", "off")
        }

    def test_routing_validation_rejects_logic_errors_and_saves_nothing(self):
        enabled = ["claude-haiku-5-5", "gemini-a"]
        valid = self.full_routing(enabled)
        self.assertEqual(
            AIModelRouter.validate_routing(valid, enabled)["off"]["simple"]["primary"],
            "claude-haiku-5-5",
        )
        empty = self.full_routing(enabled)
        empty["off"]["complex"] = {"models": [], "primary": ""}
        closed = self.full_routing(["claude-sonnet-5-5"])
        bad_primary = self.full_routing(enabled, primary="claude-haiku-5-5")
        bad_primary["business"]["simple"] = {"models": ["gemini-a"], "primary": "claude-haiku-5-5"}
        for routing, expected in (
            (empty, "Mesai dışı / kompleks istek: en az bir model"),
            (closed, "açık olmayan model"),
            (bad_primary, "öncelikli model"),
            ({}, "en az bir model"),
        ):
            with self.subTest(expected=expected):
                with self.assertRaisesRegex(ValueError, expected):
                    AIModelRouter.validate_routing(routing, enabled)

        with tempfile.TemporaryDirectory() as temporary:
            router, _, _, store = self.make_router(Path(temporary) / "p.sqlite3")
            with self.patch_provider_keys():
                with self.assertRaisesRegex(ValueError, "Mantık hatası"):
                    router.update_provider_configuration(
                        ["claude-haiku-5-5"], False, [], routing=empty,
                    )
            self.assertIsNone(store.routing_policy())
            self.assertIsNone(store.enabled_claude_models())

    def test_routing_selects_models_by_period_and_category(self):
        from datetime import datetime

        with tempfile.TemporaryDirectory() as temporary:
            router, _, _, store = self.make_router(Path(temporary) / "p.sqlite3")
            store.save_claude_models(["claude-haiku-5-5"])
            store.save_gemini_settings(False, ["gemini-a"])
            policy = self.full_routing(["claude-haiku-5-5", "gemini-a"], primary="gemini-a")
            policy["off"]["complex"] = {
                "models": ["claude-haiku-5-5"],
                "primary": "claude-haiku-5-5",
            }
            store.save_routing_policy(policy)
            day = datetime(2026, 12, 7, 11, 0).astimezone()
            night = datetime(2026, 12, 7, 22, 0).astimezone()

            with self.patch_provider_keys("g-key", ("gemini-a",)):
                self.assertEqual(
                    router.routed_model_ids("simple", day),
                    ["gemini-a", "claude-haiku-5-5"],
                )
                self.assertEqual(
                    router.routed_model_ids("standard", night),
                    ["claude-haiku-5-5"],
                )
                store.save_gemini_settings(False, [])
                self.assertEqual(
                    router.routed_model_ids("simple", day), ["claude-haiku-5-5"]
                )
                store.save_routing_policy(None)
                self.assertIsNone(router.routed_model_ids("simple", day))

    def test_escalation_uses_the_complex_cell_within_the_same_provider_only_when_enabled(self):
        with tempfile.TemporaryDirectory() as temporary:
            router, _, _, store = self.make_router(Path(temporary) / "p.sqlite3")
            store.save_claude_models(["claude-haiku-5-5"])
            store.save_gemini_settings(False, ["gemini-a", "gemini-b"])
            policy = self.full_routing(["gemini-a", "gemini-b", "claude-haiku-5-5"], primary="gemini-a")
            for period in ("business", "off"):
                policy[period]["complex"] = {"models": ["claude-haiku-5-5", "gemini-b"], "primary": "claude-haiku-5-5"}
            store.save_routing_policy(policy)
            with self.patch_provider_keys("g-key", ("gemini-a", "gemini-b")):
                self.assertIsNone(router.escalation_model("gemini-a"))  # bayrak kapalı
                store.save_escalation(True)
                self.assertEqual(router.escalation_model("gemini-a"), "gemini-b")  # Claude atlanır
                self.assertIsNone(router.escalation_model("gemini-b"))  # hücrede başka Gemini yok
                store.save_escalation(True, "gemini-a")  # seçili model hücreden önce gelir
                self.assertEqual(router.escalation_model("gemini-b"), "gemini-a")
                self.assertIsNone(router.escalation_model("gemini-a"))  # zaten aynı model
                store.save_escalation(True, "gemini-kapali")  # açık olmayan model kullanılmaz
                self.assertIsNone(router.escalation_model("gemini-b"))

    def test_gemini_model_name_is_reused_on_gemini_for_tool_loops(self):
        with tempfile.TemporaryDirectory() as temporary:
            router, claude, gemini, _ = self.make_router(Path(temporary) / "p.sqlite3")
            router._generate_gemini = Mock(return_value="gemini-response")
            claude.generate_content = Mock()
            with self.patch_provider_keys("g-key", ("gemini-a",)):
                router.settings_store.save_gemini_settings(True, ["gemini-a"])
                result = router.generate_content(
                    client=None,
                    contents=[],
                    config=object(),
                    complexity="standard",
                    model_name="gemini-a",
                )
            self.assertEqual(result, ("gemini-response", "gemini-a"))
            claude.generate_content.assert_not_called()

    def test_tool_loop_moves_to_next_gemini_model_on_quota_error(self):
        from google.genai.errors import APIError

        with tempfile.TemporaryDirectory() as temporary:
            router, _, _, _ = self.make_router(Path(temporary) / "p.sqlite3")
            seen = []

            def fake(model, contents, config):
                seen.append((model, contents))
                if model == "gemini-a":
                    raise APIError(429, {"error": {"message": "RESOURCE_EXHAUSTED"}})
                return "ok"

            router._generate_gemini = fake
            call = Part(
                function_call=FunctionCall("t", {}, "id"), thought_signature=b"old"
            )
            with self.patch_provider_keys("g-key", ("gemini-a", "gemini-b")):
                router.settings_store.save_gemini_settings(
                    True, ["gemini-a", "gemini-b"]
                )
                result = router.generate_content(
                    client=None,
                    contents=[Content(role="model", parts=[call])],
                    config=object(),
                    complexity="standard",
                    model_name="gemini-a",
                )
            self.assertEqual(result, ("ok", "gemini-b"))
            sent = seen[-1][1][0].parts[0].thought_signature
            self.assertEqual(sent, b"skip_thought_signature_validator")

    def test_sdk_timeout_moves_to_next_gemini_model_and_reads_as_ai_busy(self):
        # 2026-12-24: google-genai 3.x httpx2 kullanıyor; zaman aşımı yedek modele geçmeden turu düşürüyordu.
        import httpx2
        from nora.platform import degradation

        with tempfile.TemporaryDirectory() as temporary:
            router, _, _, _ = self.make_router(Path(temporary) / "p.sqlite3")

            def fake(model, contents, config):
                if model == "gemini-a":
                    raise httpx2.ReadTimeout("The read operation timed out")
                return "ok"

            router._generate_gemini = fake
            with self.patch_provider_keys("g-key", ("gemini-a", "gemini-b")):
                router.settings_store.save_gemini_settings(True, ["gemini-a", "gemini-b"])
                result = router.generate_content(
                    client=None, contents=[Content(role="user", parts=[Part(text="merhaba")])],
                    config=object(), complexity="standard", model_name="gemini-a",
                )
        self.assertEqual(result, ("ok", "gemini-b"))
        self.assertEqual(degradation.classify(httpx2.ReadTimeout("timed out")), "ai_busy")

    def test_only_enabled_claude_family_handles_both_complexity_levels(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "providers.sqlite3"
            router, _, _, store = self.make_router(path)
            store.save_claude_models(["claude-haiku-5-5"])

            with self.patch_provider_keys():
                self.assertEqual(
                    router.select_claude_model(object(), "simple"),
                    "claude-haiku-5-5",
                )
                self.assertEqual(
                    router.select_claude_model(object(), "complex"),
                    "claude-haiku-5-5",
                )

    def test_simple_requests_use_gemini_and_record_provider_usage(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "providers.sqlite3"
            router, claude, gemini, store = self.make_router(path)
            store.save_claude_models(["claude-haiku-5-5", "claude-sonnet-5-5"])
            store.save_gemini_settings(True, ["gemini-2.5-flash"])
            response = SimpleNamespace(
                usage_metadata=SimpleNamespace(input_tokens=5, output_tokens=7)
            )
            gemini.generate_content.return_value = response

            with self.patch_provider_keys(
                "test-gemini-key",
                ("gemini-2.5-flash",),
            ):
                result, model = router.generate_content(
                    client=object(),
                    contents=[],
                    config=object(),
                    complexity="simple",
                )

            self.assertIs(result, response)
            self.assertEqual(model, "gemini-2.5-flash")
            gemini.generate_content.assert_called_once()
            usage = claude.usage_summary(provider=None)
            self.assertEqual(usage["modelCalls"], 1)
            self.assertEqual(usage["byProvider"][0]["provider"], "gemini")
            self.assertEqual(usage["inputTokens"], 5)
            self.assertEqual(usage["outputTokens"], 7)

    def test_simple_requests_try_next_selected_gemini_model_on_unavailability(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "providers.sqlite3"
            router, _, gemini, store = self.make_router(path)
            store.save_claude_models(["claude-haiku-5-5"])
            selected_models = ["gemini-2.5-flash", "gemini-3.5-flash-lite"]
            store.save_gemini_settings(True, selected_models)
            response = SimpleNamespace(
                usage_metadata=SimpleNamespace(input_tokens=5, output_tokens=7)
            )
            gemini.generate_content.side_effect = [
                APIError(404, {"message": "Model not found"}),
                response,
            ]

            with self.patch_provider_keys(
                "test-gemini-key",
                tuple(selected_models),
            ):
                result, model = router.generate_content(
                    client=object(),
                    contents=[],
                    config=object(),
                    complexity="simple",
                )

            self.assertIs(result, response)
            self.assertEqual(model, selected_models[1])
            self.assertEqual(
                [
                    call.kwargs["model_name"]
                    for call in gemini.generate_content.call_args_list
                ],
                selected_models,
            )

    def test_all_unavailable_gemini_models_fall_back_to_claude(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "providers.sqlite3"
            router, claude, gemini, store = self.make_router(path)
            store.save_claude_models(["claude-haiku-5-5"])
            selected_models = ["gemini-2.5-flash", "gemini-3.5-flash-lite"]
            store.save_gemini_settings(True, selected_models)
            expected = (SimpleNamespace(text="Claude response"), "claude-haiku-5-5")
            claude.generate_content = Mock(return_value=expected)
            gemini.generate_content.side_effect = [
                APIError(503, {"message": "Service unavailable"}),
                APIError(429, {"message": "Resource exhausted"}),
            ]

            with self.patch_provider_keys(
                "test-gemini-key",
                tuple(selected_models),
            ):
                result = router.generate_content(
                    client=object(),
                    contents=[],
                    config=object(),
                    complexity="simple",
                )

            self.assertEqual(result, expected)
            claude.generate_content.assert_called_once()

    def test_background_preference_uses_gemini_for_standard_requests(self):
        from nora.platform.ai_preference import prefer_gemini

        with tempfile.TemporaryDirectory() as temporary:
            router, claude, gemini, store = self.make_router(
                Path(temporary) / "providers.sqlite3"
            )
            store.save_claude_models(["claude-sonnet-5-5"])
            store.save_gemini_settings(True, ["gemini-2.5-flash"])
            gemini.generate_content.return_value = SimpleNamespace(
                usage_metadata=SimpleNamespace(input_tokens=1, output_tokens=1)
            )
            claude.generate_content = Mock()

            with self.patch_provider_keys("k", ("gemini-2.5-flash",)):
                with prefer_gemini():
                    _, model = router.generate_content(
                        client=object(), contents=[], config=object(),
                        complexity="standard",
                    )

            self.assertEqual(model, "gemini-2.5-flash")
            claude.generate_content.assert_not_called()

    def test_background_preference_never_falls_back_to_claude(self):
        from nora.platform.ai_preference import prefer_gemini

        with tempfile.TemporaryDirectory() as temporary:
            router, claude, gemini, store = self.make_router(
                Path(temporary) / "providers.sqlite3"
            )
            store.save_claude_models(["claude-sonnet-5-5"])
            claude.generate_content = Mock()

            with self.patch_provider_keys("", ()):
                with prefer_gemini():
                    with self.assertRaisesRegex(RuntimeError, "Gemini-only"):
                        router.generate_content(
                            client=object(), contents=[], config=object(),
                            complexity="standard",
                        )

            store.save_gemini_settings(True, ["gemini-2.5-flash"])
            gemini.generate_content.side_effect = APIError(
                503, {"message": "down"}
            )
            with self.patch_provider_keys("k", ("gemini-2.5-flash",)):
                with prefer_gemini():
                    with self.assertRaisesRegex(RuntimeError, "unavailable"):
                        router.generate_content(
                            client=object(), contents=[], config=object(),
                            complexity="standard",
                        )
            claude.generate_content.assert_not_called()

    def test_non_retryable_gemini_error_is_not_hidden_by_claude_fallback(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "providers.sqlite3"
            router, claude, gemini, store = self.make_router(path)
            store.save_claude_models(["claude-haiku-5-5"])
            store.save_gemini_settings(True, ["gemini-2.5-flash"])
            claude.generate_content = Mock()
            gemini.generate_content.side_effect = APIError(
                400,
                {"message": "Invalid request"},
            )

            with (
                self.patch_provider_keys(
                    "test-gemini-key",
                    ("gemini-2.5-flash",),
                ),
                self.assertRaises(APIError),
            ):
                router.generate_content(
                    client=object(),
                    contents=[],
                    config=object(),
                    complexity="simple",
                )

            claude.generate_content.assert_not_called()

    def test_existing_single_gemini_model_setting_is_migrated_to_model_list(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "providers.sqlite3"
            store = AIProviderSettingsStore(path)
            with closing(sqlite3.connect(path)) as connection:
                with connection:
                    connection.execute(
                        """
                        INSERT INTO ai_provider_settings (
                            provider, enabled, model_id, enabled_models_json
                        ) VALUES ('gemini', 1, 'gemini-2.5-flash', '[]')
                        """
                    )

            self.assertEqual(
                store.gemini_settings()["modelIds"],
                ["gemini-2.5-flash"],
            )

    def test_standard_requests_stay_on_claude_when_gemini_is_enabled(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "providers.sqlite3"
            router, claude, gemini, store = self.make_router(path)
            store.save_claude_models(["claude-haiku-5-5", "claude-sonnet-5-5"])
            store.save_gemini_settings(True, ["gemini-2.5-flash"])
            expected = (SimpleNamespace(text="Claude response"), "claude-sonnet-5-5")
            claude.generate_content = Mock(return_value=expected)

            with self.patch_provider_keys("test-gemini-key"):
                result = router.generate_content(
                    client=object(),
                    contents=[],
                    config=object(),
                    complexity="standard",
                )

            self.assertEqual(result, expected)
            claude.generate_content.assert_called_once()
            gemini.generate_content.assert_not_called()

    def test_gemini_simple_priority_toggle_keeps_claude_as_default_when_off(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "providers.sqlite3"
            router, claude, gemini, store = self.make_router(path)
            store.save_claude_models(["claude-haiku-5-5"])
            store.save_gemini_settings(False, ["gemini-2.5-flash"])
            expected = (SimpleNamespace(text="Claude response"), "claude-haiku-5-5")
            claude.generate_content = Mock(return_value=expected)

            with self.patch_provider_keys(
                "test-gemini-key",
                ("gemini-2.5-flash",),
            ):
                result = router.generate_content(
                    client=object(),
                    contents=[],
                    config=object(),
                    complexity="simple",
                )

            self.assertEqual(result, expected)
            claude.generate_content.assert_called_once()
            gemini.generate_content.assert_not_called()

    def test_provider_settings_expose_selected_gemini_models_as_checkboxes(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "providers.sqlite3"
            router, _, gemini, _ = self.make_router(path)
            models = [
                {"id": "gemini-2.5-flash", "displayName": "Gemini Flash"},
                {
                    "id": "gemini-3.5-flash-lite",
                    "displayName": "Gemini Flash Lite",
                },
            ]
            gemini.list_models.return_value = models

            with self.patch_provider_keys(
                "test-gemini-key",
                tuple(model["id"] for model in models),
            ):
                config = router.update_provider_configuration(
                    enabled_claude_models=["claude-haiku-5-5"],
                    gemini_enabled=True,
                    gemini_model_ids=[
                        "gemini-2.5-flash",
                        "gemini-3.5-flash-lite",
                    ],
                )

            self.assertEqual(
                config["gemini"]["modelIds"],
                ["gemini-2.5-flash", "gemini-3.5-flash-lite"],
            )
            self.assertEqual(
                [model["enabled"] for model in config["gemini"]["models"]],
                [True, True],
            )

    def test_gemini_remains_available_when_all_claude_models_are_disabled(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "providers.sqlite3"
            router, claude, gemini, store = self.make_router(path)
            store.save_claude_models([])
            store.save_gemini_settings(False, ["gemini-2.5-flash"])
            claude.generate_content = Mock()
            gemini.generate_content.return_value = SimpleNamespace(
                usage_metadata=SimpleNamespace(input_tokens=5, output_tokens=7)
            )

            with self.patch_provider_keys(
                "test-gemini-key",
                ("gemini-2.5-flash",),
            ):
                self.assertTrue(router.has_enabled_models)
                simple_result = router.generate_content(
                    client=None,
                    contents=[],
                    config=object(),
                    complexity="simple",
                )
                complex_result = router.generate_content(
                    client=None,
                    contents=[],
                    config=object(),
                    complexity="complex",
                )

            self.assertEqual(simple_result[1], "gemini-2.5-flash")
            self.assertEqual(complex_result[1], "gemini-2.5-flash")
            self.assertEqual(gemini.generate_content.call_count, 2)
            claude.generate_content.assert_not_called()

    def test_selected_gemini_model_outside_allowlist_uses_claude(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "providers.sqlite3"
            router, claude, gemini, store = self.make_router(path)
            store.save_claude_models(["claude-haiku-5-5"])
            store.save_gemini_settings(True, ["gemini-2.5-pro"])
            expected = (SimpleNamespace(text="Claude response"), "claude-haiku-5-5")
            claude.generate_content = Mock(return_value=expected)

            with self.patch_provider_keys(
                "test-gemini-key",
                ("gemini-2.5-flash",),
            ):
                result = router.generate_content(
                    client=object(),
                    contents=[],
                    config=object(),
                    complexity="simple",
                )

            self.assertEqual(result, expected)
            gemini.generate_content.assert_not_called()


if __name__ == "__main__":
    unittest.main()
