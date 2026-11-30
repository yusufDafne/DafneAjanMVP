import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))

from model_router import GeminiModelRouter, classify_request


MODEL_A = "gemini-3.5-flash-lite"
MODEL_B = "gemini-3.1-flash-lite"


class ModelRouterTests(unittest.TestCase):
    def make_router(self, db_path, enabled_models, quotas=None, preferred=MODEL_A):
        environment = {
            "GEMINI_ENABLED_MODELS": ",".join(enabled_models),
            "GEMINI_MODEL_QUOTAS_JSON": json.dumps(quotas or {}),
        }
        with patch.dict(os.environ, environment, clear=False):
            return GeminiModelRouter(preferred, db_path)

    def test_classifies_short_chats_and_complex_analysis(self):
        self.assertEqual(classify_request("Merhaba!"), "simple")
        self.assertEqual(classify_request("Kasa hareketlerini detaylı analiz et."), "complex")
        self.assertEqual(classify_request("En son ne satın aldık?"), "standard")

    def test_persistent_quota_reservation_enforces_rpm_and_rpd(self):
        with tempfile.TemporaryDirectory() as temporary:
            router = self.make_router(
                Path(temporary) / "usage.sqlite3",
                [MODEL_A],
                {MODEL_A: {"rpm": 1, "tpm": 1000, "rpd": 1}},
            )

            first = router.reserve(MODEL_A, 100)
            self.assertIsNotNone(first)
            self.assertIsNone(router.reserve(MODEL_A, 100))
            self.assertEqual(router.usage(MODEL_A)["requestsPer24Hours"], 1)

            restarted_router = self.make_router(
                Path(temporary) / "usage.sqlite3",
                [MODEL_A],
                {MODEL_A: {"rpm": 1, "tpm": 1000, "rpd": 1}},
            )
            self.assertIsNone(restarted_router.reserve(MODEL_A, 100))

    def test_quota_error_falls_back_to_another_available_model(self):
        with tempfile.TemporaryDirectory() as temporary:
            router = self.make_router(
                Path(temporary) / "usage.sqlite3",
                [MODEL_A, MODEL_B],
            )
            calls = []

            class RateLimitError(Exception):
                status_code = 429

            def generate_content(model, contents, config):
                calls.append(model)
                if model == MODEL_A:
                    raise RateLimitError("requests per minute quota reached")
                return SimpleNamespace(
                    usage_metadata=SimpleNamespace(total_token_count=42)
                )

            client = SimpleNamespace(
                models=SimpleNamespace(generate_content=generate_content)
            )
            response, selected = router.generate_content(
                client=client,
                contents=[],
                config=None,
                complexity="standard",
                available_models={MODEL_A, MODEL_B},
                estimated_tokens=100,
            )

            self.assertEqual(selected, MODEL_B)
            self.assertEqual(calls, [MODEL_A, MODEL_B])
            self.assertEqual(router.usage(MODEL_B)["tokensPerMinute"], 42)
            self.assertIsNone(router.reserve(MODEL_A, 100))

    def test_models_with_zero_limits_are_never_routed(self):
        with tempfile.TemporaryDirectory() as temporary:
            router = self.make_router(
                Path(temporary) / "usage.sqlite3",
                [MODEL_A, "gemini-4-neon"],
            )
            candidates = router.candidates(
                "complex",
                {MODEL_A, "gemini-4-neon"},
            )
            self.assertNotIn("gemini-4-neon", candidates)

    def test_retired_gemini_25_flash_is_never_routed(self):
        retired_model = "gemini-2.5-flash"
        with tempfile.TemporaryDirectory() as temporary:
            router = self.make_router(
                Path(temporary) / "usage.sqlite3",
                [MODEL_A, retired_model],
            )
            candidates = router.candidates(
                "complex",
                {MODEL_A, retired_model},
            )
            self.assertNotIn(retired_model, candidates)


if __name__ == "__main__":
    unittest.main()
