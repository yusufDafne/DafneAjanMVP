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
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS spreadsheet_source_inventory (
                        spreadsheet_id TEXT PRIMARY KEY,
                        tabs_json TEXT NOT NULL,
                        refreshed_at REAL NOT NULL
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

    def update_sheet_info(
        self,
        spreadsheet_id: str,
        description: str,
        business_unit: str = "",
        owner_name: str = "",
        owner_email: str = "",
    ) -> None:
        """Elle girilen tablo bilgilerini tek yerden günceller ve keşfi öne alır."""
        sid = spreadsheet_id.strip()
        clean_description = self._bounded_text(description, "Tablo amacı", 2000)
        clean = [
            (value or "").strip()[:limit]
            for value, limit in (
                (business_unit, 120), (owner_name, 120), (owner_email.lower(), 320),
            )
        ]
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                updated = connection.execute(
                    "UPDATE spreadsheet_sources SET description = ?, business_unit = ?, "
                    "updated_at = ? WHERE spreadsheet_id = ?",
                    (clean_description, clean[0], time.time(), sid),
                ).rowcount
                if not updated:
                    raise ValueError("Kayıtlı tablo bulunamadı")
                connection.execute(
                    "UPDATE spreadsheet_access_history SET description = ?, "
                    "business_unit = ?, owner_name = ?, owner_email = ? "
                    "WHERE spreadsheet_id = ?",
                    (clean_description, clean[0], clean[1] or None, clean[2] or None, sid),
                )
        self.mark_source_dirty(sid)

    def mark_source_dirty(self, spreadsheet_id: str) -> None:
        """Bilgi/not değişince kaynağı bir sonraki keşifte öne al (bağlam yeniden yazılır)."""
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                try:
                    connection.execute(
                        "UPDATE sheet_discovery_state SET next_scan_at = 0 "
                        "WHERE spreadsheet_id = ?",
                        (spreadsheet_id.strip(),),
                    )
                except sqlite3.OperationalError:
                    pass  # keşif tablosu henüz yok: kaynak zaten ilk turda taranır

    def sheet_owner(self, spreadsheet_id: str) -> dict:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            row = connection.execute(
                "SELECT owner_name, owner_email FROM spreadsheet_access_history "
                "WHERE spreadsheet_id = ?",
                (spreadsheet_id,),
            ).fetchone()
        return {"ownerName": row[0] or "", "ownerEmail": row[1] or ""} if row else {
            "ownerName": "", "ownerEmail": ""}

    def register_sheet(
        self,
        spreadsheet_id: str,
        display_name: str,
        description: str,
        *,
        business_unit: str | None = None,
        owner_name: str | None = None,
        owner_email: str | None = None,
        tabs: list[dict] | None = None,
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
        clean_tabs = self._clean_sheet_tabs(tabs) if tabs is not None else None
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
                if clean_tabs is not None:
                    connection.execute(
                        """
                        INSERT INTO spreadsheet_source_inventory (
                            spreadsheet_id, tabs_json, refreshed_at
                        ) VALUES (?, ?, ?)
                        ON CONFLICT(spreadsheet_id) DO UPDATE SET
                            tabs_json = excluded.tabs_json,
                            refreshed_at = excluded.refreshed_at
                        """,
                        (
                            clean_id,
                            json.dumps(clean_tabs, ensure_ascii=False),
                            now,
                        ),
                    )
        return self._sheet_from_row(row)

    @classmethod
    def _clean_sheet_tabs(cls, tabs: list[dict]) -> list[dict]:
        if not isinstance(tabs, list) or len(tabs) > 500:
            raise ValueError("Sekme metadata listesi geçersiz veya çok büyük")
        clean_tabs = []
        seen_names = set()
        for tab in tabs:
            if not isinstance(tab, dict):
                raise ValueError("Sekme metadata öğesi nesne olmalıdır")
            cls._bounded_text(tab.get("name"), "Sekme adı", 200)
            # Kırpılmaz: GAS getSheetByName tam ad ister ("29.08.2026 " gibi sondaki boşluk dahil).
            name = tab["name"]
            normalized_name = _normalize_search_text(name)
            if normalized_name in seen_names:
                raise ValueError("Sekme adları yinelenemez")
            seen_names.add(normalized_name)
            rows = tab.get("rows")
            columns = tab.get("columns")
            if (
                isinstance(rows, bool)
                or not isinstance(rows, int)
                or rows < 1
                or isinstance(columns, bool)
                or not isinstance(columns, int)
                or columns < 1
            ):
                raise ValueError("Sekme satır ve sütun boyutları geçersiz")
            clean_tabs.append({
                "name": name,
                "rows": rows,
                "columns": columns,
            })
            if "headers" in tab:
                headers = tab["headers"]
                if not isinstance(headers, list) or len(headers) > 100:
                    raise ValueError("Sekme başlıkları geçersiz veya çok büyük")
                clean_headers = []
                for header in headers:
                    if not isinstance(header, str):
                        raise ValueError("Sekme başlıkları metin olmalıdır")
                    clean_headers.append(header.strip()[:200])
                clean_tabs[-1]["headers"] = clean_headers
            if "headersTruncated" in tab:
                headers_truncated = tab["headersTruncated"]
                if not isinstance(headers_truncated, bool):
                    raise ValueError("headersTruncated geçersiz")
                clean_tabs[-1]["headersTruncated"] = headers_truncated
            matrix_layout = tab.get("matrixLayout")
            if matrix_layout is not None:
                if not isinstance(matrix_layout, dict):
                    raise ValueError("matrixLayout geçersiz")
                clean_layout = {
                    "kind": cls._bounded_text(
                        matrix_layout.get("kind"),
                        "Matris düzeni",
                        80,
                    )
                }
                for field in (
                    "headerRow",
                    "dataStartRow",
                    "dateHeaderStartColumn",
                    "employeeDataRows",
                ):
                    if field not in matrix_layout:
                        continue
                    value = matrix_layout[field]
                    minimum = 0 if field == "employeeDataRows" else 1
                    if (
                        value is not None
                        and (
                            isinstance(value, bool)
                            or not isinstance(value, int)
                            or value < minimum
                        )
                    ):
                        raise ValueError(f"matrixLayout.{field} geçersiz")
                    clean_layout[field] = value
                if "dateHeaderStartColumnLetter" in matrix_layout:
                    value = matrix_layout["dateHeaderStartColumnLetter"]
                    if value is not None:
                        value = cls._bounded_text(
                            value,
                            "Tarih kolonu harfi",
                            10,
                        )
                    clean_layout["dateHeaderStartColumnLetter"] = value
                if "headersContainOnlyStaticColumns" in matrix_layout:
                    value = matrix_layout["headersContainOnlyStaticColumns"]
                    if not isinstance(value, bool):
                        raise ValueError(
                            "matrixLayout.headersContainOnlyStaticColumns geçersiz"
                        )
                    clean_layout["headersContainOnlyStaticColumns"] = value
                clean_tabs[-1]["matrixLayout"] = clean_layout
            sheet_id = tab.get("sheetId")
            if sheet_id is not None:
                clean_sheet_id = cls._bounded_text(
                    sheet_id,
                    "Sekme kimliği",
                    100,
                )
                clean_tabs[-1]["sheetId"] = clean_sheet_id
            for field in ("dataRows", "dataColumns"):
                value = tab.get(field)
                if value is not None:
                    if (
                        isinstance(value, bool)
                        or not isinstance(value, int)
                        or value < 0
                    ):
                        raise ValueError(f"{field} geçersiz")
                    clean_tabs[-1][field] = value
            modified_at = tab.get("modifiedAt")
            if modified_at is not None:
                clean_modified_at = cls._bounded_text(
                    modified_at,
                    "Son değiştirilme zamanı",
                    80,
                )
                clean_tabs[-1]["modifiedAt"] = clean_modified_at
            imported = cls._clean_imported_from(tab.get("importedFrom"))
            if imported:
                clean_tabs[-1]["importedFrom"] = imported
        return clean_tabs

    @staticmethod
    def _clean_imported_from(value) -> dict | None:
        # GAS IMPORTRANGE tespiti en iyi çabadır: biçimi bozuksa sekme kaydı düşmez, alan atlanır.
        if not isinstance(value, dict):
            return None
        source_id, cell, range_ = (value.get(k) for k in ("sourceId", "cell", "range"))
        wrappers = value.get("wrappers")
        if not (
            isinstance(source_id, str)
            and re.fullmatch(r"(?:[A-Za-z0-9_-]{20,100})?", source_id)
            and isinstance(cell, str)
            and re.fullmatch(r"[A-Z]{1,3}\d{1,4}", cell)
            and isinstance(range_, str)
            and len(range_) <= 150
            and isinstance(value.get("filtered"), bool)
            and isinstance(wrappers, list)
            and len(wrappers) <= 7
            and all(isinstance(w, str) and re.fullmatch(r"[A-Z_]{1,20}", w) for w in wrappers)
        ):
            return None
        scope = value.get("scope")
        return {
            "cell": cell,
            "sourceId": source_id,
            "range": range_,
            "filtered": value["filtered"],
            "wrappers": wrappers,
            # whole_tab: sekme kopyadır; partial: yalnızca bazı sütunlar içe aktarılır.
            "scope": scope if scope in {"whole_tab", "partial", "unknown"} else "unknown",
        }

    def cache_sheet_metadata(
        self,
        spreadsheet_id: str,
        tabs: list[dict],
    ) -> dict:
        clean_id = spreadsheet_id.strip() if isinstance(spreadsheet_id, str) else ""
        if not self.get_sheet(clean_id):
            raise ValueError("Sekme metadata'sı yalnızca kayıtlı kaynakta saklanabilir")
        clean_tabs = self._clean_sheet_tabs(tabs)
        refreshed_at = time.time()
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                connection.execute(
                    """
                    INSERT INTO spreadsheet_source_inventory (
                        spreadsheet_id, tabs_json, refreshed_at
                    ) VALUES (?, ?, ?)
                    ON CONFLICT(spreadsheet_id) DO UPDATE SET
                        tabs_json = excluded.tabs_json,
                        refreshed_at = excluded.refreshed_at
                    """,
                    (
                        clean_id,
                        json.dumps(clean_tabs, ensure_ascii=False),
                        refreshed_at,
                    ),
                )
        return {
            "spreadsheetId": clean_id,
            "tabs": clean_tabs,
            "refreshedAt": refreshed_at,
        }

    def cached_sheet_metadata(self, spreadsheet_id: str) -> dict | None:
        if not isinstance(spreadsheet_id, str):
            return None
        clean_id = spreadsheet_id.strip()
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute(
                """
                SELECT tabs_json, refreshed_at
                FROM spreadsheet_source_inventory
                WHERE spreadsheet_id = ?
                """,
                (clean_id,),
            ).fetchone()
        if row is None:
            return None
        return {
            "spreadsheetId": clean_id,
            "tabs": json.loads(row["tabs_json"]),
            "refreshedAt": row["refreshed_at"],
        }

    def metadata_refresh_candidates(self, limit: int = 20) -> list[dict]:
        bounded_limit = max(1, min(int(limit), 100))
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                """
                SELECT source.spreadsheet_id, source.display_name,
                    source.description, source.business_unit,
                    source.created_at, source.updated_at
                FROM spreadsheet_sources AS source
                LEFT JOIN spreadsheet_source_inventory AS inventory
                    ON inventory.spreadsheet_id = source.spreadsheet_id
                ORDER BY COALESCE(inventory.refreshed_at, 0),
                    source.display_name COLLATE NOCASE
                LIMIT ?
                """,
                (bounded_limit,),
            ).fetchall()
        return [self._sheet_from_row(row) for row in rows]

    def list_sheets(
        self,
        limit: int = 50,
        *,
        newest_first: bool = False,
        offset: int = 0,
    ) -> list[dict]:
        bounded_limit = max(1, min(int(limit), 100))
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise ValueError("Kaynak listeleme konumu geçersiz")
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
                LIMIT ? OFFSET ?
                """,
                (bounded_limit, offset),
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
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                """
                SELECT source.spreadsheet_id, source.display_name,
                    source.description, source.business_unit,
                    source.created_at, source.updated_at,
                    inventory.tabs_json, inventory.refreshed_at
                FROM spreadsheet_sources AS source
                LEFT JOIN spreadsheet_source_inventory AS inventory
                    ON inventory.spreadsheet_id = source.spreadsheet_id
                """,
            ).fetchall()
            # Admin notları (açıklama gibi) aranabilir alandır; ağırlık puanı yok.
            hints: dict[str, list[tuple[str, str]]] = {}
            try:
                for subject, payload in connection.execute(
                    "SELECT subject_id, payload_json FROM knowledge_notes "
                    "WHERE kind = 'hint' AND origin = 'admin'"
                ):
                    data = json.loads(payload)
                    hints.setdefault(subject, []).append(
                        (str(data.get("text") or ""), str(data.get("tab") or ""))
                    )
            except sqlite3.OperationalError:
                pass  # not tablosu henüz yok
        ranked = []
        test_markers = {
            "test",
            "testing",
            "sablon",
            "template",
            "sample",
            "demo",
            "ornek",
            "simulasyon",
        }
        explicit_test_query = any(
            term in test_markers for term in terms
        )
        for row in rows:
            tabs = json.loads(row["tabs_json"]) if row["tabs_json"] else []
            fields = [
                row["display_name"],
                row["description"],
                row["business_unit"],
                *(text for text, _ in hints.get(row["spreadsheet_id"], [])),
                *(tab["name"] for tab in tabs),
                *(
                    header
                    for tab in tabs
                    for header in tab.get("headers", [])
                ),
            ]
            matched_terms = [
                term for term in terms
                if any(_term_matches(term, field) for field in fields)
            ]
            if not matched_terms:
                continue
            name_matches = sum(
                _term_matches(term, row["display_name"])
                for term in terms
            )
            tab_matches = sum(
                any(
                    _term_matches(term, field)
                    for tab in tabs
                    for field in (
                        tab["name"],
                        *tab.get("headers", []),
                    )
                )
                for term in terms
            )
            matching_tabs = [
                tab
                for tab in tabs
                if any(
                    _term_matches(term, field)
                    for term in terms
                    for field in (tab["name"], *tab.get("headers", []))
                )
            ]
            # Eşleşen bir sayfa notu, o sayfayı da ilgili sayfa yapar.
            noted_tab_names = {
                note_tab.casefold()
                for text, note_tab in hints.get(row["spreadsheet_id"], [])
                if note_tab and any(_term_matches(term, text) for term in terms)
            }
            matching_tabs = [
                tab for tab in tabs
                if tab in matching_tabs or tab["name"].casefold() in noted_tab_names
            ]
            matrix_tabs = (
                [
                    tab
                    for tab in tabs
                    if (
                        isinstance(tab.get("matrixLayout"), dict)
                        and tab["matrixLayout"].get("kind") == "attendance_matrix"
                    )
                ]
                if any(
                    _term_matches(term, row["business_unit"])
                    for term in terms
                )
                else []
            )
            relevant_by_name = {
                tab["name"].casefold(): tab
                for tab in (*matching_tabs, *matrix_tabs)
            }
            relevant_tabs = (
                list(relevant_by_name.values())[:10]
                if relevant_by_name
                else tabs[:5]
            )
            result = {
                **self._sheet_from_row(row),
                "tabs": relevant_tabs,
                "metadataRefreshedAt": row["refreshed_at"],
                "tabsTruncated": len(relevant_tabs) < len(tabs),
                "matchedTerms": matched_terms,
                "matchType": (
                    "all_terms"
                    if len(matched_terms) == len(terms)
                    else "partial"
                ),
            }
            ranked.append(
                (
                    len(matched_terms) != len(terms),
                    -len(matched_terms),
                    (
                        0
                        if explicit_test_query
                        or result["sourceKind"] != "test"
                        else 1
                    ),
                    -name_matches,
                    -tab_matches,
                    row["display_name"].casefold(),
                    result,
                )
            )
        ranked.sort(key=lambda item: item[:-1])
        return [
            item[-1]
            for item in ranked[:max(1, min(limit, 50))]
        ]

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
                        DELETE FROM spreadsheet_source_inventory
                        WHERE spreadsheet_id = ?
                        """,
                        (clean_id,),
                    )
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
                connection.row_factory = sqlite3.Row
                owner = connection.execute(
                    """
                    SELECT owner_name, owner_email
                    FROM spreadsheet_access_history
                    WHERE spreadsheet_id = ?
                    """,
                    (spreadsheet_id.strip(),),
                ).fetchone()
            if owner:
                registered["ownerName"] = owner["owner_name"]
                registered["ownerEmail"] = owner["owner_email"]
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

    def detect_removed_sheets(self, limit: int = 50) -> list[dict]:
        bounded_limit = max(1, min(int(limit), 100))
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            rows = connection.execute(
                """
                SELECT history.spreadsheet_id
                FROM spreadsheet_access_history AS history
                WHERE history.active = 1
                    AND NOT EXISTS (
                        SELECT 1 FROM spreadsheet_sources AS source
                        WHERE source.spreadsheet_id = history.spreadsheet_id
                    )
                ORDER BY history.last_access_at
                LIMIT ?
                """,
                (bounded_limit,),
            ).fetchall()
        removed = []
        for row in rows:
            result = self.check_sheet_access(row[0])
            if result.get("status") == "revoked":
                removed.append(result["sheet"])
        return removed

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
        source_text = _normalize_search_text(
            " ".join(
                str(row[key] or "")
                for key in ("display_name", "description", "business_unit")
            )
        )
        source_tokens = set(re.findall(r"[\w-]+", source_text))
        test_markers = {
            "test",
            "testing",
            "sablon",
            "template",
            "sample",
            "demo",
            "ornek",
            "simulasyon",
        }
        return {
            "spreadsheetId": row["spreadsheet_id"],
            "displayName": row["display_name"],
            "description": row["description"],
            "businessUnit": row["business_unit"],
            "accessScope": "all_users",
            "sourceKind": (
                "test"
                if source_tokens & test_markers
                else "unspecified"
            ),
            "createdAt": row["created_at"],
            "updatedAt": row["updated_at"],
        }


def _term_matches(term: str, value: str) -> bool:
    normalized_value = _normalize_search_text(value)
    if term in normalized_value:
        return True
    tokens = re.findall(r"[\w-]+", normalized_value)
    return any(
        min(len(term), len(token)) >= 4
        and (term.startswith(token) or token.startswith(term))
        for token in tokens
    )
