"""Kök 06: bilgi kaynakları (paylaşılmış + admin kaydı), parçalar, gömme vektörü ve hibrit arama.

- Kaynak türleri: `doc` (Google Docs, GAS `docs.read_text`) ve `sheet_tab` (kayıtlı e-tablonun metin sekmesi:
  toplantı notları, Öğrenilmiş Dersler, `Yönerge*`).
- Güven: `Yönerge*` sekmeleri varsayılan `legacy` (operatör kararı 2026-12-23: çoğu eski; veri esastır);
  admin "güncel" işaretleyebilir. `legacy` parça aramada alt sıraya düşer ve etiketle döner.
- Gömme: Gemini embedding (AI Studio anahtarı; Vertex yok), SQLite BLOB, sorguda kosinüs; hata olursa
  yalnızca anahtar kelime. Adı "gizli/confidential" geçen belge indekslenmez. Parçalara mask_text uygulanır.
"""
import array
import math
import os
import re
import time
from pathlib import Path

from nora.modules.catalog import fold, tokens
from nora.modules.conversations.sensitive_mask import mask_text
from nora.platform.config import DATABASE_PATH
from nora.platform.database.connection import database_connection

CHUNK_CHARS = 1200
TOP_K = 5
LEGACY_WEIGHT = 0.6
SECRET_MARKERS = ("gizli", "confidential", "kisiye ozel")
LEGACY_TAB = re.compile(r"^y[oö]nerge", re.IGNORECASE)
MAX_TAB_ROWS = 400

_SCHEMA = """
CREATE TABLE IF NOT EXISTS kb_sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL CHECK (kind IN ('doc', 'sheet_tab')),
    file_id TEXT NOT NULL,
    sheet_name TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL,
    trust TEXT NOT NULL DEFAULT 'current' CHECK (trust IN ('current', 'legacy')),
    domain TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active',
    source_updated TEXT,
    indexed_at REAL,
    created_at REAL NOT NULL,
    UNIQUE (kind, file_id, sheet_name)
);
CREATE TABLE IF NOT EXISTS kb_chunks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id INTEGER NOT NULL,
    anchor TEXT NOT NULL,
    text TEXT NOT NULL,
    folded TEXT NOT NULL,
    vec BLOB,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_kb_chunks_source ON kb_chunks (source_id);
"""


def chunk_sections(sections: list[dict], limit: int = CHUNK_CHARS) -> list[dict]:
    """Başlık ve paragraf bazlı parçalar (≤limit karakter); uzun paragraf bölünür."""
    chunks = []
    for section in sections:
        heading = str(section.get("heading") or "").strip()
        buffer = ""
        for paragraph in str(section.get("text") or "").split("\n"):
            paragraph = paragraph.strip()
            while len(paragraph) > limit:
                chunks.append({"anchor": heading, "text": paragraph[:limit]})
                paragraph = paragraph[limit:]
            if buffer and len(buffer) + len(paragraph) + 1 > limit:
                chunks.append({"anchor": heading, "text": buffer})
                buffer = ""
            buffer = f"{buffer}\n{paragraph}".strip() if paragraph else buffer
        if buffer:
            chunks.append({"anchor": heading, "text": buffer})
    return chunks


def rows_to_sections(rows: list[list], heading: str) -> list[dict]:
    lines = [" | ".join(str(cell).strip() for cell in row if str(cell).strip()) for row in rows[:MAX_TAB_ROWS]]
    return [{"heading": heading, "text": "\n".join(line for line in lines if line)}]


def _pack(vector: list[float] | None) -> bytes | None:
    return array.array("f", vector).tobytes() if vector else None


def _unpack(blob: bytes | None) -> list[float] | None:
    if not blob:
        return None
    values = array.array("f")
    values.frombytes(blob)
    return list(values)


def cosine(left: list[float], right: list[float]) -> float:
    dot = sum(a * b for a, b in zip(left, right))
    norm = math.sqrt(sum(a * a for a in left)) * math.sqrt(sum(b * b for b in right))
    return dot / norm if norm else 0.0


def embed(texts: list[str]) -> list[list[float]] | None:
    """Gemini embedding; anahtar yoksa ya da hata olursa None (arama anahtar kelimeyle sürer)."""
    if os.getenv("NORA_KB_EMBEDDINGS", "on").strip().lower() == "off" or not texts:
        return None
    try:
        from google import genai
        from nora.platform.config import settings
        if not settings.gemini_api_key:
            return None
        client = genai.Client(api_key=settings.gemini_api_key, http_options={"timeout": 60_000})
        model = os.getenv("NORA_EMBEDDING_MODEL", "gemini-embedding-001")
        vectors = []
        for start in range(0, len(texts), 50):
            response = client.models.embed_content(model=model, contents=texts[start:start + 50])
            vectors.extend(list(item.values) for item in response.embeddings)
        return vectors if len(vectors) == len(texts) else None
    except Exception:
        return None


class KnowledgeBaseStore:
    def __init__(self, db_path: Path | str = DATABASE_PATH):
        self.db_path = Path(db_path)
        with database_connection(self.db_path) as connection:
            connection.executescript(_SCHEMA)

    # --- kaynaklar ---
    def add_source(self, kind: str, file_id: str, title: str, *, sheet_name: str = "", trust: str | None = None,
                   domain: str = "") -> dict:
        if kind not in ("doc", "sheet_tab"):
            raise ValueError("Kaynak türü: doc | sheet_tab")
        if not re.fullmatch(r"[A-Za-z0-9_-]{20,128}", str(file_id)):
            raise ValueError("Geçerli bir Google dosya kimliği gerekli")
        if kind == "sheet_tab" and not sheet_name.strip():
            raise ValueError("sheet_tab için sekme adı gerekli")
        if any(marker in fold(title) for marker in SECRET_MARKERS):
            raise ValueError("Gizli etiketli belge bilgi tabanına eklenmez (Kök 10)")
        trust = trust or ("legacy" if LEGACY_TAB.match(sheet_name.strip()) else "current")
        with database_connection(self.db_path) as connection:
            connection.execute(
                "INSERT INTO kb_sources (kind, file_id, sheet_name, title, trust, domain, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT (kind, file_id, sheet_name) DO UPDATE SET"
                " title = excluded.title, trust = excluded.trust, domain = excluded.domain, status = 'active'",
                (kind, file_id, sheet_name.strip(), title.strip()[:200], trust, domain[:40], time.time()),
            )
            row = connection.execute("SELECT id FROM kb_sources WHERE kind = ? AND file_id = ? AND sheet_name = ?",
                                     (kind, file_id, sheet_name.strip())).fetchone()
        return self.source(row["id"])

    def sources(self, *, active_only: bool = True) -> list[dict]:
        query = "SELECT * FROM kb_sources" + (" WHERE status = 'active'" if active_only else "")
        with database_connection(self.db_path) as connection:
            rows = connection.execute(query + " ORDER BY title, sheet_name").fetchall()
            counts = dict(connection.execute("SELECT source_id, COUNT(*) FROM kb_chunks GROUP BY source_id").fetchall())
        return [{"id": r["id"], "kind": r["kind"], "fileId": r["file_id"], "sheetName": r["sheet_name"],
                 "title": r["title"], "trust": r["trust"], "domain": r["domain"], "status": r["status"],
                 "sourceUpdated": r["source_updated"], "indexedAt": r["indexed_at"],
                 "chunks": counts.get(r["id"], 0)} for r in rows]

    def source(self, source_id: int) -> dict | None:
        return next((item for item in self.sources(active_only=False) if item["id"] == int(source_id)), None)

    def set_trust(self, source_id: int, trust: str) -> bool:
        if trust not in ("current", "legacy"):
            raise ValueError("Güven: current | legacy")
        with database_connection(self.db_path) as connection:
            return connection.execute("UPDATE kb_sources SET trust = ? WHERE id = ?", (trust, source_id)).rowcount > 0

    def remove_source(self, source_id: int) -> bool:
        with database_connection(self.db_path) as connection:
            connection.execute("DELETE FROM kb_chunks WHERE source_id = ?", (source_id,))
            return connection.execute("UPDATE kb_sources SET status = 'removed' WHERE id = ?", (source_id,)).rowcount > 0

    def is_registered_doc(self, document_id: str) -> bool:
        return any(s["kind"] == "doc" and s["fileId"] == document_id for s in self.sources())

    # --- indeks ---
    def replace_chunks(self, source_id: int, chunks: list[dict], source_updated: str | None) -> int:
        masked = []
        for chunk in chunks:
            text, _ = mask_text(chunk["text"])
            masked.append({"anchor": chunk["anchor"][:200], "text": text})
        vectors = embed([f"{c['anchor']}\n{c['text']}" for c in masked]) or [None] * len(masked)
        with database_connection(self.db_path) as connection:
            connection.execute("DELETE FROM kb_chunks WHERE source_id = ?", (source_id,))
            connection.executemany(
                "INSERT INTO kb_chunks (source_id, anchor, text, folded, vec, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                [(source_id, c["anchor"], c["text"], fold(f"{c['anchor']} {c['text']}"), _pack(v), time.time())
                 for c, v in zip(masked, vectors)],
            )
            connection.execute("UPDATE kb_sources SET indexed_at = ?, source_updated = ? WHERE id = ?",
                               (time.time(), source_updated, source_id))
        return len(masked)

    # --- arama ---
    def search(self, query: str, *, visible=None, limit: int = TOP_K) -> list[dict]:
        wanted = tokens(query)
        if not wanted:
            return []
        query_vector = (embed([query]) or [None])[0]
        sources = {s["id"]: s for s in self.sources()}
        with database_connection(self.db_path) as connection:
            rows = connection.execute("SELECT * FROM kb_chunks").fetchall()
        scored = []
        for row in rows:
            source = sources.get(row["source_id"])
            if not source or (visible and not visible(source)):
                continue
            have = set(row["folded"].split())
            keyword = len(wanted & have) / len(wanted)
            vector = _unpack(row["vec"])
            semantic = cosine(query_vector, vector) if query_vector and vector else 0.0
            score = (0.6 * semantic + 0.4 * keyword) if query_vector and vector else keyword
            if source["trust"] == "legacy":
                score *= LEGACY_WEIGHT
            if score > 0.05:
                scored.append((score, row, source))
        scored.sort(key=lambda item: -item[0])
        results = []
        for index, (score, row, source) in enumerate(scored[:limit], 1):
            results.append({
                "ref": f"[{index}]",
                "source": source["title"] + (f" / {source['sheetName']}" if source["sheetName"] else ""),
                "anchor": row["anchor"], "text": row["text"][:CHUNK_CHARS],
                "sourceUpdated": source["sourceUpdated"],
                "trust": "eski yönerge (eski olabilir; veriyle doğrulanmadı)" if source["trust"] == "legacy" else "güncel",
                "score": round(score, 3),
            })
        return results


async def index_source(gas, store: KnowledgeBaseStore, source: dict, *, tab_modified: str | None = None) -> dict:
    """Değişmeyen kaynağı yeniden gömmez (artımlı)."""
    if source["kind"] == "doc":
        result = await gas.call("docs_read_text", {"documentId": source["fileId"]})
        updated = (result or {}).get("lastUpdated")
        if updated and updated == source.get("sourceUpdated") and source.get("chunks"):
            return {"status": "unchanged"}
        chunks = chunk_sections((result or {}).get("sections") or [])
    else:
        if tab_modified and tab_modified == source.get("sourceUpdated") and source.get("chunks"):
            return {"status": "unchanged"}
        rows = await gas.call("sheet_read_range", {"spreadsheetId": source["fileId"],
                                                   "sheetName": source["sheetName"], "rangeA1": f"A1:Z{MAX_TAB_ROWS}"})
        values = rows.get("values") if isinstance(rows, dict) else rows
        chunks = chunk_sections(rows_to_sections(values or [], source["sheetName"]))
        updated = tab_modified
    count = store.replace_chunks(source["id"], chunks, updated)
    return {"status": "indexed", "chunks": count}
