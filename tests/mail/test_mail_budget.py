import asyncio
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server" / "src"))

from nora.adapters.google_apps_script.mcp_bridge import GasRemoteError
from nora.modules.administration.admin_registry import AdminRegistryStore
from nora.modules.conversations.turn_signals import extract_signals
from nora.modules.mail.mail_budget import MailBudget, MailBudgetExceeded
from nora.modules.monitoring.sheet_discovery import SheetDiscoveryStore
from nora.platform import degradation


class FakeGas:
    def __init__(self, remaining):
        self.remaining = remaining
        self.calls = 0

    async def call(self, action, params=None):
        self.calls += 1
        if isinstance(self.remaining, Exception):
            raise self.remaining
        return {"ok": True, "mailQuotaRemaining": self.remaining}


class MailBudgetTests(unittest.TestCase):
    def run_async(self, coroutine):
        return asyncio.run(coroutine)

    def test_priorities_share_the_quota(self):
        budget = MailBudget(FakeGas(15))
        self.assertTrue(self.run_async(budget.allows("forward")))
        self.assertTrue(self.run_async(budget.allows("reply")))
        self.assertFalse(self.run_async(budget.allows("notification")))
        self.assertFalse(self.run_async(budget.allows("reminder_bulk")))
        zero = MailBudget(FakeGas(0))
        self.assertTrue(self.run_async(zero.allows("critical")))
        self.assertFalse(self.run_async(zero.allows("reply")))

    def test_quota_is_cached_and_reserve_counts_down(self):
        gas = FakeGas(12)
        budget = MailBudget(gas)
        self.run_async(budget.reserve("reply"))
        self.run_async(budget.reserve("reply"))  # 11 → 10
        with self.assertRaises(MailBudgetExceeded) as raised:
            self.run_async(budget.reserve("reply"))
        self.assertEqual(gas.calls, 1)  # saatlik önbellek
        self.assertIn("quota", str(raised.exception))  # hatırlatma bunu geçici sayıp yeniden dener

    def test_unknown_quota_lets_only_urgent_mail_through(self):
        budget = MailBudget(FakeGas(RuntimeError("down")))
        self.assertTrue(self.run_async(budget.allows("reply")))
        self.assertFalse(self.run_async(budget.allows("notification")))

    def test_low_quota_alert_is_sent_once_per_day(self):
        sent = []

        async def alert(remaining):
            sent.append(remaining)

        budget = MailBudget(FakeGas(18), alert=alert)
        for _ in range(3):
            self.run_async(budget.allows("reply"))
        self.assertEqual(sent, [18])

    def test_disabled_budget_never_calls_gas(self):
        gas = FakeGas(0)
        budget = MailBudget(gas, enabled=False)
        self.assertTrue(self.run_async(budget.allows("reminder_bulk")))
        self.assertEqual(gas.calls, 0)


class DegradationTests(unittest.TestCase):
    def test_errors_map_to_plain_messages_and_signals(self):
        message, kind = degradation.user_message(httpx.ReadTimeout("slow"))
        self.assertEqual(kind, "gas_timeout")
        self.assertIn("Google tarafı", message)
        self.assertEqual(degradation.user_message(GasRemoteError("Service invoked too many times: quota"))[1],
                         "gas_busy")
        self.assertEqual(degradation.user_message(RuntimeError("429 RESOURCE_EXHAUSTED"))[1], "ai_busy")
        message, kind = degradation.user_message(RuntimeError("beklenmeyen ayrıntı /secret/path"))
        self.assertIsNone(kind)
        self.assertNotIn("secret", message)
        signals = extract_signals([{"step": "degraded", "kind": "gas_timeout"}], "")["signals"]
        self.assertEqual(signals, ["degraded:gas_timeout"])


class DiscoveryPriorityTests(unittest.TestCase):
    def test_source_with_more_due_ai_notes_is_claimed_first(self):
        with tempfile.TemporaryDirectory() as temporary:
            db = Path(temporary) / "nora.sqlite3"
            registry = AdminRegistryStore(db)
            store = SheetDiscoveryStore(db)
            registry.register_sheet("a" * 40, "A kaynağı", "Test")
            registry.register_sheet("b" * 40, "B kaynağı", "Test")
            with closing(sqlite3.connect(db)) as connection, connection:
                connection.execute(
                    "CREATE TABLE sheet_ai_context_notes (spreadsheet_id TEXT, status TEXT, next_review_at REAL)")
                connection.executemany("INSERT INTO sheet_ai_context_notes VALUES (?, ?, ?)",
                                       [("b" * 40, "CURRENT", 0), ("b" * 40, "STALE", 9e9),
                                        ("a" * 40, "CURRENT", 9e9)])
            self.assertEqual(store.claim_next_source(now=1000)["spreadsheet_id"], "b" * 40)


if __name__ == "__main__":
    unittest.main()
