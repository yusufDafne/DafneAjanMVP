import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "server" / "src"))

from nora.adapters.gemini.model_adapter import (  # noqa: E402
    CHAT_CALL_TIMEOUT_MS,
    GEMINI_CALL_TIMEOUT_MS,
    call_timeout_ms,
)
from nora.platform.operation_log import OPERATION_CONTEXT  # noqa: E402


class GeminiTimeoutTests(unittest.TestCase):
    def check(self, context, expected):
        token = OPERATION_CONTEXT.set(context)
        try:
            self.assertEqual(call_timeout_ms(), expected)
        finally:
            OPERATION_CONTEXT.reset(token)

    def test_live_chat_uses_short_timeout_others_keep_long(self):
        self.check(("chat-abc", "day"), CHAT_CALL_TIMEOUT_MS)
        self.check(("chat-abc", "background"), GEMINI_CALL_TIMEOUT_MS)  # e-posta modu
        self.check(("nightly-1", "nightly"), GEMINI_CALL_TIMEOUT_MS)
        self.check(None, GEMINI_CALL_TIMEOUT_MS)
        self.assertLess(CHAT_CALL_TIMEOUT_MS, GEMINI_CALL_TIMEOUT_MS)


if __name__ == "__main__":
    unittest.main()
