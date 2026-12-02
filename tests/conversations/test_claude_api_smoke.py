import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server" / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts import test_claude_api


class ClaudeApiSmokeTestTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.client.messages.create.return_value = SimpleNamespace(
            usage=SimpleNamespace(input_tokens=12, output_tokens=8),
            content=[SimpleNamespace(type="text", text="Merhaba.")],
        )
        self.router = Mock()

    def test_smoke_test_requests_haiku_and_reports_usage(self):
        self.router.select_model.return_value = "claude-haiku-current"
        self.router.model_family.return_value = "haiku"

        with (
            patch.object(
                test_claude_api,
                "settings",
                SimpleNamespace(anthropic_api_key="test-key"),
            ),
            patch.object(test_claude_api, "Anthropic", return_value=self.client),
            patch.object(
                test_claude_api,
                "ClaudeModelRouter",
                return_value=self.router,
            ),
        ):
            result = test_claude_api.test_claude_api()

        self.router.select_model.assert_called_once_with(self.client, "simple")
        self.client.messages.create.assert_called_once()
        self.assertEqual(
            self.client.messages.create.call_args.kwargs["model"],
            "claude-haiku-current",
        )
        self.assertEqual(result["usage"]["total_tokens"], 20)
        self.router.record_usage.assert_called_once_with(
            "claude-haiku-current",
            12,
            8,
        )

    def test_smoke_test_refuses_sonnet_fallback(self):
        self.router.select_model.return_value = "claude-sonnet-current"
        self.router.model_family.return_value = "sonnet"

        with (
            patch.object(
                test_claude_api,
                "settings",
                SimpleNamespace(anthropic_api_key="test-key"),
            ),
            patch.object(test_claude_api, "Anthropic", return_value=self.client),
            patch.object(
                test_claude_api,
                "ClaudeModelRouter",
                return_value=self.router,
            ),
        ):
            with self.assertRaisesRegex(RuntimeError, "refusing to send"):
                test_claude_api.test_claude_api()

        self.client.messages.create.assert_not_called()
        self.router.record_usage.assert_not_called()


if __name__ == "__main__":
    unittest.main()
