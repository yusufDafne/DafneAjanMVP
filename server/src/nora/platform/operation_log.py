import re
import secrets
import time
from pathlib import Path

from nora.platform.config import DATABASE_PATH
from nora.platform.database.connection import database_connection
from nora.platform.database.migrations import migrate_database


OPERATION_RETENTION_SECONDS = 90 * 24 * 60 * 60
MAX_OPERATION_EVENTS = 200_000
SAFE_LABEL = re.compile(r"^[A-Za-z0-9_.:-]{1,80}$")
SAFE_RESOURCE_ID = re.compile(r"^[A-Za-z0-9_-]{20,128}$")
SAFE_CORRELATION_ID = re.compile(r"^[A-Za-z0-9_.:-]{1,100}$")


class OperationEventStore:
    def __init__(self, db_path: str | Path = DATABASE_PATH):
        self.db_path = Path(db_path)
        migrate_database(self.db_path)
        self._writes_since_prune = 0

    def record(
        self,
        component: str,
        operation: str,
        status: str,
        *,
        duration_ms: int | None = None,
        error_type: str | None = None,
        error_code: str | None = None,
        http_status: int | None = None,
        correlation_id: str | None = None,
        resource_id: str | None = None,
        occurred_at: float | None = None,
    ) -> None:
        if status not in {"started", "succeeded", "failed", "stopped"}:
            raise ValueError("Invalid operation status")
        clean_component = _safe_label(component, "component")
        clean_operation = _safe_label(operation, "operation")
        clean_error_type = (
            _safe_label(error_type, "error_type")
            if error_type is not None
            else None
        )
        clean_error_code = (
            _safe_label(error_code, "error_code")
            if error_code is not None
            else None
        )
        clean_correlation_id = _safe_identifier(
            correlation_id,
            SAFE_CORRELATION_ID,
            "correlation_id",
        )
        clean_resource_id = _safe_identifier(
            resource_id,
            SAFE_RESOURCE_ID,
            "resource_id",
        )
        if duration_ms is not None and (
            isinstance(duration_ms, bool)
            or not isinstance(duration_ms, int)
            or duration_ms < 0
        ):
            raise ValueError("duration_ms must be a non-negative integer")
        if http_status is not None and (
            isinstance(http_status, bool)
            or not isinstance(http_status, int)
            or not 100 <= http_status <= 599
        ):
            raise ValueError("http_status must be a valid HTTP status")

        timestamp = occurred_at if occurred_at is not None else time.time()
        with database_connection(self.db_path) as connection:
            connection.execute(
                """
                INSERT INTO operation_events (
                    event_id, occurred_at, component, operation, status,
                    duration_ms, error_type, error_code, http_status,
                    correlation_id, resource_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    secrets.token_hex(16),
                    timestamp,
                    clean_component,
                    clean_operation,
                    status,
                    duration_ms,
                    clean_error_type,
                    clean_error_code,
                    http_status,
                    clean_correlation_id,
                    clean_resource_id,
                ),
            )
            self._writes_since_prune += 1
            if self._writes_since_prune >= 100:
                connection.execute(
                    """
                    DELETE FROM operation_events
                    WHERE occurred_at < ?
                       OR event_id NOT IN (
                            SELECT event_id
                            FROM operation_events
                            ORDER BY occurred_at DESC, event_id DESC
                            LIMIT ?
                       )
                    """,
                    (
                        timestamp - OPERATION_RETENTION_SECONDS,
                        MAX_OPERATION_EVENTS,
                    ),
                )
                self._writes_since_prune = 0

    def recent(
        self,
        *,
        limit: int = 100,
        since_seconds: int = 24 * 60 * 60,
        status: str | None = None,
    ) -> list[dict]:
        bounded_limit = max(1, min(int(limit), 500))
        bounded_since = max(60, min(int(since_seconds), OPERATION_RETENTION_SECONDS))
        if status is not None and status not in {
            "started",
            "succeeded",
            "failed",
            "stopped",
        }:
            raise ValueError("Invalid operation status filter")
        conditions = ["occurred_at >= ?"]
        params: list[object] = [time.time() - bounded_since]
        if status:
            conditions.append("status = ?")
            params.append(status)
        params.append(bounded_limit)
        with database_connection(self.db_path) as connection:
            rows = connection.execute(
                f"""
                SELECT occurred_at, component, operation, status, duration_ms,
                    error_type, error_code, http_status, correlation_id,
                    resource_id
                FROM operation_events
                WHERE {' AND '.join(conditions)}
                ORDER BY occurred_at DESC, event_id DESC
                LIMIT ?
                """,
                params,
            ).fetchall()
        return [
            {
                "occurredAt": row["occurred_at"],
                "component": row["component"],
                "operation": row["operation"],
                "status": row["status"],
                "durationMs": row["duration_ms"],
                "errorType": row["error_type"],
                "errorCode": row["error_code"],
                "httpStatus": row["http_status"],
                "correlationId": row["correlation_id"],
                "resourceId": row["resource_id"],
            }
            for row in rows
        ]

    def summary(self, *, since_seconds: int = 24 * 60 * 60) -> dict:
        bounded_since = max(60, min(int(since_seconds), OPERATION_RETENTION_SECONDS))
        cutoff = time.time() - bounded_since
        with database_connection(self.db_path) as connection:
            totals = connection.execute(
                """
                SELECT COUNT(*) AS total,
                    SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END) AS failed
                FROM operation_events
                WHERE occurred_at >= ?
                """,
                (cutoff,),
            ).fetchone()
            grouped = connection.execute(
                """
                SELECT component, operation, COUNT(*) AS total,
                    SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END) AS failed,
                    MAX(occurred_at) AS last_occurred_at
                FROM operation_events
                WHERE occurred_at >= ?
                GROUP BY component, operation
                ORDER BY failed DESC, last_occurred_at DESC
                LIMIT 100
                """,
                (cutoff,),
            ).fetchall()
        return {
            "total": int(totals["total"] or 0),
            "failed": int(totals["failed"] or 0),
            "byOperation": [
                {
                    "component": row["component"],
                    "operation": row["operation"],
                    "total": int(row["total"]),
                    "failed": int(row["failed"] or 0),
                    "lastOccurredAt": row["last_occurred_at"],
                }
                for row in grouped
            ],
        }


def _safe_label(value: str | None, field: str) -> str:
    if not isinstance(value, str) or not SAFE_LABEL.fullmatch(value):
        raise ValueError(f"{field} must be a short safe label")
    return value


def _safe_identifier(
    value: str | None,
    pattern: re.Pattern,
    field: str,
) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise ValueError(f"{field} must be a safe identifier")
    return value
