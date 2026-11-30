import json
import re
import sqlite3
import time
import uuid
from contextlib import closing
from pathlib import Path

from nora.platform.config import DATABASE_PATH, PROJECT_ROOT


ROOT = PROJECT_ROOT
DEFAULT_ADMIN_REGISTRY_DB = DATABASE_PATH
SHEET_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{20,128}$")


class AdminRegistryStore:
    def __init__(self, db_path: Path | str | None = None):
        self.db_path = Path(db_path) if db_path else DEFAULT_ADMIN_REGISTRY_DB
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS assigned_plans (
                        id TEXT PRIMARY KEY,
                        title TEXT NOT NULL,
                        rationale TEXT NOT NULL,
                        bounded_scope TEXT NOT NULL,
                        acceptance_criteria TEXT NOT NULL,
                        status TEXT NOT NULL DEFAULT 'OPEN'
                            CHECK(status IN ('OPEN', 'DONE')),
                        created_at REAL NOT NULL,
                        updated_at REAL NOT NULL
                    )
                    """
                )
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS spreadsheet_sources (
                        spreadsheet_id TEXT PRIMARY KEY,
                        display_name TEXT NOT NULL,
                        description TEXT NOT NULL,
                        created_at REAL NOT NULL,
                        updated_at REAL NOT NULL
                    )
                    """
                )

    @staticmethod
    def _bounded_text(value: str, label: str, limit: int) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{label} boş olamaz")
        result = value.strip()
        if len(result) > limit:
            raise ValueError(f"{label} {limit} karakteri aşamaz")
        return result

    def assign_plan(
        self,
        title: str,
        rationale: str,
        bounded_scope: str,
        acceptance_criteria: list[str],
    ) -> dict:
        clean_title = self._bounded_text(title, "Plan başlığı", 200)
        clean_rationale = self._bounded_text(rationale, "Amaç", 1000)
        clean_scope = self._bounded_text(bounded_scope, "Kapsam", 3000)
        if (
            not isinstance(acceptance_criteria, list)
            or not 1 <= len(acceptance_criteria) <= 10
        ):
            raise ValueError("1 ile 10 arasında kabul ölçütü gereklidir")
        criteria = [
            self._bounded_text(item, "Kabul ölçütü", 300)
            for item in acceptance_criteria
        ]
        plan_id = uuid.uuid4().hex
        now = time.time()
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            with connection:
                connection.execute(
                    """
                    INSERT INTO assigned_plans (
                        id, title, rationale, bounded_scope,
                        acceptance_criteria, status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, 'OPEN', ?, ?)
                    """,
                    (
                        plan_id,
                        clean_title,
                        clean_rationale,
                        clean_scope,
                        json.dumps(criteria, ensure_ascii=False),
                        now,
                        now,
                    ),
                )
                row = connection.execute(
                    "SELECT * FROM assigned_plans WHERE id = ?",
                    (plan_id,),
                ).fetchone()
        return self._plan_from_row(row)

    def list_plans(self, limit: int = 20) -> list[dict]:
        bounded_limit = max(1, min(int(limit), 50))
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                """
                SELECT * FROM assigned_plans
                ORDER BY created_at DESC, id DESC
                LIMIT ?
                """,
                (bounded_limit,),
            ).fetchall()
        return [self._plan_from_row(row) for row in rows]

    def open_plans(self, limit: int = 5) -> list[dict]:
        bounded_limit = max(1, min(int(limit), 10))
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                """
                SELECT * FROM assigned_plans
                WHERE status = 'OPEN'
                ORDER BY created_at DESC, id DESC
                LIMIT ?
                """,
                (bounded_limit,),
            ).fetchall()
        return [self._plan_from_row(row) for row in rows]

    def complete_plan(self, plan_id: str) -> dict | None:
        if not isinstance(plan_id, str) or not plan_id.strip():
            raise ValueError("Plan kimliği gereklidir")
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            with connection:
                connection.execute(
                    """
                    UPDATE assigned_plans
                    SET status = 'DONE', updated_at = ?
                    WHERE id = ?
                    """,
                    (time.time(), plan_id),
                )
                row = connection.execute(
                    "SELECT * FROM assigned_plans WHERE id = ?",
                    (plan_id,),
                ).fetchone()
        return self._plan_from_row(row) if row else None

    def register_sheet(
        self,
        spreadsheet_id: str,
        display_name: str,
        description: str,
    ) -> dict:
        if not isinstance(spreadsheet_id, str) or not SHEET_ID_PATTERN.fullmatch(
            spreadsheet_id.strip()
        ):
            raise ValueError("Geçerli bir Google Spreadsheet ID gereklidir")
        clean_id = spreadsheet_id.strip()
        clean_name = self._bounded_text(display_name, "Tablo adı", 500)
        clean_description = self._bounded_text(description, "Tablo amacı", 2000)
        now = time.time()
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            with connection:
                connection.execute(
                    """
                    INSERT INTO spreadsheet_sources (
                        spreadsheet_id, display_name, description,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(spreadsheet_id) DO UPDATE SET
                        display_name = excluded.display_name,
                        description = excluded.description,
                        updated_at = excluded.updated_at
                    """,
                    (clean_id, clean_name, clean_description, now, now),
                )
                row = connection.execute(
                    "SELECT * FROM spreadsheet_sources WHERE spreadsheet_id = ?",
                    (clean_id,),
                ).fetchone()
        return self._sheet_from_row(row)

    def list_sheets(
        self,
        limit: int = 50,
        *,
        newest_first: bool = False,
    ) -> list[dict]:
        bounded_limit = max(1, min(int(limit), 100))
        ordering = (
            "created_at DESC, spreadsheet_id"
            if newest_first
            else "display_name COLLATE NOCASE, spreadsheet_id"
        )
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                f"""
                SELECT spreadsheet_id, display_name, description, created_at, updated_at
                FROM spreadsheet_sources
                ORDER BY {ordering}
                LIMIT ?
                """,
                (bounded_limit,),
            ).fetchall()
        return [self._sheet_from_row(row) for row in rows]

    def get_sheet(self, spreadsheet_id: str) -> dict | None:
        if not isinstance(spreadsheet_id, str):
            return None
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute(
                """
                SELECT spreadsheet_id, display_name, description, created_at, updated_at
                FROM spreadsheet_sources
                WHERE spreadsheet_id = ?
                """,
                (spreadsheet_id.strip(),),
            ).fetchone()
        return self._sheet_from_row(row) if row else None

    def remove_sheet(self, spreadsheet_id: str) -> bool:
        if not isinstance(spreadsheet_id, str) or not spreadsheet_id.strip():
            raise ValueError("Spreadsheet ID gereklidir")
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                cursor = connection.execute(
                    "DELETE FROM spreadsheet_sources WHERE spreadsheet_id = ?",
                    (spreadsheet_id.strip(),),
                )
        return cursor.rowcount > 0

    @staticmethod
    def _plan_from_row(row: sqlite3.Row) -> dict:
        return {
            "id": row["id"],
            "title": row["title"],
            "rationale": row["rationale"],
            "boundedScope": row["bounded_scope"],
            "acceptanceCriteria": json.loads(row["acceptance_criteria"]),
            "status": row["status"],
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
        }

    @staticmethod
    def _sheet_from_row(row: sqlite3.Row) -> dict:
        return {
            "spreadsheetId": row["spreadsheet_id"],
            "displayName": row["display_name"],
            "description": row["description"],
            "accessScope": "admin_only",
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
        }
