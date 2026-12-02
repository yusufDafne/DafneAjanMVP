import asyncio
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server" / "src"))

from nora.modules.conversations.agent_engine import AgentEngine


class ContactSelectionTests(unittest.TestCase):
    def test_short_numeric_reply_sends_to_selected_contact(self):
        agent = AgentEngine()
        agent.audit = lambda *args: None
        agent.pending_contact_choices["browser-session"] = {
            "options": [
                {
                    "displayName": "Yusuf Acar",
                    "email": "yusufacar@dafneconstruction.com",
                },
                {
                    "displayName": "Yusuf Akçakaya",
                    "email": "yusufakcakaya@dafneconstruction.com",
                },
            ],
            "subject": "Satın alma bilgisi",
            "body": "Bilgi notu.",
            "expiresAt": time.time() + 60,
        }

        with patch(
            "nora.modules.conversations.agent_engine.gas.call",
            new_callable=AsyncMock,
            return_value={"sent": True},
        ) as send:
            result = asyncio.run(agent.chat("2", "browser-session"))

        self.assertEqual(result["pendingEmails"], [])
        self.assertIn("e-posta gönderildi", result["answer"])
        self.assertEqual(
            send.await_args.args,
            (
                "gmail_send_email",
                {
                    "to": "yusufakcakaya@dafneconstruction.com",
                    "subject": "Satın alma bilgisi",
                    "body": "Bilgi notu.",
                },
            ),
        )
        self.assertFalse(agent.pending_contact_choices)

    def test_short_numeric_reply_schedules_selected_contact_reminder(self):
        agent = AgentEngine()
        agent.audit = lambda *args: None
        agent.pending_contact_choices["browser-session"] = {
            "kind": "reminder",
            "options": [
                {
                    "displayName": "Yusuf Acar",
                    "email": "yusufacar@dafneconstruction.com",
                },
                {
                    "displayName": "Yusuf Akçakaya",
                    "email": "yusufakcakaya@dafneconstruction.com",
                },
            ],
            "delayMinutes": 10,
            "message": "Muhasebeye gitmen gerektiğini hatırlat.",
            "idempotencyKey": "contact-selection-reminder",
            "expiresAt": time.time() + 60,
        }
        scheduled = {
            "status": "scheduled",
            "recipient": "Yusuf Akçakaya",
            "email": "yusufakcakaya@dafneconstruction.com",
            "runAtIso": "2026-11-27T11:10:00+00:00",
            "taskId": 2,
        }

        with patch(
            "nora.modules.conversations.agent_engine.schedule_reminder",
            new_callable=AsyncMock,
            return_value=scheduled,
        ) as schedule:
            result = asyncio.run(agent.chat("2", "browser-session"))

        self.assertEqual(schedule.await_args.args[:3], (
            "yusufakcakaya@dafneconstruction.com",
            10,
            "Muhasebeye gitmen gerektiğini hatırlat.",
        ))
        self.assertTrue(schedule.await_args.args[3])
        self.assertIn("kuruldu", result["answer"])
        self.assertEqual(result["pendingEmails"], [])


if __name__ == "__main__":
    unittest.main()
