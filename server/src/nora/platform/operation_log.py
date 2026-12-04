import hashlib
import json
import logging
import re
import secrets
import time
import uuid
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from nora.platform.config import DATABASE_PATH, WORKSPACE_DIR
from nora.platform.database.connection import database_connection
from nora.platform.database.migrations import migrate_database


OPERATION_RETENTION_SECONDS = 90 * 24 * 60 * 60
API_RESPONSE_RETENTION_SECONDS = 60 * 24 * 60 * 60
MAX_OPERATION_EVENTS = 200_000
LOGGER = logging.getLogger(__name__)
SAFE_LABEL = re.compile(r"^[A-Za-z0-9_.:-]{1,80}$")
SAFE_RESOURCE_ID = re.compile(r"^[A-Za-z0-9_-]{20,128}$")
SAFE_CORRELATION_ID = re.compile(r"^[A-Za-z0-9_.:-]{1,100}$")
OPERATION_CONTEXT: ContextVar[tuple[str, str] | None] = ContextVar(
    "nora_operation_context",
    default=None,
)


class OperationEventStore:
    def __init__(self, db_path: str | Path = DATABASE_PATH):
        self.db_path = Path(db_path)
        migrate_database(self.db_path)
        self._writes_since_prune = 0
        with database_connection(self.db_path) as connection:
            connection.execute(
                "DELETE FROM api_response_logs WHERE occurred_at < ?",
                (time.time() - API_RESPONSE_RETENTION_SECONDS,),
            )
        if self.db_path.resolve() == Path(DATABASE_PATH).resolve():
            self._import_legacy_audit_log()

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
        mode: str | None = None,
        run_id: str | None = None,
        attempt_no: int | None = None,
        provider: str | None = None,
        model_name: str | None = None,
        retry_decision: str | None = None,
        notification_status: str | None = None,
        source_key: str | None = None,
        metadata_json: str | None = None,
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
        context = OPERATION_CONTEXT.get()
        selected_mode = mode or (context[1] if context else None)
        if selected_mode is None:
            selected_mode = (
                "background"
                if clean_component in {"worker", "mail", "nightly_review"}
                else "day"
            )
        clean_mode = _safe_label(selected_mode, "mode")
        clean_run_id = _safe_identifier(
            run_id or (context[0] if context else None) or correlation_id,
            SAFE_CORRELATION_ID,
            "run_id",
        )
        if attempt_no is not None and (
            isinstance(attempt_no, bool)
            or not isinstance(attempt_no, int)
            or attempt_no < 1
        ):
            raise ValueError("attempt_no must be a positive integer")
        clean_provider = _safe_label(provider, "provider") if provider else None
        clean_model_name = _safe_label(model_name, "model_name") if model_name else None
        clean_retry = (
            _safe_label(retry_decision, "retry_decision")
            if retry_decision
            else None
        )
        clean_notification = (
            _safe_label(notification_status, "notification_status")
            if notification_status
            else None
        )
        clean_source_key = _safe_label(source_key, "source_key") if source_key else None
        clean_metadata_json = _safe_metadata_json(metadata_json)
        event_id = (
            hashlib.sha256(clean_source_key.encode("utf-8")).hexdigest()
            if clean_source_key
            else secrets.token_hex(16)
        )
        with database_connection(self.db_path) as connection:
            connection.execute(
                """
                INSERT OR IGNORE INTO operation_events (
                    event_id, occurred_at, component, operation, status,
                    duration_ms, error_type, error_code, http_status,
                    correlation_id, resource_id, mode, run_id, attempt_no,
                    provider, model_name, retry_decision, notification_status,
                    source_key, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event_id,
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
                    clean_mode,
                    clean_run_id,
                    attempt_no,
                    clean_provider,
                    clean_model_name,
                    clean_retry,
                    clean_notification,
                    clean_source_key,
                    clean_metadata_json,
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

    def record_api_response(
        self,
        operation: str,
        request_id: str,
        status: str,
        response_json: str,
        *,
        duration_ms: int | None = None,
        http_status: int | None = None,
        error_type: str | None = None,
        error_code: str | None = None,
        occurred_at: float | None = None,
        request_json: str | None = None,
    ) -> None:
        if status not in {"succeeded", "failed"}:
            raise ValueError("Invalid API response status")
        if not isinstance(response_json, str):
            raise ValueError("response_json must be a string")
        clean_operation = _safe_label(operation, "operation")
        clean_request_id = _safe_identifier(
            request_id,
            SAFE_CORRELATION_ID,
            "request_id",
        )
        try:
            json.loads(response_json)
        except json.JSONDecodeError as error:
            raise ValueError("response_json must contain valid JSON") from error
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
                INSERT INTO api_response_logs (
                    occurred_at, component, operation, request_id, status,
                    duration_ms, http_status, error_type, error_code,
                    request_json, response_json
                ) VALUES (?, 'gas', ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    timestamp,
                    clean_operation,
                    clean_request_id,
                    status,
                    duration_ms,
                    http_status,
                    clean_error_type,
                    clean_error_code,
                    request_json,
                    response_json,
                ),
            )
            connection.execute(
                "DELETE FROM api_response_logs WHERE occurred_at < ?",
                (time.time() - API_RESPONSE_RETENTION_SECONDS,),
            )

    def recent_api_responses(
        self,
        *,
        limit: int = 100,
        since_seconds: int = 24 * 60 * 60,
        status: str | None = None,
        operation: str | None = None,
    ) -> list[dict[str, Any]]:
        bounded_limit = max(1, min(int(limit), 500))
        bounded_since = max(
            60,
            min(int(since_seconds), API_RESPONSE_RETENTION_SECONDS),
        )
        if status is not None and status not in {"succeeded", "failed"}:
            raise ValueError("Invalid API response status filter")
        conditions = ["occurred_at >= ?"]
        params: list[Any] = [time.time() - bounded_since]
        if status:
            conditions.append("status = ?")
            params.append(status)
        if operation:
            conditions.append("operation = ?")
            params.append(_safe_label(operation, "operation"))
        params.append(bounded_limit)
        with database_connection(self.db_path) as connection:
            rows = connection.execute(
                f"""
                SELECT occurred_at, operation, request_id, status, duration_ms,
                    http_status, error_type, error_code, request_json, response_json
                FROM api_response_logs
                WHERE {' AND '.join(conditions)}
                ORDER BY occurred_at DESC, id DESC
                LIMIT ?
                """,
                params,
            ).fetchall()
        return [
            {
                "occurredAt": row["occurred_at"],
                "operation": row["operation"],
                "requestId": row["request_id"],
                "status": row["status"],
                "durationMs": row["duration_ms"],
                "httpStatus": row["http_status"],
                "errorType": row["error_type"],
                "errorCode": row["error_code"],
                "request": (
                    json.loads(row["request_json"]) if row["request_json"] else None
                ),
                "response": json.loads(row["response_json"]),
            }
            for row in rows
        ]

    def recent(
        self,
        *,
        limit: int = 100,
        since_seconds: int = 24 * 60 * 60,
        status: str | None = None,
        mode: str | None = None,
        run_id: str | None = None,
        component: str | None = None,
        date: str | None = None,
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
        if date:
            conditions = [
                "occurred_at >= strftime('%s', ?)",
                "occurred_at < strftime('%s', ?, '+1 day')",
            ]
            params: list[object] = [date, date]
        else:
            conditions = ["occurred_at >= ?"]
            params = [time.time() - bounded_since]
        if status:
            conditions.append("status = ?")
            params.append(status)
        if mode:
            conditions.append("mode = ?")
            params.append(mode)
        if run_id:
            conditions.append("run_id = ?")
            params.append(run_id)
        if component:
            conditions.append("component = ?")
            params.append(component)
        params.append(bounded_limit)
        with database_connection(self.db_path) as connection:
            rows = connection.execute(
                f"""
                SELECT occurred_at, component, operation, status, duration_ms,
                    error_type, error_code, http_status, correlation_id,
                    resource_id, mode, run_id, attempt_no, provider, model_name,
                    retry_decision, notification_status, source_key, metadata_json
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
                "mode": row["mode"],
                "runId": row["run_id"],
                "attemptNo": row["attempt_no"],
                "provider": row["provider"],
                "model": row["model_name"],
                "retryDecision": row["retry_decision"],
                "notificationStatus": row["notification_status"],
                "sourceKey": row["source_key"],
                "metadata": _load_metadata(row["metadata_json"]),
            }
            for row in rows
        ]

    def record_audit(
        self,
        kind: str,
        data: dict[str, Any] | None = None,
        *,
        occurred_at: float | None = None,
        source_key: str | None = None,
        run_id: str | None = None,
        mode: str | None = None,
    ) -> None:
        clean_kind = _safe_operation_name(kind)
        metadata = _safe_audit_metadata(data)
        timestamp = occurred_at if occurred_at is not None else time.time()
        model_name = metadata.get("model")
        provider = (
            "gemini" if str(model_name).startswith("gemini-")
            else "anthropic" if model_name
            else None
        )
        context = OPERATION_CONTEXT.get()
        inferred_mode = "nightly" if "nightly" in clean_kind else (
            "background"
            if any(
                marker in clean_kind
                for marker in (
                    "discovery",
                    "maintenance",
                    "reminder",
                    "mail",
                    "worker",
                )
            )
            else "day"
        )
        status_value = str(metadata.get("status") or "").casefold()
        status = (
            "failed" if any(
                marker in status_value
                for marker in ("failed", "error", "unavailable")
            ) or clean_kind.endswith("_failed")
            else "succeeded"
        )
        selected_run_id = run_id or (context[0] if context else None) or (
            metadata.get("runId")
            or metadata.get("run_id")
            or metadata.get("jobId")
        )
        if selected_run_id:
            selected_run_id = _bounded_safe_run_id(str(selected_run_id))
        stable_source_key = source_key
        if not stable_source_key:
            stable_source_key = f"live-audit-{uuid.uuid4().hex}"
        stable_source_key = stable_source_key[:80]
        error_type = _audit_error_type(data)
        error_code = metadata.get("errorCode")
        notification_status = (
            "sent" if clean_kind.endswith("_sent")
            else "failed" if clean_kind.endswith("_failed")
            else None
        )

        self.record(
            "audit",
            clean_kind,
            status,
            error_type=error_type,
            error_code=error_code if isinstance(error_code, str) else None,
            occurred_at=timestamp,
            mode=mode or (context[1] if context else None) or inferred_mode,
            run_id=selected_run_id,
            provider=provider,
            model_name=str(model_name)[:80] if model_name else None,
            source_key=stable_source_key,
            notification_status=notification_status,
            metadata_json=json.dumps(metadata, ensure_ascii=False, separators=(",", ":")),
        )

    def _import_legacy_audit_log(self) -> None:
        audit_path = WORKSPACE_DIR / "audit_logs.jsonl"
        if not audit_path.is_file():
            return
        import_key = "legacy_audit_logs_v1"
        with database_connection(self.db_path) as connection:
            imported = connection.execute(
                "SELECT 1 FROM operation_imports WHERE import_key = ?",
                (import_key,),
            ).fetchone()
        if imported:
            return

        imported_count = 0
        malformed_count = 0
        cutoff = time.time() - OPERATION_RETENTION_SECONDS
        try:
            with audit_path.open("r", encoding="utf-8") as handle:
                for line_number, line in enumerate(handle):
                    if not line.strip():
                        continue
                    try:
                        record = json.loads(line)
                    except json.JSONDecodeError:
                        malformed_count += 1
                        continue
                    if not isinstance(record, dict):
                        malformed_count += 1
                        continue
                    kind = record.get("kind")
                    if not isinstance(kind, str):
                        malformed_count += 1
                        continue
                    occurred_at = _parse_iso_timestamp(record.get("time"))
                    if occurred_at < cutoff:
                        continue
                    metadata = _safe_audit_metadata(
                        record.get("data")
                        if isinstance(record.get("data"), dict)
                        else None
                    )
                    source_hash = hashlib.sha256(
                        f"{line_number}:{line}".encode("utf-8")
                    ).hexdigest()[:24]
                    source_key = f"legacy-audit-{source_hash}"
                    clean_kind = _safe_operation_name(kind)
                    status_value = str(metadata.get("status") or "").casefold()
                    status = (
                        "failed"
                        if clean_kind.endswith("_failed")
                        or any(
                            marker in status_value
                            for marker in ("failed", "error", "unavailable")
                        )
                        else "succeeded"
                    )
                    model_name = metadata.get("model")
                    provider = (
                        "gemini" if str(model_name).startswith("gemini-")
                        else "anthropic" if model_name
                        else None
                    )
                    self.record(
                        "audit",
                        clean_kind,
                        status,
                        error_type=_audit_error_type(
                            record.get("data") if isinstance(record.get("data"), dict) else None
                        ),
                        error_code=metadata.get("errorCode"),
                        occurred_at=occurred_at,
                        mode="legacy_unknown",
                        provider=provider,
                        model_name=str(model_name)[:80] if model_name else None,
                        source_key=source_key,
                        notification_status=(
                            "sent" if clean_kind.endswith("_sent")
                            else "failed" if clean_kind.endswith("_failed")
                            else None
                        ),
                        metadata_json=json.dumps(
                            metadata,
                            ensure_ascii=False,
                            separators=(",", ":"),
                        ),
                        retry_decision="not_available",
                    )
                    imported_count += 1
        except OSError:
            LOGGER.warning(
                "Could not read legacy audit log; import will retry on next startup"
            )
            return
        with database_connection(self.db_path) as connection:
            connection.execute(
                """
                INSERT OR IGNORE INTO operation_imports (
                    import_key, completed_at, imported_count
                ) VALUES (?, ?, ?)
                """,
                (import_key, time.time(), imported_count),
            )
        if malformed_count:
            LOGGER.warning(
                "Skipped %s malformed or unmappable legacy audit records",
                malformed_count,
            )

    def summary(self, *, since_seconds: int = 24 * 60 * 60) -> dict:
        bounded_since = max(60, min(int(since_seconds), OPERATION_RETENTION_SECONDS))
        cutoff = time.time() - bounded_since
        with database_connection(self.db_path) as connection:
            retention = connection.execute(
                """
                SELECT COUNT(*) AS total, MIN(occurred_at) AS oldest
                FROM operation_events
                """
            ).fetchone()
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
            "retention": {
                "eventCount": int(retention["total"] or 0),
                "oldestOccurredAt": retention["oldest"],
                "maxEvents": MAX_OPERATION_EVENTS,
                "retentionDays": 90,
            },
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


def _safe_operation_name(kind: str) -> str:
    normalized = re.sub(r"[^A-Za-z0-9_.:-]", "_", str(kind or "").strip())
    normalized = re.sub(r"_+", "_", normalized).strip("_.:-")
    return (normalized or "audit_event")[:80]


def _safe_audit_metadata(data: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(data, dict):
        return {}
    allowed_keys = {
        "model",
        "complexity",
        "ideaCount",
        "purpose",
        "decision",
        "enabled",
        "outcome",
        "step",
        "status",
        "category",
        "tool",
        "errorType",
        "errorCode",
        "count",
        "jobId",
        "runId",
        "run_id",
        "action",
    }
    metadata: dict[str, Any] = {}
    for key in allowed_keys:
        value = data.get(key)
        if value is None:
            continue
        if isinstance(value, bool):
            metadata[key] = value
        elif isinstance(value, int) and not isinstance(value, bool):
            metadata[key] = min(max(value, -2147483648), 2147483647)
        elif isinstance(value, str):
            clean = re.sub(r"\s+", " ", value).strip()
            if clean and SAFE_LABEL.fullmatch(clean):
                metadata[key] = clean[:80]
    return metadata


def _audit_error_type(data: dict[str, Any] | None) -> str | None:
    if not isinstance(data, dict):
        return None
    value = data.get("errorType")
    if not isinstance(value, str):
        value = data.get("error")
        if isinstance(value, str):
            value = value.split(":", 1)[0].strip()
    if isinstance(value, str) and SAFE_LABEL.fullmatch(value):
        return value
    return None


def _safe_metadata_json(metadata_json: str | None) -> str | None:
    if metadata_json is None:
        return None
    if len(metadata_json) > 2000:
        raise ValueError("metadata_json exceeds the size limit")
    try:
        parsed = json.loads(metadata_json)
    except json.JSONDecodeError as error:
        raise ValueError("metadata_json must contain a JSON object") from error
    if not isinstance(parsed, dict):
        raise ValueError("metadata_json must contain a JSON object")
    return json.dumps(parsed, ensure_ascii=False, separators=(",", ":"))


def _load_metadata(metadata_json: str | None) -> dict[str, Any]:
    if not metadata_json:
        return {}
    try:
        parsed = json.loads(metadata_json)
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _parse_iso_timestamp(value: Any) -> float:
    if not isinstance(value, str):
        return 0.0
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.timestamp()
    except (TypeError, ValueError, OverflowError):
        return 0.0


def _bounded_safe_run_id(value: str) -> str | None:
    clean = re.sub(r"[^A-Za-z0-9_.:-]", "-", value.strip())
    clean = clean[:100].strip("-.:")
    return clean or None
