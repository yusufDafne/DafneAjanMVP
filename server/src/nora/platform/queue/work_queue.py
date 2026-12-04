import json
import re
import sqlite3
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from nora.platform.config import DATABASE_PATH
from nora.platform.database.connection import database_connection
from nora.platform.database.migrations import migrate_database


@dataclass(frozen=True)
class WorkItem:
    id: str
    kind: str
    payload: dict[str, Any]
    status: str
    priority: int
    attempts: int
    max_attempts: int
    available_at: float
    created_at: float
    lease_owner: str | None
    lease_until: float | None
    cancel_requested: bool
    result: dict[str, Any] | None


class WorkQueue:
    def __init__(self, db_path: str | Path = DATABASE_PATH):
        self.db_path = Path(db_path)
        migrate_database(self.db_path)

    @staticmethod
    def _from_row(row: sqlite3.Row) -> WorkItem:
        return WorkItem(
            id=row["id"],
            kind=row["kind"],
            payload=json.loads(row["payload_json"]),
            status=row["status"],
            priority=row["priority"],
            attempts=row["attempts"],
            max_attempts=row["max_attempts"],
            available_at=row["available_at"],
            created_at=row["created_at"],
            lease_owner=row["lease_owner"],
            lease_until=row["lease_until"],
            cancel_requested=bool(row["cancel_requested"]),
            result=(
                json.loads(row["result_json"])
                if row["result_json"] is not None
                else None
            ),
        )

    def enqueue(
        self,
        kind: str,
        payload: dict[str, Any],
        *,
        priority: int = 10,
        available_at: float | None = None,
        max_attempts: int = 3,
        idempotency_key: str | None = None,
        requires_approval: bool = False,
    ) -> WorkItem:
        if not kind.strip():
            raise ValueError("Work item kind is required")
        if max_attempts < 1:
            raise ValueError("max_attempts must be at least one")
        if priority < 0:
            raise ValueError("priority cannot be negative")
        payload_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        now = time.time()
        item_id = uuid.uuid4().hex
        status = "waiting_approval" if requires_approval else "queued"
        with database_connection(self.db_path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            if idempotency_key:
                row = connection.execute(
                    "SELECT * FROM work_items WHERE idempotency_key = ?",
                    (idempotency_key,),
                ).fetchone()
                if row:
                    return self._from_row(row)
            connection.execute(
                """
                INSERT INTO work_items (
                    id, kind, payload_json, status, priority, max_attempts,
                    available_at, created_at, updated_at, idempotency_key,
                    approval_required
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item_id,
                    kind.strip(),
                    payload_json,
                    status,
                    priority,
                    max_attempts,
                    available_at if available_at is not None else now,
                    now,
                    now,
                    idempotency_key,
                    int(requires_approval),
                ),
            )
            row = connection.execute(
                "SELECT * FROM work_items WHERE id = ?",
                (item_id,),
            ).fetchone()
            return self._from_row(row)

    def claim_next(
        self,
        worker_id: str,
        *,
        lease_seconds: float = 300,
        now: float | None = None,
    ) -> WorkItem | None:
        if not worker_id.strip():
            raise ValueError("worker_id is required")
        if lease_seconds <= 0:
            raise ValueError("lease_seconds must be positive")
        current_time = now if now is not None else time.time()
        with database_connection(self.db_path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """
                UPDATE work_items
                SET status = CASE
                        WHEN cancel_requested = 1 THEN 'cancelled'
                        WHEN attempts >= max_attempts THEN 'failed'
                        ELSE 'queued'
                    END,
                    lease_owner = NULL,
                    lease_until = NULL,
                    updated_at = ?
                WHERE status = 'running' AND lease_until <= ?
                """,
                (current_time, current_time),
            )
            row = connection.execute(
                """
                SELECT * FROM work_items
                WHERE status = 'queued' AND available_at <= ?
                ORDER BY priority ASC, created_at ASC, id ASC
                LIMIT 1
                """,
                (current_time,),
            ).fetchone()
            if row is None:
                return None
            connection.execute(
                """
                UPDATE work_items
                SET status = 'running',
                    attempts = attempts + 1,
                    lease_owner = ?,
                    lease_until = ?,
                    updated_at = ?
                WHERE id = ? AND status = 'queued'
                """,
                (worker_id, current_time + lease_seconds, current_time, row["id"]),
            )
            claimed = connection.execute(
                "SELECT * FROM work_items WHERE id = ?",
                (row["id"],),
            ).fetchone()
            return self._from_row(claimed)

    def complete(
        self,
        item_id: str,
        worker_id: str,
        result: dict[str, Any] | None = None,
    ) -> None:
        result_json = json.dumps(
            result if result is not None else {},
            ensure_ascii=False,
            separators=(",", ":"),
        )
        now = time.time()
        with database_connection(self.db_path) as connection:
            cursor = connection.execute(
                """
                UPDATE work_items
                SET status = CASE
                        WHEN cancel_requested = 1 THEN 'cancelled'
                        ELSE 'completed'
                    END,
                    result_json = ?, error_code = NULL,
                    lease_owner = NULL, lease_until = NULL, updated_at = ?
                WHERE id = ? AND status = 'running' AND lease_owner = ?
                    AND lease_until > ?
                """,
                (result_json, now, item_id, worker_id, now),
            )
            if cursor.rowcount != 1:
                raise ValueError("Work item lease is not owned by this worker")

    def fail(
        self,
        item_id: str,
        worker_id: str,
        *,
        error_code: str,
        retryable: bool,
        retry_delay: float = 0,
    ) -> str:
        safe_error_code = (
            error_code
            if re.fullmatch(r"[A-Za-z0-9_]{1,64}", error_code)
            else "worker_error"
        )
        now = time.time()
        with database_connection(self.db_path) as connection:
            row = connection.execute(
                """
                SELECT attempts, max_attempts, cancel_requested
                FROM work_items
                WHERE id = ? AND status = 'running' AND lease_owner = ?
                    AND lease_until > ?
                """,
                (item_id, worker_id, now),
            ).fetchone()
            if row is None:
                raise ValueError("Work item lease is not owned by this worker")
            if row["cancel_requested"]:
                status = "cancelled"
            elif retryable and row["attempts"] < row["max_attempts"]:
                status = "queued"
            else:
                status = "failed"
            available_at = now + max(retry_delay, 0) if status == "queued" else now
            connection.execute(
                """
                UPDATE work_items
                SET status = ?, error_code = ?, available_at = ?,
                    lease_owner = NULL, lease_until = NULL, updated_at = ?
                WHERE id = ?
                """,
                (status, safe_error_code, available_at, now, item_id),
            )
            return status

    def renew_lease(
        self,
        item_id: str,
        worker_id: str,
        *,
        lease_seconds: float = 300,
        now: float | None = None,
    ) -> bool:
        if lease_seconds <= 0:
            raise ValueError("lease_seconds must be positive")
        current_time = now if now is not None else time.time()
        with database_connection(self.db_path) as connection:
            cursor = connection.execute(
                """
                UPDATE work_items
                SET lease_until = ?, updated_at = ?
                WHERE id = ? AND status = 'running' AND lease_owner = ?
                    AND lease_until > ?
                """,
                (
                    current_time + lease_seconds,
                    current_time,
                    item_id,
                    worker_id,
                    current_time,
                ),
            )
            return cursor.rowcount == 1

    def approve(self, item_id: str, approved: bool) -> bool:
        now = time.time()
        status = "queued" if approved else "cancelled"
        error_code = None if approved else "approval_denied"
        with database_connection(self.db_path) as connection:
            cursor = connection.execute(
                """
                UPDATE work_items
                SET status = ?, error_code = ?, updated_at = ?
                WHERE id = ? AND status = 'waiting_approval' AND approval_required = 1
                """,
                (status, error_code, now, item_id),
            )
            return cursor.rowcount == 1

    def cancel(self, item_id: str) -> bool:
        now = time.time()
        with database_connection(self.db_path) as connection:
            cursor = connection.execute(
                """
                UPDATE work_items
                SET status = 'cancelled', cancel_requested = 1, updated_at = ?
                WHERE id = ? AND status IN ('queued', 'waiting_approval')
                """,
                (now, item_id),
            )
            if cursor.rowcount == 1:
                return True
            cursor = connection.execute(
                """
                UPDATE work_items
                SET cancel_requested = 1, updated_at = ?
                WHERE id = ? AND status = 'running'
                """,
                (now, item_id),
            )
            return cursor.rowcount == 1

    def get(self, item_id: str) -> WorkItem | None:
        with database_connection(self.db_path) as connection:
            row = connection.execute(
                "SELECT * FROM work_items WHERE id = ?",
                (item_id,),
            ).fetchone()
            return self._from_row(row) if row else None

    def count_since(self, kind: str, since: float) -> int:
        with database_connection(self.db_path) as connection:
            return int(connection.execute(
                "SELECT COUNT(*) FROM work_items WHERE kind = ? AND created_at >= ?",
                (kind.strip(), since),
            ).fetchone()[0])

    def latest_active(self, kind: str) -> dict | None:
        if not kind.strip():
            raise ValueError("Work item kind is required")
        with database_connection(self.db_path) as connection:
            row = connection.execute(
                """
                SELECT id, status, result_json, created_at, updated_at,
                    attempts, max_attempts, error_code
                FROM work_items
                WHERE kind = ? AND status IN (
                    'queued', 'running', 'waiting_approval'
                )
                ORDER BY created_at DESC, id DESC
                LIMIT 1
                """,
                (kind.strip(),),
            ).fetchone()
        return self._latest_result(row)

    def latest(self, kind: str) -> dict | None:
        if not kind.strip():
            raise ValueError("Work item kind is required")
        with database_connection(self.db_path) as connection:
            row = connection.execute(
                """
                SELECT id, status, result_json, created_at, updated_at,
                    attempts, max_attempts, error_code
                FROM work_items
                WHERE kind = ?
                ORDER BY created_at DESC, id DESC
                LIMIT 1
                """,
                (kind.strip(),),
            ).fetchone()
        return self._latest_result(row)

    @staticmethod
    def _latest_result(row: sqlite3.Row | None) -> dict | None:
        if row is None:
            return None
        return {
            "id": row["id"],
            "status": row["status"],
            "result": (
                json.loads(row["result_json"])
                if row["result_json"] is not None
                else None
            ),
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
            "attempts": row["attempts"],
            "maxAttempts": row["max_attempts"],
            "errorCode": row["error_code"],
        }

    def status_counts(self) -> dict[str, int]:
        with database_connection(self.db_path) as connection:
            return {
                row[0]: row[1]
                for row in connection.execute(
                    "SELECT status, COUNT(*) FROM work_items GROUP BY status"
                )
            }
