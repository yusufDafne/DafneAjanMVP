import sqlite3
import time
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from nora.platform.config import DATABASE_PATH, PROJECT_ROOT


ROOT = PROJECT_ROOT
DEFAULT_MAINTENANCE_DB = DATABASE_PATH
DEFAULT_MAINTENANCE_MESSAGE = (
    "Nora şu anda bakımda. Lütfen daha sonra tekrar deneyin."
)
MAX_MAINTENANCE_MESSAGE_LENGTH = 500


class MaintenanceStore:
    def __init__(self, db_path: Path | str | None = None):
        self.db_path = Path(db_path) if db_path else DEFAULT_MAINTENANCE_DB
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS maintenance_settings (
                        key TEXT PRIMARY KEY,
                        value TEXT NOT NULL
                    )
                    """
                )
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS maintenance_windows (
                        id TEXT PRIMARY KEY,
                        starts_at REAL NOT NULL,
                        ends_at REAL NOT NULL,
                        message TEXT NOT NULL,
                        created_at REAL NOT NULL,
                        cancelled_at REAL
                    )
                    """
                )
                connection.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_maintenance_window_times
                    ON maintenance_windows (starts_at, ends_at, cancelled_at)
                    """
                )

    def set_manual(self, enabled: bool, message: str | None = None) -> dict:
        if not isinstance(enabled, bool):
            raise ValueError("Maintenance enabled must be a boolean")
        clean_message = self._clean_message(message)
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                connection.executemany(
                    """
                    INSERT INTO maintenance_settings (key, value)
                    VALUES (?, ?)
                    ON CONFLICT(key) DO UPDATE SET value = excluded.value
                    """,
                    (
                        ("manual_enabled", "1" if enabled else "0"),
                        ("manual_message", clean_message),
                    ),
                )
        return self.status()

    def add_window(
        self,
        starts_at: datetime,
        ends_at: datetime,
        message: str | None = None,
    ) -> dict:
        start = self._timestamp(starts_at, "starts_at")
        end = self._timestamp(ends_at, "ends_at")
        if end <= start:
            raise ValueError("Maintenance end must be after its start")
        clean_message = self._clean_message(message)
        window_id = uuid.uuid4().hex
        now = time.time()
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                connection.execute(
                    """
                    INSERT INTO maintenance_windows
                        (id, starts_at, ends_at, message, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (window_id, start, end, clean_message, now),
                )
        return {"id": window_id, **self.status()}

    def cancel_window(self, window_id: str) -> bool:
        now = time.time()
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                cursor = connection.execute(
                    """
                    UPDATE maintenance_windows
                    SET cancelled_at = ?
                    WHERE id = ? AND cancelled_at IS NULL
                    """,
                    (now, window_id),
                )
        return cursor.rowcount == 1

    def status(self, now: float | None = None) -> dict:
        current = time.time() if now is None else float(now)
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            settings = {
                row["key"]: row["value"]
                for row in connection.execute(
                    "SELECT key, value FROM maintenance_settings"
                )
            }
            rows = connection.execute(
                """
                SELECT id, starts_at, ends_at, message
                FROM maintenance_windows
                WHERE cancelled_at IS NULL AND ends_at > ?
                ORDER BY starts_at, created_at
                LIMIT 20
                """,
                (current,),
            ).fetchall()

        manual_enabled = settings.get("manual_enabled") == "1"
        manual_message = settings.get(
            "manual_message", DEFAULT_MAINTENANCE_MESSAGE
        )
        active_window = next(
            (
                row for row in rows
                if row["starts_at"] <= current < row["ends_at"]
            ),
            None,
        )
        if manual_enabled:
            active = True
            source = "manual"
            message = manual_message
            starts_at = None
            ends_at = None
        elif active_window:
            active = True
            source = "scheduled"
            message = active_window["message"]
            starts_at = self._iso(active_window["starts_at"])
            ends_at = self._iso(active_window["ends_at"])
        else:
            active = False
            source = None
            message = DEFAULT_MAINTENANCE_MESSAGE
            starts_at = None
            ends_at = None

        windows = [
            {
                "id": row["id"],
                "startsAt": self._iso(row["starts_at"]),
                "endsAt": self._iso(row["ends_at"]),
                "message": row["message"],
                "status": (
                    "active"
                    if row["starts_at"] <= current < row["ends_at"]
                    else "scheduled"
                ),
            }
            for row in rows
        ]
        return {
            "active": active,
            "message": message,
            "source": source,
            "startsAt": starts_at,
            "endsAt": ends_at,
            "manualEnabled": manual_enabled,
            "manualMessage": manual_message,
            "windows": windows,
        }

    @staticmethod
    def _clean_message(message: str | None) -> str:
        if message is not None and not isinstance(message, str):
            raise ValueError("Maintenance message must be text")
        if message is None or not message.strip():
            return DEFAULT_MAINTENANCE_MESSAGE
        clean_message = message.strip()
        if len(clean_message) > MAX_MAINTENANCE_MESSAGE_LENGTH:
            raise ValueError(
                "Maintenance message must be at most "
                f"{MAX_MAINTENANCE_MESSAGE_LENGTH} characters"
            )
        return clean_message

    @staticmethod
    def _timestamp(value: datetime, field: str) -> float:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError(f"{field} must include a timezone")
        return value.timestamp()

    @staticmethod
    def _iso(value: float) -> str:
        return datetime.fromtimestamp(value, timezone.utc).isoformat()
