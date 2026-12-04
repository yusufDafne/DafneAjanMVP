import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server" / "src"))

from nora.modules.conversations.agent_engine import AgentEngine


YUSUF = {
    "status": "resolved",
    "displayName": "Yusuf Akçakaya",
    "email": "yusufakcakaya@dafneconstruction.com",
}


class CriticalNotificationTests(unittest.IsolatedAsyncioTestCase):
    async def test_notification_uses_registered_yusuf_and_cooldown(self):
        agent = AgentEngine()
        agent.audit = Mock()
        gas_call = AsyncMock(return_value={"sent": True})

        with (
            patch("nora.modules.conversations.agent_engine.resolve_recipient", return_value=YUSUF),
            patch("nora.modules.conversations.agent_engine.gas.call", gas_call),
        ):
            result = await agent.notify_upper_mind("service_outage", "GAS")
            repeated_result = await agent.notify_upper_mind("service_outage", "GAS")

        self.assertTrue(result["sent"])
        self.assertEqual(repeated_result["reason"], "cooldown")
        gas_call.assert_awaited_once()
        action, params = gas_call.await_args.args
        self.assertEqual(action, "gmail_send_email")
        self.assertEqual(params["to"], YUSUF["email"])
        self.assertNotIn("approved", params)  # manuel onay bayrağı kullanılmaz
        self.assertNotIn("secret", params["body"].casefold())

    async def test_notification_does_not_send_without_unique_contact(self):
        agent = AgentEngine()
        agent.audit = Mock()
        gas_call = AsyncMock()

        with (
            patch(
                "nora.modules.conversations.agent_engine.resolve_recipient",
                return_value={"status": "ambiguous"},
            ),
            patch("nora.modules.conversations.agent_engine.gas.call", gas_call),
        ):
            result = await agent.notify_upper_mind("critical_operation_blocked")

        self.assertFalse(result["sent"])
        gas_call.assert_not_awaited()

    async def test_data_quality_alert_uses_fixed_safe_summary_and_registered_contact(self):
        agent = AgentEngine()
        agent.audit = Mock()
        gas_call = AsyncMock(return_value={"sent": True})

        with (
            patch("nora.modules.conversations.agent_engine.resolve_recipient", return_value=YUSUF),
            patch("nora.modules.conversations.agent_engine.gas.call", gas_call),
        ):
            result = await agent.notify_upper_mind(
                "data_quality_review",
                "Satın Alma POG",
            )

        self.assertTrue(result["sent"])
        _, params = gas_call.await_args.args
        self.assertEqual(params["to"], YUSUF["email"])
        self.assertIn("e-tablo sekmesinde", params["body"])
        self.assertNotIn("ST-", params["body"])

    async def test_system_wide_data_quality_alert_uses_fixed_safe_summary(self):
        agent = AgentEngine()
        agent.audit = Mock()
        gas_call = AsyncMock(return_value={"sent": True})

        with (
            patch("nora.modules.conversations.agent_engine.resolve_recipient", return_value=YUSUF),
            patch("nora.modules.conversations.agent_engine.gas.call", gas_call),
        ):
            result = await agent.notify_upper_mind(
                "data_quality_review",
                "SYSTEM_DATA",
            )

        self.assertTrue(result["sent"])
        _, params = gas_call.await_args.args
        self.assertEqual(params["to"], YUSUF["email"])
        self.assertIn("Kaynak: SYSTEM_DATA", params["body"])
        self.assertNotIn("sheet id", params["body"].casefold())

    async def test_nightly_completion_notification_is_not_labeled_critical(self):
        agent = AgentEngine()
        agent.audit = Mock()
        gas_call = AsyncMock(return_value={"sent": True})

        with (
            patch("nora.modules.conversations.agent_engine.resolve_recipient", return_value=YUSUF),
            patch("nora.modules.conversations.agent_engine.gas.call", gas_call),
        ):
            result = await agent.notify_upper_mind(
                "nightly_review_complete",
                "Ajan",
            )

        self.assertTrue(result["sent"])
        _, params = gas_call.await_args.args
        self.assertTrue(params["subject"].startswith("Ajan bildirimi:"))
        self.assertNotIn("kritik", params["body"].casefold())

    async def test_data_quality_notification_uses_interest_match_or_generic_upper_mind_fallback(self):
        agent = AgentEngine()
        notify = AsyncMock(return_value={"sent": True})

        with (
            patch(
                "nora.modules.conversations.agent_engine.find_contact_for_interests",
                return_value={
                    "status": "resolved",
                    "contact": {
                        "displayName": "Ayşe Demir",
                        "email": "ayse.demir@dafneconstruction.com",
                    },
                    "matched": True,
                },
            ),
            patch.object(agent, "notify_upper_mind", notify),
        ):
            matched = await agent.notify_data_quality_contact(
                "data_quality_review",
                "Satın Alma POG",
            )
        self.assertTrue(matched["sent"])
        notify.assert_awaited_once_with(
            "data_quality_review",
            "Satın Alma POG",
            "ayse.demir@dafneconstruction.com",
        )

        notify.reset_mock()
        with (
            patch(
                "nora.modules.conversations.agent_engine.find_contact_for_interests",
                return_value={"status": "not_found"},
            ),
            patch.object(agent, "notify_upper_mind", notify),
        ):
            await agent.notify_data_quality_contact(
                "data_quality_review",
                "PROCUREMENT_DATA",
            )
        notify.assert_awaited_once_with(
            "data_quality_review",
            "SYSTEM_DATA",
        )

        notify.reset_mock()
        with (
            patch(
                "nora.modules.conversations.agent_engine.find_contact_for_interests",
                return_value={
                    "status": "resolved",
                    "contact": {
                        "displayName": "Dafne Erp",
                        "email": "system@dafneconstruction.com",
                    },
                    "matched": True,
                },
            ) as find_contact,
            patch.object(agent, "notify_upper_mind", notify),
        ):
            await agent.notify_data_quality_contact(
                "data_quality_review",
                "Puantaj",
            )
        self.assertIn("puantaj", find_contact.call_args.args[0])
        self.assertIn("mesai", find_contact.call_args.args[0])
        notify.assert_awaited_once_with(
            "data_quality_review",
            "Puantaj",
            "system@dafneconstruction.com",
        )

    def test_error_categories_cover_limits_outages_and_repeats(self):
        agent = AgentEngine()
        self.assertEqual(
            agent._failure_category(RuntimeError("Tool calling exceeded the 10-step limit")),
            "capability_exhausted",
        )
        self.assertEqual(
            agent._failure_category(RuntimeError("503 Service unavailable")),
            "service_outage",
        )

        repeated_error = RuntimeError("same failure")
        self.assertIsNone(agent._failure_category(repeated_error))
        self.assertEqual(agent._failure_category(repeated_error), "repeat_error")


if __name__ == "__main__":
    unittest.main()
