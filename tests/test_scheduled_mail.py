import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))

from scheduled_mail import MorningMailWorker, ScheduledMailStore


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

    def test_draft_requires_exact_internal_sender_and_send_can_only_be_claimed_once(self):
        self.store.record_inbox_messages([{
            "messageId": "msg-1",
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
        with self.assertRaisesRegex(ValueError, "missing, sending"):
            self.store.claim_draft_send(draft["approval_id"])
        self.store.mark_draft_sent(draft["approval_id"])
        self.assertEqual(
            self.store.get_draft(draft["approval_id"])["status"],
            "SENT",
        )
        self.assertEqual(self.store.pending_inbound(), [])


class MorningMailWorkerTests(unittest.IsolatedAsyncioTestCase):
    async def test_poll_and_draft_windows_follow_the_configured_local_schedule(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = ScheduledMailStore(
                root / "mail.sqlite3",
                root / "contacts.sqlite3",
            )
            gas = type("Gas", (), {})()
            gas.call = AsyncMock(return_value=[])
            worker = MorningMailWorker(gas, store, AsyncMock())

            poll = await worker.run_once(datetime(2026, 6, 1, 7, 0))
            before_draft = await worker.run_once(datetime(2026, 6, 1, 8, 29))
            draft = await worker.run_once(datetime(2026, 6, 1, 8, 30))

            self.assertEqual(poll["status"], "scanned")
            self.assertEqual(before_draft["status"], "outside_schedule")
            self.assertEqual(draft["status"], "completed")
            gas.call.assert_awaited_once_with(
                "gmail_search_inbox",
                {"maxResults": 10},
            )

    async def test_reply_drafts_are_planned_but_not_sent(self):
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
            gas.call = AsyncMock(return_value=[{
                "messageId": "msg-1",
                "from": "Yusuf <yusufakcakaya@dafneconstruction.com>",
                "subject": "Durum",
                "body": "Durum bilgisini paylaşır mısın?",
            }])
            draft_reply = AsyncMock(return_value={
                "decision": "draft",
                "subject": "Re: Durum",
                "body": "Bilgiyi kontrol edip paylaşacağım.",
            })
            worker = MorningMailWorker(gas, store, draft_reply)

            result = await worker.draft_replies("2026-06-01")

            self.assertEqual(result["draftCount"], 1)
            self.assertEqual(len(store.list_pending_drafts()), 1)
            draft_reply.assert_awaited_once()
            gas.call.assert_awaited_once_with(
                "gmail_get_messages",
                {"messageIds": ["msg-1"]},
            )


if __name__ == "__main__":
    unittest.main()
