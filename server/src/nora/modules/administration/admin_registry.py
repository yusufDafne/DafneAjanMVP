import json
import re
import sqlite3
import time
import unicodedata
import uuid
from contextlib import closing
from pathlib import Path

from nora.platform.config import DATABASE_PATH, PROJECT_ROOT


ROOT = PROJECT_ROOT
DEFAULT_ADMIN_REGISTRY_DB = DATABASE_PATH
SHEET_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{20,128}$")


def _normalize_search_text(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value).casefold().replace("ı", "i")
    return "".join(char for char in decomposed if not unicodedata.combining(char))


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
                        business_unit TEXT NOT NULL DEFAULT '',
                        created_at REAL NOT NULL,
                        updated_at REAL NOT NULL
                    )
                    """
                )
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS spreadsheet_access_history (
                        spreadsheet_id TEXT PRIMARY KEY,
                        display_name TEXT NOT NULL,
                        description TEXT NOT NULL,
                        business_unit TEXT NOT NULL DEFAULT '',
                        owner_name TEXT,
                        owner_email TEXT,
                        active INTEGER NOT NULL DEFAULT 1,
                        first_granted_at REAL NOT NULL,
                        last_granted_at REAL NOT NULL,
                        last_access_at REAL,
                        revoked_at REAL,
                        revoke_reason TEXT
                    )
                    """
                )
                for table, column in (
                    ("spreadsheet_sources", "business_unit"),
                    ("spreadsheet_access_history", "business_unit"),
                ):
                    columns = {
                        row[1]
                        for row in connection.execute(
                            f"PRAGMA table_info({table})"
                        ).fetchall()
                    }
                    if column not in columns:
                        connection.execute(
                            f"ALTER TABLE {table} ADD COLUMN {column} "
                            "TEXT NOT NULL DEFAULT ''"
                        )
                connection.execute(
                    """
                    INSERT OR IGNORE INTO spreadsheet_access_history (
                        spreadsheet_id, display_name, description, business_unit,
                        active, first_granted_at, last_granted_at, last_access_at
                    )
                    SELECT
                        spreadsheet_id, display_name, description, business_unit,
                        1, created_at, updated_at, NULL
                    FROM spreadsheet_sources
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
        *,
        business_unit: str | None = None,
        owner_name: str | None = None,
        owner_email: str | None = None,
    ) -> dict:
        if not isinstance(spreadsheet_id, str) or not SHEET_ID_PATTERN.fullmatch(
            spreadsheet_id.strip()
        ):
            raise ValueError("Geçerli bir Google Spreadsheet ID gereklidir")
        clean_id = spreadsheet_id.strip()
        clean_name = self._bounded_text(display_name, "Tablo adı", 500)
        clean_description = self._bounded_text(description, "Tablo amacı", 2000)
        clean_business_unit = (
            business_unit.strip()[:120]
            if isinstance(business_unit, str) and business_unit.strip()
            else ""
        )
        now = time.time()
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            with connection:
                connection.execute(
                    """
                    INSERT INTO spreadsheet_sources (
                        spreadsheet_id, display_name, description, business_unit,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(spreadsheet_id) DO UPDATE SET
                        display_name = excluded.display_name,
                        description = excluded.description,
                        business_unit = CASE
                            WHEN excluded.business_unit != ''
                            THEN excluded.business_unit
                            ELSE spreadsheet_sources.business_unit
                        END,
                        updated_at = excluded.updated_at
                    """,
                    (
                        clean_id,
                        clean_name,
                        clean_description,
                        clean_business_unit,
                        now,
                        now,
                    ),
                )
                clean_owner_name = (
                    owner_name.strip()[:120]
                    if isinstance(owner_name, str) and owner_name.strip()
                    else None
                )
                clean_owner_email = (
                    owner_email.strip().lower()[:320]
                    if isinstance(owner_email, str) and owner_email.strip()
                    else None
                )
                connection.execute(
                    """
                    INSERT INTO spreadsheet_access_history (
                        spreadsheet_id, display_name, description, business_unit,
                        owner_name, owner_email, active,
                        first_granted_at, last_granted_at, last_access_at,
                        revoked_at, revoke_reason
                    ) VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, ?, NULL, NULL)
                    ON CONFLICT(spreadsheet_id) DO UPDATE SET
                        display_name = excluded.display_name,
                        description = excluded.description,
                        business_unit = CASE
                            WHEN excluded.business_unit != ''
                            THEN excluded.business_unit
                            ELSE spreadsheet_access_history.business_unit
                        END,
                        owner_name = COALESCE(excluded.owner_name, spreadsheet_access_history.owner_name),
                        owner_email = COALESCE(excluded.owner_email, spreadsheet_access_history.owner_email),
                        active = 1,
                        last_granted_at = excluded.last_granted_at,
                        revoked_at = NULL,
                        revoke_reason = NULL
                    """,
                    (
                        clean_id,
                        clean_name,
                        clean_description,
                        clean_business_unit,
                        clean_owner_name,
                        clean_owner_email,
                        now,
                        now,
                        now,
                    ),
                )
                row = connection.execute(
                    """
                    SELECT spreadsheet_id, display_name, description, business_unit,
                        created_at, updated_at
                    FROM spreadsheet_sources WHERE spreadsheet_id = ?
                    """,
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
                SELECT spreadsheet_id, display_name, description, business_unit,
                    created_at, updated_at
                FROM spreadsheet_sources
                ORDER BY {ordering}
                LIMIT ?
                """,
                (bounded_limit,),
            ).fetchall()
        return [self._sheet_from_row(row) for row in rows]

    def count_sheets(self) -> int:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            row = connection.execute(
                "SELECT COUNT(*) FROM spreadsheet_sources"
            ).fetchone()
        return int(row[0])

    def search_sheets(self, query: str, limit: int = 20) -> list[dict]:
        if not isinstance(query, str) or not query.strip():
            raise ValueError("Kaynak araması için bir sorgu gereklidir")
        if isinstance(limit, bool) or not isinstance(limit, int):
            raise ValueError("Kaynak arama limiti tam sayı olmalıdır")
        clean_query = query.strip()
        if len(clean_query) > 160:
            raise ValueError("Kaynak arama sorgusu 160 karakteri aşamaz")
        terms = [
            _normalize_search_text(term)
            for term in re.findall(r"[\w-]+", clean_query, flags=re.UNICODE)[:8]
        ]
        if not terms:
            raise ValueError("Kaynak arama sorgusu geçerli terim içermelidir")
        conditions = []
        params: list[str | int] = []
        for term in terms:
            conditions.append(
                """
                (instr(normalize_search_text(display_name), ?) > 0
                    OR instr(normalize_search_text(description), ?) > 0
                    OR instr(normalize_search_text(business_unit), ?) > 0)
                """
            )
            params.extend((term, term, term))
        params.append(max(1, min(limit, 50)))
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.create_function(
                "normalize_search_text",
                1,
                _normalize_search_text,
            )
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                f"""
                SELECT spreadsheet_id, display_name, description,
                    business_unit, created_at, updated_at
                FROM spreadsheet_sources
                WHERE {" AND ".join(conditions)}
                ORDER BY display_name COLLATE NOCASE, spreadsheet_id
                LIMIT ?
                """,
                params,
            ).fetchall()
        return [self._sheet_from_row(row) for row in rows]

    def get_sheet(self, spreadsheet_id: str) -> dict | None:
        if not isinstance(spreadsheet_id, str):
            return None
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute(
                """
                SELECT spreadsheet_id, display_name, description, business_unit,
                    created_at, updated_at
                FROM spreadsheet_sources
                WHERE spreadsheet_id = ?
                """,
                (spreadsheet_id.strip(),),
            ).fetchone()
        return self._sheet_from_row(row) if row else None

    def remove_sheet(self, spreadsheet_id: str) -> bool:
        if not isinstance(spreadsheet_id, str) or not spreadsheet_id.strip():
            raise ValueError("Spreadsheet ID gereklidir")
        clean_id = spreadsheet_id.strip()
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                cursor = connection.execute(
                    "DELETE FROM spreadsheet_sources WHERE spreadsheet_id = ?",
                    (clean_id,),
                )
                if cursor.rowcount > 0:
                    connection.execute(
                        """
                        UPDATE spreadsheet_access_history
                        SET active = 0,
                            revoked_at = ?,
                            revoke_reason = 'admin_explicit'
                        WHERE spreadsheet_id = ?
                        """,
                        (time.time(), clean_id),
                    )
        return cursor.rowcount > 0

    def resolve_sheet(self, identifier: str) -> dict | None:
        if not isinstance(identifier, str) or not identifier.strip():
            return None
        raw = identifier.strip()
        exact = self.get_sheet(raw)
        if exact:
            return exact
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                """
                SELECT spreadsheet_id, display_name, description, business_unit,
                    created_at, updated_at
                FROM spreadsheet_sources
                WHERE display_name COLLATE NOCASE = ?
                """,
                (raw,),
            ).fetchall()
        if len(rows) == 1:
            return self._sheet_from_row(rows[0])
        return None

    def check_sheet_access(self, spreadsheet_id: str) -> dict:
        registered = self.get_sheet(spreadsheet_id)
        if registered:
            now = time.time()
            with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
                with connection:
                    connection.execute(
                        """
                        UPDATE spreadsheet_access_history
                        SET active = 1,
                            last_access_at = ?,
                            revoked_at = NULL,
                            revoke_reason = NULL
                        WHERE spreadsheet_id = ?
                        """,
                        (now, spreadsheet_id.strip()),
                    )
            return {"status": "granted", "sheet": registered}

        clean_id = spreadsheet_id.strip() if isinstance(spreadsheet_id, str) else ""
        if not clean_id:
            return {"status": "unregistered"}
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute(
                """
                SELECT * FROM spreadsheet_access_history
                WHERE spreadsheet_id = ? AND active = 1
                """,
                (clean_id,),
            ).fetchone()
        if not row:
            return {"status": "unregistered"}
        now = time.time()
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                connection.execute(
                    """
                    UPDATE spreadsheet_access_history
                    SET active = 0,
                        revoked_at = COALESCE(revoked_at, ?),
                        revoke_reason = 'detected_missing_or_direct_delete'
                    WHERE spreadsheet_id = ? AND active = 1
                    """,
                    (now, clean_id),
                )
        return {
            "status": "revoked",
            "sheet": {
                "spreadsheetId": row["spreadsheet_id"],
                "displayName": row["display_name"],
                "description": row["description"],
                "ownerName": row["owner_name"],
                "ownerEmail": row["owner_email"],
            },
        }

    def revoked_sheets(self, limit: int = 10) -> list[dict]:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                """
                SELECT * FROM spreadsheet_access_history
                WHERE active = 0
                ORDER BY COALESCE(revoked_at, 0) DESC
                LIMIT ?
                """,
                (max(1, min(int(limit), 50)),),
            ).fetchall()
        return [
            {
                "spreadsheetId": row["spreadsheet_id"],
                "displayName": row["display_name"],
                "description": row["description"],
                "ownerName": row["owner_name"],
                "ownerEmail": row["owner_email"],
                "revokedAt": row["revoked_at"],
                "revokeReason": row["revoke_reason"],
            }
            for row in rows
        ]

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
            "businessUnit": row["business_unit"],
            "accessScope": "all_users",
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
        }
