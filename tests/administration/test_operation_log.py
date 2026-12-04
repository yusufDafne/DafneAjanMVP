import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server" / "src"))

from nora.modules.mail.scheduled_mail import ScheduledMailStore
from nora.platform.operation_log import OperationEventStore
from nora.platform import operation_log
from nora.platform.operation_log import OPERATION_CONTEXT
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
        self.assertEqual(failed["mode"], "day")
        self.assertEqual(failed["runId"], "request-123")
        self.assertEqual(summary["failed"], 1)
        self.assertEqual(summary["retention"]["eventCount"], 2)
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

    def test_agentic_audit_uses_central_schema_and_redacts_content(self):
        context_token = OPERATION_CONTEXT.set(("chat-0123456789abcdef", "day"))
        try:
            self.store.record_audit(
                "model_selected",
                {
                    "model": "gemini-3.8-flash",
                    "complexity": "complex",
                    "ideaCount": 2,
                    "message": "private prompt content",
                    "to": "person@example.com",
                },
            )
            self.store.record_audit(
                "critical_notification_failed",
                {"error": "RuntimeError: sensitive error details"},
            )
        finally:
            OPERATION_CONTEXT.reset(context_token)

        events = self.store.recent()
        event = next(item for item in events if item["operation"] == "model_selected")
        self.assertEqual(event["mode"], "day")
        self.assertEqual(event["runId"], "chat-0123456789abcdef")
        self.assertEqual(event["provider"], "gemini")
        self.assertEqual(event["model"], "gemini-3.8-flash")
        filtered = self.store.recent(
            mode="day",
            run_id="chat-0123456789abcdef",
        )
        self.assertEqual(
            {event["operation"] for event in filtered},
            {"model_selected", "critical_notification_failed"},
        )
        self.assertEqual(
            event["metadata"],
            {"model": "gemini-3.8-flash", "complexity": "complex", "ideaCount": 2},
        )
        self.assertNotIn("private prompt content", str(event))
        self.assertNotIn("person@example.com", str(event))
        failed = next(
            item for item in events
            if item["operation"] == "critical_notification_failed"
        )
        self.assertEqual(failed["errorType"], "RuntimeError")
        self.assertEqual(failed["notificationStatus"], "failed")
        self.assertNotIn("sensitive error details", str(failed))

    def test_imports_legacy_jsonl_once_with_redacted_metadata(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            db_path = root / "nora.sqlite3"
            workspace = root / "workspace"
            workspace.mkdir()
            audit_path = workspace / "audit_logs.jsonl"
            audit_path.write_text(
                json.dumps({
                    "time": "2026-12-01T10:00:00+00:00",
                    "kind": "model_selected",
                    "data": {
                        "model": "claude-sonnet-5-5",
                        "message": "private prompt",
                        "to": "person@example.com",
                    },
                }) + "\n",
                encoding="utf-8",
            )
            with (
                patch.object(operation_log, "DATABASE_PATH", db_path),
                patch.object(operation_log, "WORKSPACE_DIR", workspace),
            ):
                OperationEventStore(db_path)
                OperationEventStore(db_path)
                with database_connection(db_path) as connection:
                    rows = connection.execute(
                        """
                        SELECT mode, run_id, provider, model_name, metadata_json
                        FROM operation_events WHERE source_key LIKE 'legacy-audit-%'
                        """
                    ).fetchall()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["mode"], "legacy_unknown")
            self.assertIsNone(rows[0]["run_id"])
            self.assertEqual(rows[0]["provider"], "anthropic")
            self.assertNotIn("private prompt", rows[0]["metadata_json"])
            self.assertNotIn("person@example.com", rows[0]["metadata_json"])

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

    def test_work_runs_are_recorded_in_the_agent_run_ledger(self):
        from nora.platform.ai_exchange_log import AgentRunLedger
        from nora.modules.administration.ai_provider_settings import (
            AIProviderSettingsStore,
        )

        queue = WorkQueue(self.db_path)
        skipped = queue.enqueue("idea_generation", {})
        worker = WorkWorker(
            queue,
            "test-worker",
            {"idea_generation": lambda _p: {"status": "skipped", "reason": "api_disabled"}},
            operation_store=self.store,
        )
        asyncio.run(worker.run_once())
        ledger = AgentRunLedger(self.db_path)
        run = ledger.recent()[0]
        self.assertEqual(
            (run["run_id"], run["status"], run["skip_reason"]),
            (skipped.id, "skipped", "api_disabled"),
        )

        def boom(_payload):
            raise RuntimeError("model unavailable")

        failed = queue.enqueue("idea_generation", {"n": 2})
        worker.handlers["idea_generation"] = boom
        asyncio.run(worker.run_once())
        failed_run = next(r for r in ledger.recent() if r["run_id"] == failed.id)
        self.assertEqual(failed_run["status"], "failed")
        self.assertIn("model unavailable", failed_run["error_message"])

        settings = AIProviderSettingsStore(self.db_path)
        settings.save_gemini_settings(True, ["gemini-3.1-flash-lite"])
        with database_connection(self.db_path) as connection:
            history = connection.execute(
                "SELECT provider, enabled FROM ai_provider_settings_history"
            ).fetchall()
        self.assertEqual([tuple(row) for row in history], [("gemini", 1)])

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
