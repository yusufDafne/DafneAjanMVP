import os
import hashlib
import json
import sqlite3
import time
import uuid
from collections import Counter
from contextlib import closing
from pathlib import Path

from nora.platform.config import DATABASE_PATH


DEFAULT_SCAN_INTERVAL_SECONDS = 4 * 60 * 60
MIN_SCAN_INTERVAL_SECONDS = 30 * 60
MAX_SCAN_INTERVAL_SECONDS = 48 * 60 * 60
FAILED_SCAN_RETRY_SECONDS = 60 * 60
SCAN_LEASE_SECONDS = 20 * 60
MAX_SNAPSHOT_ROWS = 20000
MAX_SNAPSHOT_CELLS = 100000
MAX_SNAPSHOT_CHARS = 5000000
# Gemini ücretsiz katman: arka plan keşif bütçesi .env ile ayarlanabilir.
MAX_NIGHTLY_AI_CALLS = int(os.getenv("NORA_DISCOVERY_MAX_AI_CALLS", "60"))
MAX_NIGHTLY_ESTIMATED_TOKENS = int(
    os.getenv("NORA_DISCOVERY_MAX_ESTIMATED_TOKENS", "300000")
)
EVENT_RETRY_BASE_SECONDS = 15 * 60
MAX_EVENT_RETRY_SECONDS = 6 * 60 * 60
MAX_EXPLICIT_EVENT_RETRY_SECONDS = 24 * 60 * 60


class SheetDiscoveryStore:
    def __init__(self, db_path: Path | str | None = None):
        self.db_path = Path(db_path) if db_path else DATABASE_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            with connection:
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS sheet_discovery_state (
                        spreadsheet_id TEXT PRIMARY KEY,
                        last_scan_at REAL,
                        next_scan_at REAL NOT NULL DEFAULT 0,
                        interval_seconds INTEGER NOT NULL DEFAULT 14400,
                        unchanged_scans INTEGER NOT NULL DEFAULT 0,
                        last_modified_at TEXT,
                        last_status TEXT,
                        last_error_type TEXT,
                        lease_owner TEXT,
                        lease_expires_at REAL,
                        updated_at REAL NOT NULL
                    )
                    """
                )
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS sheet_discovery_snapshots (
                        spreadsheet_id TEXT NOT NULL,
                        sheet_key TEXT NOT NULL,
                        sheet_id TEXT,
                        sheet_name TEXT NOT NULL,
                        row_count INTEGER NOT NULL,
                        column_count INTEGER NOT NULL,
                        schema_fingerprint TEXT NOT NULL,
                        content_fingerprint TEXT NOT NULL,
                        headers_json TEXT NOT NULL,
                        row_hashes_json TEXT NOT NULL,
                        last_scan_at REAL NOT NULL,
                        PRIMARY KEY (spreadsheet_id, sheet_key)
                    )
                    """
                )
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS sheet_discovery_findings (
                        fingerprint TEXT PRIMARY KEY,
                        spreadsheet_id TEXT NOT NULL,
                        sheet_key TEXT NOT NULL,
                        sheet_name TEXT NOT NULL,
                        category TEXT NOT NULL,
                        severity TEXT NOT NULL,
                        summary TEXT NOT NULL,
                        evidence_json TEXT NOT NULL,
                        status TEXT NOT NULL DEFAULT 'OPEN'
                            CHECK(status IN ('OPEN', 'RESOLVED', 'DISMISSED')),
                        plan_path TEXT,
                        notification_sent INTEGER NOT NULL DEFAULT 0,
                        created_at REAL NOT NULL,
                        updated_at REAL NOT NULL,
                        notified_at REAL
                    )
                    """
                )
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS sheet_discovery_events (
                        event_id TEXT PRIMARY KEY,
                        spreadsheet_id TEXT NOT NULL,
                        sheet_key TEXT NOT NULL,
                        sheet_name TEXT NOT NULL,
                        change_json TEXT NOT NULL,
                        status TEXT NOT NULL DEFAULT 'PENDING'
                            CHECK(status IN ('PENDING', 'REVIEWED')),
                        attempts INTEGER NOT NULL DEFAULT 0,
                        next_attempt_at REAL NOT NULL DEFAULT 0,
                        lease_owner TEXT,
                        lease_expires_at REAL,
                        created_at REAL NOT NULL,
                        updated_at REAL NOT NULL
                    )
                    """
                )
                event_columns = {
                    row[1]
                    for row in connection.execute(
                        "PRAGMA table_info(sheet_discovery_events)"
                    )
                }
                if "next_attempt_at" not in event_columns:
                    connection.execute(
                        """
                        ALTER TABLE sheet_discovery_events
                        ADD COLUMN next_attempt_at REAL NOT NULL DEFAULT 0
                        """
                    )
                connection.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_sheet_discovery_events_pending
                    ON sheet_discovery_events (status, created_at)
                    """
                )
                connection.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_sheet_findings_status_time
                    ON sheet_discovery_findings (status, updated_at)
                    """
                )
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS nightly_discovery_usage (
                        run_date TEXT PRIMARY KEY,
                        ai_calls INTEGER NOT NULL DEFAULT 0,
                        estimated_tokens INTEGER NOT NULL DEFAULT 0,
                        sources_scanned INTEGER NOT NULL DEFAULT 0,
                        updated_at REAL NOT NULL
                    )
                    """
                )

    def claim_next_source(self, now: float | None = None) -> dict | None:
        current = time.time() if now is None else now
        lease_owner = uuid.uuid4().hex
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("BEGIN IMMEDIATE")
            try:
                # Plan 07: AI bütçesi gece dolduğu için vadesi geçmiş AI notu çok olan kaynak önce gelir.
                has_notes = connection.execute(
                    "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'sheet_ai_context_notes'"
                ).fetchone()
                due_order = (
                    "(SELECT COUNT(*) FROM sheet_ai_context_notes AS note "
                    "WHERE note.spreadsheet_id = source.spreadsheet_id "
                    "AND (note.status != 'CURRENT' OR note.next_review_at <= ?)) DESC,"
                    if has_notes else ""
                )
                row = connection.execute(
                    f"""
                    SELECT source.spreadsheet_id, source.display_name,
                        source.description, source.business_unit
                    FROM spreadsheet_sources AS source
                    LEFT JOIN sheet_discovery_state AS state
                        ON state.spreadsheet_id = source.spreadsheet_id
                    WHERE COALESCE(state.next_scan_at, 0) <= ?
                        AND COALESCE(state.lease_expires_at, 0) <= ?
                    ORDER BY {due_order} COALESCE(state.next_scan_at, 0),
                        source.display_name COLLATE NOCASE,
                        source.spreadsheet_id
                    LIMIT 1
                    """,
                    (current, current, *((current,) if has_notes else ())),
                ).fetchone()
                if row is None:
                    connection.commit()
                    return None
                source = dict(row)
                connection.execute(
                    """
                    INSERT INTO sheet_discovery_state (
                        spreadsheet_id, next_scan_at, interval_seconds,
                        updated_at
                    ) VALUES (?, 0, ?, ?)
                    ON CONFLICT(spreadsheet_id) DO NOTHING
                    """,
                    (
                        source["spreadsheet_id"],
                        DEFAULT_SCAN_INTERVAL_SECONDS,
                        current,
                    ),
                )
                connection.execute(
                    """
                    UPDATE sheet_discovery_state
                    SET lease_owner = ?, lease_expires_at = ?, updated_at = ?
                    WHERE spreadsheet_id = ?
                    """,
                    (
                        lease_owner,
                        current + SCAN_LEASE_SECONDS,
                        current,
                        source["spreadsheet_id"],
                    ),
                )
                state = connection.execute(
                    """
                    SELECT last_scan_at, interval_seconds, unchanged_scans,
                        last_modified_at, last_status
                    FROM sheet_discovery_state
                    WHERE spreadsheet_id = ?
                    """,
                    (source["spreadsheet_id"],),
                ).fetchone()
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        source.update(dict(state))
        source["leaseOwner"] = lease_owner
        return source

    def source_state(self, spreadsheet_id: str) -> dict | None:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute(
                """
                SELECT last_scan_at, next_scan_at, interval_seconds,
                    unchanged_scans, last_modified_at, last_status,
                    last_error_type, lease_expires_at
                FROM sheet_discovery_state
                WHERE spreadsheet_id = ?
                """,
                (spreadsheet_id,),
            ).fetchone()
        return dict(row) if row else None

    def snapshot_names(self, spreadsheet_id: str) -> set[str]:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            rows = connection.execute(
                """
                SELECT sheet_key FROM sheet_discovery_snapshots
                WHERE spreadsheet_id = ?
                """,
                (spreadsheet_id,),
            ).fetchall()
        return {row[0] for row in rows}

    def record_unchanged_scan(
        self,
        spreadsheet_id: str,
        lease_owner: str,
        modified_at: str | None,
        run_date: str | None = None,
        now: float | None = None,
    ) -> dict:
        current = time.time() if now is None else now
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            with connection:
                state = connection.execute(
                    """
                    SELECT interval_seconds, unchanged_scans, lease_owner
                    FROM sheet_discovery_state WHERE spreadsheet_id = ?
                    """,
                    (spreadsheet_id,),
                ).fetchone()
                self._require_lease(state, lease_owner)
                interval = min(
                    MAX_SCAN_INTERVAL_SECONDS,
                    max(
                        MIN_SCAN_INTERVAL_SECONDS,
                        int(state["interval_seconds"]) * 2,
                    ),
                )
                unchanged_scans = int(state["unchanged_scans"]) + 1
                connection.execute(
                    """
                    UPDATE sheet_discovery_state
                    SET last_scan_at = ?, next_scan_at = ?,
                        interval_seconds = ?, unchanged_scans = ?,
                        last_modified_at = ?, last_status = 'unchanged',
                        last_error_type = NULL, lease_owner = NULL,
                        lease_expires_at = NULL, updated_at = ?
                    WHERE spreadsheet_id = ?
                    """,
                    (
                        current,
                        current + interval,
                        interval,
                        unchanged_scans,
                        modified_at or None,
                        current,
                        spreadsheet_id,
                    ),
                )
                if run_date:
                    connection.execute(
                        """
                        INSERT INTO nightly_discovery_usage (
                            run_date, sources_scanned, updated_at
                        ) VALUES (?, 1, ?)
                        ON CONFLICT(run_date) DO UPDATE SET
                            sources_scanned = sources_scanned + 1,
                            updated_at = excluded.updated_at
                        """,
                        (run_date, current),
                    )
        return {
            "status": "unchanged",
            "intervalSeconds": interval,
            "nextScanAt": current + interval,
        }

    def record_scan(
        self,
        spreadsheet_id: str,
        lease_owner: str,
        modified_at: str | None,
        snapshots: list[dict],
        run_date: str | None = None,
        now: float | None = None,
    ) -> dict:
        current = time.time() if now is None else now
        self._validate_snapshots(snapshots)
        changes = []
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("BEGIN IMMEDIATE")
            try:
                state = connection.execute(
                    """
                    SELECT interval_seconds, unchanged_scans, lease_owner
                    FROM sheet_discovery_state WHERE spreadsheet_id = ?
                    """,
                    (spreadsheet_id,),
                ).fetchone()
                self._require_lease(state, lease_owner)
                previous_rows = connection.execute(
                    """
                    SELECT * FROM sheet_discovery_snapshots
                    WHERE spreadsheet_id = ?
                    """,
                    (spreadsheet_id,),
                ).fetchall()
                previous = {row["sheet_key"]: row for row in previous_rows}
                current_keys = set()

                for snapshot in snapshots:
                    sheet_key = snapshot["sheetKey"]
                    current_keys.add(sheet_key)
                    old = previous.get(sheet_key)
                    old_hashes = (
                        Counter(json.loads(old["row_hashes_json"]))
                        if old
                        else Counter()
                    )
                    new_hashes = Counter(snapshot["rowHashCounts"])
                    added_rows = sum((new_hashes - old_hashes).values())
                    removed_rows = sum((old_hashes - new_hashes).values())
                    schema_changed = bool(
                        old
                        and old["schema_fingerprint"]
                        != snapshot["schemaFingerprint"]
                    )
                    content_changed = bool(
                        old
                        and old["content_fingerprint"]
                        != snapshot["contentFingerprint"]
                    )
                    baseline = old is None
                    changed = baseline or schema_changed or content_changed
                    if changed:
                        change = {
                            "sheetKey": sheet_key,
                            "sheetName": snapshot["sheetName"],
                            "sheetId": snapshot.get("sheetId"),
                            "baseline": baseline,
                            "schemaChanged": schema_changed,
                            "contentChanged": content_changed,
                            "addedRows": added_rows,
                            "removedRows": removed_rows,
                            "rowCount": snapshot["rowCount"],
                            "columnCount": snapshot["columnCount"],
                            "headers": snapshot["headers"][:200],
                            "dateRanges": snapshot.get("dateRanges", []),
                            "blankCellCount": snapshot.get("blankCellCount", 0),
                            "duplicateRowCount": snapshot.get(
                                "duplicateRowCount",
                                0,
                            ),
                            "duplicateHeaderCount": snapshot[
                                "duplicateHeaderCount"
                            ],
                            "blankHeaderCount": snapshot["blankHeaderCount"],
                            "previousFingerprint": (
                                old["content_fingerprint"] if old else None
                            ),
                            "currentFingerprint": snapshot["contentFingerprint"],
                        }
                        change["eventId"] = fingerprint(json.dumps(
                            {
                                "spreadsheetId": spreadsheet_id,
                                "sheetKey": sheet_key,
                                "previous": change["previousFingerprint"],
                                "current": change["currentFingerprint"],
                                "schema": snapshot["schemaFingerprint"],
                            },
                            sort_keys=True,
                        ))
                        changes.append(change)
                    connection.execute(
                        """
                        INSERT INTO sheet_discovery_snapshots (
                            spreadsheet_id, sheet_key, sheet_id, sheet_name,
                            row_count, column_count, schema_fingerprint,
                            content_fingerprint, headers_json, row_hashes_json,
                            last_scan_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(spreadsheet_id, sheet_key) DO UPDATE SET
                            sheet_id = excluded.sheet_id,
                            sheet_name = excluded.sheet_name,
                            row_count = excluded.row_count,
                            column_count = excluded.column_count,
                            schema_fingerprint = excluded.schema_fingerprint,
                            content_fingerprint = excluded.content_fingerprint,
                            headers_json = excluded.headers_json,
                            row_hashes_json = excluded.row_hashes_json,
                            last_scan_at = excluded.last_scan_at
                        """,
                        (
                            spreadsheet_id,
                            sheet_key,
                            snapshot.get("sheetId"),
                            snapshot["sheetName"],
                            snapshot["rowCount"],
                            snapshot["columnCount"],
                            snapshot["schemaFingerprint"],
                            snapshot["contentFingerprint"],
                            json.dumps(
                                snapshot["headers"],
                                ensure_ascii=False,
                            ),
                            json.dumps(
                                snapshot["rowHashCounts"],
                                ensure_ascii=False,
                                sort_keys=True,
                            ),
                            current,
                        ),
                    )

                for old_key, old in previous.items():
                    if old_key in current_keys:
                        continue
                    change = {
                        "sheetKey": old_key,
                        "sheetName": old["sheet_name"],
                        "sheetId": old["sheet_id"],
                        "tabRemoved": True,
                        "baseline": False,
                        "schemaChanged": True,
                        "contentChanged": False,
                        "addedRows": 0,
                        "removedRows": old["row_count"],
                        "rowCount": 0,
                        "columnCount": 0,
                        "headers": [],
                        "blankCellCount": 0,
                        "duplicateRowCount": 0,
                        "duplicateHeaderCount": 0,
                        "blankHeaderCount": 0,
                        "previousFingerprint": old["content_fingerprint"],
                        "currentFingerprint": None,
                    }
                    change["eventId"] = fingerprint(json.dumps(
                        {
                            "spreadsheetId": spreadsheet_id,
                            "sheetKey": old_key,
                            "previous": change["previousFingerprint"],
                            "current": None,
                            "schema": None,
                        },
                        sort_keys=True,
                    ))
                    changes.append(change)
                    connection.execute(
                        """
                        DELETE FROM sheet_discovery_snapshots
                        WHERE spreadsheet_id = ? AND sheet_key = ?
                        """,
                        (spreadsheet_id, old_key),
                    )

                interval_seconds, unchanged_scans = self.next_interval(
                    int(state["interval_seconds"]),
                    int(state["unchanged_scans"]),
                    changed=bool(changes),
                    baseline=bool(changes) and all(
                        item["baseline"] for item in changes
                    ),
                )
                status = "changed" if changes else "unchanged"
                for change in changes:
                    connection.execute(
                        """
                        INSERT OR IGNORE INTO sheet_discovery_events (
                            event_id, spreadsheet_id, sheet_key, sheet_name,
                            change_json, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            change["eventId"],
                            spreadsheet_id,
                            change["sheetKey"],
                            change["sheetName"],
                            json.dumps(change, ensure_ascii=False),
                            current,
                            current,
                        ),
                    )
                connection.execute(
                    """
                    UPDATE sheet_discovery_state
                    SET last_scan_at = ?, next_scan_at = ?,
                        interval_seconds = ?, unchanged_scans = ?,
                        last_modified_at = ?, last_status = ?,
                        last_error_type = NULL, lease_owner = NULL,
                        lease_expires_at = NULL, updated_at = ?
                    WHERE spreadsheet_id = ?
                    """,
                    (
                        current,
                        current + interval_seconds,
                        interval_seconds,
                        unchanged_scans,
                        modified_at or None,
                        status,
                        current,
                        spreadsheet_id,
                    ),
                )
                if run_date:
                    connection.execute(
                        """
                        INSERT INTO nightly_discovery_usage (
                            run_date, sources_scanned, updated_at
                        ) VALUES (?, 1, ?)
                        ON CONFLICT(run_date) DO UPDATE SET
                            sources_scanned = sources_scanned + 1,
                            updated_at = excluded.updated_at
                        """,
                        (run_date, current),
                    )
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        return {
            "status": "changed" if changes else "unchanged",
            "changes": changes,
            "intervalSeconds": interval_seconds,
            "nextScanAt": current + interval_seconds,
        }

    def record_scan_failure(
        self,
        spreadsheet_id: str,
        lease_owner: str,
        error_type: str,
        now: float | None = None,
        *,
        retry_after_seconds: int | None = None,
    ) -> None:
        if retry_after_seconds is not None and (
            isinstance(retry_after_seconds, bool)
            or not isinstance(retry_after_seconds, int)
            or retry_after_seconds < 1
        ):
            raise ValueError("retry_after_seconds must be a positive integer")
        current = time.time() if now is None else now
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            with connection:
                state = connection.execute(
                    """
                    SELECT lease_owner, interval_seconds
                    FROM sheet_discovery_state WHERE spreadsheet_id = ?
                    """,
                    (spreadsheet_id,),
                ).fetchone()
                self._require_lease(state, lease_owner)
                retry_delay = (
                    min(MAX_EXPLICIT_EVENT_RETRY_SECONDS, retry_after_seconds)
                    if retry_after_seconds is not None
                    else min(
                        MAX_SCAN_INTERVAL_SECONDS,
                        max(
                            FAILED_SCAN_RETRY_SECONDS,
                            int(state["interval_seconds"]),
                        ),
                    )
                )
                connection.execute(
                    """
                    UPDATE sheet_discovery_state
                    SET next_scan_at = ?, last_status = 'failed',
                        last_error_type = ?, lease_owner = NULL,
                        lease_expires_at = NULL, updated_at = ?
                    WHERE spreadsheet_id = ?
                    """,
                    (
                        current + retry_delay,
                        error_type[:80],
                        current,
                        spreadsheet_id,
                    ),
                )

    def defer_source_scan(
        self,
        spreadsheet_id: str,
        retry_after_seconds: int,
        now: float | None = None,
    ) -> None:
        if (
            isinstance(retry_after_seconds, bool)
            or not isinstance(retry_after_seconds, int)
            or retry_after_seconds < 1
        ):
            raise ValueError("retry_after_seconds must be a positive integer")
        current = time.time() if now is None else now
        next_scan_at = current + min(
            MAX_EXPLICIT_EVENT_RETRY_SECONDS,
            retry_after_seconds,
        )
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                cursor = connection.execute(
                    """
                    UPDATE sheet_discovery_state
                    SET next_scan_at = MIN(next_scan_at, ?), updated_at = ?
                    WHERE spreadsheet_id = ?
                    """,
                    (next_scan_at, current, spreadsheet_id),
                )
                if cursor.rowcount != 1:
                    raise ValueError("Discovery source state does not exist")

    def reserve_nightly_ai_call(
        self,
        run_date: str,
        estimated_tokens: int,
        *,
        max_calls: int = MAX_NIGHTLY_AI_CALLS,
        max_tokens: int = MAX_NIGHTLY_ESTIMATED_TOKENS,
    ) -> bool:
        if (
            isinstance(estimated_tokens, bool)
            or not isinstance(estimated_tokens, int)
            or estimated_tokens < 1
        ):
            raise ValueError("estimated_tokens must be a positive integer")
        now = time.time()
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("BEGIN IMMEDIATE")
            try:
                connection.execute(
                    """
                    INSERT INTO nightly_discovery_usage (run_date, updated_at)
                    VALUES (?, ?)
                    ON CONFLICT(run_date) DO NOTHING
                    """,
                    (run_date, now),
                )
                usage = connection.execute(
                    """
                    SELECT ai_calls, estimated_tokens
                    FROM nightly_discovery_usage WHERE run_date = ?
                    """,
                    (run_date,),
                ).fetchone()
                if (
                    usage["ai_calls"] >= max_calls
                    or usage["estimated_tokens"] + estimated_tokens > max_tokens
                ):
                    connection.commit()
                    return False
                connection.execute(
                    """
                    UPDATE nightly_discovery_usage
                    SET ai_calls = ai_calls + 1,
                        estimated_tokens = estimated_tokens + ?,
                        updated_at = ?
                    WHERE run_date = ?
                    """,
                    (estimated_tokens, now, run_date),
                )
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        return True

    def claim_pending_event(
        self,
        now: float | None = None,
    ) -> dict | None:
        current = time.time() if now is None else now
        owner = uuid.uuid4().hex
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("BEGIN IMMEDIATE")
            try:
                row = connection.execute(
                    """
                    SELECT event_id, spreadsheet_id, sheet_key, sheet_name,
                        change_json, attempts
                    FROM sheet_discovery_events
                    WHERE status = 'PENDING'
                        AND next_attempt_at <= ?
                        AND COALESCE(lease_expires_at, 0) <= ?
                    ORDER BY created_at, event_id
                    LIMIT 1
                    """,
                    (current, current),
                ).fetchone()
                if row is None:
                    connection.commit()
                    return None
                connection.execute(
                    """
                    UPDATE sheet_discovery_events
                    SET lease_owner = ?, lease_expires_at = ?,
                        attempts = attempts + 1, updated_at = ?
                    WHERE event_id = ?
                    """,
                    (
                        owner,
                        current + SCAN_LEASE_SECONDS,
                        current,
                        row["event_id"],
                    ),
                )
                event = dict(row)
                event["attempts"] = int(row["attempts"] or 0) + 1  # bu sahiplenme dahil
                event["change"] = json.loads(event.pop("change_json"))
                event["leaseOwner"] = owner
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        return event

    def complete_event(self, event_id: str, lease_owner: str) -> None:
        self._set_event_status(event_id, lease_owner, "REVIEWED")

    def release_event(
        self,
        event_id: str,
        lease_owner: str,
        *,
        retry_after_seconds: int | None = None,
    ) -> None:
        self._set_event_status(
            event_id,
            lease_owner,
            "PENDING",
            retry_after_seconds=retry_after_seconds,
        )

    def _set_event_status(
        self,
        event_id: str,
        lease_owner: str,
        status: str,
        *,
        retry_after_seconds: int | None = None,
    ) -> None:
        if retry_after_seconds is not None and (
            isinstance(retry_after_seconds, bool)
            or not isinstance(retry_after_seconds, int)
            or retry_after_seconds < 1
        ):
            raise ValueError("retry_after_seconds must be a positive integer")
        current = time.time()
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("BEGIN IMMEDIATE")
            try:
                row = connection.execute(
                    """
                    SELECT attempts FROM sheet_discovery_events
                    WHERE event_id = ? AND lease_owner = ?
                    """,
                    (event_id, lease_owner),
                ).fetchone()
                if row is None:
                    raise RuntimeError(
                        "Discovery event lease expired or was lost"
                    )
                retry_delay = 0
                if status == "PENDING":
                    retry_delay = (
                        min(
                            MAX_EXPLICIT_EVENT_RETRY_SECONDS,
                            retry_after_seconds,
                        )
                        if retry_after_seconds is not None
                        else min(
                            MAX_EVENT_RETRY_SECONDS,
                            EVENT_RETRY_BASE_SECONDS
                            * (2 ** min(max(int(row["attempts"]) - 1, 0), 4)),
                        )
                    )
                cursor = connection.execute(
                    """
                    UPDATE sheet_discovery_events
                    SET status = ?, next_attempt_at = ?,
                        lease_owner = NULL, lease_expires_at = NULL,
                        updated_at = ?
                    WHERE event_id = ? AND lease_owner = ?
                    """,
                    (
                        status,
                        current + retry_delay,
                        current,
                        event_id,
                        lease_owner,
                    ),
                )
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        if cursor.rowcount != 1:
            raise RuntimeError("Discovery event lease expired or was lost")

    def nightly_usage(self, run_date: str) -> dict:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute(
                """
                SELECT ai_calls, estimated_tokens, sources_scanned
                FROM nightly_discovery_usage WHERE run_date = ?
                """,
                (run_date,),
            ).fetchone()
        return (
            dict(row)
            if row
            else {"ai_calls": 0, "estimated_tokens": 0, "sources_scanned": 0}
        )

    def record_finding(
        self,
        fingerprint: str,
        spreadsheet_id: str,
        sheet_key: str,
        sheet_name: str,
        category: str,
        severity: str,
        summary: str,
        evidence: dict,
        now: float | None = None,
    ) -> bool:
        if severity not in {"info", "warning", "critical"}:
            raise ValueError("Finding severity is invalid")
        current = time.time() if now is None else now
        clean_summary = summary.strip()[:1200]
        if not clean_summary:
            raise ValueError("Finding summary is required")
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                cursor = connection.execute(
                    """
                    INSERT OR IGNORE INTO sheet_discovery_findings (
                        fingerprint, spreadsheet_id, sheet_key, sheet_name,
                        category, severity, summary, evidence_json, created_at,
                        updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        fingerprint,
                        spreadsheet_id,
                        sheet_key,
                        sheet_name,
                        category[:80],
                        severity,
                        clean_summary,
                        json.dumps(evidence, ensure_ascii=False),
                        current,
                        current,
                    ),
                )
        return cursor.rowcount == 1

    def mark_finding_plan(
        self,
        fingerprint: str,
        plan_path: str,
        now: float | None = None,
    ) -> None:
        current = time.time() if now is None else now
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                connection.execute(
                    """
                    UPDATE sheet_discovery_findings
                    SET plan_path = ?, updated_at = ?
                    WHERE fingerprint = ?
                    """,
                    (plan_path, current, fingerprint),
                )

    def mark_finding_notified(
        self,
        fingerprint: str,
        now: float | None = None,
    ) -> None:
        current = time.time() if now is None else now
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                connection.execute(
                    """
                    UPDATE sheet_discovery_findings
                    SET notification_sent = 1, notified_at = ?, updated_at = ?
                    WHERE fingerprint = ?
                    """,
                    (current, current, fingerprint),
                )

    def pending_notifications(self, limit: int = 5) -> list[dict]:
        bounded_limit = max(1, min(int(limit), 50))
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                """
                SELECT finding.fingerprint, source.display_name,
                    source.business_unit
                FROM sheet_discovery_findings AS finding
                JOIN spreadsheet_sources AS source
                    ON source.spreadsheet_id = finding.spreadsheet_id
                WHERE finding.status = 'OPEN'
                    AND finding.severity IN ('warning', 'critical')
                    AND finding.notification_sent = 0
                ORDER BY CASE finding.severity
                    WHEN 'critical' THEN 0
                    ELSE 1 END,
                    finding.created_at
                LIMIT ?
                """,
                (bounded_limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def list_findings(self, limit: int = 20) -> list[dict]:
        bounded_limit = max(1, min(int(limit), 100))
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                """
                SELECT fingerprint, spreadsheet_id, sheet_name, category,
                    severity, summary, evidence_json, status, plan_path,
                    notification_sent, created_at, updated_at, notified_at
                FROM sheet_discovery_findings
                ORDER BY CASE severity
                    WHEN 'critical' THEN 0
                    WHEN 'warning' THEN 1
                    ELSE 2 END,
                    created_at DESC
                LIMIT ?
                """,
                (bounded_limit,),
            ).fetchall()
        return [
            {
                **dict(row),
                "evidence": json.loads(row["evidence_json"]),
                "evidence_json": None,
            }
            for row in rows
        ]

    def status(self, now: float | None = None) -> dict:
        current = time.time() if now is None else now
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            counts = connection.execute(
                """
                SELECT COUNT(*) AS source_count,
                    SUM(CASE WHEN COALESCE(state.next_scan_at, 0) <= ? THEN 1 ELSE 0 END)
                        AS due_count,
                    SUM(CASE WHEN state.last_status = 'failed' THEN 1 ELSE 0 END)
                        AS failed_count,
                    MAX(state.last_scan_at) AS last_scan_at
                FROM spreadsheet_sources AS source
                LEFT JOIN sheet_discovery_state AS state
                    ON state.spreadsheet_id = source.spreadsheet_id
                """,
                (current,),
            ).fetchone()
            usage = connection.execute(
                """
                SELECT run_date, ai_calls, estimated_tokens, sources_scanned
                FROM nightly_discovery_usage
                ORDER BY run_date DESC
                LIMIT 1
                """
            ).fetchone()
            pending_events = connection.execute(
                """
                SELECT COUNT(*) AS count
                FROM sheet_discovery_events
                WHERE status = 'PENDING'
                """
            ).fetchone()["count"]
            open_findings = connection.execute(
                """
                SELECT COUNT(*) AS count
                FROM sheet_discovery_findings
                WHERE status = 'OPEN'
                """
            ).fetchone()["count"]
            sources = connection.execute(
                """
                SELECT source.display_name, state.last_scan_at,
                    state.next_scan_at, state.interval_seconds,
                    state.last_status, state.last_error_type
                FROM spreadsheet_sources AS source
                LEFT JOIN sheet_discovery_state AS state
                    ON state.spreadsheet_id = source.spreadsheet_id
                ORDER BY COALESCE(state.next_scan_at, 0),
                    source.display_name COLLATE NOCASE
                LIMIT 100
                """
            ).fetchall()
        return {
            "sourceCount": int(counts["source_count"] or 0),
            "dueCount": int(counts["due_count"] or 0),
            "failedCount": int(counts["failed_count"] or 0),
            "lastScanAt": counts["last_scan_at"],
            "pendingEvents": int(pending_events or 0),
            "openFindings": int(open_findings or 0),
            "latestNightlyUsage": dict(usage) if usage else None,
            "sources": [dict(row) for row in sources],
        }

    @staticmethod
    def next_interval(
        previous_interval: int,
        unchanged_scans: int,
        changed: bool,
        baseline: bool = False,
    ) -> tuple[int, int]:
        if baseline:
            return DEFAULT_SCAN_INTERVAL_SECONDS, 0
        if changed:
            return (
                max(MIN_SCAN_INTERVAL_SECONDS, previous_interval // 2),
                0,
            )
        return (
            min(
                MAX_SCAN_INTERVAL_SECONDS,
                max(MIN_SCAN_INTERVAL_SECONDS, previous_interval * 2),
            ),
            unchanged_scans + 1,
        )

    @staticmethod
    def _require_lease(state: sqlite3.Row | None, lease_owner: str) -> None:
        if state is None or state["lease_owner"] != lease_owner:
            raise RuntimeError("Discovery lease expired or is no longer owned")

    @staticmethod
    def _validate_snapshots(snapshots: list[dict]) -> None:
        if not isinstance(snapshots, list) or len(snapshots) > 500:
            raise ValueError("Snapshot tab list is invalid")
        seen_keys = set()
        for item in snapshots:
            if not isinstance(item, dict):
                raise ValueError("Snapshot entry must be an object")
            for field in (
                "sheetKey",
                "sheetName",
                "schemaFingerprint",
                "contentFingerprint",
            ):
                if not isinstance(item.get(field), str) or not item[field]:
                    raise ValueError(f"Snapshot {field} is required")
            key = item["sheetKey"]
            if key in seen_keys:
                raise ValueError("Snapshot contains duplicate tab identities")
            seen_keys.add(key)
            for field in ("rowCount", "columnCount"):
                value = item.get(field)
                if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                    raise ValueError(f"Snapshot {field} must be a non-negative integer")
            if (
                item["rowCount"] > MAX_SNAPSHOT_ROWS
                or item["rowCount"] * item["columnCount"] > MAX_SNAPSHOT_CELLS
            ):
                raise ValueError("Snapshot exceeds the configured size limit")
            if not isinstance(item.get("headers"), list) or not all(
                isinstance(header, str) for header in item["headers"]
            ):
                raise ValueError("Snapshot headers must be a list of strings")
            if not isinstance(item.get("rowHashCounts"), dict):
                raise ValueError("Snapshot row hashes must be an object")
            for digest, count in item["rowHashCounts"].items():
                if (
                    not isinstance(digest, str)
                    or len(digest) != 64
                    or isinstance(count, bool)
                    or not isinstance(count, int)
                    or count < 1
                ):
                    raise ValueError("Snapshot row hash count is invalid")


def fingerprint(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()
