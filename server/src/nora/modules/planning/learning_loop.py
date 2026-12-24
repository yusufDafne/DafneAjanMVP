"""Kök 09: gece öğrenme döngüsü — bulgu → olay → (otomatik kapanış | karar kartı) → görev.

- Sütun bazlı bulgu dosya üretmez: (kaynak, sekme, değişiklik türü, gün) olayının `columns` dizisine girer.
- Sınıflandırıcı deterministiktir (AI yok): expected_rollover, report_screen_churn, content_tab_growth,
  noise → kendiliğinden kapanır; sensitive_column_seen → yalnızca bilgi; schema_change, quality_drift,
  schema_mismatch → (kaynak, sekme, tür) başına tek karar kartı. Yeni olay mevcut kartı günceller.
- Kart durumu SQLite'ta; inceleme dosyası karttan bir kez üretilir (DevelopmentIdeaStore biçimi).
- "Beklenen davranış" kararı sınıflandırıcıya kural satırı yazar; aynı tür bir daha kart üretmez.
"""
import hashlib
import json
import re
import shutil
import time
from datetime import date
from pathlib import Path

from nora.modules.catalog import fold, tokens
from nora.platform.config import DATABASE_PATH
from nora.platform.database.connection import database_connection

AUTO_CLOSE_KINDS = {"expected_rollover", "report_screen_churn", "content_tab_growth", "noise"}
CARD_KINDS = {"schema_change", "quality_drift", "schema_mismatch", "ai_idea", "tool_gap"}
INFO_KINDS = {"sensitive_column_seen"}
DECISIONS = ("update_note", "add_check", "expected", "ignore", "done")
SENSITIVE_HEADER = re.compile(r"\b(t ?c|tckn|kimlik|iban|maas|ucret|salary|pasaport)\b")
DATE_HEADER = re.compile(r"^\d{1,2}[./]\d{1,2}([./]\d{2,4})?$|^\d{4}-\d{2}-\d{2}")
REPORT_TABS = re.compile(r"(rapor|report|icmal|ozet|mail|dashboard|carikontrol)", re.IGNORECASE)
DUPLICATE_COSINE = 0.85
DUPLICATE_JACCARD = 0.5
ROOT_PLAN_KEYWORDS = [
    ("Kök 01", ("kullanici", "yetki", "kimlik", "pilot")),
    ("Kök 02", ("paylas", "iliski", "capraz", "anahtar", "kota")),
    ("Kök 03", ("katalog", "soy", "import", "rapor ekrani", "sekme turu")),
    ("Kök 04", ("mutabakat", "cari", "butce", "isg", "denetim")),
    ("Kök 06", ("yonerge", "toplanti", "sss", "belge", "bilgi taban")),
    ("Kök 07", ("abonelik", "ozet", "hatirlat", "bildirim")),
    ("Kök 08", ("gerileme", "degerlendirme", "hakem", "oracle")),
    ("Kök 09", ("profil", "kayma", "analiz kapsam", "gas analiz", "betik", "uyumsuz")),
    ("Kök 10", ("gizlilik", "maskele", "hassas", "kvkk", "guvenlik")),
    ("Kök 11", ("sema", "dugum")),
]

_SCHEMA = """
CREATE TABLE IF NOT EXISTS discovery_events (
    event_key TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    tab TEXT NOT NULL,
    change_type TEXT NOT NULL,
    day TEXT NOT NULL,
    columns_json TEXT NOT NULL DEFAULT '[]',
    kind TEXT NOT NULL,
    card_id TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS review_cards (
    card_id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    tab TEXT NOT NULL,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'OPEN',
    decision TEXT,
    root_plan TEXT,
    idea_id TEXT,
    signal_count INTEGER NOT NULL DEFAULT 1,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS classifier_rules (
    source TEXT NOT NULL,
    tab TEXT NOT NULL,
    kind TEXT NOT NULL,
    created_at REAL NOT NULL,
    PRIMARY KEY (source, tab, kind)
);
"""


def root_plan_for(text: str) -> str:
    folded = fold(text)
    for plan, words in ROOT_PLAN_KEYWORDS:
        if any(word in folded for word in words):
            return plan
    return "yeni plan adayı"


MONTH_BULK_COLUMNS = 28
ROLLOVER_TABS = re.compile(r"puantaj|mesai|kadro")


def classify(change_types: list[str], columns: list[dict], *, tab: str, matrix_tab: bool = False,
             tab_kind: str = "unknown", bulk_columns: int = 0) -> str:
    """Olay türü. Öncelik: hassas sütun → beklenen dönüşüm → rapor ekranı → içerik büyümesi → şema/kalite → gürültü."""
    headers = [str(column.get("header") or "") for column in columns]
    types = set(change_types)
    if any(SENSITIVE_HEADER.search(fold(header)) for header in headers):
        return "sensitive_column_seen"
    structural = types & {"column_added", "column_removed", "header_changed"}
    date_like = [h for h in headers if DATE_HEADER.match(h.strip())]
    if matrix_tab and structural and (not headers or len(date_like) >= max(1, len(headers) // 2)):
        return "expected_rollover"
    # Ay dönüşümü: puantaj/mesai matrisinde bir aylık gün sütunu birlikte eklenir ya da kaldırılır.
    if structural and bulk_columns >= MONTH_BULK_COLUMNS and (matrix_tab or ROLLOVER_TABS.search(fold(tab))):
        return "expected_rollover"
    if tab_kind == "report_screen" or REPORT_TABS.search(fold(tab)):
        return "report_screen_churn"
    if (DATE_HEADER.match(tab.strip()) and structural) or (structural and headers and len(date_like) == len(headers)):
        return "content_tab_growth"
    if structural and any(h.strip() for h in headers if not DATE_HEADER.match(h.strip())):
        return "schema_change"
    if types & {"empty_rate_increased", "error_rate_increased"}:
        return "quality_drift"
    if structural and not headers:
        return "expected_rollover" if matrix_tab else "schema_change"
    return "noise"


def card_id(source: str, tab: str, kind: str) -> str:
    return hashlib.sha256(f"{source}|{tab}|{kind}".encode()).hexdigest()[:16]


class LearningLoop:
    def __init__(self, db_path: Path | str = DATABASE_PATH):
        self.db_path = Path(db_path)
        with database_connection(self.db_path) as connection:
            connection.executescript(_SCHEMA)

    def _expected(self, connection, source: str, tab: str, kind: str) -> bool:
        return bool(connection.execute(
            "SELECT 1 FROM classifier_rules WHERE source = ? AND tab = ? AND kind = ?", (source, tab, kind)
        ).fetchone())

    def ingest(self, *, source: str, tab: str, change_types: list[str], columns: list[dict],
               matrix_tab: bool = False, tab_kind: str = "unknown", day: str | None = None,
               kind: str | None = None, bulk_columns: int = 0) -> dict:
        day = day or date.today().isoformat()
        kind = kind or classify(change_types, columns, tab=tab, matrix_tab=matrix_tab, tab_kind=tab_kind,
                                bulk_columns=bulk_columns)
        key = f"{source}|{tab}|{','.join(sorted(set(change_types)))}|{day}"
        now = time.time()
        with database_connection(self.db_path) as connection:
            if kind in CARD_KINDS and self._expected(connection, source, tab, kind):
                kind = "noise"  # admin "beklenen davranış" dedi
            row = connection.execute("SELECT columns_json FROM discovery_events WHERE event_key = ?", (key,)).fetchone()
            merged = (json.loads(row["columns_json"]) if row else []) + [
                {k: c.get(k) for k in ("header", "columnIndex", "changes")} for c in columns]
            cid = card_id(source, tab, kind) if kind in CARD_KINDS else None
            connection.execute(
                "INSERT INTO discovery_events (event_key, source, tab, change_type, day, columns_json, kind, card_id,"
                " created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (event_key) DO UPDATE SET"
                " columns_json = excluded.columns_json, kind = excluded.kind, card_id = excluded.card_id,"
                " updated_at = excluded.updated_at",
                (key, source, tab, ",".join(sorted(set(change_types))), day,
                 json.dumps(merged[-200:], ensure_ascii=False), kind, cid, now, now),
            )
            created = False
            if cid:
                created = self._upsert_card(connection, cid, source, tab, kind, change_types, merged)
        return {"kind": kind, "cardId": cid, "cardCreated": created}

    def _upsert_card(self, connection, cid, source, tab, kind, change_types, columns, title=None, summary=None,
                     root_plan=None, signals: int = 1) -> bool:
        now = time.time()
        headers = sorted({str(c.get("header") or "") for c in columns if c.get("header")})[:12]
        title = title or f"{source} / {tab}: {kind}"
        summary = summary or (f"Değişiklik: {', '.join(sorted(set(change_types)))}; sütunlar: "
                              f"{', '.join(headers) or '(başlıksız)'}. Ham hücre değeri saklanmadı.")
        existing = connection.execute("SELECT status FROM review_cards WHERE card_id = ?", (cid,)).fetchone()
        if existing:
            connection.execute(
                "UPDATE review_cards SET summary = ?, signal_count = signal_count + ?, updated_at = ?,"
                " status = CASE WHEN status IN ('DONE', 'SKIPPED') AND ? = 'reopen' THEN 'OPEN' ELSE status END"
                " WHERE card_id = ?", (summary[:1500], signals, now, "keep", cid),
            )
            return False
        connection.execute(
            "INSERT INTO review_cards (card_id, source, tab, kind, title, summary, root_plan, signal_count,"
            " created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (cid, source, tab, kind, title[:200], summary[:1500], root_plan or root_plan_for(f"{title} {summary}"),
             signals, now, now),
        )
        return True

    def record_tool_gap(self, source: str, tab: str, question: str, reason: str) -> str:
        """Kök 12: çalışmayan sorgu tarifi → operatör için hazır araç talebi (sekme başına tek kart)."""
        cid = card_id(source, tab, "tool_gap")
        with database_connection(self.db_path) as connection:
            self._upsert_card(
                connection, cid, source, tab, "tool_gap", [], [],
                title=f"Araç boşluğu: {source} / {tab}",
                summary=f"Soru: {question[:160]} — mevcut araçla çalışmadı: {reason[:300]}",
                root_plan="Kök 12",
            )
        return cid

    def cards(self, status: str | None = "OPEN", limit: int = 100) -> list[dict]:
        query, args = "SELECT * FROM review_cards", []
        if status:
            query, args = query + " WHERE status = ?", [status]
        with database_connection(self.db_path) as connection:
            rows = connection.execute(query + " ORDER BY updated_at DESC LIMIT ?", (*args, limit)).fetchall()
        return [{"cardId": r["card_id"], "source": r["source"], "tab": r["tab"], "kind": r["kind"],
                 "title": r["title"], "summary": r["summary"], "status": r["status"], "decision": r["decision"],
                 "rootPlan": r["root_plan"], "ideaId": r["idea_id"], "signalCount": r["signal_count"],
                 "updatedAt": r["updated_at"]} for r in rows]

    def decide(self, cid: str, decision: str) -> dict | None:
        if decision not in DECISIONS:
            raise ValueError(f"Karar: {', '.join(DECISIONS)}")
        status = {"ignore": "SKIPPED", "expected": "SKIPPED", "done": "DONE"}.get(decision, "REVIEWED")
        with database_connection(self.db_path) as connection:
            row = connection.execute("SELECT * FROM review_cards WHERE card_id = ?", (cid,)).fetchone()
            if not row:
                return None
            connection.execute("UPDATE review_cards SET status = ?, decision = ?, updated_at = ? WHERE card_id = ?",
                               (status, decision, time.time(), cid))
            if decision == "expected":
                connection.execute("INSERT OR IGNORE INTO classifier_rules (source, tab, kind, created_at)"
                                   " VALUES (?, ?, ?, ?)", (row["source"], row["tab"], row["kind"], time.time()))
        return next((c for c in self.cards(status=None) if c["cardId"] == cid), None)

    def link_idea(self, cid: str, idea_id: str) -> None:
        with database_connection(self.db_path) as connection:
            connection.execute("UPDATE review_cards SET idea_id = ? WHERE card_id = ?", (idea_id, cid))

    def bump(self, cid: str, signals: int = 1) -> None:
        with database_connection(self.db_path) as connection:
            connection.execute("UPDATE review_cards SET signal_count = signal_count + ?, updated_at = ?"
                               " WHERE card_id = ?", (signals, time.time(), cid))

    def summary(self, since: float | None = None) -> dict:
        since = since if since is not None else time.time() - 86400
        with database_connection(self.db_path) as connection:
            kinds = dict(connection.execute(
                "SELECT kind, COUNT(*) FROM discovery_events WHERE updated_at >= ? GROUP BY kind", (since,)).fetchall())
        return {"autoClosed": {k: v for k, v in kinds.items() if k in AUTO_CLOSE_KINDS},
                "info": {k: v for k, v in kinds.items() if k in INFO_KINDS},
                "cardEvents": {k: v for k, v in kinds.items() if k in CARD_KINDS},
                "openCards": len(self.cards("OPEN", limit=500))}

    def record_ai_idea(self, title: str, description: str, existing: list[dict]) -> dict:
        """Gece içi tekrar önleme: yakın fikir yeni kart açmaz, mevcut karta +1 sinyal yazar."""
        match = semantic_duplicate(f"{title}\n{description}", existing)
        with database_connection(self.db_path) as connection:
            if match:
                cid = card_id("ai", match["title"], "ai_idea")
                self._upsert_card(connection, cid, "ai", match["title"], "ai_idea", [], [], title=match["title"],
                                  summary=match.get("description", "")[:1500])
                return {"duplicateOf": match["title"], "cardId": cid}
            cid = card_id("ai", title, "ai_idea")
            self._upsert_card(connection, cid, "ai", title, "ai_idea", [], [], title=title, summary=description[:1500])
        return {"duplicateOf": None, "cardId": cid}


def semantic_duplicate(text: str, existing: list[dict]) -> dict | None:
    """Gömme kosinüsü ≥0,85 (yoksa kelime Jaccard ≥0,5) olan mevcut fikir."""
    if not existing:
        return None
    from nora.modules.knowledge.kb_store import cosine, embed
    candidates = [f"{item.get('title', '')}\n{item.get('description', '')}" for item in existing]
    vectors = embed([text] + candidates)
    if vectors:
        scores = [cosine(vectors[0], vector) for vector in vectors[1:]]
        best = max(range(len(scores)), key=lambda i: scores[i])
        return existing[best] if scores[best] >= DUPLICATE_COSINE else None
    wanted = tokens(text)
    for item, candidate in zip(existing, candidates):
        have = tokens(candidate)
        if wanted and have and len(wanted & have) / len(wanted | have) >= DUPLICATE_JACCARD:
            return item
    return None


# --- mevcut 47 dosyanın işlenmesi (bir kerelik; dosyalar silinmez, arşive taşınır) ---
META = re.compile(r"<!-- nora-idea: (\{.*?\}) -->")
DESCRIPTION = re.compile(r"<!-- nora-idea-description:begin -->(.*?)<!-- nora-idea-description:end -->", re.S)
TITLE = re.compile(r"^# (.+)$", re.M)
DETAIL_JSON = re.compile(r"(\{\"source\".*\})\s*$", re.S)


def _parse_review(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    meta = json.loads(META.search(text).group(1)) if META.search(text) else {}
    description = DESCRIPTION.search(text).group(1).strip() if DESCRIPTION.search(text) else ""
    detail = {}
    found = DETAIL_JSON.search(description)
    if found:
        try:
            detail = json.loads(found.group(1))
        except ValueError:
            detail = {}
    title = TITLE.search(text).group(1).strip() if TITLE.search(text) else path.stem
    return {"meta": meta, "title": title, "description": description, "detail": detail}


def process_existing_reviews(review_dir: Path, loop: LearningLoop, *, matrix_tabs: set[tuple[str, str]],
                             tab_kinds: dict | None = None) -> dict:
    archive = review_dir / "archive"
    archive.mkdir(parents=True, exist_ok=True)
    counts = {"archived": 0, "events": 0, "cards": 0, "mergedIdeas": 0, "kept": 0}
    ai_ideas: list[dict] = []
    kept_cards: set[str] = set()
    for path in sorted(review_dir.glob("*.md")):
        review = _parse_review(path)
        status = review["meta"].get("status", "OPEN")
        source_kind = review["meta"].get("source")
        title_match = re.match(r"Kaynak bağlamını incele: (.+?) / (.+)$", review["title"])
        if status in ("DONE", "SKIPPED"):
            shutil.move(str(path), archive / path.name)
            counts["archived"] += 1
            continue
        if source_kind == "sheet-context-discovery" and title_match:
            source, tab = title_match.group(1).strip(), title_match.group(2).strip()
            detail = review["detail"]
            changes = detail.get("changes") or sorted({
                change for column in detail.get("columns") or [] for change in column.get("changes") or []})
            if not changes:
                found = re.findall(r"(column_added|column_removed|header_changed|empty_rate_increased|"
                                   r"error_rate_increased|type_distribution_changed)", review["description"])
                changes = sorted(set(found))
            columns = [{"header": detail.get("header"), "columnIndex": detail.get("columnIndex"),
                        "changes": changes}] if detail.get("header") else []
            bulk = max([int(n) for n in re.findall(r"column_(?:removed|added): (\d+)", review["description"])] or [0])
            result = loop.ingest(source=source, tab=tab, change_types=changes, columns=columns, bulk_columns=bulk,
                                 matrix_tab=(source, tab) in matrix_tabs,
                                 tab_kind=(tab_kinds or {}).get((source, tab), "unknown"),
                                 day=time.strftime("%Y-%m-%d", time.localtime(review["meta"].get("created_at") or time.time())))
            counts["events"] += 1
            counts["cards"] += int(result["cardCreated"])
            if result["cardId"] and result["cardId"] not in kept_cards:  # kart başına tek dosya kalır
                kept_cards.add(result["cardId"])
                loop.link_idea(result["cardId"], path.stem)
                counts["kept"] += 1
                continue
            shutil.move(str(path), archive / path.name)
            counts["archived"] += 1
            continue
        if source_kind == "ai-generated" and status == "OPEN":  # yalnızca açık fikirler tekrar kümesidir
            ai_ideas.append({"path": path, **review})
            continue
        # REVIEWED fikirler (SSS, toplantı) kök planlara işlendi → kart DONE, dosya arşive.
        with database_connection(loop.db_path) as connection:
            cid = card_id("idea", review["title"], "ai_idea")
            loop._upsert_card(connection, cid, "idea", review["title"], "ai_idea", [], [], title=review["title"],
                              summary=review["description"][:1500], root_plan=root_plan_for(review["title"]))
            final = "BLOCKED" if status == "BLOCKED" else "DONE"  # REVIEWED: kök planlara işlendi
            connection.execute("UPDATE review_cards SET status = ?, decision = 'done', idea_id = ?"
                               " WHERE card_id = ?", (final, path.stem, cid))
        shutil.move(str(path), archive / path.name)
        counts["archived"] += 1
    if ai_ideas:
        first = ai_ideas[0]
        with database_connection(loop.db_path) as connection:
            cid = card_id("ai", "gas-analiz-kapsami", "ai_idea")
            loop._upsert_card(
                connection, cid, "ai", "GAS analiz kapsamı önceliği", "ai_idea", [], [],
                title="GAS analiz kapsamı ve profil uyumsuzluğu önceliği (birleşik)",
                summary=("Aynı gecenin aynı iki sinyalinden (profile_mismatch × large_tab_without_script) üretilen "
                         f"{len(ai_ideas)} fikir tek kartta: " + "; ".join(i["title"] for i in ai_ideas))[:1500],
                root_plan="Kök 09 + Kök 11", signals=len(ai_ideas),
            )
            connection.execute("UPDATE review_cards SET idea_id = ? WHERE card_id = ?", (first["path"].stem, cid))
        for idea in ai_ideas:
            if idea is first:
                counts["kept"] += 1
                continue
            shutil.move(str(idea["path"]), archive / idea["path"].name)
            counts["mergedIdeas"] += 1
            counts["archived"] += 1
        counts["cards"] += 1
    return counts
