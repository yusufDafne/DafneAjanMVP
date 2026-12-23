import hashlib
import asyncio
import sqlite3
import sys
import tempfile
import time
import unittest
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server" / "src"))

from nora.modules.mail.scheduled_mail import (
    MorningMailWorker,
    ScheduledMailStore,
    _bounded_thread_history,
)
from nora.modules.administration.maintenance_mode import MaintenanceStore
from nora.modules.planning.development_backlog import DevelopmentIdeaStore
from nora.modules.contacts.contact_store import register_internal_contact


class ScheduledMailStoreTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        root = Path(self.temporary.name)
        self.store = ScheduledMailStore(
            root / "mail.sqlite3",
            root / "contacts.sqlite3",
        )

    def tearDown(self):
        self.temporary.cleanup()

    def test_existing_scan_state_schema_is_migrated(self):
        with tempfile.TemporaryDirectory() as temporary:
            db_path = Path(temporary) / "mail.sqlite3"
            with closing(sqlite3.connect(db_path)) as connection:
                connection.execute(
                    """
                    CREATE TABLE mail_scan_state (
                        id INTEGER PRIMARY KEY CHECK(id = 1),
                        last_scan_at REAL,
                        last_status TEXT
                    )
                    """
                )
                connection.execute(
                    "INSERT INTO mail_scan_state (id, last_scan_at, last_status) "
                    "VALUES (1, 123.0, 'COMPLETED')"
                )
                connection.commit()

            store = ScheduledMailStore(db_path, Path(temporary) / "contacts.sqlite3")

            state = store.scan_state()
            self.assertEqual(state["last_scan_at"], 123.0)
            self.assertEqual(state["last_status"], "COMPLETED")
            self.assertIsNone(state["next_scan_at"])

    def test_existing_inbound_mail_schema_is_migrated(self):
        with tempfile.TemporaryDirectory() as temporary:
            db_path = Path(temporary) / "mail.sqlite3"
            with closing(sqlite3.connect(db_path)) as connection:
                connection.execute(
                    """
                    CREATE TABLE inbound_mail (
                        message_id TEXT PRIMARY KEY,
                        from_name TEXT NOT NULL,
                        from_email TEXT NOT NULL,
                        subject TEXT NOT NULL,
                        received_at TEXT NOT NULL,
                        body TEXT NOT NULL,
                        status TEXT NOT NULL,
                        updated_at REAL NOT NULL
                    )
                    """
                )
                connection.execute(
                    """
                    INSERT INTO inbound_mail (
                        message_id, from_name, from_email, subject,
                        received_at, body, status, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        "legacy-message",
                        "Yusuf",
                        "yusufakcakaya@dafneconstruction.com",
                        "Old",
                        "2026-06-01T07:00:00Z",
                        "",
                        "RECEIVED",
                        1.0,
                    ),
                )
                connection.commit()

            store = ScheduledMailStore(db_path)

            with closing(sqlite3.connect(db_path)) as connection:
                columns = {
                    row[1] for row in connection.execute(
                        "PRAGMA table_info(inbound_mail)"
                    )
                }
                thread_id = connection.execute(
                    "SELECT thread_id FROM inbound_mail WHERE message_id = ?",
                    ("legacy-message",),
                ).fetchone()[0]
            self.assertIn("body_saved_at", columns)
            self.assertIn("thread_id", columns)
            self.assertEqual(thread_id, "legacy-message")

    def test_scans_and_remembers_internal_and_external_senders_without_external_body(self):
        messages = [
            {
                "messageId": "msg-internal",
                "from": "Yusuf Akçakaya <yusufakcakaya@dafneconstruction.com>",
                "subject": "Rapor",
                "date": "2026-06-01T07:00:00Z",
                "body": "Lütfen raporu incele.",
            },
            {
                "messageId": "msg-external",
                "from": "Outside Contact <outside@example.com>",
                "subject": "Teklif",
                "date": "2026-06-01T07:01:00Z",
                "body": "Dış e-posta içeriği saklanmamalı.",
            },
        ]

        first = self.store.record_inbox_messages(messages)
        duplicate = self.store.record_inbox_messages(messages)

        self.assertEqual(first, {"internal": 1, "external": 1})
        self.assertEqual(duplicate, {"internal": 0, "external": 0})
        self.assertEqual(len(self.store.pending_inbound()), 1)
        with closing(sqlite3.connect(self.store.db_path)) as connection:
            internal_body = connection.execute(
                "SELECT body FROM inbound_mail WHERE message_id = 'msg-internal'"
            ).fetchone()[0]
            external_body, external_status = connection.execute(
                "SELECT body, status FROM inbound_mail WHERE message_id = 'msg-external'"
            ).fetchone()
            contact = connection.execute(
                "SELECT affiliation, identity_source FROM observed_mail_contacts "
                "WHERE email = 'outside@example.com'"
            ).fetchone()
        self.assertEqual(internal_body, "")
        self.assertEqual(external_body, "")
        self.assertEqual(external_status, "EXTERNAL_REVIEW")
        self.assertEqual(contact, ("external", "email_header"))

    def test_internal_body_is_saved_privately_and_expires_after_retention(self):
        self.store.record_inbox_messages([{
            "messageId": "msg-retained",
            "threadId": "thread-retained",
            "from": "Yusuf <yusufakcakaya@dafneconstruction.com>",
            "subject": "Rapor",
            "date": "2026-06-01T07:00:00Z",
        }])
        saved_at = 1_800_000_000.0
        self.store.save_inbound_body(
            "msg-retained",
            "Raporu incele.",
            now=saved_at,
        )

        with closing(sqlite3.connect(self.store.db_path)) as connection:
            body, body_saved_at, thread_id = connection.execute(
                "SELECT body, body_saved_at, thread_id FROM inbound_mail "
                "WHERE message_id = 'msg-retained'"
            ).fetchone()
        self.assertEqual(body, "Raporu incele.")
        self.assertEqual(body_saved_at, saved_at)
        self.assertEqual(thread_id, "thread-retained")
        self.assertNotIn("body", self.store.list_inbound_requests()[0])

        expired_count = self.store.expire_inbound_bodies(
            saved_at + 90 * 24 * 60 * 60 + 1,
        )
        with closing(sqlite3.connect(self.store.db_path)) as connection:
            expired_body, expired_at = connection.execute(
                "SELECT body, body_saved_at FROM inbound_mail "
                "WHERE message_id = 'msg-retained'"
            ).fetchone()
        self.assertEqual(expired_count, 1)
        self.assertEqual(expired_body, "")
        self.assertIsNone(expired_at)

    def test_external_body_cannot_be_saved(self):
        self.store.record_inbox_messages([{
            "messageId": "msg-external-body",
            "from": "Outside <outside@example.com>",
            "subject": "Offer",
            "date": "2026-06-01T07:00:00Z",
        }])

        with self.assertRaises(ValueError):
            self.store.save_inbound_body(
                "msg-external-body",
                "External content.",
            )

    def test_draft_requires_exact_internal_sender_and_send_can_only_be_claimed_once(self):
        self.store.record_inbox_messages([{
            "messageId": "msg-1",
            "threadId": "thread-draft",
            "from": "Yusuf <yusufakcakaya@dafneconstruction.com>",
            "subject": "Durum",
            "date": "2026-06-01T07:00:00Z",
            "body": "Durum bilgisini paylaşır mısın?",
        }])
        inbound = self.store.pending_inbound()[0]

        with self.assertRaisesRegex(ValueError, "does not match"):
            self.store.create_draft(
                inbound["message_id"],
                "other@dafneconstruction.com",
                "Re: Durum",
                "Yanıt",
            )
        draft = self.store.create_draft(
            inbound["message_id"],
            "yusufakcakaya@dafneconstruction.com",
            "Re: Durum",
            "Bilgiyi kontrol edip paylaşacağım.",
        )
        claimed = self.store.claim_draft_send(draft["approval_id"])
        self.assertEqual(claimed["status"], "SENDING")
        self.assertEqual(claimed["thread_id"], "thread-draft")
        with self.assertRaisesRegex(ValueError, "missing, sending"):
            self.store.claim_draft_send(draft["approval_id"])
        self.store.mark_draft_sent(draft["approval_id"])
        self.assertEqual(
            self.store.get_draft(draft["approval_id"])["status"],
            "SENT",
        )
        self.assertEqual(self.store.pending_inbound(), [])

    def test_admin_review_reply_moves_to_sent_and_replied(self):
        self.store.record_inbox_messages([{
            "messageId": "msg-review",
            "threadId": "thread-review",
            "from": "Yusuf <yusufakcakaya@dafneconstruction.com>",
            "subject": "Rapor",
            "date": "2026-06-01T07:00:00Z",
            "body": "İncelenmesi gereken ileti.",
        }])
        self.store.save_inbound_body(
            "msg-review",
            "İncelenmesi gereken ileti.",
        )
        self.store.mark_processing_started("msg-review")
        self.store.set_inbound_status("msg-review", "NEEDS_REVIEW")
        self.store.finish_processing(
            "msg-review",
            "NEEDS_REVIEW",
            "unsafe_thread_recipients_require_review",
        )

        review = self.store.get_review_request("msg-review")
        self.assertEqual(review["body"], "İncelenmesi gereken ileti.")
        with self.assertRaisesRegex(ValueError, "gövdesi boş"):
            self.store.create_review_reply_draft(
                "msg-review",
                "Re: Rapor",
                "",
            )

        draft = self.store.create_review_reply_draft(
            "msg-review",
            "Re: Rapor",
            "İletiyi inceledim.",
        )

        self.assertEqual(draft["to_email"], "yusufakcakaya@dafneconstruction.com")
        self.assertEqual(draft["thread_id"], "thread-review")
        self.assertEqual(draft["status"], "AWAITING_APPROVAL")
        self.store.claim_draft_send(draft["approval_id"])
        self.store.mark_review_reply_sent(draft["approval_id"])
        self.assertEqual(
            self.store.get_draft(draft["approval_id"])["status"],
            "SENT",
        )
        self.assertIsNone(self.store.get_review_request("msg-review"))
        request = self.store.list_inbound_requests()[0]
        self.assertEqual(request["work_status"], "REPLIED")
        self.assertEqual(request["outcome"], "admin_review_reply_sent")

    def test_admin_review_can_dismiss_and_external_messages_are_not_exposed(self):
        self.store.record_inbox_messages([{
            "messageId": "msg-review-dismiss",
            "from": "Yusuf <yusufakcakaya@dafneconstruction.com>",
            "subject": "Gereksiz",
            "date": "2026-06-01T07:00:00Z",
            "body": "Gözden geçirilecek ileti.",
        }])
        self.store.mark_processing_started("msg-review-dismiss")
        self.store.set_inbound_status("msg-review-dismiss", "NEEDS_REVIEW")
        self.store.finish_processing(
            "msg-review-dismiss",
            "NEEDS_REVIEW",
            "escalated_for_review",
        )
        self.store.dismiss_review_request("msg-review-dismiss")
        self.assertIsNone(self.store.get_review_request("msg-review-dismiss"))
        dismissed = self.store.list_inbound_requests()[0]
        self.assertEqual(dismissed["work_status"], "IGNORED")
        self.assertEqual(dismissed["outcome"], "admin_review_dismissed")

        self.store.record_inbox_messages([{
            "messageId": "msg-external-review",
            "from": "Outside <outside@example.com>",
            "subject": "External",
            "date": "2026-06-01T08:00:00Z",
        }])
        self.store.mark_processing_started("msg-external-review")
        self.store.set_inbound_status("msg-external-review", "NEEDS_REVIEW")
        self.store.finish_processing(
            "msg-external-review",
            "NEEDS_REVIEW",
            "escalated_for_review",
        )
        self.assertIsNone(self.store.get_review_request("msg-external-review"))

    def test_external_reply_creates_admin_approval_draft(self):
        self.store.record_inbox_messages([{
            "messageId": "msg-external",
            "from": "Partner <partner@example.com>",
            "subject": "Teklif",
            "date": "2026-06-01T07:00:00Z",
            "body": "Teklif talebi.",
        }])
        inbound = self.store.pending_external_inbound()[0]

        draft = self.store.create_external_draft(
            inbound["message_id"],
            "partner@example.com",
            "Re: Teklif",
            "Teklifinizi inceleyeceğiz.",
        )

        self.assertEqual(draft["status"], "AWAITING_APPROVAL")
        self.assertEqual(draft["to_email"], "partner@example.com")
        self.assertEqual(len(self.store.list_pending_drafts()), 1)

    def test_scan_state_records_completion_without_storing_message_content(self):
        self.store.update_scan_state("RUNNING")
        running = self.store.scan_state()
        self.assertEqual(running["last_status"], "RUNNING")
        self.assertIsNone(running["last_scan_at"])

        self.store.update_scan_state("COMPLETED")
        completed = self.store.scan_state()
        self.assertEqual(completed["last_status"], "COMPLETED")
        self.assertIsInstance(completed["last_scan_at"], float)

    def test_failed_mail_retries_later_without_blocking_queued_mail(self):
        now = time.time()
        self.store.record_inbox_messages([
            {
                "messageId": "msg-1",
                "from": "Yusuf <yusufakcakaya@dafneconstruction.com>",
                "subject": "Rapor",
                "date": "2026-06-01T07:00:00Z",
            },
            {
                "messageId": "msg-2",
                "from": "Yusuf <yusufakcakaya@dafneconstruction.com>",
                "subject": "Durum",
                "date": "2026-06-01T07:01:00Z",
            },
        ])
        self.store.mark_processing_started("msg-1", now=now - 20)
        self.store.finish_processing(
            "msg-1",
            "FAILED",
            "processing_failed",
            error_type="ReadTimeout",
            now=now,
        )

        pending = self.store.pending_inbound(now=now)
        failed_request = next(
            item
            for item in self.store.list_inbound_requests()
            if item["message_id"] == "msg-1"
        )
        failed_event = next(
            event
            for event in self.store.operation_log.recent(
                since_seconds=90 * 24 * 60 * 60,
            )
            if event["component"] == "mail"
            and event["operation"] == "inbound_email.process"
            and event["status"] == "failed"
        )

        self.assertEqual([item["message_id"] for item in pending], ["msg-2"])
        self.store.mark_processing_started("msg-2", now=now)
        self.store.finish_processing(
            "msg-2",
            "IGNORED",
            "test_completed",
            now=now + 1,
        )
        self.assertFalse(self.store.has_pending_processing(now=now + 1))
        self.assertEqual(
            failed_request["next_process_at"],
            now + 5 * 60,
        )
        self.assertEqual(failed_event["errorType"], "ReadTimeout")
        self.assertEqual(failed_event["durationMs"], 20_000)
        self.assertEqual(
            [item["message_id"] for item in self.store.pending_inbound(
                now=now + 5 * 60,
            )],
            ["msg-1"],
        )
        self.assertTrue(self.store.has_pending_processing(now=now + 5 * 60))

    def test_processing_claim_is_atomic(self):
        self.store.record_inbox_messages([{
            "messageId": "msg-claim",
            "from": "Yusuf <yusufakcakaya@dafneconstruction.com>",
            "subject": "Rapor",
            "date": "2026-06-01T07:00:00Z",
        }])

        self.assertTrue(self.store.mark_processing_started("msg-claim"))
        self.assertFalse(self.store.mark_processing_started("msg-claim"))

    def test_stale_processing_is_finalized_and_retried(self):
        now = time.time()
        self.store.record_inbox_messages([{
            "messageId": "msg-stale",
            "from": "Yusuf <yusufakcakaya@dafneconstruction.com>",
            "subject": "Rapor",
            "date": "2026-06-01T07:00:00Z",
        }])
        self.store.mark_processing_started("msg-stale", now=now - 16 * 60)

        recovered = self.store.recover_stale_processing(now=now)
        request = self.store.list_inbound_requests()[0]

        self.assertEqual(recovered, 1)
        self.assertEqual(request["work_status"], "FAILED")
        self.assertEqual(request["outcome"], "processing_interrupted")
        self.assertEqual(
            request["next_process_at"],
            now + 5 * 60,
        )
        self.assertEqual(
            self.store.stale_processing_summary(now=now)["processingCount"],
            0,
        )

    def test_stale_processing_during_send_requires_review_without_retry(self):
        now = time.time()
        self.store.record_inbox_messages([{
            "messageId": "msg-stale-send",
            "from": "Yusuf <yusufakcakaya@dafneconstruction.com>",
            "subject": "Rapor",
            "date": "2026-06-01T07:00:00Z",
        }])
        self.store.mark_processing_started(
            "msg-stale-send",
            now=now - 16 * 60,
        )
        draft = self.store.create_draft(
            "msg-stale-send",
            "yusufakcakaya@dafneconstruction.com",
            "Re: Rapor",
            "Yanıt",
        )
        self.store.claim_draft_send(draft["approval_id"])

        recovered = self.store.recover_stale_processing(now=now)
        request = self.store.list_inbound_requests()[0]

        self.assertEqual(recovered, 1)
        self.assertEqual(request["work_status"], "NEEDS_REVIEW")
        self.assertEqual(request["mail_status"], "NEEDS_REVIEW")
        self.assertEqual(request["outcome"], "reply_send_outcome_uncertain")
        self.assertIsNone(request["next_process_at"])
        self.assertEqual(self.store.pending_inbound(now=now + 60 * 60), [])


class MorningMailWorkerTests(unittest.IsolatedAsyncioTestCase):
    async def test_cancellation_finalizes_the_current_message_for_retry(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = ScheduledMailStore(
                root / "mail.sqlite3",
                root / "contacts.sqlite3",
            )
            message = {
                "messageId": "msg-cancelled",
                "from": "Yusuf <yusufakcakaya@dafneconstruction.com>",
                "subject": "Rapor",
                "date": "2026-06-01T07:00:00Z",
            }
            store.record_inbox_messages([message])
            gas = type("Gas", (), {})()
            gas.call = AsyncMock(return_value=[{
                **message,
                "body": "Lütfen raporu hazırla.",
            }])
            reply_generator = AsyncMock(
                side_effect=asyncio.CancelledError(),
            )
            worker = MorningMailWorker(gas, store, reply_generator)

            with patch.object(
                worker,
                "_processing_window",
                return_value={"allowed": True},
            ):
                with self.assertRaises(asyncio.CancelledError):
                    await worker.draft_replies(
                        date_key="2026-06-01",
                        current_time=datetime.now().astimezone(),
                    )

            request = store.list_inbound_requests()[0]
            self.assertEqual(request["work_status"], "FAILED")
            self.assertEqual(request["outcome"], "processing_interrupted")
            self.assertGreater(request["next_process_at"], time.time())
            with closing(sqlite3.connect(store.db_path)) as connection:
                phase = connection.execute(
                    """
                    SELECT status FROM mail_job_runs
                    WHERE job_date = ? AND phase = 'draft'
                    """,
                    ("2026-06-01",),
                ).fetchone()
            self.assertEqual(phase[0], "FAILED")

    async def test_reply_generation_failure_is_logged_and_scheduled_for_retry(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = ScheduledMailStore(Path(temporary) / "mail.sqlite3")
            store.record_inbox_messages([{
                "messageId": "msg-reply-failure",
                "from": "Yusuf <yusufakcakaya@dafneconstruction.com>",
                "subject": "Rapor",
                "date": "2026-06-01T07:00:00Z",
            }])
            store.save_inbound_body(
                "msg-reply-failure",
                "Gizli talep metni",
            )
            gas = type("Gas", (), {})()
            gas.call = AsyncMock(return_value=[{
                "messageId": "msg-reply-failure",
                "threadId": "msg-reply-failure",
                "from": "Yusuf <yusufakcakaya@dafneconstruction.com>",
                "subject": "Rapor",
                "body": "Gizli talep metni",
                "threadHistory": [],
                "historyStatus": "empty",
            }])
            reply_generator = AsyncMock(
                side_effect=RuntimeError("sensitive exception text"),
            )
            worker = MorningMailWorker(gas, store, reply_generator)

            with self.assertRaisesRegex(RuntimeError, "sensitive exception text"):
                await worker.draft_replies(
                    scheduled=False,
                    current_time=datetime(2026, 6, 1, 10, 0).astimezone(),
                )

            request = store.list_inbound_requests()[0]
            events = store.operation_log.recent(
                since_seconds=90 * 24 * 60 * 60,
            )
            reply_failure = next(
                event
                for event in events
                if event["operation"] == "inbound_email.reply_generation"
                and event["status"] == "failed"
            )
            process_failure = next(
                event
                for event in events
                if event["operation"] == "inbound_email.process"
                and event["status"] == "failed"
            )

            self.assertEqual(request["work_status"], "FAILED")
            self.assertGreater(request["next_process_at"], time.time())
            self.assertEqual(reply_failure["errorType"], "RuntimeError")
            self.assertEqual(process_failure["errorType"], "RuntimeError")
            # Hata mesajı teşhis için kaydedilir; mail gövdesi operation log'a girmez.
            self.assertIn("sensitive exception text", str(reply_failure))
            self.assertNotIn("Gizli talep metni", str(events))
            gas.call.assert_awaited_once()

    async def test_repeated_reply_generation_failures_stop_retrying(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = ScheduledMailStore(Path(temporary) / "mail.sqlite3")
            store.record_inbox_messages([{
                "messageId": "msg-repeat",
                "from": "Yusuf <yusufakcakaya@dafneconstruction.com>",
                "subject": "Rapor",
                "date": "2026-06-01T07:00:00Z",
            }])
            store.save_inbound_body("msg-repeat", "talep")
            correlation_id = hashlib.sha256(b"msg-repeat").hexdigest()[:32]
            for _ in range(2):
                store.record_operation(
                    "inbound_email.reply_generation",
                    "failed",
                    error_type="RuntimeError",
                    correlation_id=correlation_id,
                )
            gas = type("Gas", (), {})()
            gas.call = AsyncMock(return_value=[{
                "messageId": "msg-repeat",
                "threadId": "msg-repeat",
                "from": "Yusuf <yusufakcakaya@dafneconstruction.com>",
                "subject": "Rapor",
                "body": "talep",
                "threadHistory": [],
                "historyStatus": "empty",
            }])
            reply_generator = AsyncMock()
            worker = MorningMailWorker(gas, store, reply_generator)

            await worker.draft_replies(
                scheduled=False,
                current_time=datetime(2026, 6, 1, 10, 0).astimezone(),
            )

            reply_generator.assert_not_awaited()
            request = store.list_inbound_requests()[0]
            self.assertEqual(request["work_status"], "NEEDS_REVIEW")

    def test_thread_history_is_ordered_deduplicated_and_bounded(self):
        history = [
            {
                "from": "Yusuf <yusufakcakaya@dafneconstruction.com>",
                "subject": "Status",
                "date": f"2026-06-01T0{index}:00:00Z",
                "to": "",
                "cc": "",
                "body": "x" * 2000,
            }
            for index in range(8)
        ]
        history.extend([
            {
                **history[-1],
                "messageId": "current",
                "body": "CURRENT_SENTINEL",
                "date": "2026-06-01T09:00:00Z",
            },
            {
                **history[0],
                "messageId": "latest",
                "date": "2026-06-01T10:00:00Z",
                "body": "latest context",
            },
        ])

        bounded = _bounded_thread_history(
            history,
            current_message_id="current",
            current_body="current body",
        )

        self.assertLessEqual(len(bounded), 8)
        self.assertEqual(
            [item["date"] for item in bounded],
            sorted(item["date"] for item in bounded),
        )
        self.assertNotIn("CURRENT_SENTINEL", str(bounded))
        self.assertEqual(bounded[-1]["body"], "latest context")
        self.assertLessEqual(
            len("current body") + sum(
                len(value)
                for item in bounded
                for value in item.values()
            ),
            12000,
        )

    async def test_message_fetch_failure_defers_entire_batch(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = ScheduledMailStore(Path(temporary) / "mail.sqlite3")
            store.record_inbox_messages([
                {
                    "messageId": "msg-fetch-1",
                    "from": "Yusuf <yusufakcakaya@dafneconstruction.com>",
                    "subject": "Rapor",
                    "date": "2026-06-01T07:00:00Z",
                },
                {
                    "messageId": "msg-fetch-2",
                    "from": "Yusuf <yusufakcakaya@dafneconstruction.com>",
                    "subject": "Durum",
                    "date": "2026-06-01T07:01:00Z",
                },
            ])
            gas = type("Gas", (), {})()
            gas.call = AsyncMock(side_effect=RuntimeError("GAS unavailable"))
            worker = MorningMailWorker(gas, store, AsyncMock())

            with self.assertRaisesRegex(RuntimeError, "GAS unavailable"):
                await worker.draft_replies(
                    scheduled=False,
                    current_time=datetime(2026, 6, 1, 10, 0).astimezone(),
                )

            self.assertFalse(store.has_pending_processing(now=time.time()))
            self.assertEqual(
                [item["work_status"] for item in store.list_inbound_requests()],
                ["FAILED", "FAILED"],
            )
            fetch_failure = next(
                event
                for event in store.operation_log.recent(
                    since_seconds=90 * 24 * 60 * 60,
                )
                if event["operation"] == "inbound_email.fetch"
                and event["status"] == "failed"
            )
            self.assertEqual(fetch_failure["errorType"], "RuntimeError")

    async def test_after_hours_request_is_acknowledged_once_and_deferred(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = ScheduledMailStore(root / "mail.sqlite3")
            store.record_inbox_messages([{
                "messageId": "msg-after-hours",
                "from": "Yusuf <yusufakcakaya@dafneconstruction.com>",
                "subject": "Rapor",
                "date": "2026-06-01T20:00:00Z",
            }])
            gas = type("Gas", (), {})()
            gas.call = AsyncMock(return_value={"status": "sent"})
            reply_generator = AsyncMock()
            worker = MorningMailWorker(gas, store, reply_generator)
            after_hours = datetime(2026, 6, 1, 20, 0).astimezone()

            first = await worker.draft_replies(
                scheduled=False,
                current_time=after_hours,
            )
            second = await worker.draft_replies(
                scheduled=False,
                current_time=after_hours,
            )
            request = store.list_inbound_requests()[0]

            self.assertEqual(first["status"], "deferred")
            self.assertEqual(second["status"], "deferred")
            self.assertEqual(request["work_status"], "DEFERRED")
            self.assertEqual(request["acknowledgement_status"], "SENT")
            self.assertIsNotNone(request["next_process_at"])
            self.assertIn("mesai saatleri dışındayım", gas.call.await_args.args[1]["body"])
            self.assertEqual(gas.call.await_count, 1)
            reply_generator.assert_not_awaited()

    async def test_uncertain_deferral_acknowledgement_is_not_retried(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = ScheduledMailStore(root / "mail.sqlite3")
            store.record_inbox_messages([{
                "messageId": "msg-uncertain-ack",
                "from": "Yusuf <yusufakcakaya@dafneconstruction.com>",
                "subject": "Rapor",
                "date": "2026-06-01T20:00:00Z",
            }])
            gas = type("Gas", (), {})()
            gas.call = AsyncMock(side_effect=RuntimeError("GAS unavailable"))
            worker = MorningMailWorker(gas, store, AsyncMock())
            after_hours = datetime(2026, 6, 1, 20, 0).astimezone()

            await worker.draft_replies(
                scheduled=False,
                current_time=after_hours,
            )
            await worker.draft_replies(
                scheduled=False,
                current_time=after_hours,
            )

            request = store.list_inbound_requests()[0]
            self.assertEqual(request["acknowledgement_status"], "UNCERTAIN")
            gas.call.assert_awaited_once()

    async def test_external_request_is_deferred_without_automatic_acknowledgement(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = ScheduledMailStore(root / "mail.sqlite3")
            store.record_inbox_messages([{
                "messageId": "msg-external-after-hours",
                "from": "Partner <partner@example.com>",
                "subject": "Teklif",
                "date": "2026-06-01T20:00:00Z",
            }])
            gas = type("Gas", (), {})()
            gas.call = AsyncMock()
            worker = MorningMailWorker(gas, store, AsyncMock())

            result = await worker.draft_replies(
                scheduled=False,
                current_time=datetime(2026, 6, 1, 20, 0).astimezone(),
            )

            request = store.list_inbound_requests()[0]
            self.assertEqual(result["status"], "deferred")
            self.assertEqual(request["work_status"], "DEFERRED")
            self.assertEqual(request["acknowledgement_status"], "NOT_REQUIRED")
            gas.call.assert_not_awaited()

    async def test_maintenance_defers_and_processing_resumes_when_maintenance_ends(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = ScheduledMailStore(root / "mail.sqlite3")
            maintenance = MaintenanceStore(root / "maintenance.sqlite3")
            maintenance.set_manual(True)
            store.record_inbox_messages([{
                "messageId": "msg-maintenance",
                "from": "Yusuf <yusufakcakaya@dafneconstruction.com>",
                "subject": "Durum",
                "date": "2026-06-01T10:00:00Z",
            }])
            gas = type("Gas", (), {})()
            gas.call = AsyncMock(side_effect=[
                {"status": "sent"},
                [{
                    "messageId": "msg-maintenance",
                    "from": "Yusuf <yusufakcakaya@dafneconstruction.com>",
                    "subject": "Durum",
                    "body": "Güncel durum nedir?",
                }],
            ])
            reply_generator = AsyncMock(return_value={"decision": "ignore"})
            worker = MorningMailWorker(
                gas,
                store,
                reply_generator,
                maintenance_store=maintenance,
            )
            work_time = datetime(2026, 6, 1, 10, 0).astimezone()

            deferred = await worker.draft_replies(
                scheduled=False,
                current_time=work_time,
            )
            maintenance.set_manual(False)
            processed = await worker.draft_replies(
                scheduled=False,
                current_time=work_time,
            )
            request = store.list_inbound_requests()[0]

            self.assertEqual(deferred["reason"], "maintenance")
            self.assertIsNone(deferred["nextProcessAt"])
            self.assertIn(
                "Şu anda bakım modundayım",
                gas.call.await_args_list[0].args[1]["body"],
            )
            self.assertEqual(processed["status"], "completed")
            self.assertEqual(request["work_status"], "IGNORED")
            self.assertIsNotNone(request["started_at"])
            self.assertIsNotNone(request["completed_at"])
            reply_generator.assert_awaited_once()

    async def test_scheduled_maintenance_deferral_uses_maintenance_end_time(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = ScheduledMailStore(root / "mail.sqlite3")
            maintenance = MaintenanceStore(root / "maintenance.sqlite3")
            now = datetime(2026, 6, 1, 10, 0).astimezone()
            maintenance_end = now + timedelta(hours=1)
            maintenance.add_window(
                now - timedelta(minutes=1),
                maintenance_end,
            )
            store.record_inbox_messages([{
                "messageId": "msg-window",
                "from": "Yusuf <yusufakcakaya@dafneconstruction.com>",
                "subject": "Durum",
                "date": "2026-06-01T10:00:00Z",
            }])
            gas = type("Gas", (), {})()
            gas.call = AsyncMock(return_value={"status": "sent"})
            worker = MorningMailWorker(
                gas,
                store,
                AsyncMock(),
                maintenance_store=maintenance,
            )

            result = await worker.draft_replies(
                scheduled=False,
                current_time=now,
            )

            request = store.list_inbound_requests()[0]
            self.assertEqual(result["reason"], "maintenance")
            self.assertAlmostEqual(
                request["next_process_at"],
                maintenance_end.timestamp(),
                delta=1,
            )

    async def test_business_hours_processing_records_reply_completion_time(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = ScheduledMailStore(root / "mail.sqlite3")
            message = {
                "messageId": "msg-business-hours",
                "from": "Yusuf <yusufakcakaya@dafneconstruction.com>",
                "subject": "Durum",
                "date": "2026-06-01T10:00:00Z",
            }
            store.record_inbox_messages([message])
            gas = type("Gas", (), {})()
            gas.call = AsyncMock(side_effect=[
                [{
                    **message,
                    "body": "Durum bilgisini paylaşır mısın?",
                }],
                {"status": "sent"},
            ])
            reply_generator = AsyncMock(return_value={
                "decision": "draft",
                "subject": "Re: Durum",
                "body": "Bilgiyi kontrol edip paylaşacağım.",
            })
            worker = MorningMailWorker(gas, store, reply_generator)

            result = await worker.draft_replies(
                scheduled=False,
                current_time=datetime(2026, 6, 1, 10, 0).astimezone(),
            )

            request = store.list_inbound_requests()[0]
            self.assertEqual(result["sentInternalCount"], 1)
            self.assertEqual(request["work_status"], "REPLIED")
            self.assertEqual(request["outcome"], "internal_reply_sent")
            self.assertIsNotNone(request["started_at"])
            self.assertIsNotNone(request["completed_at"])
            self.assertNotIn("body", request)
            with closing(sqlite3.connect(store.db_path)) as connection:
                body = connection.execute(
                    "SELECT body FROM inbound_mail WHERE message_id = ?",
                    ("msg-business-hours",),
                ).fetchone()[0]
            self.assertEqual(body, "Durum bilgisini paylaşır mısın?")
            mail_operations = [
                (event["operation"], event["status"])
                for event in store.operation_log.recent(
                    since_seconds=90 * 24 * 60 * 60,
                )
                if event["component"] == "mail"
            ]
            self.assertIn(
                ("inbound_email.reply_generation", "started"),
                mail_operations,
            )
            self.assertIn(
                ("inbound_email.reply_generation", "succeeded"),
                mail_operations,
            )
            self.assertIn(
                ("inbound_email.send_reply", "succeeded"),
                mail_operations,
            )

    async def test_internal_capability_plan_outcome_is_recorded_after_reply(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = ScheduledMailStore(root / "mail.sqlite3")
            message = {
                "messageId": "msg-capability-gap",
                "from": "Yusuf <yusufakcakaya@dafneconstruction.com>",
                "subject": "Rapor",
                "date": "2026-06-01T10:00:00Z",
            }
            store.record_inbox_messages([message])
            gas = type("Gas", (), {})()
            gas.call = AsyncMock(side_effect=[
                [{**message, "body": "Gelişmiş raporu hazırla."}],
                {"status": "sent"},
            ])
            processor = AsyncMock(return_value={
                "decision": "draft",
                "subject": "Re: Rapor",
                "body": "Plan kaydedildi.",
                "outcome": "internal_capability_gap_plan_created",
            })
            worker = MorningMailWorker(gas, store, processor)

            result = await worker.draft_replies(
                scheduled=False,
                current_time=datetime(2026, 6, 1, 10, 0).astimezone(),
            )

            request = store.list_inbound_requests()[0]
            self.assertEqual(result["sentInternalCount"], 1)
            self.assertEqual(
                request["outcome"],
                "internal_capability_gap_plan_created",
            )

    async def test_scan_phase_can_run_at_any_hour_and_processes_pending_mail(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = ScheduledMailStore(
                root / "mail.sqlite3",
                root / "contacts.sqlite3",
            )
            gas = type("Gas", (), {})()
            gas.call = AsyncMock(return_value=[])
            worker = MorningMailWorker(gas, store, AsyncMock())

            poll = await worker.run_once(
                datetime(2026, 6, 1, 13, 0),
                phase="scan",
            )
            draft = await worker.run_once(
                datetime(2026, 6, 1, 13, 0),
                phase="draft",
            )

            self.assertEqual(poll["status"], "scanned")
            self.assertEqual(draft["status"], "completed")
            gas.call.assert_awaited_once_with(
                "gmail_search_inbox",
                {"maxResults": 10},
            )

    async def test_scan_persists_randomized_next_poll_time(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = ScheduledMailStore(
                root / "mail.sqlite3",
                root / "contacts.sqlite3",
            )
            gas = type("Gas", (), {})()
            gas.call = AsyncMock(return_value=[])
            worker = MorningMailWorker(gas, store, AsyncMock())

            with patch("nora.modules.mail.scheduled_mail.random.randint", return_value=7 * 60):
                await worker.scan_inbox()

            state = store.scan_state()
            self.assertAlmostEqual(
                state["next_scan_at"] - state["last_scan_at"],
                7 * 60,
                delta=1,
            )

    async def test_zero_minute_poll_delay_uses_safety_floor(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = ScheduledMailStore(
                root / "mail.sqlite3",
                root / "contacts.sqlite3",
            )
            gas = type("Gas", (), {})()
            gas.call = AsyncMock(return_value=[])
            worker = MorningMailWorker(gas, store, AsyncMock())

            with patch("nora.modules.mail.scheduled_mail.random.randint", return_value=0):
                await worker.scan_inbox()

            state = store.scan_state()
            self.assertAlmostEqual(
                state["next_scan_at"] - state["last_scan_at"],
                30,
                delta=1,
            )

    async def test_worker_starts_polling_immediately_and_does_not_block_chat_work(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = ScheduledMailStore(
                root / "mail.sqlite3",
                root / "contacts.sqlite3",
            )
            scan_started = asyncio.Event()
            finish_scan = asyncio.Event()
            gas = type("Gas", (), {})()

            async def blocked_gas_call(*_args, **_kwargs):
                scan_started.set()
                await finish_scan.wait()
                return []

            gas.call = AsyncMock(side_effect=blocked_gas_call)
            worker = MorningMailWorker(gas, store, AsyncMock())

            with patch("nora.modules.mail.scheduled_mail.random.randint", return_value=23 * 60):
                task = asyncio.create_task(worker.run())
                try:
                    await asyncio.wait_for(scan_started.wait(), timeout=1)
                    chat_result = await asyncio.wait_for(
                        asyncio.sleep(0, result="chat completed"),
                        timeout=0.1,
                    )
                    self.assertEqual(chat_result, "chat completed")
                    self.assertTrue(worker.running)
                finally:
                    finish_scan.set()
                    await worker.stop()
                    await task

    async def test_admin_scan_runs_now_and_reports_new_headers(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = ScheduledMailStore(
                root / "mail.sqlite3",
                root / "contacts.sqlite3",
            )
            message = {
                "messageId": "msg-1",
                "from": "Yusuf <yusufakcakaya@dafneconstruction.com>",
                "subject": "Durum",
                "date": "2026-06-01T07:00:00Z",
            }
            gas = type("Gas", (), {})()
            gas.call = AsyncMock(side_effect=[
                [message],
                [{
                    **message,
                    "body": "Selam, nasılsın?",
                }],
            ])
            reply_generator = AsyncMock(return_value={"decision": "ignore"})
            worker = MorningMailWorker(gas, store, reply_generator)

            result = await worker.request_manual_scan()
            status = worker.status()

            self.assertEqual(result["status"], "scanned")
            self.assertEqual(result["requestStatus"], "started")
            self.assertEqual(result["internal"], 1)
            self.assertEqual(result["processing"]["handledCount"], 1)
            self.assertEqual(status["lastScanStatus"], "COMPLETED")
            self.assertIsNotNone(status["lastScanAt"])
            self.assertEqual(gas.call.await_count, 2)
            reply_generator.assert_awaited_once()
            self.assertEqual(store.pending_inbound(), [])

    async def test_manual_scan_processes_queued_mail_even_if_daily_run_completed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = ScheduledMailStore(
                root / "mail.sqlite3",
                root / "contacts.sqlite3",
            )
            message = {
                "messageId": "msg-pending",
                "from": "Yusuf <yusufakcakaya@dafneconstruction.com>",
                "subject": "Selam",
                "date": "2026-11-30T12:55:00Z",
            }
            store.record_inbox_messages([message])
            run_date = datetime.now().astimezone().date().isoformat()
            self.assertTrue(store.claim_draft_phase(run_date))
            store.finish_draft_phase(run_date, "COMPLETED")

            gas = type("Gas", (), {})()
            gas.call = AsyncMock(side_effect=[
                [],
                [{
                    **message,
                    "body": "Selam, nasılsın?",
                }],
            ])
            reply_generator = AsyncMock(return_value={"decision": "ignore"})
            worker = MorningMailWorker(gas, store, reply_generator)

            result = await worker.request_manual_scan()

            self.assertEqual(result["internal"], 0)
            self.assertEqual(result["processing"]["handledCount"], 1)
            reply_generator.assert_awaited_once()
            self.assertEqual(store.pending_inbound(), [])

    async def test_periodic_inbox_poll_processes_new_mail_immediately(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = ScheduledMailStore(
                root / "mail.sqlite3",
                root / "contacts.sqlite3",
            )
            header = {
                "messageId": "msg-auto",
                "from": "Yusuf <yusufakcakaya@dafneconstruction.com>",
                "subject": "Selam",
                "date": "2026-11-30T12:55:00Z",
            }
            scan_count = 0
            processed = asyncio.Event()

            async def gas_call(action, _params):
                nonlocal scan_count
                if action == "gmail_search_inbox":
                    scan_count += 1
                    return [header] if scan_count == 1 else []
                if action == "gmail_get_messages":
                    return [{
                        **header,
                        "body": "Selam, nasılsın?",
                    }]
                raise AssertionError(f"Unexpected GAS action: {action}")

            async def process_message(_message):
                processed.set()
                return {"decision": "ignore"}

            gas = type("Gas", (), {})()
            gas.call = AsyncMock(side_effect=gas_call)
            worker = MorningMailWorker(
                gas,
                store,
                AsyncMock(side_effect=process_message),
            )

            with patch(
                "nora.modules.mail.scheduled_mail.random.randint",
                return_value=23 * 60,
            ):
                task = asyncio.create_task(worker.run())
                try:
                    await asyncio.wait_for(processed.wait(), timeout=1)
                finally:
                    await worker.stop()
                    await task

            self.assertEqual(scan_count, 1)
            self.assertEqual(store.pending_inbound(), [])

    async def test_admin_scan_waits_for_active_mail_work(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = ScheduledMailStore(
                root / "mail.sqlite3",
                root / "contacts.sqlite3",
            )
            gas = type("Gas", (), {})()
            gas.call = AsyncMock(return_value=[])
            worker = MorningMailWorker(gas, store, AsyncMock())
            await worker._mail_work_lock.acquire()
            try:
                task = asyncio.create_task(worker.request_manual_scan())
                await asyncio.sleep(0)
                self.assertFalse(task.done())
                self.assertEqual(worker.status()["manualScanState"], "queued")
                gas.call.assert_not_awaited()
            finally:
                worker._mail_work_lock.release()

            result = await task
            self.assertEqual(result["requestStatus"], "queued")
            self.assertEqual(gas.call.await_count, 1)

    async def test_duplicate_manual_scan_requests_do_not_queue_duplicate_reads(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = ScheduledMailStore(
                root / "mail.sqlite3",
                root / "contacts.sqlite3",
            )
            gas = type("Gas", (), {})()
            gas.call = AsyncMock(return_value=[])
            worker = MorningMailWorker(gas, store, AsyncMock())
            await worker._mail_work_lock.acquire()
            try:
                first = asyncio.create_task(worker.request_manual_scan())
                await asyncio.sleep(0)
                second = await worker.request_manual_scan()
                self.assertEqual(second["requestStatus"], "already_queued")
                gas.call.assert_not_awaited()
            finally:
                worker._mail_work_lock.release()

            await first
            self.assertEqual(gas.call.await_count, 1)

    async def test_status_uses_persisted_next_scan_time(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = ScheduledMailStore(
                root / "mail.sqlite3",
                root / "contacts.sqlite3",
            )
            gas = type("Gas", (), {})()
            gas.call = AsyncMock(return_value=[])
            worker = MorningMailWorker(gas, store, AsyncMock())
            timezone = datetime.now().astimezone().tzinfo
            now = datetime(2026, 6, 1, 13, 25, tzinfo=timezone)
            next_scan = now + timedelta(minutes=7)
            with closing(sqlite3.connect(store.db_path)) as connection:
                connection.execute(
                    "UPDATE mail_scan_state SET last_scan_at = ?, last_status = 'COMPLETED', "
                    "next_scan_at = ? "
                    "WHERE id = 1",
                    (now.timestamp(), next_scan.timestamp()),
                )
                connection.commit()

            actual_next_scan = datetime.fromisoformat(worker.status(now)["nextScanAt"])

            self.assertEqual(actual_next_scan, next_scan)

    async def test_internal_reply_is_automatically_sent(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = ScheduledMailStore(
                root / "mail.sqlite3",
                root / "contacts.sqlite3",
            )
            store.record_inbox_messages([{
                "messageId": "msg-1",
                "from": "Yusuf <yusufakcakaya@dafneconstruction.com>",
                "subject": "Durum",
                "date": "2026-06-01T07:00:00Z",
                "body": "Durum bilgisini paylaşır mısın?",
            }])
            gas = type("Gas", (), {})()
            gas.call = AsyncMock(side_effect=[
                [{
                    "messageId": "msg-1",
                    "from": "Yusuf <yusufakcakaya@dafneconstruction.com>",
                    "subject": "Durum",
                    "body": "Durum bilgisini paylaşır mısın?",
                }],
                {"status": "sent"},
            ])
            draft_reply = AsyncMock(return_value={
                "decision": "draft",
                "subject": "Re: Durum",
                "body": "Bilgiyi kontrol edip paylaşacağım.",
            })
            worker = MorningMailWorker(gas, store, draft_reply)

            result = await worker.draft_replies(
                "2026-06-01",
                current_time=datetime(2026, 6, 1, 13, 0).astimezone(),
            )

            self.assertEqual(result["sentInternalCount"], 1)
            self.assertEqual(len(store.list_pending_drafts()), 0)
            draft_reply.assert_awaited_once()
            self.assertEqual(gas.call.await_args_list[0].args[0], "gmail_get_messages")
            self.assertEqual(gas.call.await_args_list[1].args[0], "gmail_send_email")

    async def test_internal_reply_is_sent_automatically(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = ScheduledMailStore(
                root / "mail.sqlite3",
                root / "contacts.sqlite3",
            )
            store.record_inbox_messages([{
                "messageId": "msg-1",
                "from": "Yusuf <yusufakcakaya@dafneconstruction.com>",
                "subject": "Durum",
                "date": "2026-06-01T07:00:00Z",
                "body": "Durum?",
            }])
            gas = type("Gas", (), {})()
            gas.call = AsyncMock(side_effect=[
                [{
                    "messageId": "msg-1",
                    "from": "Yusuf <yusufakcakaya@dafneconstruction.com>",
                    "subject": "Durum",
                    "body": "Durum?",
                }],
                {"status": "sent"},
            ])
            draft_reply = AsyncMock(return_value={
                "decision": "draft",
                "subject": "Re: Durum",
                "body": "Sistem hazır.",
            })
            worker = MorningMailWorker(gas, store, draft_reply)

            result = await worker.draft_replies(
                "2026-06-01",
                current_time=datetime(2026, 6, 1, 13, 0).astimezone(),
            )

            self.assertEqual(result["sentInternalCount"], 1)
            self.assertEqual(store.list_pending_drafts(), [])
            self.assertEqual(gas.call.await_args_list[-1].args[0], "gmail_send_email")
            self.assertNotIn("approved", gas.call.await_args_list[-1].args[1])

    async def test_thread_context_reaches_model_and_reply_all_stays_in_thread(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = ScheduledMailStore(Path(temporary) / "mail.sqlite3")
            store.record_inbox_messages([{
                "messageId": "msg-thread-current",
                "threadId": "thread-77",
                "from": "Yusuf <yusufakcakaya@dafneconstruction.com>",
                "subject": "Mesai raporu",
                "date": "2026-06-01T10:00:00Z",
            }])
            fetched_current = {
                "messageId": "msg-thread-current",
                "threadId": "thread-77",
                "from": "Yusuf <yusufakcakaya@dafneconstruction.com>",
                "subject": "Mesai raporu",
                "date": "2026-06-01T10:00:00Z",
                "to": "Nora <nora@dafneconstruction.com>",
                "cc": "Ekip <team@dafneconstruction.com>",
                "body": "Kasım ayında en çok mesai yapan kim?",
                "selfAddresses": ["nora@dafneconstruction.com"],
                "historyStatus": "available",
                "threadRecipientStatus": "verified",
                "threadHistory": [
                    {
                        "messageId": "msg-thread-current",
                        "from": "Yusuf <yusufakcakaya@dafneconstruction.com>",
                        "subject": "Mesai raporu",
                        "date": "2026-06-01T10:00:00Z",
                        "body": "Kasım ayında en çok mesai yapan kim?",
                    },
                    {
                        "from": "Yusuf <yusufakcakaya@dafneconstruction.com>",
                        "subject": "Puantaj",
                        "date": "2026-06-01T08:00:00Z",
                        "body": "Önceki bağlam.",
                    },
                    {
                        "from": "Yusuf <yusufakcakaya@dafneconstruction.com>",
                        "subject": "Puantaj",
                        "date": "2026-06-01T09:00:00Z",
                        "body": "Daha yeni bağlam.",
                    },
                ],
            }
            gas = type("Gas", (), {})()
            gas.call = AsyncMock(side_effect=[
                [fetched_current],
                {"sent": True},
            ])
            reply_generator = AsyncMock(return_value={
                "decision": "draft",
                "subject": "Re: Mesai raporu",
                "body": "Raporu kontrol ettim.",
            })
            worker = MorningMailWorker(gas, store, reply_generator)

            result = await worker.draft_replies(
                scheduled=False,
                current_time=datetime(2026, 6, 1, 13, 0).astimezone(),
            )

            generated_message = reply_generator.await_args.args[0]
            sent_params = gas.call.await_args_list[1].args[1]
            self.assertEqual(result["sentInternalCount"], 1)
            self.assertEqual(
                [item["body"] for item in generated_message["thread_history"]],
                ["Önceki bağlam.", "Daha yeni bağlam."],
            )
            self.assertEqual(sent_params["threadId"], "thread-77")
            self.assertTrue(sent_params["replyAll"])
            self.assertNotIn("approved", sent_params)
            self.assertEqual(
                gas.call.await_args_list[0].args[1]["messages"],
                [{"messageId": "msg-thread-current", "threadId": "thread-77"}],
            )
            events = store.operation_log.recent(
                since_seconds=90 * 24 * 60 * 60,
            )
            self.assertIn(
                ("inbound_email.thread_context.fetch", "succeeded"),
                [(event["operation"], event["status"]) for event in events],
            )
            self.assertIn(
                ("inbound_email.send_reply", "succeeded"),
                [(event["operation"], event["status"]) for event in events],
            )
            self.assertNotIn("Önceki bağlam.", str(events))

    async def test_external_group_recipient_routes_internal_reply_to_review(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = ScheduledMailStore(Path(temporary) / "mail.sqlite3")
            store.record_inbox_messages([{
                "messageId": "msg-unsafe-group",
                "threadId": "thread-unsafe",
                "from": "Yusuf <yusufakcakaya@dafneconstruction.com>",
                "subject": "Rapor",
                "date": "2026-06-01T10:00:00Z",
            }])
            gas = type("Gas", (), {})()
            gas.call = AsyncMock(return_value=[{
                "messageId": "msg-unsafe-group",
                "threadId": "thread-unsafe",
                "from": "Yusuf <yusufakcakaya@dafneconstruction.com>",
                "subject": "Rapor",
                "date": "2026-06-01T10:00:00Z",
                "to": "Nora <nora@dafneconstruction.com>",
                "cc": "Outside <outside@example.com>",
                "body": "Lütfen raporu paylaş.",
                "selfAddresses": ["nora@dafneconstruction.com"],
                "historyStatus": "available",
                "threadRecipientStatus": "unsafe",
                "threadHistory": [],
            }])
            reply_generator = AsyncMock()
            worker = MorningMailWorker(gas, store, reply_generator)

            result = await worker.draft_replies(
                scheduled=False,
                current_time=datetime(2026, 6, 1, 13, 0).astimezone(),
            )

            request = store.list_inbound_requests()[0]
            self.assertEqual(result["sentInternalCount"], 0)
            self.assertEqual(request["work_status"], "NEEDS_REVIEW")
            self.assertEqual(
                request["outcome"],
                "external_current_recipient",
            )
            self.assertEqual(gas.call.await_count, 1)
            reply_generator.assert_not_awaited()

    async def test_internal_sender_to_nora_gmail_address_is_replied_to_directly(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = ScheduledMailStore(Path(temporary) / "mail.sqlite3")
            store.record_inbox_messages([{
                "messageId": "msg-nora-gmail",
                "threadId": "thread-nora-gmail",
                "from": "Yusuf <yusufakcakaya@dafneconstruction.com>",
                "subject": "Mesai",
                "date": "2026-06-01T10:00:00Z",
            }])
            fetched = {
                "messageId": "msg-nora-gmail",
                "threadId": "thread-nora-gmail",
                "from": "Yusuf <yusufakcakaya@dafneconstruction.com>",
                "subject": "Mesai",
                "date": "2026-06-01T10:00:00Z",
                "to": "Nora <sistemyedeklemepmc@gmail.com>",
                "cc": "",
                "body": "Kasım mesai raporunu paylaşır mısın?",
                "selfAddresses": ["sistemyedeklemepmc@gmail.com"],
                "historyStatus": "unavailable",
                "threadRecipientStatus": "unavailable",
                "threadHistory": [],
            }
            gas = type("Gas", (), {})()
            gas.call = AsyncMock(side_effect=[
                [fetched],
                {"sent": True},
            ])
            reply_generator = AsyncMock(return_value={
                "decision": "draft",
                "subject": "Re: Mesai",
                "body": "Raporu kontrol edip paylaşacağım.",
            })
            worker = MorningMailWorker(gas, store, reply_generator)

            result = await worker.draft_replies(
                scheduled=False,
                current_time=datetime(2026, 6, 1, 13, 0).astimezone(),
            )

            request = store.list_inbound_requests()[0]
            sent_params = gas.call.await_args_list[1].args[1]
            self.assertEqual(result["sentInternalCount"], 1)
            self.assertEqual(request["work_status"], "REPLIED")
            self.assertEqual(sent_params["to"], "yusufakcakaya@dafneconstruction.com")
            self.assertEqual(sent_params["threadId"], "thread-nora-gmail")
            self.assertFalse(sent_params["replyAll"])
            reply_generator.assert_awaited_once()

    async def test_unavailable_thread_history_falls_back_to_saved_current_message(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = ScheduledMailStore(Path(temporary) / "mail.sqlite3")
            store.record_inbox_messages([{
                "messageId": "msg-history-missing",
                "threadId": "thread-history-missing",
                "from": "Yusuf <yusufakcakaya@dafneconstruction.com>",
                "subject": "Rapor",
                "date": "2026-06-01T10:00:00Z",
                "body": "Güncel istek.",
            }])
            store.save_inbound_body(
                "msg-history-missing",
                "Güncel istek.",
            )
            gas = type("Gas", (), {})()
            gas.call = AsyncMock(side_effect=[
                [],
                {"sent": True},
            ])
            reply_generator = AsyncMock(return_value={
                "decision": "draft",
                "subject": "Re: Rapor",
                "body": "Yanıt.",
            })
            worker = MorningMailWorker(gas, store, reply_generator)

            result = await worker.draft_replies(
                scheduled=False,
                current_time=datetime(2026, 6, 1, 13, 0).astimezone(),
            )

            self.assertEqual(result["sentInternalCount"], 1)
            self.assertEqual(
                reply_generator.await_args.args[0]["body"],
                "Güncel istek.",
            )
            self.assertEqual(
                gas.call.await_args_list[1].args[1]["threadId"],
                "thread-history-missing",
            )
            self.assertIn(
                ("inbound_email.thread_context.fetch", "failed"),
                [
                    (event["operation"], event["status"])
                    for event in store.operation_log.recent(
                        since_seconds=90 * 24 * 60 * 60,
                    )
                ],
            )

    async def test_thread_fetch_error_keeps_saved_current_message_usable(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = ScheduledMailStore(Path(temporary) / "mail.sqlite3")
            store.record_inbox_messages([{
                "messageId": "msg-thread-fetch-error",
                "threadId": "thread-fetch-error",
                "from": "Yusuf <yusufakcakaya@dafneconstruction.com>",
                "subject": "Rapor",
                "date": "2026-06-01T10:00:00Z",
            }])
            store.save_inbound_body(
                "msg-thread-fetch-error",
                "İşlenecek mevcut ileti.",
            )
            gas = type("Gas", (), {})()
            gas.call = AsyncMock(side_effect=[
                RuntimeError("GAS unavailable"),
                {"sent": True},
            ])
            reply_generator = AsyncMock(return_value={
                "decision": "draft",
                "subject": "Re: Rapor",
                "body": "Yanıt.",
            })
            worker = MorningMailWorker(gas, store, reply_generator)

            result = await worker.draft_replies(
                scheduled=False,
                current_time=datetime(2026, 6, 1, 13, 0).astimezone(),
            )

            self.assertEqual(result["sentInternalCount"], 1)
            self.assertEqual(
                reply_generator.await_args.args[0]["body"],
                "İşlenecek mevcut ileti.",
            )
            self.assertEqual(
                gas.call.await_args_list[1].args[1]["threadId"],
                "thread-fetch-error",
            )
            self.assertIn(
                ("inbound_email.thread_context.fetch", "failed"),
                [
                    (event["operation"], event["status"])
                    for event in store.operation_log.recent(
                        since_seconds=90 * 24 * 60 * 60,
                    )
                ],
            )

    async def _run_external(self, decision, *, to="Nora <nora@dafneconstruction.com>", cc=""):
        """Dış e-postayı verilen yönlendirme kararıyla işler; (sonuç, gas çağrıları, store) döner."""
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        store = ScheduledMailStore(root / "mail.sqlite3", root / "contacts.sqlite3")
        register_internal_contact("Yusuf Akçakaya", "yusufakcakaya@dafneconstruction.com", root / "contacts.sqlite3")
        register_internal_contact("Ali Satın", "ali@dafneconstruction.com", root / "contacts.sqlite3")
        store.record_inbox_messages([{
            "messageId": "msg-ext", "from": "Partner <partner@example.com>",
            "subject": "Teklif", "date": "2026-06-01T07:00:00Z",
        }])
        gas = type("Gas", (), {})()
        gas.call = AsyncMock(side_effect=lambda action, params: (
            [{"messageId": "msg-ext", "from": "Partner <partner@example.com>", "subject": "Teklif",
              "body": "Çimento teklifimiz ektedir.", "to": to, "cc": cc}]
            if action == "gmail_get_messages" else {"forwarded": True, "to": params["to"]}
        ))
        idea_store = DevelopmentIdeaStore(root / "agentic_reviews")
        worker = MorningMailWorker(gas, store, AsyncMock(return_value=decision), idea_store)
        result = await worker.draft_replies(
            "2026-06-01", current_time=datetime(2026, 6, 1, 13, 0).astimezone(),
        )
        forwards = [c.args[1] for c in gas.call.await_args_list if c.args[0] == "gmail_forward_message"]
        return result, forwards, store, idea_store

    async def test_external_mail_is_forwarded_to_the_matching_owner(self):
        result, forwards, store, _ = await self._run_external({
            "decision": "route", "recipientEmail": "ali@dafneconstruction.com",
            "reason": "Satın alma sorumlusu", "summary": "Çimento teklifi", "confidence": 0.9,
            "suspicious": False,
        })

        self.assertEqual([f["to"] for f in forwards], ["ali@dafneconstruction.com"])
        self.assertIn("Neden siz: Satın alma sorumlusu", forwards[0]["introText"])
        self.assertIn("Dış gönderen", forwards[0]["introText"])
        self.assertEqual(store.list_pending_drafts(), [])  # dış göndericiye taslak yok
        self.assertEqual(result["sentInternalCount"], 1)

    async def test_low_confidence_suspicious_or_unknown_recipient_goes_to_admin(self):
        for decision in (
            {"decision": "route", "recipientEmail": "ali@dafneconstruction.com", "confidence": 0.4},
            {"decision": "route", "recipientEmail": "ali@dafneconstruction.com", "confidence": 0.9, "suspicious": True},
            {"decision": "route", "recipientEmail": "uydurma@dafneconstruction.com", "confidence": 0.95},
            {"decision": "escalate", "reason": "Belirsiz"},
        ):
            with self.subTest(decision=decision):
                _, forwards, store, _ = await self._run_external(decision)
                self.assertEqual([f["to"] for f in forwards], ["yusufakcakaya@dafneconstruction.com"])
                self.assertEqual(store.list_pending_drafts(), [])

    async def test_external_mail_already_sent_to_owner_or_ignored_is_not_forwarded(self):
        _, forwards, _, _ = await self._run_external(
            {"decision": "route", "recipientEmail": "ali@dafneconstruction.com", "confidence": 0.9},
            cc="Ali <ali@dafneconstruction.com>",
        )
        self.assertEqual(forwards, [])
        _, forwards, _, _ = await self._run_external({"decision": "ignore"})
        self.assertEqual(forwards, [])

    async def test_external_feature_request_records_idea_and_goes_to_admin(self):
        _, forwards, store, idea_store = await self._run_external({
            "decision": "feature_request", "title": "Mobil veri filtresi",
            "description": "Mobil arayüze filtre seçimi ekle; masaüstü ve mobil test edilir.",
            "summary": "Panel talebi",
        })
        self.assertEqual(idea_store.open_count(), 1)
        self.assertEqual([f["to"] for f in forwards], ["yusufakcakaya@dafneconstruction.com"])
        self.assertIn("geliştirme fikri", forwards[0]["introText"])
        self.assertEqual(store.list_pending_drafts(), [])



if __name__ == "__main__":
    unittest.main()
