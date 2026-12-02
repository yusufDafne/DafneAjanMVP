import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server" / "src"))

from nora.api.routes import mail as mail_routes
from nora.api.schemas.requests import (
    GmailReviewReplyRequest,
)


class ScheduledMailRouteTests(unittest.IsolatedAsyncioTestCase):
    async def test_admin_review_detail_only_comes_from_review_store(self):
        store = Mock()
        store.get_review_request.return_value = {
            "message_id": "message-review",
            "from_name": "Yusuf",
            "from_email": "yusufakcakaya@dafneconstruction.com",
            "subject": "Rapor",
            "received_at": "2026-06-01T10:00:00Z",
            "body": "Gözden geçirilecek içerik.",
            "outcome": "unsafe_thread_recipients_require_review",
        }

        result = await mail_routes.gmail_review_request(
            "message-review",
            SimpleNamespace(scheduled_mail_store=store),
        )

        self.assertEqual(result["body"], "Gözden geçirilecek içerik.")
        store.get_review_request.assert_called_once_with("message-review")

    async def test_review_detail_hides_handled_or_expired_messages(self):
        store = Mock()
        services = SimpleNamespace(scheduled_mail_store=store)
        store.get_review_request.return_value = None
        with self.assertRaises(HTTPException) as missing:
            await mail_routes.gmail_review_request("handled-message", services)
        self.assertEqual(missing.exception.status_code, 404)

        store.get_review_request.return_value = {
            "body": "",
        }
        with self.assertRaises(HTTPException) as expired:
            await mail_routes.gmail_review_request("expired-message", services)
        self.assertEqual(expired.exception.status_code, 410)

    async def test_request_list_exposes_review_availability_not_message_bodies(self):
        def request_row(message_id, from_email, body):
            return {
                "message_id": message_id,
                "from_name": "Sender",
                "from_email": from_email,
                "subject": "Review",
                "received_at": "2026-06-01T10:00:00Z",
                "body": body,
                "mail_status": "NEEDS_REVIEW",
                "work_status": "NEEDS_REVIEW",
                "deferred_reason": None,
                "next_process_at": None,
                "acknowledgement_status": None,
                "acknowledged_at": None,
                "started_at": None,
                "completed_at": None,
                "outcome": "unsafe_thread_recipients_require_review",
            }

        store = Mock()
        store.list_inbound_requests.return_value = [
            request_row(
                "internal",
                "yusufakcakaya@dafneconstruction.com",
                "Private body",
            ),
            request_row("external", "outside@example.com", ""),
        ]
        store.get_review_request.side_effect = [
            {"body": "Private body"},
            None,
        ]

        result = await mail_routes.gmail_requests(
            services=SimpleNamespace(scheduled_mail_store=store),
        )

        self.assertTrue(result["requests"][0]["reviewAvailable"])
        self.assertFalse(result["requests"][1]["reviewAvailable"])
        self.assertNotIn("body", result["requests"][0])

    async def test_admin_review_reply_sends_immediately_without_token(self):
        draft = {
            "approval_id": "approval-1",
            "to_email": "yusufakcakaya@dafneconstruction.com",
            "subject": "Re: Rapor",
            "body": "İnceledim.",
            "status": "AWAITING_APPROVAL",
            "message_id": "message-review",
            "thread_id": "thread-review",
        }
        store = Mock()
        store.create_review_reply_draft.return_value = draft
        store.claim_draft_send.return_value = draft
        store.mark_review_reply_sent = Mock()
        agent = SimpleNamespace(
            notify_upper_mind=AsyncMock(),
            audit=Mock(),
        )
        services = SimpleNamespace(scheduled_mail_store=store, agent=agent)
        gas_call = AsyncMock(return_value={"sent": True})

        with patch.object(mail_routes.gas, "call", new=gas_call):
            result = await mail_routes.reply_to_gmail_review_request(
                "message-review",
                GmailReviewReplyRequest(subject="Re: Rapor", body="İnceledim."),
                services,
            )

        self.assertTrue(result["sent"])
        self.assertEqual(result["to"], draft["to_email"])
        store.create_review_reply_draft.assert_called_once_with(
            "message-review",
            "Re: Rapor",
            "İnceledim.",
        )
        store.claim_draft_send.assert_called_once_with("approval-1")
        self.assertEqual(
            gas_call.await_args.args[1],
            {
                "to": draft["to_email"],
                "subject": draft["subject"],
                "body": "İnceledim.",
                "replyToMessageId": draft["message_id"],
                "threadId": draft["thread_id"],
            },
        )
        store.mark_review_reply_sent.assert_called_once_with("approval-1")

        store.dismiss_review_request = Mock()
        dismissed = await mail_routes.dismiss_gmail_review_request(
            "message-review",
            services,
        )
        self.assertEqual(dismissed, {"dismissed": True})
        store.dismiss_review_request.assert_called_once_with("message-review")

    async def test_admin_scheduled_draft_sends_without_token_or_body(self):
        draft = {
            "to_email": "yusufakcakaya@dafneconstruction.com",
            "subject": "Re: Puantaj",
            "body": "Kontrol ediyorum.",
            "message_id": "message-123",
            "thread_id": "thread-456",
        }
        store = Mock()
        store.claim_draft_send.return_value = draft
        store.mark_draft_sent = Mock()
        agent = SimpleNamespace(
            notify_upper_mind=AsyncMock(),
            audit=Mock(),
        )
        services = SimpleNamespace(
            scheduled_mail_store=store,
            agent=agent,
        )
        gas_call = AsyncMock(return_value={"sent": True})

        with patch.object(mail_routes.gas, "call", new=gas_call):
            result = await mail_routes.send_scheduled_gmail_draft(
                "approval-1",
                services=services,
            )

        self.assertEqual(result, {"sent": True})
        self.assertEqual(
            gas_call.await_args.args,
            (
                "gmail_send_email",
                {
                    "to": draft["to_email"],
                    "subject": draft["subject"],
                    "body": draft["body"],
                    "replyToMessageId": draft["message_id"],
                    "threadId": draft["thread_id"],
                },
            ),
        )
        store.mark_draft_sent.assert_called_once_with("approval-1")


if __name__ == "__main__":
    unittest.main()
