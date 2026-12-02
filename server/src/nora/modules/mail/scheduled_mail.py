import asyncio
import hashlib
import logging
import random
import sqlite3
import time
import uuid
from contextlib import closing
from datetime import datetime, time as datetime_time, timedelta
from email.utils import parseaddr
from pathlib import Path
from typing import Awaitable, Callable

import httpx

from nora.modules.contacts.contact_store import register_internal_contact
from nora.modules.mail.email_policy import validate_email_content, validate_internal_email
from nora.platform.config import DATABASE_PATH, PROJECT_ROOT
from nora.platform.operation_log import OperationEventStore


ROOT = PROJECT_ROOT
DEFAULT_MAIL_DB = DATABASE_PATH
INTERNAL_DOMAIN = "@dafneconstruction.com"
INBOX_BATCH_SIZE = 10
MAX_PENDING_EMAILS_PER_AFFILIATION = 3
GMAIL_MESSAGE_BATCH_SIZE = 3
INBOX_POLL_MIN_DELAY_SECONDS = 30
INBOX_POLL_MAX_DELAY_SECONDS = 23 * 60
INBOUND_BODY_RETENTION_SECONDS = 90 * 24 * 60 * 60
BUSINESS_START = datetime_time(8, 30)
BUSINESS_END = datetime_time(19, 0)
LOGGER = logging.getLogger(__name__)


class ScheduledMailStore:
    def __init__(
        self,
        db_path: Path | str | None = None,
        contacts_db_path: Path | str | None = None,
    ):
        self.db_path = Path(db_path) if db_path else DEFAULT_MAIL_DB
        self.contacts_db_path = (
            Path(contacts_db_path)
            if contacts_db_path
            else DATABASE_PATH
        )
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            with connection:
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS inbound_mail (
                        message_id TEXT PRIMARY KEY,
                        thread_id TEXT NOT NULL,
                        from_name TEXT NOT NULL,
                        from_email TEXT NOT NULL,
                        subject TEXT NOT NULL,
                        received_at TEXT NOT NULL,
                        body TEXT NOT NULL,
                        status TEXT NOT NULL CHECK(status IN (
                            'RECEIVED', 'DRAFTED', 'IGNORED',
                            'NEEDS_REVIEW', 'EXTERNAL_REVIEW'
                        )),
                        updated_at REAL NOT NULL
                    )
                    """
                )
                inbound_mail_columns = {
                    row[1]
                    for row in connection.execute(
                        "PRAGMA table_info(inbound_mail)"
                    ).fetchall()
                }
                if "body_saved_at" not in inbound_mail_columns:
                    connection.execute(
                        "ALTER TABLE inbound_mail ADD COLUMN body_saved_at REAL"
                    )
                if "thread_id" not in inbound_mail_columns:
                    connection.execute(
                        "ALTER TABLE inbound_mail ADD COLUMN thread_id TEXT"
                    )
                    connection.execute(
                        "UPDATE inbound_mail SET thread_id = message_id "
                        "WHERE thread_id IS NULL"
                    )
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS observed_mail_contacts (
                        email TEXT PRIMARY KEY,
                        display_name TEXT NOT NULL,
                        affiliation TEXT NOT NULL CHECK(affiliation IN ('internal', 'external')),
                        identity_source TEXT NOT NULL,
                        first_seen_at REAL NOT NULL,
                        last_seen_at REAL NOT NULL
                    )
                    """
                )
                connection.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_inbound_mail_status_date
                    ON inbound_mail (status, received_at)
                    """
                )
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS scheduled_mail_drafts (
                        approval_id TEXT PRIMARY KEY,
                        message_id TEXT NOT NULL UNIQUE,
                        to_email TEXT NOT NULL,
                        subject TEXT NOT NULL,
                        body TEXT NOT NULL,
                        status TEXT NOT NULL CHECK(status IN (
                            'AWAITING_APPROVAL', 'SENDING', 'SENT'
                        )),
                        created_at REAL NOT NULL,
                        sent_at REAL,
                        FOREIGN KEY(message_id) REFERENCES inbound_mail(message_id)
                    )
                    """
                )
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS mail_job_runs (
                        job_date TEXT NOT NULL,
                        phase TEXT NOT NULL,
                        status TEXT NOT NULL,
                        updated_at REAL NOT NULL,
                        PRIMARY KEY (job_date, phase)
                    )
                    """
                )
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS mail_scan_state (
                        id INTEGER PRIMARY KEY CHECK(id = 1),
                        last_scan_at REAL,
                        last_status TEXT,
                        next_scan_at REAL
                    )
                    """
                )
                scan_state_columns = {
                    row[1]
                    for row in connection.execute(
                        "PRAGMA table_info(mail_scan_state)"
                    ).fetchall()
                }
                if "next_scan_at" not in scan_state_columns:
                    connection.execute(
                        "ALTER TABLE mail_scan_state ADD COLUMN next_scan_at REAL"
                    )
                connection.execute(
                    "INSERT OR IGNORE INTO mail_scan_state (id) VALUES (1)"
                )
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS inbound_mail_processing (
                        message_id TEXT PRIMARY KEY,
                        work_status TEXT NOT NULL CHECK(work_status IN (
                            'QUEUED', 'DEFERRED', 'PROCESSING', 'REPLIED',
                            'IGNORED', 'NEEDS_REVIEW', 'AWAITING_APPROVAL',
                            'FAILED'
                        )),
                        deferred_reason TEXT,
                        next_process_at REAL,
                        acknowledgement_status TEXT NOT NULL CHECK(
                            acknowledgement_status IN (
                                'NOT_REQUIRED', 'PENDING', 'SENDING',
                                'SENT', 'UNCERTAIN'
                            )
                        ),
                        acknowledged_at REAL,
                        started_at REAL,
                        completed_at REAL,
                        outcome TEXT,
                        updated_at REAL NOT NULL,
                        FOREIGN KEY(message_id) REFERENCES inbound_mail(message_id)
                    )
                    """
                )
                connection.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_mail_processing_status
                    ON inbound_mail_processing (work_status, next_process_at)
                    """
                )
                connection.execute(
                    """
                    INSERT OR IGNORE INTO inbound_mail_processing (
                        message_id, work_status, acknowledgement_status, updated_at
                    )
                    SELECT message_id,
                        CASE status
                            WHEN 'RECEIVED' THEN 'QUEUED'
                            WHEN 'DRAFTED' THEN 'REPLIED'
                            WHEN 'IGNORED' THEN 'IGNORED'
                            WHEN 'NEEDS_REVIEW' THEN 'NEEDS_REVIEW'
                            ELSE 'AWAITING_APPROVAL'
                        END,
                        'NOT_REQUIRED',
                        ?
                    FROM inbound_mail
                    """,
                    (time.time(),),
                )
        self.operation_log = OperationEventStore(self.db_path)

    def record_inbox_messages(self, messages: list[dict]) -> dict[str, int]:
        if not isinstance(messages, list):
            raise ValueError("Gmail inbox result must be a list")
        self.expire_inbound_bodies()
        inserted = {"internal": 0, "external": 0}
        now = time.time()
        for message in messages[:INBOX_BATCH_SIZE]:
            if not isinstance(message, dict):
                raise ValueError("Gmail inbox message must be an object")
            message_id = _bounded_string(message.get("messageId"), "messageId", 200)
            thread_id = _bounded_string(
                message.get("threadId") or message_id,
                "threadId",
                200,
            )
            raw_from = _bounded_string(message.get("from"), "from", 320)
            subject = _bounded_string(message.get("subject") or "(Konu yok)", "subject", 255)
            received_at = _bounded_string(message.get("date"), "date", 80)
            body = message.get("body", "")
            if not isinstance(body, str):
                raise ValueError("Gmail message body must be text")
            sender_name, sender_email = parseaddr(raw_from)
            sender_email = sender_email.strip().lower()
            is_internal = sender_email.endswith(INTERNAL_DOMAIN)
            if not sender_email or "@" not in sender_email:
                raise ValueError("Gmail sender address could not be parsed")
            if is_internal:
                sender_email = _validate_internal_address(sender_email)
                sender_name = sender_name.strip()[:120]
                stored_body = ""
                status = "RECEIVED"
                register_internal_contact(
                    sender_name,
                    sender_email,
                    self.contacts_db_path,
                )
            else:
                sender_name = sender_name.strip()[:120]
                stored_body = ""
                status = "EXTERNAL_REVIEW"
            with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
                with connection:
                    connection.execute(
                        """
                        INSERT INTO observed_mail_contacts (
                            email, display_name, affiliation, identity_source,
                            first_seen_at, last_seen_at
                        ) VALUES (?, ?, ?, 'email_header', ?, ?)
                        ON CONFLICT(email) DO UPDATE SET
                            display_name = CASE
                                WHEN excluded.display_name != ''
                                THEN excluded.display_name
                                ELSE observed_mail_contacts.display_name
                            END,
                            affiliation = excluded.affiliation,
                            last_seen_at = excluded.last_seen_at
                        """,
                        (
                            sender_email,
                            sender_name,
                            "internal" if is_internal else "external",
                            now,
                            now,
                        ),
                    )
                    cursor = connection.execute(
                        """
                        INSERT OR IGNORE INTO inbound_mail (
                            message_id, thread_id, from_name, from_email, subject,
                            received_at, body, status, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            message_id,
                            thread_id,
                            sender_name,
                            sender_email,
                            subject,
                            received_at,
                            stored_body,
                            status,
                            now,
                        ),
                    )
                    if cursor.rowcount:
                        connection.execute(
                            """
                            INSERT INTO inbound_mail_processing (
                                message_id, work_status, acknowledgement_status,
                                updated_at
                            ) VALUES (?, 'QUEUED', 'NOT_REQUIRED', ?)
                            """,
                            (message_id, now),
                        )
                        inserted["internal" if is_internal else "external"] += 1
        return inserted

    def save_inbound_body(
        self,
        message_id: str,
        body: str,
        now: float | None = None,
    ) -> None:
        if not isinstance(body, str) or not body.strip() or len(body) > 6000:
            raise ValueError("Inbound email body must be non-empty text up to 6000 characters")
        saved_at = time.time() if now is None else float(now)
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            row = connection.execute(
                "SELECT from_email FROM inbound_mail WHERE message_id = ?",
                (message_id,),
            ).fetchone()
            if row is None:
                raise ValueError("Inbound message is missing")
            validated_sender = _validate_internal_address(row[0])
            if validated_sender.lower() != row[0].lower():
                raise ValueError("Inbound body sender is not a verified internal address")
            with connection:
                cursor = connection.execute(
                    """
                    UPDATE inbound_mail
                    SET body = ?, body_saved_at = ?, updated_at = ?
                    WHERE message_id = ? AND lower(from_email) = ?
                    """,
                    (body, saved_at, saved_at, message_id, validated_sender.lower()),
                )
                if cursor.rowcount != 1:
                    raise ValueError("Inbound message changed while saving its body")

    def expire_inbound_bodies(self, now: float | None = None) -> int:
        current_time = time.time() if now is None else float(now)
        cutoff = current_time - INBOUND_BODY_RETENTION_SECONDS
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                cursor = connection.execute(
                    """
                    UPDATE inbound_mail
                    SET body = '', body_saved_at = NULL, updated_at = ?
                    WHERE body_saved_at IS NOT NULL AND body_saved_at < ?
                    """,
                    (current_time, cutoff),
                )
        return cursor.rowcount

    def pending_inbound(
        self,
        limit: int = MAX_PENDING_EMAILS_PER_AFFILIATION,
    ) -> list[dict]:
        bounded_limit = max(1, min(int(limit), MAX_PENDING_EMAILS_PER_AFFILIATION))
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                """
                SELECT message_id, thread_id, from_name, from_email, subject,
                    received_at, body
                FROM inbound_mail
                WHERE status = 'RECEIVED'
                ORDER BY received_at, message_id
                LIMIT ?
                """,
                (bounded_limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def create_draft(
        self,
        message_id: str,
        to_email: str,
        subject: str,
        body: str,
    ) -> dict:
        clean = validate_internal_email(to_email, subject, body)
        approval_id = uuid.uuid4().hex
        now = time.time()
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            with connection:
                row = connection.execute(
                    """
                    SELECT message_id, from_email FROM inbound_mail
                    WHERE message_id = ? AND status = 'RECEIVED'
                    """,
                    (message_id,),
                ).fetchone()
                if row is None:
                    raise ValueError("Inbound message is missing or already handled")
                if row["from_email"].lower() != clean["to"].lower():
                    raise ValueError("Reply recipient does not match the inbound sender")
                connection.execute(
                    """
                    INSERT INTO scheduled_mail_drafts (
                        approval_id, message_id, to_email, subject, body,
                        status, created_at
                    ) VALUES (?, ?, ?, ?, ?, 'AWAITING_APPROVAL', ?)
                    """,
                    (
                        approval_id,
                        message_id,
                        clean["to"],
                        clean["subject"],
                        clean["body"],
                        now,
                    ),
                )
                connection.execute(
                    """
                    UPDATE inbound_mail
                    SET status = 'DRAFTED', updated_at = ?
                    WHERE message_id = ?
                    """,
                    (now, message_id),
                )
        return self.get_draft(approval_id)

    def pending_external_inbound(
        self,
        limit: int = MAX_PENDING_EMAILS_PER_AFFILIATION,
    ) -> list[dict]:
        bounded_limit = max(1, min(int(limit), MAX_PENDING_EMAILS_PER_AFFILIATION))
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                """
                SELECT message_id, thread_id, from_name, from_email, subject,
                    received_at, body
                FROM inbound_mail
                WHERE status = 'EXTERNAL_REVIEW'
                ORDER BY received_at, message_id
                LIMIT ?
                """,
                (bounded_limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def create_external_draft(
        self,
        message_id: str,
        to_email: str,
        subject: str,
        body: str,
    ) -> dict:
        clean_address = _bounded_string(to_email, "to_email", 320)
        if "@dafneconstruction.com" in clean_address.lower():
            raise ValueError("External drafts may not use an internal recipient")
        if not clean_address or "@" not in clean_address:
            raise ValueError("External reply recipient is invalid")
        clean = validate_email_content(subject, body)
        approval_id = uuid.uuid4().hex
        now = time.time()
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            with connection:
                row = connection.execute(
                    """
                    SELECT message_id, from_email
                    FROM inbound_mail
                    WHERE message_id = ? AND status = 'EXTERNAL_REVIEW'
                    """,
                    (message_id,),
                ).fetchone()
                if row is None:
                    raise ValueError("External inbound message is missing or already handled")
                if row["from_email"].lower() != clean_address.lower():
                    raise ValueError("Reply recipient does not match the inbound sender")
                connection.execute(
                    """
                    INSERT INTO scheduled_mail_drafts (
                        approval_id, message_id, to_email, subject, body,
                        status, created_at
                    ) VALUES (?, ?, ?, ?, ?, 'AWAITING_APPROVAL', ?)
                    """,
                    (
                        approval_id,
                        message_id,
                        clean_address,
                        clean["subject"],
                        clean["body"],
                        now,
                    ),
                )
                connection.execute(
                    """
                    UPDATE inbound_mail
                    SET body = '', status = 'NEEDS_REVIEW', updated_at = ?
                    WHERE message_id = ?
                    """,
                    (now, message_id),
                )
        return self.get_draft(approval_id)

    def set_inbound_status(self, message_id: str, status: str) -> None:
        if status not in {"IGNORED", "NEEDS_REVIEW"}:
            raise ValueError("Invalid inbound mail status")
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                cursor = connection.execute(
                    """
                    UPDATE inbound_mail
                    SET status = ?, updated_at = ?
                    WHERE message_id = ? AND status IN ('RECEIVED', 'EXTERNAL_REVIEW')
                    """,
                    (status, time.time(), message_id),
                )
                if cursor.rowcount != 1:
                    raise ValueError("Inbound message is missing or already handled")

    def defer_pending(
        self,
        reason: str,
        next_process_at: float | None,
    ) -> list[str]:
        if reason not in {"outside_business_hours", "maintenance"}:
            raise ValueError("Invalid mail deferral reason")
        now = time.time()
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            with connection:
                pending = connection.execute(
                    """
                    SELECT inbound_mail.message_id, inbound_mail.from_email
                    FROM inbound_mail
                    WHERE inbound_mail.status IN ('RECEIVED', 'EXTERNAL_REVIEW')
                    """
                ).fetchall()
                for message in pending:
                    is_internal = message["from_email"].lower().endswith(
                        INTERNAL_DOMAIN
                    )
                    connection.execute(
                        """
                        UPDATE inbound_mail_processing
                        SET work_status = 'DEFERRED',
                            deferred_reason = ?,
                            next_process_at = ?,
                            acknowledgement_status = CASE
                                WHEN ? AND acknowledgement_status = 'NOT_REQUIRED'
                                THEN 'PENDING'
                                ELSE acknowledgement_status
                            END,
                            updated_at = ?
                        WHERE message_id = ?
                            AND work_status IN ('QUEUED', 'DEFERRED')
                        """,
                        (
                            reason,
                            next_process_at,
                            int(is_internal),
                            now,
                            message["message_id"],
                        ),
                    )
                rows = connection.execute(
                    """
                    SELECT message_id
                    FROM inbound_mail_processing
                    WHERE acknowledgement_status = 'PENDING'
                    ORDER BY updated_at, message_id
                    """
                ).fetchall()
        return [row["message_id"] for row in rows]

    def claim_deferred_acknowledgement(self, message_id: str) -> dict | None:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            with connection:
                cursor = connection.execute(
                    """
                    UPDATE inbound_mail_processing
                    SET acknowledgement_status = 'SENDING', updated_at = ?
                    WHERE message_id = ? AND acknowledgement_status = 'PENDING'
                    """,
                    (time.time(), message_id),
                )
                if cursor.rowcount != 1:
                    return None
                row = connection.execute(
                    """
                    SELECT inbound_mail.message_id, inbound_mail.from_email,
                        inbound_mail.subject, inbound_mail_processing.deferred_reason,
                        inbound_mail_processing.next_process_at
                    FROM inbound_mail
                    JOIN inbound_mail_processing USING (message_id)
                    WHERE message_id = ?
                    """,
                    (message_id,),
                ).fetchone()
        return dict(row) if row else None

    def finish_deferred_acknowledgement(
        self,
        message_id: str,
        *,
        sent: bool,
    ) -> None:
        status = "SENT" if sent else "UNCERTAIN"
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                cursor = connection.execute(
                    """
                    UPDATE inbound_mail_processing
                    SET acknowledgement_status = ?,
                        acknowledged_at = ?,
                        updated_at = ?
                    WHERE message_id = ? AND acknowledgement_status = 'SENDING'
                    """,
                    (
                        status,
                        time.time() if sent else None,
                        time.time(),
                        message_id,
                    ),
                )
                if cursor.rowcount != 1:
                    raise ValueError("Mail acknowledgement is not being sent")

    def mark_processing_started(self, message_id: str) -> None:
        now = time.time()
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                cursor = connection.execute(
                    """
                    UPDATE inbound_mail_processing
                    SET work_status = 'PROCESSING', deferred_reason = NULL,
                        next_process_at = NULL, started_at = COALESCE(started_at, ?),
                        completed_at = NULL, outcome = NULL, updated_at = ?
                    WHERE message_id = ?
                    """,
                    (now, now, message_id),
                )
                if cursor.rowcount != 1:
                    raise ValueError("Inbound mail processing record is missing")
        self._record_email_operation("started", message_id, occurred_at=now)

    def finish_processing(
        self,
        message_id: str,
        status: str,
        outcome: str,
    ) -> None:
        if status not in {
            "REPLIED",
            "IGNORED",
            "NEEDS_REVIEW",
            "AWAITING_APPROVAL",
            "FAILED",
        }:
            raise ValueError("Invalid inbound mail processing status")
        now = time.time()
        started_at = None
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                row = connection.execute(
                    """
                    SELECT started_at FROM inbound_mail_processing
                    WHERE message_id = ?
                    """,
                    (message_id,),
                ).fetchone()
                started_at = row[0] if row else None
                cursor = connection.execute(
                    """
                    UPDATE inbound_mail_processing
                    SET work_status = ?, completed_at = ?, outcome = ?,
                        deferred_reason = NULL, next_process_at = NULL,
                        updated_at = ?
                    WHERE message_id = ?
                    """,
                    (status, now, outcome, now, message_id),
                )
                if cursor.rowcount != 1:
                    raise ValueError("Inbound mail processing record is missing")
        operation_status = (
            "failed"
            if status == "FAILED"
            else "stopped"
            if status == "NEEDS_REVIEW"
            else "succeeded"
        )
        self._record_email_operation(
            operation_status,
            message_id,
            duration_ms=(
                max(0, int((now - started_at) * 1000))
                if started_at is not None
                else None
            ),
            error_code=outcome if operation_status in {"failed", "stopped"} else None,
            occurred_at=now,
        )

    def _record_email_operation(
        self,
        status: str,
        message_id: str,
        *,
        duration_ms: int | None = None,
        error_code: str | None = None,
        occurred_at: float,
    ) -> None:
        correlation_id = hashlib.sha256(
            message_id.encode("utf-8")
        ).hexdigest()[:32]
        try:
            self.operation_log.record(
                "mail",
                "inbound_email.process",
                status,
                duration_ms=duration_ms,
                error_code=error_code,
                correlation_id=correlation_id,
                occurred_at=occurred_at,
            )
        except Exception as log_error:
            LOGGER.error(
                "Could not persist inbound email operation event "
                "(error_type=%s)",
                type(log_error).__name__,
            )

    def stale_processing_summary(
        self,
        *,
        now: float | None = None,
        stale_after_seconds: int = 15 * 60,
    ) -> dict:
        current = now if now is not None else time.time()
        threshold = max(60, stale_after_seconds)
        cutoff = current - threshold
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            row = connection.execute(
                """
                SELECT COUNT(*) AS processing_count,
                    SUM(CASE WHEN updated_at <= ? THEN 1 ELSE 0 END) AS stale_count,
                    MIN(CASE WHEN updated_at <= ? THEN updated_at END) AS oldest_stale_at
                FROM inbound_mail_processing
                WHERE work_status = 'PROCESSING'
                """,
                (cutoff, cutoff),
            ).fetchone()
        oldest_stale_at = row[2]
        return {
            "processingCount": int(row[0] or 0),
            "staleCount": int(row[1] or 0),
            "oldestStaleSeconds": (
                max(0, int(current - oldest_stale_at))
                if oldest_stale_at is not None
                else None
            ),
            "staleAfterSeconds": threshold,
        }

    def has_pending_processing(self) -> bool:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            row = connection.execute(
                """
                SELECT 1 FROM inbound_mail_processing
                WHERE work_status IN ('QUEUED', 'DEFERRED')
                LIMIT 1
                """
            ).fetchone()
        return row is not None

    def list_inbound_requests(self, limit: int = 50) -> list[dict]:
        bounded_limit = max(1, min(int(limit), 100))
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                """
                SELECT inbound_mail.message_id, inbound_mail.from_name,
                    inbound_mail.from_email, inbound_mail.subject,
                    inbound_mail.received_at, inbound_mail.status AS mail_status,
                    inbound_mail_processing.work_status,
                    inbound_mail_processing.deferred_reason,
                    inbound_mail_processing.next_process_at,
                    inbound_mail_processing.acknowledgement_status,
                    inbound_mail_processing.acknowledged_at,
                    inbound_mail_processing.started_at,
                    inbound_mail_processing.completed_at,
                    inbound_mail_processing.outcome
                FROM inbound_mail
                LEFT JOIN inbound_mail_processing USING (message_id)
                ORDER BY inbound_mail.received_at DESC, inbound_mail.message_id DESC
                LIMIT ?
                """,
                (bounded_limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_draft(self, approval_id: str) -> dict | None:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute(
                """
                SELECT approval_id, message_id, to_email, subject, body,
                    status, created_at
                FROM scheduled_mail_drafts
                WHERE approval_id = ?
                """,
                (approval_id,),
            ).fetchone()
        return dict(row) if row else None

    def list_pending_drafts(self, limit: int = 20) -> list[dict]:
        bounded_limit = max(1, min(int(limit), 50))
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                """
                SELECT approval_id, message_id, to_email, subject, body,
                    status, created_at
                FROM scheduled_mail_drafts
                WHERE status IN ('AWAITING_APPROVAL', 'SENDING')
                ORDER BY created_at
                LIMIT ?
                """,
                (bounded_limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def mark_draft_sent(self, approval_id: str) -> None:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                cursor = connection.execute(
                    """
                    UPDATE scheduled_mail_drafts
                    SET status = 'SENT', sent_at = ?
                    WHERE approval_id = ? AND status = 'SENDING'
                    """,
                    (time.time(), approval_id),
                )
                if cursor.rowcount != 1:
                    raise ValueError("Email draft is missing or not being sent")

    def claim_draft_send(self, approval_id: str) -> dict:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            with connection:
                cursor = connection.execute(
                    """
                    UPDATE scheduled_mail_drafts
                    SET status = 'SENDING'
                    WHERE approval_id = ? AND status = 'AWAITING_APPROVAL'
                    """,
                    (approval_id,),
                )
                if cursor.rowcount != 1:
                    raise ValueError("Email draft is missing, sending, or already sent")
                row = connection.execute(
                    """
                    SELECT approval_id, message_id, to_email, subject, body, status
                    FROM scheduled_mail_drafts WHERE approval_id = ?
                    """,
                    (approval_id,),
                ).fetchone()
        return dict(row)

    def claim_draft_phase(self, date_key: str) -> bool:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                cursor = connection.execute(
                    """
                    INSERT OR IGNORE INTO mail_job_runs
                        (job_date, phase, status, updated_at)
                    VALUES (?, 'draft', 'RUNNING', ?)
                    """,
                    (date_key, time.time()),
                )
                return cursor.rowcount == 1

    def finish_draft_phase(self, date_key: str, status: str) -> None:
        if status not in {"COMPLETED", "FAILED"}:
            raise ValueError("Invalid mail job status")
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                connection.execute(
                    """
                    UPDATE mail_job_runs SET status = ?, updated_at = ?
                    WHERE job_date = ? AND phase = 'draft'
                    """,
                    (status, time.time(), date_key),
                )

    def draft_phase_claimed(self, date_key: str) -> bool:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            row = connection.execute(
                """
                SELECT 1 FROM mail_job_runs WHERE job_date = ? AND phase = 'draft'
                """,
                (date_key,),
            ).fetchone()
        return row is not None

    def status(self) -> dict:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            counts = dict(
                connection.execute(
                    "SELECT status, COUNT(*) FROM inbound_mail GROUP BY status"
                ).fetchall()
            )
            draft_count = connection.execute(
                """
                SELECT COUNT(*) FROM scheduled_mail_drafts
                WHERE status = 'AWAITING_APPROVAL'
                """
            ).fetchone()[0]
            last_phase = connection.execute(
                """
                SELECT job_date, status, updated_at
                FROM mail_job_runs
                WHERE phase = 'draft'
                ORDER BY job_date DESC
                LIMIT 1
                """
            ).fetchone()
            processing_counts = dict(
                connection.execute(
                    """
                    SELECT work_status, COUNT(*)
                    FROM inbound_mail_processing
                    GROUP BY work_status
                    """
                ).fetchall()
            )
        return {
            "pendingDraftCount": int(draft_count),
            "externalReviewCount": int(counts.get("EXTERNAL_REVIEW", 0)),
            "needsReviewCount": int(counts.get("NEEDS_REVIEW", 0)),
            "deferredRequestCount": int(
                processing_counts.get("QUEUED", 0)
                + processing_counts.get("DEFERRED", 0)
            ),
            "processingCounts": processing_counts,
            "lastDraftPhase": (
                {
                    "date": last_phase[0],
                    "status": last_phase[1],
                    "updatedAt": last_phase[2],
                }
                if last_phase
                else None
            ),
        }

    def update_scan_state(
        self,
        status: str,
        next_scan_at: float | None = None,
    ) -> None:
        if status not in {"RUNNING", "COMPLETED", "FAILED"}:
            raise ValueError("Invalid mail scan status")
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                if status == "RUNNING":
                    connection.execute(
                        "UPDATE mail_scan_state SET last_status = ? WHERE id = 1",
                        (status,),
                    )
                else:
                    connection.execute(
                        """
                        UPDATE mail_scan_state
                        SET last_scan_at = ?, last_status = ?, next_scan_at = ?
                        WHERE id = 1
                        """,
                        (time.time(), status, next_scan_at),
                    )

    def schedule_next_scan(self, next_scan_at: float) -> None:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                connection.execute(
                    "UPDATE mail_scan_state SET next_scan_at = ? WHERE id = 1",
                    (next_scan_at,),
                )

    def scan_state(self) -> dict:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute(
                """
                SELECT last_scan_at, last_status, next_scan_at
                FROM mail_scan_state WHERE id = 1
                """
            ).fetchone()
        return (
            dict(row)
            if row
            else {
                "last_scan_at": None,
                "last_status": None,
                "next_scan_at": None,
            }
        )


class MorningMailWorker:
    def __init__(
        self,
        gas_client,
        store: ScheduledMailStore,
        reply_generator: Callable[[dict], Awaitable[dict]],
        idea_store=None,
        maintenance_store=None,
    ):
        self.gas = gas_client
        self.store = store
        self.reply_generator = reply_generator
        self.idea_store = idea_store
        self.maintenance_store = maintenance_store
        self._stop_event = asyncio.Event()
        self._schedule_changed = asyncio.Event()
        self._mail_work_lock = asyncio.Lock()
        self._active_phase: str | None = None
        self._manual_scan_pending = False
        self.running = False

    async def scan_inbox(self, manual: bool = False) -> dict:
        async with self._mail_work_lock:
            self._active_phase = "manual_scan" if manual else "scan"
            self.store.update_scan_state("RUNNING")
            try:
                messages = await self.gas.call(
                    "gmail_search_inbox",
                    {"maxResults": INBOX_BATCH_SIZE},
                )
                result = self.store.record_inbox_messages(messages)
                self.store.update_scan_state(
                    "COMPLETED",
                    _next_scan_timestamp(),
                )
                return {"status": "scanned", **result}
            except BaseException:
                self.store.update_scan_state(
                    "FAILED",
                    _next_scan_timestamp(),
                )
                raise
            finally:
                self._active_phase = None
                self._schedule_changed.set()

    async def request_manual_scan(self) -> dict:
        if self._manual_scan_pending:
            return {
                "status": "queued",
                "requestStatus": "already_queued",
            }
        if self._active_phase == "scan":
            return {
                "status": "already_running",
                "requestStatus": "already_running",
            }

        request_status = (
            "queued" if self._mail_work_lock.locked() else "started"
        )
        self._manual_scan_pending = True
        try:
            result = await self.scan_and_process(manual=True)
            return {**result, "requestStatus": request_status}
        finally:
            self._manual_scan_pending = False

    async def scan_and_process(
        self,
        manual: bool = False,
        now: datetime | None = None,
    ) -> dict:
        scan_result = await self.scan_inbox(manual=manual)
        processing_result = await self.draft_replies(
            scheduled=False,
            manual=manual,
            current_time=now,
        )
        return {**scan_result, "processing": processing_result}

    @staticmethod
    def _next_business_start(current: datetime) -> datetime:
        start = current.replace(
            hour=BUSINESS_START.hour,
            minute=BUSINESS_START.minute,
            second=0,
            microsecond=0,
        )
        if current.time() < BUSINESS_START:
            return start
        return start + timedelta(days=1)

    def _processing_window(self, now: datetime | None = None) -> dict:
        current = (now or datetime.now().astimezone()).astimezone()
        in_business_hours = BUSINESS_START <= current.time() < BUSINESS_END
        next_business_start = (
            self._next_business_start(current)
            if not in_business_hours
            else current
        )
        maintenance = (
            self.maintenance_store.status(current.timestamp())
            if self.maintenance_store is not None
            else {"active": False}
        )
        if maintenance.get("active"):
            maintenance_end = maintenance.get("endsAt")
            next_process = None
            if maintenance_end:
                maintenance_end_at = datetime.fromisoformat(
                    maintenance_end
                ).astimezone()
                next_process = max(next_business_start, maintenance_end_at)
            return {
                "allowed": False,
                "reason": "maintenance",
                "nextProcessAt": next_process,
                "maintenance": maintenance,
            }
        if not in_business_hours:
            return {
                "allowed": False,
                "reason": "outside_business_hours",
                "nextProcessAt": next_business_start,
                "maintenance": maintenance,
            }
        return {
            "allowed": True,
            "reason": None,
            "nextProcessAt": None,
            "maintenance": maintenance,
        }

    async def _send_deferred_acknowledgements(
        self,
        message_ids: list[str],
    ) -> None:
        for message_id in message_ids:
            message = self.store.claim_deferred_acknowledgement(message_id)
            if message is None:
                continue
            if message["deferred_reason"] == "maintenance":
                opening = (
                    datetime.fromtimestamp(
                        message["next_process_at"]
                    ).astimezone().strftime("%Y-%m-%d %H:%M")
                    if message["next_process_at"] is not None
                    else "bakım tamamlandıktan sonraki ilk mesai başlangıcında"
                )
                body = (
                    "Talebinizi aldım. Şu anda bakım modundayım; bakım "
                    f"tamamlandıktan ve mesai başladığında (en erken {opening}) "
                    "talebinizi işlemeye başlayıp size dönüş yapacağım."
                )
            else:
                opening = datetime.fromtimestamp(
                    message["next_process_at"]
                ).astimezone().strftime("%Y-%m-%d %H:%M")
                body = (
                    "Talebinizi aldım. Şu anda mesai saatleri dışındayım; "
                    f"mesai başlangıcında (en erken {opening}) talebinizi "
                    "işlemeye başlayıp size dönüş yapacağım."
                )
            try:
                email = validate_internal_email(
                    message["from_email"],
                    f"Re: {message['subject']}"[:255],
                    body,
                )
                await self.gas.call(
                    "gmail_send_email",
                    {
                        "to": email["to"],
                        "subject": email["subject"],
                        "body": email["body"],
                        "replyToMessageId": message["message_id"],
                        "approved": True,
                    },
                )
            except (RuntimeError, ValueError, httpx.HTTPError):
                self.store.finish_deferred_acknowledgement(
                    message["message_id"],
                    sent=False,
                )
                LOGGER.error("Deferred inbound email acknowledgement failed")
            else:
                self.store.finish_deferred_acknowledgement(
                    message["message_id"],
                    sent=True,
                )

    def notify_schedule_changed(self) -> None:
        self._schedule_changed.set()

    def status(self, now: datetime | None = None) -> dict:
        current = now or datetime.now().astimezone()
        current = current.astimezone()
        processing_window = self._processing_window(current)
        scan_state = self.store.scan_state()
        last_scan_at = scan_state.get("last_scan_at")
        next_scan_at = scan_state.get("next_scan_at")
        next_scan = (
            datetime.fromtimestamp(next_scan_at).astimezone()
            if next_scan_at is not None
            else current
        )
        if next_scan < current:
            next_scan = current

        return {
            "nextScanAt": next_scan.isoformat(),
            "lastScanAt": (
                datetime.fromtimestamp(last_scan_at).astimezone().isoformat()
                if last_scan_at is not None
                else None
            ),
            "lastScanStatus": scan_state.get("last_status"),
            "processingWindow": "Her gün 08:30–19:00 (sunucu yerel saati)",
            "processingAllowed": processing_window["allowed"],
            "processingDeferredReason": processing_window["reason"],
            "nextProcessingAt": (
                processing_window["nextProcessAt"].isoformat()
                if processing_window["nextProcessAt"] is not None
                else None
            ),
            "maintenanceActive": bool(
                processing_window["maintenance"].get("active")
            ),
            "activePhase": self._active_phase,
            "manualScanState": (
                "queued"
                if self._manual_scan_pending
                and self._active_phase not in {"manual_scan", "manual_processing"}
                else "running"
                if self._active_phase in {"manual_scan", "manual_processing"}
                else None
            ),
        }

    async def draft_replies(
        self,
        date_key: str | None = None,
        *,
        scheduled: bool = True,
        manual: bool = False,
        current_time: datetime | None = None,
    ) -> dict:
        async with self._mail_work_lock:
            self._active_phase = "manual_processing" if manual else "draft"
            try:
                processing_window = self._processing_window(current_time)
                if not processing_window["allowed"]:
                    deferred_ids = self.store.defer_pending(
                        processing_window["reason"],
                        (
                            processing_window["nextProcessAt"].timestamp()
                            if processing_window["nextProcessAt"] is not None
                            else None
                        ),
                    )
                    await self._send_deferred_acknowledgements(deferred_ids)
                    return {
                        "status": "deferred",
                        "reason": processing_window["reason"],
                        "nextProcessAt": (
                            processing_window["nextProcessAt"].isoformat()
                            if processing_window["nextProcessAt"] is not None
                            else None
                        ),
                        "deferredCount": (
                            len(self.store.pending_inbound())
                            + len(self.store.pending_external_inbound())
                        ),
                    }
                return await self._draft_replies(
                    date_key,
                    scheduled=scheduled,
                    current_time=current_time,
                )
            finally:
                self._active_phase = None

    async def _draft_replies(
        self,
        date_key: str | None = None,
        *,
        scheduled: bool = True,
        current_time: datetime | None = None,
    ) -> dict:
        run_date = date_key or (
            current_time or datetime.now().astimezone()
        ).astimezone().date().isoformat()
        if scheduled and not self.store.claim_draft_phase(run_date):
            return {"status": "already_planned", "runDate": run_date}
        current_message_id = None
        try:
            internal_messages = self.store.pending_inbound()
            external_messages = self.store.pending_external_inbound()
            messages = internal_messages + external_messages
            message_contents = {
                message["message_id"]: {
                    "from": message["from_email"],
                    "subject": message["subject"],
                    "body": message["body"],
                }
                for message in messages
                if message.get("body")
            }
            messages_without_body = [
                message for message in messages if not message.get("body")
            ]
            for offset in range(
                0,
                len(messages_without_body),
                GMAIL_MESSAGE_BATCH_SIZE,
            ):
                fetched = await self.gas.call(
                    "gmail_get_messages",
                    {
                        "messageIds": [
                            message["message_id"]
                            for message in messages_without_body[
                                offset:offset + GMAIL_MESSAGE_BATCH_SIZE
                            ]
                        ],
                    },
                )
                if not isinstance(fetched, list):
                    raise ValueError("GAS returned invalid inbound email content")
                message_contents.update({
                    item.get("messageId"): item
                    for item in fetched
                    if isinstance(item, dict)
                })
            drafted = 0
            sent_internal = 0
            handled = 0
            for message in messages:
                current_message_id = message["message_id"]
                self.store.mark_processing_started(current_message_id)
                content = message_contents.get(message["message_id"])
                if not isinstance(content, dict):
                    raise ValueError("GAS omitted an inbound email message")
                sender_name, sender_email = parseaddr(
                    str(content.get("from", ""))
                )
                sender_email = sender_email.strip().lower()
                is_internal = sender_email.endswith(INTERNAL_DOMAIN)
                if sender_email != message["from_email"].lower():
                    self.store.set_inbound_status(
                        message["message_id"],
                        "NEEDS_REVIEW",
                    )
                    self.store.finish_processing(
                        message["message_id"],
                        "NEEDS_REVIEW",
                        "sender_mismatch",
                    )
                    handled += 1
                    current_message_id = None
                    continue
                if not is_internal and message["from_email"].endswith(INTERNAL_DOMAIN):
                    self.store.set_inbound_status(
                        message["message_id"],
                        "NEEDS_REVIEW",
                    )
                    self.store.finish_processing(
                        message["message_id"],
                        "NEEDS_REVIEW",
                        "sender_mismatch",
                    )
                    handled += 1
                    current_message_id = None
                    continue
                body = content.get("body")
                if not isinstance(body, str) or not body.strip():
                    self.store.set_inbound_status(
                        message["message_id"],
                        "NEEDS_REVIEW",
                    )
                    self.store.finish_processing(
                        message["message_id"],
                        "NEEDS_REVIEW",
                        "missing_message_body",
                    )
                    handled += 1
                    current_message_id = None
                    continue
                if is_internal and not message.get("body"):
                    self.store.save_inbound_body(
                        message["message_id"],
                        body[:6000],
                    )
                message_for_reply = {
                    **message,
                    "from_name": sender_name.strip()[:120] or message["from_name"],
                    "subject": str(content.get("subject") or message["subject"])[:255],
                    "body": body[:6000],
                    "affiliation": "internal" if is_internal else "external",
                }
                result = await self.reply_generator(message_for_reply)
                decision = result.get("decision")
                if decision == "draft":
                    if is_internal:
                        draft = self.store.create_draft(
                            message["message_id"],
                            message["from_email"],
                            result.get("subject"),
                            result.get("body"),
                        )
                        claimed = self.store.claim_draft_send(draft["approval_id"])
                        send_result = await self.gas.call(
                            "gmail_send_email",
                            {
                                "to": claimed["to_email"],
                                "subject": claimed["subject"],
                                "body": claimed["body"],
                                "replyToMessageId": claimed["message_id"],
                                "approved": True,
                            },
                        )
                        self.store.mark_draft_sent(draft["approval_id"])
                        self.store.finish_processing(
                            message["message_id"],
                            "REPLIED",
                            result.get("outcome") or "internal_reply_sent",
                        )
                        sent_internal += 1
                        LOGGER.info(
                            "Automatically sent approved internal reply: %s",
                            send_result.get("status", "ok"),
                        )
                    else:
                        draft = self.store.create_external_draft(
                            message["message_id"],
                            message["from_email"],
                            result.get("subject"),
                            result.get("body"),
                        )
                        drafted += 1
                        self.store.finish_processing(
                            message["message_id"],
                            "AWAITING_APPROVAL",
                            "external_reply_requires_approval",
                        )
                        LOGGER.info(
                            "External reply requires admin approval: %s",
                            draft["approval_id"],
                        )
                elif decision == "ignore":
                    self.store.set_inbound_status(
                        message["message_id"],
                        "IGNORED",
                    )
                    self.store.finish_processing(
                        message["message_id"],
                        "IGNORED",
                        "not_actionable",
                    )
                elif decision == "escalate":
                    self.store.set_inbound_status(
                        message["message_id"],
                        "NEEDS_REVIEW",
                    )
                    self.store.finish_processing(
                        message["message_id"],
                        "NEEDS_REVIEW",
                        "escalated_for_review",
                    )
                elif decision == "feature_request":
                    title = _bounded_string(
                        result.get("title"),
                        "feature title",
                        200,
                    )
                    description = _bounded_string(
                        result.get("description"),
                        "feature description",
                        4000,
                    )
                    if self.idea_store is not None:
                        self.idea_store.add_idea(
                            title,
                            description,
                            "inbound-email",
                        )
                    if is_internal:
                        reply_subject = _bounded_string(
                            result.get("subject") or f"Re: {message['subject']}",
                            "reply subject",
                            255,
                        )
                        reply_body = _bounded_string(
                            result.get("body")
                            or "Talebiniz geliştirilebilir özellik listesine teknik olarak kaydedildi.",
                            "reply body",
                            50000,
                        )
                        draft = self.store.create_draft(
                            message["message_id"],
                            message["from_email"],
                            reply_subject,
                            reply_body,
                        )
                        claimed = self.store.claim_draft_send(draft["approval_id"])
                        await self.gas.call(
                            "gmail_send_email",
                            {
                                "to": claimed["to_email"],
                                "subject": claimed["subject"],
                                "body": claimed["body"],
                                "replyToMessageId": claimed["message_id"],
                                "approved": True,
                            },
                        )
                        self.store.mark_draft_sent(draft["approval_id"])
                        self.store.finish_processing(
                            message["message_id"],
                            "REPLIED",
                            "internal_feature_request_recorded",
                        )
                        sent_internal += 1
                    else:
                        reply_subject = _bounded_string(
                            result.get("subject") or f"Re: {message['subject']}",
                            "reply subject",
                            255,
                        )
                        reply_body = _bounded_string(
                            result.get("body")
                            or "Talebiniz geliştirme listesine kaydedildi.",
                            "reply body",
                            50000,
                        )
                        self.store.create_external_draft(
                            message["message_id"],
                            message["from_email"],
                            reply_subject,
                            reply_body,
                        )
                        drafted += 1
                        self.store.finish_processing(
                            message["message_id"],
                            "AWAITING_APPROVAL",
                            "external_feature_request_requires_approval",
                        )
                else:
                    raise ValueError("Email reply model returned an invalid decision")
                handled += 1
                current_message_id = None
            if scheduled:
                self.store.finish_draft_phase(run_date, "COMPLETED")
            return {
                "status": "completed",
                "runDate": run_date,
                "draftCount": drafted,
                "sentInternalCount": sent_internal,
                "handledCount": handled,
            }
        except Exception:
            if current_message_id is not None:
                self.store.finish_processing(
                    current_message_id,
                    "FAILED",
                    "processing_failed",
                )
            if scheduled:
                self.store.finish_draft_phase(run_date, "FAILED")
            raise

    async def run_once(
        self,
        now: datetime | None = None,
        phase: str | None = None,
    ) -> dict:
        current = now or datetime.now().astimezone()
        if phase is None or phase == "scan":
            return await self.scan_and_process(now=current)
        if phase == "draft":
            return await self.draft_replies(
                current.date().isoformat(),
                current_time=current,
            )
        return {"status": "outside_schedule"}

    async def run(self) -> None:
        self.running = True
        try:
            scan_state = self.store.scan_state()
            if scan_state.get("next_scan_at") is None:
                self.store.schedule_next_scan(time.time())
            while not self._stop_event.is_set():
                current = datetime.now().astimezone()
                scan_state = self.store.scan_state()
                next_scan_at = scan_state.get("next_scan_at")
                if next_scan_at is None or next_scan_at <= time.time():
                    try:
                        await self.scan_and_process()
                    except Exception:
                        LOGGER.exception(
                            "Scheduled email scan or reply processing failed"
                        )
                    self._schedule_changed.clear()
                    continue

                processing_window = self._processing_window(current)
                if (
                    processing_window["allowed"]
                    and self.store.has_pending_processing()
                ):
                    try:
                        await self.draft_replies(
                            scheduled=False,
                            current_time=current,
                        )
                    except Exception:
                        LOGGER.exception("Deferred inbound email processing failed")
                    continue

                date_key = current.date().isoformat()
                draft_due = BUSINESS_START <= current.time() < BUSINESS_END
                if (
                    processing_window["allowed"]
                    and draft_due
                    and not self.store.draft_phase_claimed(date_key)
                ):
                    try:
                        await self.draft_replies(
                            date_key,
                            current_time=current,
                        )
                    except Exception:
                        LOGGER.exception("Scheduled email reply planning failed")
                    continue

                next_wake_at = next_scan_at
                next_processing_at = processing_window["nextProcessAt"]
                if next_processing_at is not None:
                    next_wake_at = min(
                        next_wake_at,
                        next_processing_at.timestamp(),
                    )
                delay = max(0.1, next_wake_at - time.time())
                try:
                    await asyncio.wait_for(
                        self._schedule_changed.wait(),
                        timeout=delay,
                    )
                except asyncio.TimeoutError:
                    pass
                self._schedule_changed.clear()
        finally:
            self.running = False

    async def stop(self) -> None:
        self._stop_event.set()
        self._schedule_changed.set()


def _validate_internal_address(address: str) -> str:
    from nora.modules.mail.email_policy import validate_internal_recipients

    return validate_internal_recipients(address)


def _bounded_string(value, field: str, limit: int) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
        raise ValueError(f"{field} must be a non-empty bounded string")
    return value.strip()


def _next_scan_timestamp() -> float:
    delay = random.randint(0, INBOX_POLL_MAX_DELAY_SECONDS)
    return time.time() + max(INBOX_POLL_MIN_DELAY_SECONDS, delay)
