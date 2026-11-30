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
from development_backlog import DevelopmentIdeaStore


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

            result = await worker.draft_replies("2026-06-01")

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

            result = await worker.draft_replies("2026-06-01")

            self.assertEqual(result["sentInternalCount"], 1)
            self.assertEqual(store.list_pending_drafts(), [])
            self.assertEqual(gas.call.await_args_list[-1].args[0], "gmail_send_email")
            self.assertTrue(gas.call.await_args_list[-1].args[1]["approved"])

    async def test_external_feature_request_creates_draft_and_idea(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            store = ScheduledMailStore(
                root / "mail.sqlite3",
                root / "contacts.sqlite3",
            )
            idea_store = DevelopmentIdeaStore(root / "ideas.sqlite3")
            store.record_inbox_messages([{
                "messageId": "msg-ext",
                "from": "Partner <partner@example.com>",
                "subject": "Yeni panel",
                "date": "2026-06-01T07:00:00Z",
                "body": "Mobil panel talebimiz var.",
            }])
            gas = type("Gas", (), {})()
            gas.call = AsyncMock(return_value=[{
                "messageId": "msg-ext",
                "from": "Partner <partner@example.com>",
                "subject": "Yeni panel",
                "body": "Mobil kullanıcılar için yeni filtre paneli talep ediyoruz.",
            }])
            draft_reply = AsyncMock(return_value={
                "decision": "feature_request",
                "title": "Mobil veri filtresi",
                "description": (
                    "Mobil kullanıcı arayüzüne filtre seçimi ekle; beklenen davranış "
                    "IP dışında kurum kimliğiyle filtreleme, olası etki performans "
                    "kısıtı, test kapsamı mobil ve masaüstü senaryoları."
                ),
                "subject": "Re: Yeni panel",
                "body": "Talebiniz teknik backlog'a kaydedildi.",
            })
            worker = MorningMailWorker(
                gas,
                store,
                draft_reply,
                idea_store,
            )

            result = await worker.draft_replies("2026-06-01")

            self.assertEqual(result["draftCount"], 1)
            self.assertEqual(idea_store.open_count(), 7)
            self.assertEqual(len(store.list_pending_drafts()), 1)
            self.assertTrue(store.status()["externalReviewCount"] >= 0)


if __name__ == "__main__":
    unittest.main()
