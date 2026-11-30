import ipaddress
import sqlite3
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path

from nora.platform.config import DATABASE_PATH, PROJECT_ROOT


ROOT = PROJECT_ROOT
DEFAULT_CLIENT_USAGE_DB = DATABASE_PATH


class ClientUsageStore:
    def __init__(self, db_path: Path | str | None = None):
        self.db_path = Path(db_path) if db_path else DEFAULT_CLIENT_USAGE_DB
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS client_usage (
                        client_ip TEXT PRIMARY KEY,
                        request_count INTEGER NOT NULL DEFAULT 0,
                        input_chars INTEGER NOT NULL DEFAULT 0,
                        output_chars INTEGER NOT NULL DEFAULT 0,
                        last_seen REAL NOT NULL
                    )
                    """
                )

    def record(
        self,
        client_ip: str | None,
        input_chars: int,
        output_chars: int,
        now: float | None = None,
    ) -> None:
        if client_ip is None:
            return
        address = ipaddress.ip_address(client_ip)
        if address.version == 6 and address.ipv4_mapped is not None:
            address = address.ipv4_mapped
        incoming = max(0, int(input_chars))
        outgoing = max(0, int(output_chars))
        timestamp = time.time() if now is None else float(now)
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                connection.execute(
                    """
                    INSERT INTO client_usage
                        (client_ip, request_count, input_chars, output_chars, last_seen)
                    VALUES (?, 1, ?, ?, ?)
                    ON CONFLICT(client_ip) DO UPDATE SET
                        request_count = client_usage.request_count + 1,
                        input_chars = client_usage.input_chars + excluded.input_chars,
                        output_chars = client_usage.output_chars + excluded.output_chars,
                        last_seen = MAX(client_usage.last_seen, excluded.last_seen)
                    """,
                    (str(address), incoming, outgoing, timestamp),
                )

    def summary(self, limit: int | None = 10) -> dict[str, list[dict]]:
        bounded_limit = None if limit is None else max(1, min(int(limit), 50))
        limit_clause = "" if bounded_limit is None else " LIMIT ?"
        query_parameters = () if bounded_limit is None else (bounded_limit,)
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            recent = connection.execute(
                f"""
                SELECT client_ip, request_count, input_chars, output_chars, last_seen
                FROM client_usage
                ORDER BY last_seen DESC{limit_clause}
                """,
                query_parameters,
            ).fetchall()
            frequent = connection.execute(
                f"""
                SELECT client_ip, request_count, input_chars, output_chars, last_seen
                FROM client_usage
                ORDER BY request_count DESC, last_seen DESC{limit_clause}
                """,
                query_parameters,
            ).fetchall()
        return {
            "recent": [self._format(row) for row in recent],
            "mostActive": [self._format(row) for row in frequent],
            "retention": "cumulative chat counts and character totals; no message text",
        }

    @staticmethod
    def _format(row: sqlite3.Row) -> dict:
        input_chars = int(row["input_chars"])
        output_chars = int(row["output_chars"])
        return {
            "ip": row["client_ip"],
            "requestCount": int(row["request_count"]),
            "inputChars": input_chars,
            "outputChars": output_chars,
            "approxTokensFromChars": (input_chars + output_chars + 3) // 4,
            "lastSeen": datetime.fromtimestamp(row["last_seen"]).astimezone().isoformat(),
        }
