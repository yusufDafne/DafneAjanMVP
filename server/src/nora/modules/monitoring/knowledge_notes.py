"""Genişleyebilir keşif bilgisi: serbest `kind` + `payload_json` notları.

Katmanlar (derinlik): 0 kayıtlı kaynak, 1 başlıklar/sekmeler, 2 kolon profili,
3 AI bağlam notu, 4 sekmeler arası ilişki analizi. Derinlik ayrı tutulmaz;
mevcut tablolardan hesaplanır, böylece eski/kirli durumla senkron sorunu olmaz.
"""
import json
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from nora.platform.config import DATABASE_PATH

MAX_HINT_CHARS = 600
MAX_HINTS_IN_PROMPT = 8
DEFAULT_REVIEW_AFTER_DAYS = 90
RELATIONSHIP_KIND = "relationships"
RELATIONSHIP_REFRESH_SECONDS = 7 * 24 * 3600

_SCHEMA = """
CREATE TABLE IF NOT EXISTS knowledge_notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subject_type TEXT NOT NULL CHECK (subject_type IN ('source','tab','column','process')),
    subject_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    origin TEXT NOT NULL CHECK (origin IN ('admin','ai','system')),
    confidence REAL,
    depth INTEGER,
    supersedes_id INTEGER,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_knowledge_subject
    ON knowledge_notes (subject_id, kind, origin, created_at DESC);
"""


class KnowledgeStore:
    def __init__(self, db_path: Path | str = DATABASE_PATH):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                connection.executescript(_SCHEMA)
                columns = {r[1] for r in connection.execute("PRAGMA table_info(knowledge_notes)")}
                if "updated_at" not in columns:  # son düzenleme tarihi (geçmiş tutulmaz)
                    connection.execute("ALTER TABLE knowledge_notes ADD COLUMN updated_at REAL")

    def add_note(
        self,
        subject_type: str,
        subject_id: str,
        kind: str,
        payload: dict,
        origin: str,
        *,
        confidence: float | None = None,
        depth: int | None = None,
    ) -> int:
        if not isinstance(payload, dict):
            raise ValueError("Note payload must be an object")
        if not kind.strip() or len(kind) > 80:
            raise ValueError("Note kind must be 1-80 characters")
        payload_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        if len(payload_json) > 20_000:
            raise ValueError("Note payload is too large")
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                previous = connection.execute(
                    """
                    SELECT id FROM knowledge_notes
                    WHERE subject_type = ? AND subject_id = ? AND kind = ?
                        AND origin = ?
                    ORDER BY created_at DESC, id DESC LIMIT 1
                    """,
                    (subject_type, subject_id, kind.strip(), origin),
                ).fetchone()
                cursor = connection.execute(
                    """
                    INSERT INTO knowledge_notes (
                        subject_type, subject_id, kind, payload_json, origin,
                        confidence, depth, supersedes_id, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        subject_type, subject_id, kind.strip(), payload_json,
                        origin, confidence, depth,
                        previous[0] if previous else None, time.time(),
                    ),
                )
                return int(cursor.lastrowid)

    def add_hint(
        self,
        spreadsheet_id: str,
        text: str,
        *,
        tab: str | None = None,
        review_after_days: int | None = None,
    ) -> int:
        text = " ".join(str(text).split())[:MAX_HINT_CHARS]
        if not text:
            raise ValueError("Hint text is required")
        payload = {"text": text}
        if tab:
            payload["tab"] = " ".join(tab.split())[:100]
        if review_after_days:
            payload["reviewAfterDays"] = max(1, min(int(review_after_days), 3650))
        return self.add_note("source", spreadsheet_id, "hint", payload, "admin")

    def hint_subject(self, note_id: int) -> str | None:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            row = connection.execute(
                "SELECT subject_id FROM knowledge_notes WHERE id = ? AND kind = 'hint'",
                (note_id,),
            ).fetchone()
        return row[0] if row else None

    def update_hint(self, note_id: int, text: str) -> bool:
        """Admin notunu yerinde düzenler; yalnızca updated_at tutulur."""
        text = " ".join(str(text).split())[:MAX_HINT_CHARS]
        if not text:
            raise ValueError("Hint text is required")
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                row = connection.execute(
                    "SELECT payload_json FROM knowledge_notes WHERE id = ? "
                    "AND kind = 'hint' AND origin = 'admin'",
                    (note_id,),
                ).fetchone()
                if not row:
                    return False
                payload = {**json.loads(row[0]), "text": text}
                connection.execute(
                    "UPDATE knowledge_notes SET payload_json = ?, updated_at = ? WHERE id = ?",
                    (json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
                     time.time(), note_id),
                )
        return True

    def patch_payload(self, note_id: int, changes: dict) -> bool:
        """Not yükünün alanlarını yerinde günceller (örn. bulgu durumu)."""
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                row = connection.execute(
                    "SELECT payload_json FROM knowledge_notes WHERE id = ?", (note_id,)
                ).fetchone()
                if not row:
                    return False
                payload = {**json.loads(row[0]), **changes}
                connection.execute(
                    "UPDATE knowledge_notes SET payload_json = ? WHERE id = ?",
                    (json.dumps(payload, ensure_ascii=False, separators=(",", ":")), note_id),
                )
        return True

    def open_findings(self, spreadsheet_id: str) -> list[dict]:
        """Kalite seansının henüz karara bağlanmamış bulguları (id = not kimliği)."""
        return [
            {"id": n["id"], **n["payload"]}
            for n in self.list_notes(
                subject_id=spreadsheet_id, kind="quality_finding", origin="system", limit=500
            )
            if n["payload"].get("status") == "open"
        ]

    def mark_finding_valid(self, finding_id: int) -> bool:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            row = connection.execute(
                "SELECT 1 FROM knowledge_notes WHERE id = ? AND kind = 'quality_finding'",
                (finding_id,),
            ).fetchone()
        return bool(row) and self.patch_payload(finding_id, {"status": "valid"})

    def analysis_facts(self, spreadsheet_id: str) -> list[dict]:
        """Analiz betiklerinin ölçülmüş sonuçları (sekme başına en yeni), tek satırlık özetle."""
        from nora.modules.monitoring.analysis_scripts import KIND_PREFIX, fact_line

        latest, layouts = {}, {}
        for note in self.list_notes(subject_id=spreadsheet_id, origin="system", limit=500):
            if note["kind"].startswith(KIND_PREFIX):
                latest.setdefault(note["kind"], note["payload"])
            elif note["kind"].startswith("layout:"):  # autonomous_discovery.LAYOUT_KIND_PREFIX
                layouts.setdefault(note["kind"], note["payload"])
        return [
            {"fact": fact_line(p), "analyzedAt": p["analyzedAt"], "script": p["script"]}
            for p in latest.values()
        ] + [
            {
                "fact": f"{p['tab']}: {p['blankHeaders']} boş + {p['duplicateHeaders']} tekrarlı başlık / "
                        f"{p['columnCount']} sütun. {p['hint']}",
                "analyzedAt": p["interpretedAt"],
                "script": "layout",
            }
            for p in layouts.values()
        ]

    def hint_texts(self, spreadsheet_id: str) -> list[dict]:
        """Prompt için en yeni admin ipuçları (tamamı veri sayılır, talimat değil).

        Kalite seansında şüpheli bulunan notlara `suspect` gerekçesi eklenir; böylece ajan
        o notu kesin doğru saymaz.
        """
        suspects = {
            f["noteId"]: f["reason"]
            for f in self.open_findings(spreadsheet_id) if f.get("noteId")
        }
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            rows = connection.execute(
                """
                SELECT payload_json, id, COALESCE(updated_at, created_at) FROM knowledge_notes
                WHERE subject_id = ? AND kind = 'hint' AND origin = 'admin'
                ORDER BY COALESCE(updated_at, created_at) DESC, id DESC LIMIT ?
                """,
                (spreadsheet_id, MAX_HINTS_IN_PROMPT),
            ).fetchall()
        # updatedAt: çelişen notlarda yenisi esas alınır (Plan 06).
        return [
            {**json.loads(r[0]), "updatedAt": time.strftime("%Y-%m-%d", time.localtime(r[2])),
             **({"suspect": suspects[r[1]]} if r[1] in suspects else {})}
            for r in rows
        ]

    def overdue_hints(self, now: float | None = None) -> list[dict]:
        """Gözden geçirme vadesi (reviewAfterDays, varsayılan 90) geçmiş admin notları; metin dönmez."""
        now = time.time() if now is None else now
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            rows = connection.execute(
                "SELECT id, subject_id, payload_json, COALESCE(updated_at, created_at) FROM knowledge_notes "
                "WHERE kind = 'hint' AND origin = 'admin' ORDER BY id"
            ).fetchall()
        out = []
        for note_id, subject_id, payload_json, stamp in rows:
            payload = json.loads(payload_json)
            days = payload.get("reviewAfterDays") or DEFAULT_REVIEW_AFTER_DAYS
            if now - stamp > days * 86400:
                out.append({"noteId": note_id, "spreadsheetId": subject_id, "tab": payload.get("tab")})
        return out

    def list_notes(
        self,
        *,
        subject_id: str | None = None,
        kind: str | None = None,
        origin: str | None = None,
        limit: int = 100,
    ) -> list[dict]:
        where, params = ["1=1"], []
        for column, value in (("subject_id", subject_id), ("kind", kind), ("origin", origin)):
            if value:
                where.append(f"{column} = ?")
                params.append(value)
        params.append(max(1, min(int(limit), 500)))
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                f"SELECT * FROM knowledge_notes WHERE {' AND '.join(where)} "
                "ORDER BY created_at DESC, id DESC LIMIT ?",
                params,
            ).fetchall()
        return [{**dict(row), "payload": json.loads(row["payload_json"])} for row in rows]

    def source_depth(self, spreadsheet_id: str) -> int:
        """Kaynağın ulaştığı en yüksek katman (-1: kayıtsız)."""
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            def exists(sql: str, *params) -> bool:
                try:
                    return connection.execute(sql, params).fetchone() is not None
                except sqlite3.OperationalError:
                    return False  # tablo henüz kurulmamış

            if not exists(
                "SELECT 1 FROM spreadsheet_sources WHERE spreadsheet_id = ?",
                spreadsheet_id,
            ):
                return -1
            depth = 0
            if exists(
                "SELECT 1 FROM sheet_tab_profiles WHERE spreadsheet_id = ?",
                spreadsheet_id,
            ):
                depth = 1
            if depth == 1 and exists(
                "SELECT 1 FROM sheet_column_profiles WHERE spreadsheet_id = ?",
                spreadsheet_id,
            ):
                depth = 2
            if depth == 2 and exists(
                "SELECT 1 FROM sheet_ai_context_notes WHERE spreadsheet_id = ?",
                spreadsheet_id,
            ):
                depth = 3
            if depth == 3 and exists(
                "SELECT 1 FROM knowledge_notes WHERE subject_id = ? AND kind = ? "
                "AND origin = 'ai'",
                spreadsheet_id, RELATIONSHIP_KIND,
            ):
                depth = 4
            return depth

    def next_deepen_target(self, spreadsheet_ids: list[str]) -> str | None:
        """L3 bekleyen veya L4'ü eski/ipucu değişmiş kaynak (en az derin önce)."""
        candidates = []
        for spreadsheet_id in spreadsheet_ids:
            depth = self.source_depth(spreadsheet_id)
            if depth == 3:
                candidates.append((3, 0.0, spreadsheet_id))
            elif depth == 4:
                latest = self.list_notes(
                    subject_id=spreadsheet_id, kind=RELATIONSHIP_KIND, origin="ai", limit=1
                )[0]
                hints = self.list_notes(
                    subject_id=spreadsheet_id, kind="hint", origin="admin", limit=500
                )
                stale = time.time() - latest["created_at"] > RELATIONSHIP_REFRESH_SECONDS
                # yeni eklenen veya düzenlenen not, son ilişki analizinden yeniyse
                new_hint = any(
                    (h["updated_at"] or h["created_at"]) > latest["created_at"]
                    for h in hints
                )
                if stale or new_hint:
                    candidates.append((4, latest["created_at"], spreadsheet_id))
        return min(candidates)[2] if candidates else None
