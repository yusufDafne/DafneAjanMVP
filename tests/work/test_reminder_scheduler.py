import asyncio
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server" / "src"))

from nora.modules.work.reminder_scheduler import LocalReminderScheduler, ReminderStore


class ReminderSchedulerTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.store = ReminderStore(Path(self.temporary.name) / "reminders.sqlite3")

    def tearDown(self):
        self.temporary.cleanup()

    def enqueue(self, run_at=None, idempotency_key="reminder-1"):
        return self.store.enqueue(
            run_at=run_at if run_at is not None else time.time() + 60,
            idempotency_key=idempotency_key,
            recipient="yusufakcakaya@dafneconstruction.com",
            subject="Hatırlatma",
            body="Muhasebeye gitmeniz gerekiyor.",
        )

    def test_reminder_persists_and_idempotent_enqueue_returns_same_task(self):
        first = self.enqueue()
        duplicate = self.enqueue(idempotency_key="reminder-1")

        self.assertEqual(first["id"], duplicate["id"])
        self.assertFalse(first["duplicate"])
        self.assertTrue(duplicate["duplicate"])
        self.assertEqual(self.store.status_counts(), {"PENDING": 1})

    def test_claiming_due_task_is_single_and_marks_sending(self):
        self.enqueue(run_at=time.time() - 1)

        task = self.store.claim_due()

        self.assertIsNotNone(task)
        self.assertEqual(task["attempts"], 1)
        self.assertIsNone(self.store.claim_due())
        self.assertEqual(self.store.status_counts(), {"SENDING": 1})

    def test_interrupted_send_is_held_for_review_not_resent(self):
        self.enqueue(run_at=time.time() - 1)
        task = self.store.claim_due()

        self.assertEqual(self.store.recover_interrupted(), 1)

        self.assertIsNone(self.store.claim_due())
        self.assertEqual(self.store.status_counts(), {"NEEDS_REVIEW": 1})

    def test_due_task_is_delivered_and_marked_sent(self):
        async def verify():
            self.enqueue(run_at=time.time() - 1)
            delivered = asyncio.Event()

            async def sender(task):
                self.assertEqual(task["recipient"], "yusufakcakaya@dafneconstruction.com")
                delivered.set()
                return {"sent": True}

            scheduler = LocalReminderScheduler(sender, self.store, poll_seconds=0.02)
            worker = asyncio.create_task(scheduler.run())
            try:
                await asyncio.wait_for(delivered.wait(), timeout=2)
                self.assertTrue(self.store.is_worker_running())
            finally:
                await scheduler.stop()
                await asyncio.wait_for(worker, timeout=2)

            self.assertEqual(self.store.status_counts(), {"SENT": 1})
            self.assertFalse(self.store.is_worker_running())

        asyncio.run(verify())

    def test_worker_discovers_reminder_enqueued_by_another_process(self):
        async def verify():
            delivered = asyncio.Event()

            async def sender(task):
                delivered.set()
                return {"sent": True}

            scheduler = LocalReminderScheduler(
                sender,
                self.store,
                poll_seconds=0.02,
            )
            worker = asyncio.create_task(scheduler.run())
            try:
                await asyncio.sleep(0.05)
                self.enqueue(run_at=time.time() - 1)
                await asyncio.wait_for(delivered.wait(), timeout=2)
            finally:
                await scheduler.stop()
                await asyncio.wait_for(worker, timeout=2)

            self.assertEqual(self.store.status_counts(), {"SENT": 1})

        asyncio.run(verify())

    def test_worker_rejects_nonpositive_poll_interval(self):
        with self.assertRaisesRegex(ValueError, "greater than zero"):
            LocalReminderScheduler(lambda _: None, self.store, poll_seconds=0)


if __name__ == "__main__":
    unittest.main()
