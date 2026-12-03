import asyncio
import tempfile
import unittest
from pathlib import Path

from nora.platform.queue.work_queue import WorkQueue
from nora.platform.queue.worker import WorkWorker


class WorkQueueTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.queue = WorkQueue(Path(self.temp_dir.name) / "queue.sqlite3")

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_idempotent_enqueue_and_priority_order(self):
        first = self.queue.enqueue(
            "low",
            {"value": 1},
            priority=20,
            idempotency_key="same-request",
        )
        duplicate = self.queue.enqueue(
            "different",
            {"value": 2},
            priority=1,
            idempotency_key="same-request",
        )
        urgent = self.queue.enqueue("urgent", {}, priority=1)

        self.assertEqual(first.id, duplicate.id)
        self.assertEqual(self.queue.claim_next("worker").id, urgent.id)
        self.assertEqual(self.queue.claim_next("worker").id, first.id)

    def test_latest_returns_most_recent_job_and_persisted_result(self):
        older = self.queue.enqueue("sheet_template_index", {})
        latest = self.queue.enqueue("sheet_template_index", {"aiIntensity": "high"})
        self.queue.complete(
            self.queue.claim_next("worker").id,
            "worker",
            {"older": True},
        )
        self.queue.complete(
            self.queue.claim_next("worker").id,
            "worker",
            {"status": "completed"},
        )

        result = self.queue.latest("sheet_template_index")

        self.assertEqual(result["id"], latest.id)
        self.assertEqual(result["result"], {"status": "completed"})
        self.assertEqual(result["attempts"], 1)
        self.assertEqual(result["maxAttempts"], 3)
        self.assertGreaterEqual(result["createdAt"], older.created_at)

    def test_latest_active_prefers_active_job_over_a_newer_completed_job(self):
        older = self.queue.enqueue("idea_generation", {})
        self.assertEqual(self.queue.claim_next("worker-a").id, older.id)
        newer = self.queue.enqueue("idea_generation", {})
        claimed_newer = self.queue.claim_next("worker-b")
        self.assertEqual(claimed_newer.id, newer.id)
        self.queue.complete(newer.id, "worker-b", {"status": "generated"})

        self.assertEqual(self.queue.latest("idea_generation")["id"], newer.id)
        self.assertEqual(
            self.queue.latest_active("idea_generation")["id"],
            older.id,
        )

    def test_approval_cancel_and_running_cancel_request(self):
        awaiting = self.queue.enqueue("review", {}, requires_approval=True)
        self.assertIsNone(self.queue.claim_next("worker"))
        self.assertTrue(self.queue.approve(awaiting.id, True))
        claimed = self.queue.claim_next("worker")
        self.assertEqual(claimed.id, awaiting.id)

        self.assertTrue(self.queue.cancel(claimed.id))
        self.queue.complete(claimed.id, "worker", {"done": True})
        self.assertEqual(self.queue.get(claimed.id).status, "cancelled")

    def test_expired_final_attempt_fails_and_stale_owner_cannot_complete(self):
        item = self.queue.enqueue(
            "limited",
            {},
            max_attempts=1,
            available_at=100,
        )
        claimed = self.queue.claim_next("worker-a", lease_seconds=1, now=100)
        self.assertEqual(claimed.id, item.id)

        self.assertIsNone(self.queue.claim_next("worker-b", now=101))
        self.assertEqual(self.queue.get(item.id).status, "failed")
        with self.assertRaises(ValueError):
            self.queue.complete(item.id, "worker-a")

    def test_retry_lease_renewal_and_worker_completion(self):
        item = self.queue.enqueue("retry", {}, max_attempts=2)
        claimed = self.queue.claim_next("worker", lease_seconds=10)
        self.assertTrue(
            self.queue.renew_lease(
                item.id,
                "worker",
                lease_seconds=20,
            )
        )
        self.assertEqual(
            self.queue.fail(
                item.id,
                "worker",
                error_code="TemporaryError",
                retryable=True,
            ),
            "queued",
        )

        async def handler(payload):
            return {"processed": True}

        worker = WorkWorker(self.queue, "worker", {"retry": handler})
        self.assertTrue(asyncio.run(worker.run_once()))
        self.assertEqual(self.queue.get(item.id).status, "completed")


if __name__ == "__main__":
    unittest.main()
