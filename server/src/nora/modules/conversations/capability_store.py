import sqlite3
import time
import uuid
from contextlib import closing
from pathlib import Path

from nora.platform.config import DATABASE_PATH


DEFAULT_CAPABILITIES = (
    (
        "general-tabular-analysis",
        "Generic tabular analysis",
        "data-analysis",
        (
            "Use the registered source's persisted discovery/schema before analysis. "
            "Inspect a source's schema once when it is first indexed, then reuse the "
            "stored map; do not fetch full metadata for every question. Map the "
            "user's question to observed columns, validate date and amount "
            "semantics, distinguish evidence from hypotheses, and report data gaps. "
            "Never treat a reusable playbook as permission to access an unregistered "
            "source or to send a notification."
        ),
    ),
    (
        "payroll-test-review",
        "Payroll and overtime test review",
        "puantaj",
        (
            "Use only when an active registered source belongs to the Puantaj unit. "
            "Treat test sources as test data, not production. Inspect headers and "
            "date ranges from the persisted discovery map first; if that map is "
            "missing, state that explicit discovery/refresh is needed rather than "
            "starting a metadata scan during routine analysis. Then look for "
            "unusually long consecutive work or "
            "overtime sequences, including patterns around ten consecutive days "
            "and days with four or more overtime hours when those fields exist. "
            "Describe these as review candidates unless a formal company rule is "
            "provided. State the calculation and evidence, avoid conclusions about "
            "employee intent, and do not email anyone unless the user or an approved "
            "notification workflow explicitly requests it."
        ),
    ),
    (
        "attendance-date-header-analysis",
        "Attendance date-header and latest-date analysis",
        "puantaj",
        (
            "For attendance questions, distinguish a row-oriented PUANTAJ activity "
            "tab from the employee attendance matrix. In the administrator's "
            "workbook, IdariKadro and Mesai_Puantaj share the attendance-matrix "
            "layout: row 1 contains headers, rows 2 onward contain employee and "
            "attendance data, and date headers begin in column M (13); PUANTAJ is "
            "a separate row-oriented table. Resolve the registered workbook and "
            "tab through the local discovery catalog; reuse the persisted mapping "
            "instead of fetching full metadata on every question. Do not transfer "
            "this mapping to a different source without evidence. If the mapping is "
            "missing, do not fetch metadata during normal analysis; state that the "
            "source needs explicit discovery/refresh. For a latest-date question "
            "never infer the "
            "maximum from sample rows or row order. Use the locally persisted "
            "matrixLayout, or the administrator-confirmed matrix layout above, "
            "without making a metadata tool call; pass its dateHeaderStartColumn to "
            "sheet_get_date_summary with mode=date_headers, headerRow=1 and "
            "dataStartRow=2. Report the latest date header separately from the "
            "latest date column containing data; flag future headers and "
            "single-cell latest columns as caveats. The tool returns aggregate "
            "counts only; never request employee row values for a maximum-date "
            "query. If the only matching registered source is explicitly marked "
            "test/template, state that scope and do not call it production data."
        ),
    ),
)


class AgentCapabilityStore:
    def __init__(self, db_path: Path | str | None = None):
        self.db_path = Path(db_path) if db_path else DATABASE_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS agent_capabilities (
                        id TEXT PRIMARY KEY,
                        title TEXT NOT NULL,
                        domain TEXT NOT NULL,
                        instructions TEXT NOT NULL,
                        status TEXT NOT NULL
                            CHECK(status IN ('PROPOSED', 'ACTIVE', 'DISABLED')),
                        source TEXT NOT NULL,
                        created_at REAL NOT NULL,
                        updated_at REAL NOT NULL
                    )
                    """
                )
                now = time.time()
                connection.executemany(
                    """
                    INSERT INTO agent_capabilities (
                        id, title, domain, instructions, status, source,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, 'ACTIVE', 'built-in', ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        title = excluded.title,
                        domain = excluded.domain,
                        instructions = excluded.instructions,
                        updated_at = excluded.updated_at
                    WHERE agent_capabilities.source = 'built-in'
                        AND (
                            agent_capabilities.title != excluded.title
                            OR agent_capabilities.domain != excluded.domain
                            OR agent_capabilities.instructions != excluded.instructions
                        )
                    """,
                    (
                        (*capability, now, now)
                        for capability in DEFAULT_CAPABILITIES
                    ),
                )

    @staticmethod
    def _text(value: str, label: str, limit: int) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{label} boş olamaz")
        clean = value.strip()
        if len(clean) > limit:
            raise ValueError(f"{label} {limit} karakteri aşamaz")
        return clean

    def propose(
        self,
        title: str,
        domain: str,
        instructions: str,
        *,
        source: str = "agent",
    ) -> dict:
        return self._create(
            title,
            domain,
            instructions,
            status="PROPOSED",
            source=source,
        )

    def create_active(
        self,
        title: str,
        domain: str,
        instructions: str,
        *,
        source: str = "admin",
    ) -> dict:
        return self._create(
            title,
            domain,
            instructions,
            status="ACTIVE",
            source=source,
        )

    def _create(
        self,
        title: str,
        domain: str,
        instructions: str,
        *,
        status: str,
        source: str,
    ) -> dict:
        clean_title = self._text(title, "Yetkinlik başlığı", 200)
        clean_domain = self._text(domain, "Alan", 100)
        clean_instructions = self._text(instructions, "Yetkinlik yönergesi", 4000)
        clean_source = self._text(source, "Kaynak", 40)
        capability_id = uuid.uuid4().hex
        now = time.time()
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            with connection:
                connection.execute(
                    """
                    INSERT INTO agent_capabilities (
                        id, title, domain, instructions, status, source,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        capability_id,
                        clean_title,
                        clean_domain,
                        clean_instructions,
                        status,
                        clean_source,
                        now,
                        now,
                    ),
                )
                row = connection.execute(
                    "SELECT * FROM agent_capabilities WHERE id = ?",
                    (capability_id,),
                ).fetchone()
        return self._from_row(row)

    def list_capabilities(
        self,
        *,
        status: str | None = None,
        limit: int = 50,
    ) -> list[dict]:
        bounded_limit = max(1, min(int(limit), 100))
        clean_status = status.upper() if status else None
        if clean_status not in {None, "PROPOSED", "ACTIVE", "DISABLED"}:
            raise ValueError("Geçersiz yetkinlik durumu")
        query = "SELECT * FROM agent_capabilities"
        params: list[object] = []
        if clean_status:
            query += " WHERE status = ?"
            params.append(clean_status)
        query += " ORDER BY created_at DESC, id LIMIT ?"
        params.append(bounded_limit)
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(query, params).fetchall()
        return [self._from_row(row) for row in rows]

    def set_status(self, capability_id: str, status: str) -> dict | None:
        if status not in {"ACTIVE", "DISABLED"}:
            raise ValueError("Yetkinlik durumu ACTIVE veya DISABLED olmalıdır")
        if not isinstance(capability_id, str) or not capability_id.strip():
            raise ValueError("Yetkinlik kimliği gereklidir")
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            with connection:
                connection.execute(
                    """
                    UPDATE agent_capabilities
                    SET status = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (status, time.time(), capability_id.strip()),
                )
                row = connection.execute(
                    "SELECT * FROM agent_capabilities WHERE id = ?",
                    (capability_id.strip(),),
                ).fetchone()
        return self._from_row(row) if row else None

    def activate_admin_feedback_proposals(self) -> int:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                cursor = connection.execute(
                    """
                    UPDATE agent_capabilities
                    SET status = 'ACTIVE', updated_at = ?
                    WHERE status = 'PROPOSED' AND source = 'admin-feedback'
                    """,
                    (time.time(),),
                )
        return cursor.rowcount

    @staticmethod
    def _from_row(row: sqlite3.Row) -> dict:
        return {
            "id": row["id"],
            "title": row["title"],
            "domain": row["domain"],
            "instructions": row["instructions"],
            "status": row["status"],
            "source": row["source"],
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
        }
