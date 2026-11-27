import asyncio
import hashlib
import json
import logging
import random
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from typing import Awaitable, Callable

from autonomous_jobs import detect_procurement_data_quality_findings


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MONITOR_DB = ROOT / "workspace" / "data_quality_monitor.sqlite3"
LOGGER = logging.getLogger(__name__)
ALLOWED_SPREADSHEET_NAMES = frozenset({"KASA_LBY_SHAHAT", "PROCUREMENT_DATA"})
INVENTORY_INTERVAL = 24 * 60 * 60
HEADER_INTERVAL = 14 * 24 * 60 * 60
DISCOVERY_MIN_INTERVAL = 30
DISCOVERY_MAX_INTERVAL = 90
SCOPE_MIN_INTERVAL = 0
SCOPE_MAX_INTERVAL = 30 * 60
MIN_MONITOR_SLEEP = 60
RETRY_INTERVAL = 30 * 60
DEFAULT_SCOPE_INTERVAL = 4 * 60 * 60
MAX_SCOPE_INTERVAL = 24 * 60 * 60


class SystemMonitorStore:
    def __init__(
        self,
        db_path: Path | str | None = None,
        rng: random.Random | None = None,
    ):
        self.db_path = Path(db_path) if db_path else DEFAULT_MONITOR_DB
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.rng = rng or random.Random()
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            with connection:
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS monitor_state (
                        id INTEGER PRIMARY KEY CHECK (id = 1),
                        next_check_at REAL NOT NULL,
                        last_check_at REAL,
                        last_status TEXT,
                        last_inventory_at REAL,
                        next_discovery_at REAL,
                        next_scope_at REAL
                    )
                    """
                )
                self._ensure_column(connection, "monitor_state", "last_inventory_at", "REAL")
                self._ensure_column(connection, "monitor_state", "next_discovery_at", "REAL")
                self._ensure_column(connection, "monitor_state", "next_scope_at", "REAL")
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS monitor_workbooks (
                        spreadsheet_id TEXT PRIMARY KEY,
                        name TEXT NOT NULL,
                        modified_at TEXT,
                        approved_root_source INTEGER NOT NULL DEFAULT 0,
                        active INTEGER NOT NULL DEFAULT 1,
                        last_inventory_at REAL,
                        next_inventory_at REAL NOT NULL,
                        last_status TEXT
                    )
                    """
                )
                file_name_inventory_exists = connection.execute(
                    """
                    SELECT 1 FROM sqlite_master
                    WHERE type = 'table' AND name = 'monitor_file_names'
                    """
                ).fetchone() is not None
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS monitor_file_names (
                        name TEXT PRIMARY KEY,
                        active INTEGER NOT NULL DEFAULT 1,
                        last_seen_at REAL NOT NULL
                    )
                    """
                )
                self._ensure_column(
                    connection,
                    "monitor_workbooks",
                    "approved_root_source",
                    "INTEGER NOT NULL DEFAULT 0",
                )
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS monitor_scopes (
                        scope_id TEXT PRIMARY KEY,
                        spreadsheet_id TEXT NOT NULL,
                        spreadsheet_name TEXT NOT NULL,
                        sheet_id TEXT NOT NULL,
                        sheet_name TEXT NOT NULL,
                        approved_root_source INTEGER NOT NULL DEFAULT 0,
                        active INTEGER NOT NULL DEFAULT 1,
                        row_count INTEGER,
                        column_count INTEGER,
                        last_checked_at REAL,
                        next_check_at REAL NOT NULL,
                        unchanged_checks INTEGER NOT NULL DEFAULT 0,
                        header_json TEXT,
                        header_fingerprint TEXT,
                        last_header_check_at REAL,
                        modified_at TEXT,
                        last_status TEXT
                    )
                    """
                )
                self._ensure_column(
                    connection,
                    "monitor_scopes",
                    "approved_root_source",
                    "INTEGER NOT NULL DEFAULT 0",
                )
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS monitor_findings (
                        fingerprint TEXT PRIMARY KEY,
                        scope_id TEXT,
                        category TEXT NOT NULL,
                        detail_json TEXT NOT NULL,
                        active INTEGER NOT NULL,
                        notification_sent INTEGER NOT NULL DEFAULT 0,
                        first_seen_at REAL NOT NULL,
                        last_seen_at REAL NOT NULL,
                        last_notified_at REAL
                    )
                    """
                )
                self._ensure_column(connection, "monitor_findings", "scope_id", "TEXT")
                connection.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_monitor_findings_scope_active
                    ON monitor_findings (scope_id, active)
                    """
                )
                connection.execute(
                    "UPDATE monitor_findings SET active = 0 WHERE scope_id IS NULL"
                )
                connection.execute(
                    """
                    DELETE FROM monitor_findings
                    WHERE scope_id IN (
                        SELECT scope_id FROM monitor_scopes
                        WHERE spreadsheet_name NOT IN (?, ?)
                            OR approved_root_source != 1
                    )
                    """,
                    tuple(ALLOWED_SPREADSHEET_NAMES),
                )
                connection.execute(
                    """
                    DELETE FROM monitor_findings
                    WHERE scope_id IS NOT NULL AND scope_id NOT IN (
                        SELECT scope_id FROM monitor_scopes
                        WHERE spreadsheet_name IN (?, ?)
                            AND approved_root_source = 1
                    )
                    """,
                    tuple(ALLOWED_SPREADSHEET_NAMES),
                )
                connection.execute(
                    """
                    DELETE FROM monitor_scopes
                    WHERE spreadsheet_name NOT IN (?, ?)
                        OR approved_root_source != 1
                    """,
                    tuple(ALLOWED_SPREADSHEET_NAMES),
                )
                connection.execute(
                    """
                    DELETE FROM monitor_workbooks
                    WHERE name NOT IN (?, ?) OR approved_root_source != 1
                    """,
                    tuple(ALLOWED_SPREADSHEET_NAMES),
                )
                connection.execute(
                    """
                    INSERT OR IGNORE INTO monitor_state (id, next_check_at)
                    VALUES (1, ?)
                    """,
                    (time.time(),),
                )
                if not file_name_inventory_exists:
                    connection.execute(
                        "UPDATE monitor_state SET last_inventory_at = NULL WHERE id = 1"
                    )
                connection.execute(
                    """
                    UPDATE monitor_state SET
                        next_discovery_at = COALESCE(next_discovery_at, ?),
                        next_scope_at = COALESCE(next_scope_at, ?)
                    WHERE id = 1
                    """,
                    (time.time(), time.time()),
                )
                current = time.time()
                connection.execute(
                    """
                    UPDATE monitor_state
                    SET next_discovery_at = ?
                    WHERE id = 1 AND next_discovery_at > ?
                        AND EXISTS (
                            SELECT 1 FROM monitor_workbooks
                            WHERE active = 1 AND next_inventory_at <= ?
                        )
                    """,
                    (
                        current + self.rng.randint(
                            DISCOVERY_MIN_INTERVAL,
                            DISCOVERY_MAX_INTERVAL,
                        ),
                        current + DISCOVERY_MAX_INTERVAL,
                        current,
                    ),
                )

    @staticmethod
    def _ensure_column(
        connection: sqlite3.Connection,
        table: str,
        column: str,
        definition: str,
    ) -> None:
        columns = {
            row[1]
            for row in connection.execute(f"PRAGMA table_info({table})").fetchall()
        }
        if column not in columns:
            connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")

    def inventory_due(self, now: float) -> bool:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            row = connection.execute(
                "SELECT last_inventory_at FROM monitor_state WHERE id = 1"
            ).fetchone()
        return row is None or row[0] is None or row[0] + INVENTORY_INTERVAL <= now

    def sync_workbooks(self, workbooks: list[dict], now: float) -> None:
        if not isinstance(workbooks, list):
            raise ValueError("Spreadsheet inventory must be a list")
        current = {}
        for item in workbooks:
            if not isinstance(item, dict):
                raise ValueError("Spreadsheet inventory entry must be an object")
            spreadsheet_id = str(item.get("spreadsheetId", "")).strip()
            name = str(item.get("name", "")).strip()
            if (
                not spreadsheet_id
                or name not in ALLOWED_SPREADSHEET_NAMES
                or item.get("approvedRootSource") is not True
            ):
                raise ValueError("Spreadsheet inventory is outside the approved scope")
            current[spreadsheet_id] = {
                "name": name,
                "modifiedAt": str(item.get("modifiedAt", "")),
                "approvedRootSource": True,
            }

        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                previous = connection.execute(
                    "SELECT spreadsheet_id FROM monitor_workbooks WHERE active = 1"
                ).fetchall()
                for (spreadsheet_id,) in previous:
                    if spreadsheet_id not in current:
                        connection.execute(
                            """
                            UPDATE monitor_workbooks SET active = 0,
                                last_status = 'removed'
                            WHERE spreadsheet_id = ?
                            """,
                            (spreadsheet_id,),
                        )
                        connection.execute(
                            """
                            UPDATE monitor_scopes SET active = 0,
                                last_status = 'removed'
                            WHERE spreadsheet_id = ?
                            """,
                            (spreadsheet_id,),
                        )
                        connection.execute(
                            """
                            UPDATE monitor_findings SET active = 0,
                                notification_sent = 0
                            WHERE scope_id IN (
                                SELECT scope_id FROM monitor_scopes
                                WHERE spreadsheet_id = ?
                            )
                            """,
                            (spreadsheet_id,),
                        )

                for spreadsheet_id, item in current.items():
                    existing = connection.execute(
                        """
                        SELECT active FROM monitor_workbooks
                        WHERE spreadsheet_id = ?
                        """,
                        (spreadsheet_id,),
                    ).fetchone()
                    if existing is None:
                        connection.execute(
                            """
                            INSERT INTO monitor_workbooks (
                                spreadsheet_id, name, modified_at,
                                approved_root_source, active, next_inventory_at,
                                last_status
                            ) VALUES (?, ?, ?, ?, 1, ?, 'discovered')
                            """,
                            (
                                spreadsheet_id,
                                item["name"],
                                item["modifiedAt"],
                                int(item["approvedRootSource"]),
                                now,
                            ),
                        )
                    else:
                        reactivated = not bool(existing[0])
                        connection.execute(
                            """
                            UPDATE monitor_workbooks
                            SET name = ?, modified_at = ?, approved_root_source = ?,
                                active = 1,
                                next_inventory_at = CASE WHEN ? THEN ?
                                    ELSE next_inventory_at END,
                                last_status = CASE WHEN ? THEN 'discovered'
                                    ELSE last_status END
                            WHERE spreadsheet_id = ?
                            """,
                            (
                                item["name"],
                                item["modifiedAt"],
                                int(item["approvedRootSource"]),
                                int(reactivated),
                                now,
                                int(reactivated),
                                spreadsheet_id,
                            ),
                        )
                connection.commit()
            except Exception:
                connection.rollback()
                raise

    def sync_file_names(self, names: list[str], now: float) -> None:
        if not isinstance(names, list) or not all(
            isinstance(name, str) for name in names
        ):
            raise ValueError("Drive file-name inventory must be a list of names")
        current = {name.strip() for name in names if name.strip()}
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                previous = connection.execute(
                    "SELECT name FROM monitor_file_names WHERE active = 1"
                ).fetchall()
                for (name,) in previous:
                    if name not in current:
                        connection.execute(
                            "UPDATE monitor_file_names SET active = 0 WHERE name = ?",
                            (name,),
                        )
                connection.executemany(
                    """
                    INSERT INTO monitor_file_names (name, active, last_seen_at)
                    VALUES (?, 1, ?)
                    ON CONFLICT(name) DO UPDATE SET
                        active = 1, last_seen_at = excluded.last_seen_at
                    """,
                    ((name, now) for name in current),
                )
                connection.commit()
            except Exception:
                connection.rollback()
                raise

    def mark_inventory(self, now: float) -> None:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                connection.execute(
                    """
                    UPDATE monitor_state SET last_inventory_at = ?,
                        last_status = 'inventory'
                    WHERE id = 1
                    """,
                    (now,),
                )

    def pending_workbook(self, now: float) -> dict | None:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute(
                """
                SELECT spreadsheet_id, name, approved_root_source
                FROM monitor_workbooks
                WHERE active = 1 AND next_inventory_at <= ?
                ORDER BY CASE WHEN last_inventory_at IS NULL THEN 0 ELSE 1 END,
                    next_inventory_at, spreadsheet_id
                LIMIT 1
                """,
                (now,),
            ).fetchone()
        return dict(row) if row else None

    def discovery_due(self, now: float) -> bool:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            row = connection.execute(
                "SELECT next_discovery_at FROM monitor_state WHERE id = 1"
            ).fetchone()
        return row is None or row[0] is None or row[0] <= now

    def record_workbook_inventory(
        self,
        spreadsheet_id: str,
        spreadsheet_name: str,
        approved_root_source: bool,
        sheets: list[dict],
        now: float,
    ) -> int:
        if (
            spreadsheet_name not in ALLOWED_SPREADSHEET_NAMES
            or not approved_root_source
        ):
            raise ValueError("Workbook is outside the approved monitoring scope")
        if not isinstance(sheets, list):
            raise ValueError("Sheet scope inventory must be a list")
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            workbook = connection.execute(
                """
                SELECT name, approved_root_source FROM monitor_workbooks
                WHERE spreadsheet_id = ? AND active = 1
                """,
                (spreadsheet_id,),
            ).fetchone()
        if (
            workbook is None
            or workbook[0] != spreadsheet_name
            or workbook[1] != 1
        ):
            raise ValueError("Workbook identity is outside the approved scope")
        current = {}
        for item in sheets:
            if not isinstance(item, dict):
                raise ValueError("Sheet scope entry must be an object")
            sheet_id = str(item.get("sheetId", "")).strip()
            sheet_name = str(item.get("name", "")).strip()
            if not sheet_id or not sheet_name:
                raise ValueError("Sheet scope entry is missing its identity")
            current[sheet_id] = {
                "name": sheet_name,
                "rowCount": _nonnegative_integer(item.get("rowCount"), "rowCount"),
                "columnCount": _nonnegative_integer(
                    item.get("columnCount"), "columnCount"
                ),
            }

        new_count = 0
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("BEGIN IMMEDIATE")
            try:
                previous = connection.execute(
                    """
                    SELECT scope_id, sheet_id, active FROM monitor_scopes
                    WHERE spreadsheet_id = ?
                    """,
                    (spreadsheet_id,),
                ).fetchall()
                for scope in previous:
                    if scope["sheet_id"] not in current and scope["active"]:
                        connection.execute(
                            """
                            UPDATE monitor_scopes SET active = 0,
                                last_status = 'removed'
                            WHERE scope_id = ?
                            """,
                            (scope["scope_id"],),
                        )
                        connection.execute(
                            """
                            UPDATE monitor_findings SET active = 0,
                                notification_sent = 0
                            WHERE scope_id = ?
                            """,
                            (scope["scope_id"],),
                        )

                for sheet_id, item in current.items():
                    scope_id = f"{spreadsheet_id}:{sheet_id}"
                    existing = connection.execute(
                        "SELECT active FROM monitor_scopes WHERE scope_id = ?",
                        (scope_id,),
                    ).fetchone()
                    if existing is None:
                        new_count += 1
                        connection.execute(
                            """
                            INSERT INTO monitor_scopes (
                                scope_id, spreadsheet_id, spreadsheet_name,
                                sheet_id, sheet_name, approved_root_source, active,
                                row_count, column_count, next_check_at, last_status
                            ) VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, ?, 'discovered')
                            """,
                            (
                                scope_id,
                                spreadsheet_id,
                                spreadsheet_name,
                                sheet_id,
                                item["name"],
                                int(approved_root_source),
                                item["rowCount"],
                                item["columnCount"],
                                now,
                            ),
                        )
                    else:
                        reactivated = not bool(existing["active"])
                        connection.execute(
                            """
                            UPDATE monitor_scopes
                            SET spreadsheet_name = ?, sheet_name = ?,
                                approved_root_source = ?, active = 1,
                                next_check_at = CASE WHEN ? THEN ?
                                    ELSE next_check_at END,
                                last_status = CASE WHEN ? THEN 'discovered'
                                    ELSE last_status END
                            WHERE scope_id = ?
                            """,
                            (
                                spreadsheet_name,
                                item["name"],
                                int(approved_root_source),
                                int(reactivated),
                                now,
                                int(reactivated),
                                scope_id,
                            ),
                        )
                connection.execute(
                    """
                    UPDATE monitor_workbooks
                    SET last_inventory_at = ?, next_inventory_at = ?,
                        last_status = 'scopes_discovered'
                    WHERE spreadsheet_id = ?
                    """,
                    (now, now + INVENTORY_INTERVAL, spreadsheet_id),
                )
                connection.execute(
                    """
                    UPDATE monitor_state SET next_discovery_at = ?
                    WHERE id = 1
                    """,
                    (
                        now + self.rng.randint(
                            DISCOVERY_MIN_INTERVAL, DISCOVERY_MAX_INTERVAL
                        ),
                    ),
                )
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        return new_count

    def next_due_scope(self, now: float) -> dict | None:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            state = connection.execute(
                "SELECT next_scope_at FROM monitor_state WHERE id = 1"
            ).fetchone()
            if state and state["next_scope_at"] and state["next_scope_at"] > now:
                return None
            row = connection.execute(
                """
                SELECT scope_id, spreadsheet_id, spreadsheet_name, sheet_id,
                    sheet_name, approved_root_source
                FROM monitor_scopes
                WHERE active = 1 AND next_check_at <= ?
                ORDER BY CASE WHEN last_checked_at IS NULL THEN 0 ELSE 1 END,
                    last_checked_at, next_check_at, scope_id
                LIMIT 1
                """,
                (now,),
            ).fetchone()
        return dict(row) if row else None

    def headers_due(self, scope_id: str, now: float) -> bool:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            row = connection.execute(
                """
                SELECT last_header_check_at FROM monitor_scopes
                WHERE scope_id = ? AND active = 1
                """,
                (scope_id,),
            ).fetchone()
        return row is not None and (
            row[0] is None or row[0] + HEADER_INTERVAL <= now
        )

    def record_scope_check(
        self,
        scope: dict,
        result: dict,
        findings: list[dict],
        now: float,
    ) -> list[dict]:
        if not isinstance(result, dict):
            raise ValueError("Sheet scope check returned an invalid result")
        row_count = _nonnegative_integer(result.get("rowCount"), "rowCount")
        column_count = _nonnegative_integer(result.get("columnCount"), "columnCount")
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            previous = connection.execute(
                """
                SELECT row_count, unchanged_checks, header_json,
                    header_fingerprint, last_checked_at, modified_at
                FROM monitor_scopes WHERE scope_id = ? AND active = 1
                """,
                (scope["scope_id"],),
            ).fetchone()
            if previous is None:
                raise ValueError("Sheet scope disappeared during its check")

            next_findings = list(findings)
            header_json = previous["header_json"]
            header_fingerprint = previous["header_fingerprint"]
            header_checked_at = None
            headers = result.get("headers")
            if headers is not None:
                if not isinstance(headers, list) or not all(
                    isinstance(header, str) for header in headers
                ):
                    raise ValueError("Sheet headers must be a list of strings")
                header_json = json.dumps(headers, ensure_ascii=False)
                header_fingerprint = hashlib.sha256(
                    header_json.encode("utf-8")
                ).hexdigest()
                header_checked_at = now
                if (
                    previous["header_fingerprint"]
                    and previous["header_fingerprint"] != header_fingerprint
                ):
                    previous_headers = json.loads(previous["header_json"] or "[]")
                    next_findings.append(
                        {
                            "fingerprint": "headers_changed",
                            "category": "header_structure_changed",
                            "detail": {
                                "previousHeaderCount": len(previous_headers),
                                "currentHeaderCount": len(headers),
                            },
                        }
                    )
                duplicate_count = _duplicate_header_count(headers)
                if duplicate_count:
                    next_findings.append(
                        {
                            "fingerprint": "duplicate_headers",
                            "category": "duplicate_headers",
                            "detail": {"duplicateCount": duplicate_count},
                        }
                    )

            unchanged_checks = int(previous["unchanged_checks"] or 0)
            if previous["last_checked_at"] is None or previous["row_count"] is None:
                interval = DEFAULT_SCOPE_INTERVAL
                unchanged_checks = 0
            else:
                delta = row_count - int(previous["row_count"])
                modified_at = str(result.get("modifiedAt", ""))
                file_changed = bool(
                    previous["modified_at"]
                    and modified_at
                    and previous["modified_at"] != modified_at
                )
                if delta >= 100:
                    interval = 30 * 60
                    unchanged_checks = 0
                elif delta >= 20:
                    interval = 60 * 60
                    unchanged_checks = 0
                elif delta > 0:
                    interval = 2 * 60 * 60
                    unchanged_checks = 0
                elif delta < 0:
                    interval = DEFAULT_SCOPE_INTERVAL
                    unchanged_checks = 0
                elif file_changed:
                    interval = 2 * 60 * 60
                    unchanged_checks = 0
                else:
                    unchanged_checks = min(unchanged_checks + 1, 3)
                    interval = min(
                        DEFAULT_SCOPE_INTERVAL * (2 ** unchanged_checks),
                        MAX_SCOPE_INTERVAL,
                    )

            with connection:
                connection.execute(
                    """
                    UPDATE monitor_scopes
                    SET row_count = ?, column_count = ?, last_checked_at = ?,
                        next_check_at = ?, unchanged_checks = ?, header_json = ?,
                        header_fingerprint = ?,
                        last_header_check_at = COALESCE(?, last_header_check_at),
                        modified_at = ?, last_status = 'checked'
                    WHERE scope_id = ?
                    """,
                    (
                        row_count,
                        column_count,
                        now,
                        next_daytime_timestamp(now + interval),
                        unchanged_checks,
                        header_json,
                        header_fingerprint,
                        header_checked_at,
                        str(result.get("modifiedAt", "")),
                        scope["scope_id"],
                    ),
                )
                connection.execute(
                    """
                    UPDATE monitor_state SET last_check_at = ?, last_status = ?
                    WHERE id = 1
                    """,
                    (now, "findings" if next_findings else "clean"),
                )
                connection.execute(
                    "UPDATE monitor_state SET next_scope_at = ? WHERE id = 1",
                    (
                        now + self.rng.randint(
                            SCOPE_MIN_INTERVAL,
                            SCOPE_MAX_INTERVAL,
                        ),
                    ),
                )
        return self.sync_scope_findings(scope["scope_id"], next_findings, now)

    def sync_scope_findings(
        self,
        scope_id: str,
        findings: list[dict],
        now: float,
    ) -> list[dict]:
        occurred_at = now
        current = {
            f"{scope_id}:{finding['fingerprint']}": finding
            for finding in findings
        }
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            connection.execute("BEGIN IMMEDIATE")
            try:
                active_rows = connection.execute(
                    """
                    SELECT fingerprint FROM monitor_findings
                    WHERE scope_id = ? AND active = 1
                    """,
                    (scope_id,),
                ).fetchall()
                for row in active_rows:
                    if row["fingerprint"] not in current:
                        connection.execute(
                            """
                            UPDATE monitor_findings
                            SET active = 0, notification_sent = 0
                            WHERE fingerprint = ?
                            """,
                            (row["fingerprint"],),
                        )

                for fingerprint, finding in current.items():
                    existing = connection.execute(
                        "SELECT active FROM monitor_findings WHERE fingerprint = ?",
                        (fingerprint,),
                    ).fetchone()
                    detail_json = json.dumps(
                        finding["detail"],
                        ensure_ascii=False,
                        sort_keys=True,
                    )
                    if existing:
                        reactivated = not bool(existing["active"])
                        connection.execute(
                            """
                            UPDATE monitor_findings
                            SET category = ?, detail_json = ?, active = 1,
                                notification_sent = CASE WHEN ? THEN 0
                                    ELSE notification_sent END,
                                first_seen_at = CASE WHEN ? THEN ?
                                    ELSE first_seen_at END,
                                last_seen_at = ?
                            WHERE fingerprint = ?
                            """,
                            (
                                finding["category"],
                                detail_json,
                                int(reactivated),
                                int(reactivated),
                                occurred_at,
                                occurred_at,
                                fingerprint,
                            ),
                        )
                    else:
                        connection.execute(
                            """
                            INSERT INTO monitor_findings (
                                fingerprint, scope_id, category, detail_json,
                                active, notification_sent, first_seen_at, last_seen_at
                            ) VALUES (?, ?, ?, ?, 1, 0, ?, ?)
                            """,
                            (
                                fingerprint,
                                scope_id,
                                finding["category"],
                                detail_json,
                                occurred_at,
                                occurred_at,
                            ),
                        )

                pending = connection.execute(
                    """
                    SELECT fingerprint, category, detail_json
                    FROM monitor_findings
                    WHERE scope_id = ? AND active = 1 AND notification_sent = 0
                    ORDER BY first_seen_at
                    """,
                    (scope_id,),
                ).fetchall()
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        return [
            {
                "fingerprint": row["fingerprint"],
                "category": row["category"],
                "detail": json.loads(row["detail_json"]),
            }
            for row in pending
        ]

    def mark_notified(self, fingerprints: list[str], now: float) -> None:
        if not fingerprints:
            return
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                connection.executemany(
                    """
                    UPDATE monitor_findings SET notification_sent = 1,
                        last_notified_at = ?
                    WHERE fingerprint = ? AND active = 1
                    """,
                    ((now, fingerprint) for fingerprint in fingerprints),
                )

    def defer_inventory(self, retry_at: float) -> None:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                connection.execute(
                    "UPDATE monitor_state SET last_inventory_at = ? WHERE id = 1",
                    (retry_at - INVENTORY_INTERVAL,),
                )

    def defer_workbook(self, spreadsheet_id: str, retry_at: float) -> None:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                connection.execute(
                    """
                    UPDATE monitor_workbooks SET next_inventory_at = ?,
                        last_status = 'retry' WHERE spreadsheet_id = ?
                    """,
                    (retry_at, spreadsheet_id),
                )
                connection.execute(
                    "UPDATE monitor_state SET next_discovery_at = ? WHERE id = 1",
                    (retry_at,),
                )

    def defer_scope(self, scope_id: str, retry_at: float) -> None:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                connection.execute(
                    """
                    UPDATE monitor_scopes SET next_check_at = ?, last_status = 'retry'
                    WHERE scope_id = ?
                    """,
                    (retry_at, scope_id),
                )

    def mark_check(self, status: str, now: float) -> None:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                connection.execute(
                    """
                    UPDATE monitor_state SET last_check_at = ?, last_status = ?
                    WHERE id = 1
                    """,
                    (now, status),
                )

    def next_action_at(self, now: float) -> float:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            state = connection.execute(
                """
                SELECT last_inventory_at, next_discovery_at, next_scope_at
                FROM monitor_state WHERE id = 1
                """
            ).fetchone()
            if state is None or state[0] is None:
                return now
            inventory_due_at = state[0] + INVENTORY_INTERVAL

            workbook_due = connection.execute(
                """
                SELECT MIN(next_inventory_at) FROM monitor_workbooks
                WHERE active = 1
                """
            ).fetchone()[0]
            if workbook_due is not None and workbook_due <= now:
                return min(inventory_due_at, max(workbook_due, state[1] or now))

            scope_due = connection.execute(
                "SELECT MIN(next_check_at) FROM monitor_scopes WHERE active = 1"
            ).fetchone()[0]
            candidates = [inventory_due_at]
            if workbook_due is not None:
                candidates.append(workbook_due)
            if scope_due is not None:
                candidates.append(max(scope_due, state[2] or now))
            return min(candidates)

    def status(self, now: float) -> dict:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            state = connection.execute(
                """
                SELECT last_check_at, last_status FROM monitor_state WHERE id = 1
                """
            ).fetchone()
            workbook_count = connection.execute(
                "SELECT COUNT(*) FROM monitor_workbooks WHERE active = 1"
            ).fetchone()[0]
            file_name_count = connection.execute(
                "SELECT COUNT(*) FROM monitor_file_names WHERE active = 1"
            ).fetchone()[0]
            scope_counts = connection.execute(
                """
                SELECT COUNT(*) AS total,
                    SUM(CASE WHEN last_checked_at IS NULL THEN 1 ELSE 0 END) AS unseen
                FROM monitor_scopes WHERE active = 1
                """
            ).fetchone()
            finding_count = connection.execute(
                "SELECT COUNT(*) FROM monitor_findings WHERE active = 1"
            ).fetchone()[0]
        next_check = next_daytime_timestamp(self.next_action_at(now))
        return {
            "nextCheckAt": datetime.fromtimestamp(next_check).astimezone().isoformat(),
            "lastCheckAt": (
                datetime.fromtimestamp(state["last_check_at"])
                .astimezone()
                .isoformat()
                if state and state["last_check_at"]
                else None
            ),
            "lastStatus": state["last_status"] if state else None,
            "spreadsheetCount": int(workbook_count),
            "fileNameCount": int(file_name_count),
            "scopeCount": int(scope_counts["total"] or 0),
            "unvisitedScopeCount": int(scope_counts["unseen"] or 0),
            "activeFindingCount": int(finding_count),
        }


class ProactiveDataQualityMonitor:
    def __init__(
        self,
        gas_client,
        notify_upper_mind: Callable[[str, str], Awaitable[dict]],
        store: SystemMonitorStore | None = None,
    ):
        self.gas = gas_client
        self.notify_upper_mind = notify_upper_mind
        self.store = store or SystemMonitorStore()
        self._stop_event = asyncio.Event()
        self.running = False

    async def run_once(self, now: float | None = None) -> dict:
        current = now or time.time()
        if self.store.inventory_due(current):
            try:
                file_names = await self.gas.call("monitor_list_file_names")
                self.store.sync_file_names(file_names, current)
                workbooks = await self.gas.call("monitor_list_spreadsheets")
                self.store.sync_workbooks(workbooks, current)
                self.store.mark_inventory(current)
            except Exception:
                self.store.defer_inventory(current + RETRY_INTERVAL)
                self.store.mark_check("failed", current)
                raise
            self.store.mark_check("inventory", current)
            return {
                "status": "inventory",
                "fileNameCount": len(set(file_names)),
                "spreadsheetCount": len(workbooks),
            }

        workbook = self.store.pending_workbook(current)
        if workbook:
            if not self.store.discovery_due(current):
                self.store.mark_check("discovery_wait", current)
                return {"status": "discovery_wait"}
            try:
                result = await self.gas.call(
                    "monitor_get_sheet_scopes",
                    {"spreadsheetId": workbook["spreadsheet_id"]},
                )
                if not isinstance(result, dict) or not isinstance(
                    result.get("sheets"), list
                ):
                    raise ValueError("GAS returned an invalid sheet scope inventory")
                if result.get("spreadsheetId") != workbook["spreadsheet_id"]:
                    raise ValueError("GAS returned a different spreadsheet identity")
                new_count = self.store.record_workbook_inventory(
                    workbook["spreadsheet_id"],
                    str(result.get("spreadsheetName", workbook["name"])),
                    bool(result.get("approvedRootSource", False)),
                    result["sheets"],
                    current,
                )
            except Exception:
                self.store.defer_workbook(
                    workbook["spreadsheet_id"],
                    current + RETRY_INTERVAL,
                )
                self.store.mark_check("failed", current)
                raise
            self.store.mark_check("scope_discovery", current)
            return {
                "status": "scope_discovery",
                "spreadsheet": workbook["name"],
                "newScopeCount": new_count,
            }

        scope = self.store.next_due_scope(current)
        if not scope:
            self.store.mark_check("idle", current)
            return {"status": "idle"}

        include_headers = self.store.headers_due(scope["scope_id"], current)
        try:
            result = await self.gas.call(
                "monitor_sheet_scope",
                {
                    "spreadsheetId": scope["spreadsheet_id"],
                    "sheetId": scope["sheet_id"],
                    "includeHeaders": include_headers,
                },
            )
            if not isinstance(result, dict):
                raise ValueError("GAS returned an invalid sheet scope result")
            if (
                result.get("spreadsheetId") != scope["spreadsheet_id"]
                or str(result.get("sheetId")) != scope["sheet_id"]
            ):
                raise ValueError("GAS returned a different sheet scope identity")

            findings = []
            is_procurement_source = (
                scope["approved_root_source"]
                and scope["spreadsheet_name"] == "PROCUREMENT_DATA"
                and scope["sheet_name"] == "Data_Proc"
            )
            if is_procurement_source:
                summary = await self.gas.call("procurement_quality_summary")
                findings.extend(detect_procurement_data_quality_findings(summary))
            pending = self.store.record_scope_check(
                scope,
                result,
                findings,
                current,
            )
        except Exception:
            self.store.defer_scope(scope["scope_id"], current + RETRY_INTERVAL)
            self.store.mark_check("failed", current)
            raise

        notification = {"sent": False, "reason": "no_new_findings"}
        if pending:
            source = "PROCUREMENT_DATA" if is_procurement_source else "SYSTEM_DATA"
            notification = await self.notify_upper_mind(
                "data_quality_review",
                source,
            )
            if notification.get("sent") is True:
                self.store.mark_notified(
                    [finding["fingerprint"] for finding in pending],
                    current,
                )
        return {
            "status": "findings" if pending else "checked",
            "scope": scope["scope_id"],
            "findingCount": len(pending),
            "headersChecked": include_headers,
            "notification": notification,
        }

    async def run(self) -> None:
        self.running = True
        try:
            while not self._stop_event.is_set():
                delay = max(
                    MIN_MONITOR_SLEEP,
                    next_daytime_timestamp(
                        self.store.next_action_at(time.time())
                    )
                    - time.time(),
                )
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=delay)
                except asyncio.TimeoutError:
                    try:
                        await self.run_once()
                    except Exception:
                        LOGGER.exception("System-wide data-quality check failed")
        finally:
            self.running = False

    async def stop(self) -> None:
        self._stop_event.set()

    def status(self) -> dict:
        return {"running": self.running, **self.store.status(time.time())}


def _nonnegative_integer(value, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{field} must be a non-negative integer")
    return value


def _duplicate_header_count(headers: list[str]) -> int:
    normalized = [
        " ".join(header.split()).casefold()
        for header in headers
        if header.strip()
    ]
    return len(normalized) - len(set(normalized))


def next_daytime_timestamp(timestamp: float) -> float:
    candidate = datetime.fromtimestamp(timestamp).astimezone()
    if candidate.hour < 8:
        candidate = candidate.replace(hour=8, minute=0, second=0, microsecond=0)
    elif 12 <= candidate.hour < 13:
        candidate = candidate.replace(hour=13, minute=0, second=0, microsecond=0)
    elif candidate.hour >= 18:
        candidate = (candidate + timedelta(days=1)).replace(
            hour=8,
            minute=0,
            second=0,
            microsecond=0,
        )
    return candidate.timestamp()
