import asyncio
import logging
import os
import sqlite3
import time
import uuid
from contextlib import closing
from pathlib import Path
from typing import Awaitable, Callable

import httpx


from nora.platform.config import DATABASE_PATH, PROJECT_ROOT


ROOT = PROJECT_ROOT
DEFAULT_REMINDER_DB = DATABASE_PATH
RETRY_DELAYS_SECONDS = (60, 300, 900)
LOGGER = logging.getLogger(__name__)


class ReminderStore:
    def __init__(self, db_path: Path | str | None = None):
        self.db_path = Path(db_path) if db_path else DEFAULT_REMINDER_DB
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.db_path, timeout=15)) as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            with connection:
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS reminders (
                        id TEXT PRIMARY KEY,
                        idempotency_key TEXT NOT NULL UNIQUE,
                        run_at REAL NOT NULL,
                        next_attempt_at REAL NOT NULL,
                        recipient TEXT NOT NULL,
                        subject TEXT NOT NULL,
                        body TEXT NOT NULL,
                        status TEXT NOT NULL,
                        attempts INTEGER NOT NULL DEFAULT 0,
                        created_at REAL NOT NULL,
                        updated_at REAL NOT NULL,
                        sent_at REAL,
                        last_error TEXT
                    )
                    """
                )
                connection.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_reminders_due
                    ON reminders (status, next_attempt_at)
                    """
                )
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS reminder_worker_state (
                        id INTEGER PRIMARY KEY CHECK (id = 1),
                        is_running INTEGER NOT NULL DEFAULT 0,
                        heartbeat_at REAL NOT NULL
                    )
                    """
                )
                connection.execute(
                    """
                    INSERT OR IGNORE INTO reminder_worker_state (
                        id, is_running, heartbeat_at
                    ) VALUES (1, 0, ?)
                    """,
                    (time.time(),),
                )
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS reminder_events (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        reminder_id TEXT NOT NULL,
                        occurred_at REAL NOT NULL,
                        status TEXT NOT NULL,
                        detail TEXT NOT NULL,
                        FOREIGN KEY(reminder_id) REFERENCES reminders(id)
                    )
                    """
                )

    def set_worker_running(self, is_running: bool) -> None:
        with closing(sqlite3.connect(self.db_path, timeout=15)) as connection:
            with connection:
                connection.execute(
                    """
                    UPDATE reminder_worker_state
                    SET is_running = ?, heartbeat_at = ?
                    WHERE id = 1
                    """,
                    (int(is_running), time.time()),
                )

    def is_worker_running(self, max_age_seconds: float = 15) -> bool:
        with closing(sqlite3.connect(self.db_path, timeout=15)) as connection:
            row = connection.execute(
                """
                SELECT is_running, heartbeat_at
                FROM reminder_worker_state
                WHERE id = 1
                """
            ).fetchone()
        return bool(
            row
            and row[0]
            and time.time() - row[1] <= max_age_seconds
        )

    def enqueue(
        self,
        run_at: float,
        idempotency_key: str,
        recipient: str,
        subject: str,
        body: str,
    ) -> dict:
        now = time.time()
        reminder_id = uuid.uuid4().hex
        payload = (recipient, subject, body)
        with closing(sqlite3.connect(self.db_path, timeout=15)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("BEGIN IMMEDIATE")
            try:
                existing = connection.execute(
                    """
                    SELECT id, run_at, recipient, subject, body, status
                    FROM reminders WHERE idempotency_key = ?
                    """,
                    (idempotency_key,),
                ).fetchone()
                if existing:
                    same_request = tuple(
                        existing[key] for key in ("recipient", "subject", "body")
                    ) == payload
                    if not same_request:
                        raise ValueError("Idempotency key was already used for another reminder")
                    connection.commit()
                    return {
                        "id": existing["id"],
                        "runAt": existing["run_at"],
                        "status": existing["status"],
                        "duplicate": True,
                    }

                connection.execute(
                    """
                    INSERT INTO reminders (
                        id, idempotency_key, run_at, next_attempt_at,
                        recipient, subject, body, status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 'PENDING', ?, ?)
                    """,
                    (
                        reminder_id,
                        idempotency_key,
                        run_at,
                        run_at,
                        recipient,
                        subject,
                        body,
                        now,
                        now,
                    ),
                )
                self._event(connection, reminder_id, "PENDING", "REMINDER_SCHEDULED", now)
                connection.commit()
                return {
                    "id": reminder_id,
                    "runAt": run_at,
                    "status": "PENDING",
                    "duplicate": False,
                }
            except Exception:
                connection.rollback()
                raise

    def recover_interrupted(self) -> int:
        now = time.time()
        with closing(sqlite3.connect(self.db_path, timeout=15)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("BEGIN IMMEDIATE")
            try:
                interrupted = connection.execute(
                    "SELECT id FROM reminders WHERE status = 'SENDING'"
                ).fetchall()
                for row in interrupted:
                    connection.execute(
                        """
                        UPDATE reminders
                        SET status = 'NEEDS_REVIEW', updated_at = ?,
                            last_error = ?
                        WHERE id = ?
                        """,
                        (
                            now,
                            "Server stopped during delivery; automatic retry skipped to avoid duplicates",
                            row["id"],
                        ),
                    )
                    self._event(
                        connection,
                        row["id"],
                        "NEEDS_REVIEW",
                        "INTERRUPTED_DELIVERY",
                        now,
                    )
                connection.commit()
                return len(interrupted)
            except Exception:
                connection.rollback()
                raise

    def claim_due(self) -> dict | None:
        now = time.time()
        with closing(sqlite3.connect(self.db_path, timeout=15)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("BEGIN IMMEDIATE")
            try:
                row = connection.execute(
                    """
                    SELECT id, run_at, recipient, subject, body, attempts
                    FROM reminders
                    WHERE status IN ('PENDING', 'RETRY')
                      AND next_attempt_at <= ?
                    ORDER BY next_attempt_at, created_at
                    LIMIT 1
                    """,
                    (now,),
                ).fetchone()
                if row is None:
                    connection.commit()
                    return None

                connection.execute(
                    """
                    UPDATE reminders
                    SET status = 'SENDING', attempts = attempts + 1, updated_at = ?
                    WHERE id = ? AND status IN ('PENDING', 'RETRY')
                    """,
                    (now, row["id"]),
                )
                self._event(connection, row["id"], "SENDING", "DELIVERY_STARTED", now)
                connection.commit()
                return {
                    "id": row["id"],
                    "runAt": row["run_at"],
                    "recipient": row["recipient"],
                    "subject": row["subject"],
                    "body": row["body"],
                    "attempts": row["attempts"] + 1,
                }
            except Exception:
                connection.rollback()
                raise

    def next_due_at(self) -> float | None:
        with closing(sqlite3.connect(self.db_path, timeout=15)) as connection:
            row = connection.execute(
                """
                SELECT MIN(next_attempt_at)
                FROM reminders
                WHERE status IN ('PENDING', 'RETRY')
                """
            ).fetchone()
        return row[0] if row and row[0] is not None else None

    def mark_sent(self, reminder_id: str) -> None:
        now = time.time()
        with closing(sqlite3.connect(self.db_path, timeout=15)) as connection:
            with connection:
                connection.execute(
                    """
                    UPDATE reminders
                    SET status = 'SENT', sent_at = ?, updated_at = ?, last_error = NULL
                    WHERE id = ? AND status = 'SENDING'
                    """,
                    (now, now, reminder_id),
                )
                self._event(connection, reminder_id, "SENT", "DELIVERY_CONFIRMED", now)

    def retry_or_fail(self, task: dict, error: str) -> str:
        now = time.time()
        attempts = task["attempts"]
        if attempts <= len(RETRY_DELAYS_SECONDS):
            status = "RETRY"
            next_attempt = now + RETRY_DELAYS_SECONDS[attempts - 1]
            detail = f"RETRY_AFTER_{RETRY_DELAYS_SECONDS[attempts - 1]}S"
        else:
            status = "FAILED"
            next_attempt = now
            detail = "RETRY_LIMIT_REACHED"
        with closing(sqlite3.connect(self.db_path, timeout=15)) as connection:
            with connection:
                connection.execute(
                    """
                    UPDATE reminders
                    SET status = ?, next_attempt_at = ?, updated_at = ?, last_error = ?
                    WHERE id = ? AND status = 'SENDING'
                    """,
                    (status, next_attempt, now, error[:500], task["id"]),
                )
                self._event(connection, task["id"], status, detail, now)
        return status

    def mark_failed(self, task: dict, error: str) -> None:
        now = time.time()
        with closing(sqlite3.connect(self.db_path, timeout=15)) as connection:
            with connection:
                connection.execute(
                    """
                    UPDATE reminders
                    SET status = 'FAILED', updated_at = ?, last_error = ?
                    WHERE id = ? AND status = 'SENDING'
                    """,
                    (now, error[:500], task["id"]),
                )
                self._event(connection, task["id"], "FAILED", "DELIVERY_FAILED", now)

    def mark_needs_review(self, task: dict, error: str) -> None:
        now = time.time()
        with closing(sqlite3.connect(self.db_path, timeout=15)) as connection:
            with connection:
                connection.execute(
                    """
                    UPDATE reminders
                    SET status = 'NEEDS_REVIEW', updated_at = ?, last_error = ?
                    WHERE id = ? AND status = 'SENDING'
                    """,
                    (now, error[:500], task["id"]),
                )
                self._event(connection, task["id"], "NEEDS_REVIEW", "DELIVERY_UNKNOWN", now)

    def status_counts(self) -> dict[str, int]:
        with closing(sqlite3.connect(self.db_path, timeout=15)) as connection:
            rows = connection.execute(
                "SELECT status, COUNT(*) FROM reminders GROUP BY status"
            ).fetchall()
        return {status: count for status, count in rows}

    @staticmethod
    def _event(
        connection: sqlite3.Connection,
        reminder_id: str,
        status: str,
        detail: str,
        occurred_at: float,
    ) -> None:
        connection.execute(
            """
            INSERT INTO reminder_events (reminder_id, occurred_at, status, detail)
            VALUES (?, ?, ?, ?)
            """,
            (reminder_id, occurred_at, status, detail),
        )


class LocalReminderScheduler:
    def __init__(
        self,
        sender: Callable[[dict], Awaitable[dict]],
        store: ReminderStore | None = None,
        *,
        poll_seconds: float = 1,
    ):
        if poll_seconds <= 0:
            raise ValueError("poll_seconds must be greater than zero")
        self.store = store or ReminderStore()
        self.sender = sender
        self.poll_seconds = poll_seconds
        self._wake_event = asyncio.Event()
        self._stop_event = asyncio.Event()
        self.running = False

    async def run(self) -> None:
        lock_handle = self._acquire_process_lock()
        try:
            self.running = True
            self.store.set_worker_running(True)
            self.store.recover_interrupted()
            while not self._stop_event.is_set():
                self.store.set_worker_running(True)
                try:
                    task = self.store.claim_due()
                except Exception:
                    LOGGER.exception("Local reminder queue claim failed")
                    await asyncio.sleep(5)
                    continue
                if task:
                    try:
                        await self._deliver(task)
                    except Exception as error:
                        LOGGER.exception("Could not persist reminder delivery result")
                        self.store.mark_needs_review(
                            task,
                            f"Delivery result could not be persisted: {type(error).__name__}",
                        )
                    continue
                try:
                    await self._wait_for_next_due()
                except Exception:
                    LOGGER.exception("Local reminder scheduler wait failed")
                    await asyncio.sleep(5)
        finally:
            self.running = False
            try:
                self.store.set_worker_running(False)
            finally:
                self._release_process_lock(lock_handle)

    async def stop(self) -> None:
        self._stop_event.set()
        self._wake_event.set()

    async def _deliver(self, task: dict) -> None:
        try:
            result = await self.sender(task)
            if not isinstance(result, dict) or result.get("sent") is not True:
                raise RuntimeError("GAS did not confirm successful email delivery")
        except (httpx.TimeoutException, httpx.TransportError) as error:
            self.store.mark_needs_review(
                task,
                f"Delivery outcome is unknown: {type(error).__name__}",
            )
        except httpx.HTTPStatusError as error:
            if error.response.status_code == 429:
                self.store.retry_or_fail(task, "GAS rejected request with HTTP 429")
            elif error.response.status_code >= 500 or error.response.status_code == 408:
                self.store.mark_needs_review(
                    task,
                    f"Delivery outcome is unknown: HTTP {error.response.status_code}",
                )
            else:
                self.store.mark_failed(task, f"HTTP {error.response.status_code}")
        except RuntimeError as error:
            text = str(error).casefold()
            if any(
                marker in text
                for marker in (
                    "quota",
                    "resource_exhausted",
                    "429",
                    "500",
                    "502",
                    "503",
                    "504",
                    "temporarily",
                )
            ):
                self.store.retry_or_fail(task, str(error))
            else:
                self.store.mark_failed(task, str(error))
        except Exception as error:
            LOGGER.exception("Unexpected reminder delivery failure")
            self.store.mark_needs_review(
                task,
                f"Delivery outcome is unknown: {type(error).__name__}",
            )
        else:
            self.store.mark_sent(task["id"])

    async def _wait_for_next_due(self) -> None:
        self._wake_event.clear()
        due_at = self.store.next_due_at()
        if due_at is None:
            timeout = self.poll_seconds
        else:
            timeout = max(0.0, min(due_at - time.time(), self.poll_seconds))

        waiters = [
            asyncio.create_task(self._wake_event.wait()),
            asyncio.create_task(self._stop_event.wait()),
        ]
        try:
            done, pending = await asyncio.wait(
                waiters,
                timeout=timeout,
                return_when=asyncio.FIRST_COMPLETED,
            )
            for waiter in pending:
                waiter.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
            for waiter in done:
                waiter.result()
        finally:
            for waiter in waiters:
                if not waiter.done():
                    waiter.cancel()
            if waiters:
                await asyncio.gather(*waiters, return_exceptions=True)

    def _acquire_process_lock(self):
        lock_path = self.store.db_path.with_name("reminder_scheduler.lock")
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        handle = open(lock_path, "a+b")
        try:
            handle.seek(0)
            if not handle.read(1):
                handle.seek(0)
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return handle
        except Exception:
            handle.close()
            raise RuntimeError(
                "Another server process already owns the local reminder scheduler"
            )

    @staticmethod
    def _release_process_lock(handle) -> None:
        try:
            handle.seek(0)
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()


async def deliver_reminder_via_gas(task: dict) -> dict:
    from nora.adapters.google_apps_script.mcp_bridge import gas
    from nora.modules.mail.mail_budget import mail_budget

    # Kota yetmezse MailBudgetExceeded ("quota") → _deliver bunu geçici sayıp retry_or_fail ile erteler.
    await mail_budget.reserve("reminder_bulk")
    return await gas.call(
        "gmail_send_email",
        {
            "to": task["recipient"],
            "subject": task["subject"],
            "body": task["body"],
        },
    )

