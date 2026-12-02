import asyncio
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server" / "src"))

from nora.modules.mail.scheduled_mail import ScheduledMailStore
from nora.platform.operation_log import OperationEventStore
from nora.platform.database.connection import database_connection
from nora.platform.queue.work_queue import WorkQueue
from nora.platform.queue.worker import WorkWorker


class OperationEventStoreTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temporary.name) / "nora.sqlite3"
        self.store = OperationEventStore(self.db_path)

    def tearDown(self):
        self.temporary.cleanup()

    def test_records_safe_metadata_and_provides_failure_summary(self):
        self.store.record(
            "gas",
            "sheets.metadata",
            "failed",
            duration_ms=60000,
            error_type="ReadTimeout",
            http_status=None,
            correlation_id="request-123",
            resource_id="abcdefghijklmnopqrstuvwx1234567890",
        )
        self.store.record(
            "anthropic",
            "messages.create",
            "succeeded",
            duration_ms=250,
        )

        recent = self.store.recent()
        summary = self.store.summary()

        self.assertEqual(len(recent), 2)
        failed = next(item for item in recent if item["status"] == "failed")
        self.assertEqual(failed["errorType"], "ReadTimeout")
        self.assertEqual(failed["resourceId"], "abcdefghijklmnopqrstuvwx1234567890")
        self.assertEqual(summary["failed"], 1)
        self.assertEqual(
            next(
                item for item in summary["byOperation"]
                if item["operation"] == "sheets.metadata"
            )["failed"],
            1,
        )
        self.assertNotIn("body", failed)
        self.assertNotIn("response", failed)

    def test_rejects_sensitive_or_unbounded_values(self):
        with self.assertRaisesRegex(ValueError, "safe label"):
            self.store.record(
                "gas",
                "call",
                "failed",
                error_code="secret=value",
            )
        with self.assertRaisesRegex(ValueError, "safe identifier"):
            self.store.record(
                "gas",
                "call",
                "failed",
                correlation_id="sender@example.com",
            )

    def test_background_work_records_lifecycle_without_payload(self):
        queue = WorkQueue(self.db_path)
        item = queue.enqueue(
            "diagnostic_test",
            {"private": "must not be logged"},
        )
        worker = WorkWorker(
            queue,
            "test-worker",
            {"diagnostic_test": lambda _payload: {"status": "completed"}},
            operation_store=self.store,
        )

        self.assertTrue(asyncio.run(worker.run_once()))

        events = self.store.recent()
        self.assertEqual(
            [event["status"] for event in reversed(events)],
            ["started", "succeeded"],
        )
        self.assertTrue(all(event["correlationId"] == item.id for event in events))
        self.assertNotIn("private", str(events))
        self.assertNotIn("must not be logged", str(events))

    def test_stale_inbound_processing_is_detectable_without_exposing_email(self):
        mail = ScheduledMailStore(self.db_path)
        mail.record_inbox_messages([{
            "messageId": "message-private-id",
            "from": "Internal <user@dafneconstruction.com>",
            "subject": "Sensitive subject",
            "date": "2026-12-01T10:00:00Z",
        }])
        mail.mark_processing_started("message-private-id")
        with database_connection(self.db_path) as connection:
            connection.execute(
                """
                UPDATE inbound_mail_processing
                SET updated_at = ?, started_at = ?
                WHERE message_id = ?
                """,
                (1000, 1000, "message-private-id"),
            )

        summary = mail.stale_processing_summary(
            now=2000,
            stale_after_seconds=500,
        )
        events = self.store.recent(since_seconds=90 * 24 * 60 * 60)

        self.assertEqual(summary["processingCount"], 1)
        self.assertEqual(summary["staleCount"], 1)
        self.assertEqual(summary["oldestStaleSeconds"], 1000)
        self.assertNotIn("Sensitive subject", str(events))
        self.assertNotIn("user@dafneconstruction.com", str(events))
        self.assertNotIn("message-private-id", str(events))
        self.assertEqual(
            [event["status"] for event in events if event["component"] == "mail"],
            ["started"],
        )


if __name__ == "__main__":
    unittest.main()
