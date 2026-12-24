"""Kök 02: paylaşılan kaynaklar arasında ortak anahtarların ölçümü ve ilişkiden çapraz kontrol önerisi.

GAS `sheets.table.key_overlap` değer döndürmez; yalnızca oran ve ayrık değer sayısı. Önce sistem
şemasının (Kök 11) önerdiği kaynak çiftleri denenir; şema dışı kaynaklarda yalnızca aynı başlık
kategorisindeki ve aynı katlanmış başlıklı sütun çiftleri. Kaynak başına ve gece başına üst sınır var.
Öneri admin onaylamadan çalışmaz.
"""
from __future__ import annotations

import hashlib
import re
import json
import time
from pathlib import Path

from nora.modules.catalog import fold
from nora.platform.config import DATABASE_PATH
from nora.platform.database.connection import database_connection

KEY_THRESHOLD = 0.6
RECHECK_SECONDS = 7 * 86400
MAX_PAIRS_PER_SOURCE_PAIR = 4
SENSITIVE_PARTS = ("tc", "t c", "kimlik", "iban", "maas", "telefon", "gsm", "pasaport", "sigorta")
# Anahtar adayı başlık kategorileri (katlanmış ifade parçaları). Tarih bilerek yok: yanlış pozitif üretir.
KEY_CATEGORIES = {
    "firma": ("firma", "tedarikci", "tedarik edilen", "company", "vendor", "taseron", "cari"),
    "kod": ("maliyet kodu", "kasa kodu", "cost code", "kod", "kodu", "code", "maliyet merkezi"),
    "proje": ("proje", "project"),
    "personel": ("personel", "ad soyad", "adi soyadi", "isim soyisim", "calisan", "talep eden", "employee"),
    "talep": ("talep no", "talep numarasi", "request no"),
    "irsaliye": ("irsaliye",),
    "fatura": ("fatura no", "fatura numarasi", "invoice"),
    "malzeme": ("envanter", "malzeme", "urun", "inventory", "item"),
}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS source_relations (
    pair_key TEXT PRIMARY KEY,
    a_source TEXT NOT NULL, a_tab TEXT NOT NULL, a_col TEXT NOT NULL,
    b_source TEXT NOT NULL, b_tab TEXT NOT NULL, b_col TEXT NOT NULL,
    category TEXT NOT NULL,
    overlap_a REAL, overlap_b REAL, distinct_a INTEGER, distinct_b INTEGER,
    kind TEXT NOT NULL,
    origin TEXT NOT NULL,
    hypothesis_id TEXT,
    error TEXT,
    measured_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS relation_checks (
    id TEXT PRIMARY KEY,
    pair_key TEXT NOT NULL,
    title TEXT NOT NULL,
    template TEXT NOT NULL,
    params_json TEXT NOT NULL,
    status TEXT NOT NULL,
    overlap REAL,
    last_count INTEGER,
    last_run_at REAL,
    last_error TEXT,
    created_at REAL NOT NULL
);
"""


# Değer gibi görünen başlıklar ("01. Proje Ve Mühendislik Hizmetleri", "x proje kasadan") ve yardımcı sekmeler
# (açılır liste, yeniden adlandırma, kaynak listesi) anahtar adayı değildir (2026-12-24 canlı ölçüm).
HELPER_TABS = re.compile(r"dropdown|menu|rename|tidyup|^source$|hatali|confirmation|kodlari$|^sources$")
MAX_HEADER_WORDS = 4


def header_category(header: str) -> str | None:
    raw = str(header or "").strip()
    text = fold(raw)
    if not text or raw[:1].isdigit() or len(text.split()) > MAX_HEADER_WORDS or len(raw) > 40:
        return None
    if any(part == text or text.startswith(part + " ") for part in SENSITIVE_PARTS):
        return None
    padded = f" {text} "
    for category, parts in KEY_CATEGORIES.items():
        if any(f" {part} " in padded for part in parts):
            return category
    return None


def key_columns(source: dict) -> list[dict]:
    """Kayıtlı kaynağın veri satırı olan sekmelerindeki anahtar adayı sütunlar."""
    found = []
    for tab in source.get("tabs") or []:
        if not isinstance(tab, dict) or not tab.get("dataRows") or tab.get("importedFrom"):
            continue  # IMPORTRANGE kopyası ilişkinin kendisi değil, kaynağın kopyası
        if HELPER_TABS.search(fold(tab.get("name") or "").replace(" ", "")):
            continue
        for header in tab.get("headers") or []:
            category = header_category(str(header))
            if category:
                found.append({"tab": tab["name"], "column": str(header), "category": category})
    return found


def pair_key(a: str, a_tab: str, a_col: str, b: str, b_tab: str, b_col: str) -> str:
    left, right = sorted([(a, a_tab, a_col), (b, b_tab, b_col)])
    return hashlib.sha256(json.dumps([left, right]).encode()).hexdigest()[:20]


def candidate_pairs(sources: list[dict], hypotheses: list[dict], *, bound: set[str]) -> list[dict]:
    """Önce şema hipotezlerinin kaynak çiftleri; sonra şema dışı kaynaklar arasında aynı başlık."""
    by_id = {source["spreadsheetId"]: source for source in sources}
    columns = {sid: key_columns(source) for sid, source in by_id.items()}
    pairs, seen = [], set()

    def add(a, ca, b, cb, origin, hypothesis_id=None):
        key = pair_key(a, ca["tab"], ca["column"], b, cb["tab"], cb["column"])
        if key in seen:
            return
        seen.add(key)
        pairs.append({"pairKey": key, "a": a, "aTab": ca["tab"], "aCol": ca["column"],
                      "b": b, "bTab": cb["tab"], "bCol": cb["column"], "category": ca["category"],
                      "origin": origin, "hypothesisId": hypothesis_id})

    for hypothesis in hypotheses:
        if hypothesis["status"] not in ("proposed", "measured", "mismatch"):
            continue
        for a in hypothesis["fromSources"]:
            for b in hypothesis["toSources"]:
                if a == b or a not in columns or b not in columns:
                    continue
                count = 0
                for ca in columns[a]:
                    for cb in columns[b]:
                        if ca["category"] == cb["category"] and count < MAX_PAIRS_PER_SOURCE_PAIR:
                            add(a, ca, b, cb, "schema", hypothesis["id"])
                            count += 1
    unbound = [sid for sid in columns if sid not in bound]
    for i, a in enumerate(unbound):
        for b in unbound[i + 1:]:
            for ca in columns[a]:
                for cb in columns[b]:
                    if fold(ca["column"]) == fold(cb["column"]):
                        add(a, ca, b, cb, "header")
    return pairs


def check_template(relation: dict) -> dict:
    """İlişki türünden anti-join şablonu: örtüşme oranı düşük taraf, karşılığı olmayan değerleri taşır."""
    left_is_a = (relation["overlapA"] or 0) <= (relation["overlapB"] or 0)
    left = ("a", "aTab", "aCol") if left_is_a else ("b", "bTab", "bCol")
    right = ("b", "bTab", "bCol") if left_is_a else ("a", "aTab", "aCol")
    return {
        "mode": "left_only",
        "left": {"spreadsheetId": relation[left[0]], "sheetName": relation[left[1]], "keyColumns": [relation[left[2]]]},
        "right": {"spreadsheetId": relation[right[0]], "sheetName": relation[right[1]], "keyColumns": [relation[right[2]]]},
        "limit": 30,
    }


class RelationStore:
    def __init__(self, db_path: Path | str = DATABASE_PATH):
        self.db_path = Path(db_path)
        with database_connection(self.db_path) as connection:
            connection.executescript(_SCHEMA)

    def fresh_keys(self, now: float | None = None) -> set[str]:
        cutoff = (now or time.time()) - RECHECK_SECONDS
        with database_connection(self.db_path) as connection:
            return {r[0] for r in connection.execute(
                "SELECT pair_key FROM source_relations WHERE measured_at >= ?", (cutoff,))}

    def save(self, pair: dict, result: dict | None, error: str | None = None) -> dict:
        overlap_a = (result or {}).get("overlapRatioA")
        overlap_b = (result or {}).get("overlapRatioB")
        best = max(overlap_a or 0, overlap_b or 0)
        kind = "error" if error else ("key" if best >= KEY_THRESHOLD else "weak")
        with database_connection(self.db_path) as connection:
            connection.execute(
                "INSERT INTO source_relations (pair_key, a_source, a_tab, a_col, b_source, b_tab, b_col, category,"
                " overlap_a, overlap_b, distinct_a, distinct_b, kind, origin, hypothesis_id, error, measured_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT (pair_key) DO UPDATE SET overlap_a = excluded.overlap_a, overlap_b = excluded.overlap_b,"
                " distinct_a = excluded.distinct_a, distinct_b = excluded.distinct_b, kind = excluded.kind,"
                " error = excluded.error, measured_at = excluded.measured_at",
                (pair["pairKey"], pair["a"], pair["aTab"], pair["aCol"], pair["b"], pair["bTab"], pair["bCol"],
                 pair["category"], overlap_a, overlap_b, (result or {}).get("distinctA"),
                 (result or {}).get("distinctB"), kind, pair["origin"], pair.get("hypothesisId"),
                 (error or "")[:200] or None, time.time()),
            )
        return {**pair, "overlapA": overlap_a, "overlapB": overlap_b, "kind": kind}

    def list(self, *, kind: str | None = None, source: str | None = None, limit: int = 200) -> list[dict]:
        clauses, args = [], []
        if kind:
            clauses.append("kind = ?")
            args.append(kind)
        if source:
            clauses.append("(a_source = ? OR b_source = ?)")
            args += [source, source]
        query = "SELECT * FROM source_relations" + (" WHERE " + " AND ".join(clauses) if clauses else "")
        with database_connection(self.db_path) as connection:
            rows = connection.execute(query + " ORDER BY measured_at DESC LIMIT ?", (*args, limit)).fetchall()
        return [{
            "pairKey": r["pair_key"], "a": r["a_source"], "aTab": r["a_tab"], "aCol": r["a_col"],
            "b": r["b_source"], "bTab": r["b_tab"], "bCol": r["b_col"], "category": r["category"],
            "overlapA": r["overlap_a"], "overlapB": r["overlap_b"], "distinctA": r["distinct_a"],
            "distinctB": r["distinct_b"], "kind": r["kind"], "origin": r["origin"],
            "hypothesisId": r["hypothesis_id"], "error": r["error"], "measuredAt": r["measured_at"],
        } for r in rows]

    def related_sources(self, spreadsheet_id: str, names: dict[str, str], limit: int = 5) -> list[str]:
        lines = []
        for relation in self.list(kind="key", source=spreadsheet_id, limit=limit):
            mine_a = relation["a"] == spreadsheet_id
            other = relation["b"] if mine_a else relation["a"]
            col, other_col = (relation["aCol"], relation["bCol"]) if mine_a else (relation["bCol"], relation["aCol"])
            ratio = relation["overlapA"] if mine_a else relation["overlapB"]
            lines.append(
                f"{names.get(other, other)} ile `{col}` ↔ `{other_col}` üzerinden %{round((ratio or 0) * 100)} örtüşüyor"
            )
        return lines

    # --- öneriler ---
    def propose_checks(self, names: dict[str, str]) -> int:
        """Anahtar ilişkisinden kapalı anti-join önerisi; ilişki başına tek öneri."""
        created = 0
        with database_connection(self.db_path) as connection:
            existing = {r[0] for r in connection.execute("SELECT pair_key FROM relation_checks")}
        for relation in self.list(kind="key", limit=500):
            if relation["pairKey"] in existing:
                continue
            params = check_template(relation)
            left, right = params["left"], params["right"]
            title = (f"{names.get(left['spreadsheetId'], left['spreadsheetId'])}/{left['sheetName']} "
                     f"`{left['keyColumns'][0]}` değerlerinden "
                     f"{names.get(right['spreadsheetId'], right['spreadsheetId'])}/{right['sheetName']} "
                     f"içinde karşılığı olmayanlar")
            with database_connection(self.db_path) as connection:
                connection.execute(
                    "INSERT INTO relation_checks (id, pair_key, title, template, params_json, status, overlap,"
                    " created_at) VALUES (?, ?, ?, 'anti_join', ?, 'proposed', ?, ?)",
                    ("rel_" + relation["pairKey"][:12], relation["pairKey"], title[:300],
                     json.dumps(params, ensure_ascii=False),
                     max(relation["overlapA"] or 0, relation["overlapB"] or 0), time.time()),
                )
            created += 1
        return created

    def checks(self, status: str | None = None) -> list[dict]:
        query, args = "SELECT * FROM relation_checks", []
        if status:
            query, args = query + " WHERE status = ?", [status]
        with database_connection(self.db_path) as connection:
            rows = connection.execute(query + " ORDER BY created_at DESC", args).fetchall()
        return [{"id": r["id"], "pairKey": r["pair_key"], "title": r["title"], "template": r["template"],
                 "params": json.loads(r["params_json"]), "status": r["status"], "overlap": r["overlap"],
                 "lastCount": r["last_count"], "lastRunAt": r["last_run_at"], "lastError": r["last_error"]}
                for r in rows]

    def decide(self, check_id: str, approve: bool) -> bool:
        with database_connection(self.db_path) as connection:
            cursor = connection.execute(
                "UPDATE relation_checks SET status = ? WHERE id = ? AND status IN ('proposed', 'approved', 'rejected')",
                ("approved" if approve else "rejected", check_id),
            )
        return cursor.rowcount > 0

    async def run_approved(self, gas, limit: int = 10) -> list[dict]:
        results = []
        for check in self.checks("approved")[:limit]:
            count, error = None, None
            try:
                result = await gas.call("sheet_table_match", check["params"])
                count = int((result or {}).get("count") or 0)
            except Exception as exc:  # tek denetimin hatası diğerlerini durdurmaz
                error = f"{type(exc).__name__}: {str(exc)[:150]}"
            with database_connection(self.db_path) as connection:
                connection.execute(
                    "UPDATE relation_checks SET last_count = ?, last_run_at = ?, last_error = ? WHERE id = ?",
                    (count, time.time(), error, check["id"]),
                )
            results.append({"id": check["id"], "title": check["title"], "count": count, "error": error})
        return results


async def measure_pairs(gas, store: RelationStore, pairs: list[dict], *, max_calls: int,
                        hypotheses=None) -> dict:
    """Taze olmayan çiftleri ölçer (en çok max_calls GAS çağrısı); hipotezin en iyi örtüşmesini yazar."""
    fresh = store.fresh_keys()
    todo = [pair for pair in pairs if pair["pairKey"] not in fresh][:max_calls]
    measured, keys, best_by_hypothesis = 0, 0, {}
    for pair in todo:
        try:
            result = await gas.call("sheet_key_overlap", {
                "left": {"spreadsheetId": pair["a"], "sheetName": pair["aTab"], "column": pair["aCol"]},
                "right": {"spreadsheetId": pair["b"], "sheetName": pair["bTab"], "column": pair["bCol"]},
            })
            saved = store.save(pair, result)
        except Exception as error:  # sekme/sütun değişmiş olabilir; çift hata olarak işaretlenir
            saved = store.save(pair, None, f"{type(error).__name__}: {str(error)[:150]}")
        measured += 1
        keys += saved["kind"] == "key"
        if pair.get("hypothesisId") and saved["kind"] != "error":
            best = max(saved["overlapA"] or 0, saved["overlapB"] or 0)
            best_by_hypothesis[pair["hypothesisId"]] = max(best_by_hypothesis.get(pair["hypothesisId"], 0), best)
    if hypotheses is not None:
        for hypothesis_id, best in best_by_hypothesis.items():
            hypotheses.record_measurement(hypothesis_id, best, threshold=KEY_THRESHOLD)
    return {"candidates": len(pairs), "measured": measured, "keyRelations": keys,
            "skippedFresh": len([p for p in pairs if p["pairKey"] in fresh])}
