import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server" / "src"))

from nora.modules.work.reminders import schedule_reminder
from nora.modules.work.reminder_scheduler import ReminderStore


YUSUF = {
    "status": "resolved",
    "displayName": "Yusuf Akçakaya",
    "email": "yusufakcakaya@dafneconstruction.com",
}


class ReminderTests(unittest.IsolatedAsyncioTestCase):
    async def test_schedules_internal_email_using_contact_book_address(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = ReminderStore(
                Path(temporary) / "reminders.sqlite3"
            )
            enqueue = Mock(wraps=store.enqueue)
            started_at = datetime.now(timezone.utc)

            with (
                patch("nora.modules.work.reminders.resolve_recipient", return_value=YUSUF),
                patch("nora.modules.work.reminders.reminder_store", store),
            ):
                store.enqueue = enqueue
                result = await schedule_reminder(
                    "Yusuf",
                    10,
                    "Muhasebeye gitmen gerektiğini hatırlat.",
                    "test-reminder",
                )

            self.assertEqual(result["status"], "scheduled")
            self.assertEqual(result["email"], YUSUF["email"])
            enqueue.assert_called_once()
            call = enqueue.call_args.kwargs
            self.assertEqual(call["recipient"], YUSUF["email"])
            self.assertEqual(call["idempotency_key"], "test-reminder")
            scheduled_at = datetime.fromtimestamp(call["run_at"], timezone.utc)
            self.assertGreaterEqual(scheduled_at, started_at + timedelta(minutes=10))
            self.assertLessEqual(
                scheduled_at,
                datetime.now(timezone.utc) + timedelta(minutes=10),
            )

    async def test_does_not_schedule_for_ambiguous_contact(self):
        with patch(
            "nora.modules.work.reminders.resolve_recipient",
            return_value={"status": "ambiguous", "options": []},
        ):
            result = await schedule_reminder("Yusuf", 10, "Hatırlat.")

        self.assertEqual(result["status"], "ambiguous")

    async def test_rejects_invalid_delay_before_contact_or_gas_lookup(self):
        with (
            patch("nora.modules.work.reminders.resolve_recipient") as resolve,
        ):
            with self.assertRaises(ValueError):
                await schedule_reminder("Yusuf", True, "Hatırlat.")

        resolve.assert_not_called()


if __name__ == "__main__":
    unittest.main()
