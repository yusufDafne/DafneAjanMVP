"""Kök 12 / 1. basamak: sorgu tarifleri — "bu sekmeye şu soru gelirse şu araç, şu parametre".

Gece: sekmenin başlıkları ve türlerinden (hücre değeri yok) 2–3 tipik soru + `sheet_table_query` parametresi
üretilir, parametreler yalnızca var olan başlıklara ve izinli alanlara karşı doğrulanır, GAS'ta salt okuma ile bir
kez çalıştırılır. Çalışan `verified`, boş dönen `empty`, hata veren `failed` (araç boşluğu kartı) olur; yalnızca
satır sayısı saklanır. Sekme yapısı değişince tarif `stale` olur. Sohbette `find_registered_sources` doğrulanmış
tarifleri döndürür (`NORA_QUERY_RECIPES=on`).
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

from nora.modules.catalog import fold, tokens
from nora.platform.config import DATABASE_PATH
from nora.platform.database.connection import database_connection

RECIPES_PER_TAB = 3
ALLOWED_ARGS = {"filters", "select", "sort", "limit", "groupBy", "aggregates", "dateColumn", "period", "headerRow"}
FILTER_OPS = {"eq", "ne", "in", "contains", "empty", "notEmpty", "isTrue", "isFalse", "gt", "lt", "between",
              "eqColumn", "neColumn", "gtColumn", "ltColumn"}
AGG_FNS = {"sum", "min", "max", "avg", "count"}
PERIOD = re.compile(r"^(today|yesterday|this_month|last_month|month:\d{4}-\d{2}|last_n_days:\d{1,3}|range:\d{4}-\d{2}-\d{2}\.\.\d{4}-\d{2}-\d{2})$")
STATUSES = ("verified", "empty", "failed", "stale")

GENERATE_INSTRUCTION = (
    "Bir şirketin paylaşılan e-tablo sekmesi için, çalışanların bu sekmeye soracağı 2-3 tipik soruyu ve her birini "
    "cevaplayan tablo sorgusunu üret. Girdi: sekme adı, başlıklar ve sütun türleri (hücre değeri yok), varsa notlar. "
    "Yalnızca verilen başlık adlarını birebir kullan; başlık uydurma. Sorgu alanları: filters [{column, op, value?}] "
    "(op: eq, ne, contains, notEmpty, empty, gt, lt, isTrue, isFalse), select [başlıklar], sort {by, dir: "
    "asc|desc}, limit (1-50), groupBy [başlıklar], aggregates [{column, fn: sum|min|max|avg|count}], dateColumn + period "
    "(today | this_month | last_month | month:YYYY-MM | last_n_days:N). 'En son/en yeni' soruları için tarih sütununda "
    "notEmpty filtresi + sort desc + limit 1 kullan; toplam/sayı soruları için aggregates; değer bilmediğin filtre "
    "(eq ile belirli metin) kullanma. Yalnızca JSON dizi döndür: "
    '[{"question": "<=120 karakter Türkçe", "args": {...}}]'
)


def enabled() -> bool:
    return os.getenv("NORA_QUERY_RECIPES", "on").strip().lower() != "off"


def validate_args(args: dict, headers: list[str]) -> dict:
    """Var olmayan başlık, izinsiz alan ya da operatör → ValueError (uydurulmuş tarif kaydedilmez)."""
    if not isinstance(args, dict) or set(args) - ALLOWED_ARGS:
        raise ValueError(f"izinsiz alan: {sorted(set(args) - ALLOWED_ARGS) if isinstance(args, dict) else args}")
    known = {h.strip() for h in headers if str(h).strip()}

    def column(name):
        if str(name).strip() not in known:
            raise ValueError(f"başlık yok: {name}")
        return str(name).strip()

    clean = {}
    for item in args.get("filters") or []:
        if not isinstance(item, dict) or item.get("op") not in FILTER_OPS:
            raise ValueError(f"filtre geçersiz: {item}")
        entry = {"column": column(item.get("column")), "op": item["op"]}
        for key in ("value", "other", "from", "to"):
            if item.get(key) not in (None, ""):
                entry[key] = column(item[key]) if key == "other" else str(item[key])[:120]
        clean.setdefault("filters", []).append(entry)
    if args.get("select"):
        clean["select"] = [column(name) for name in args["select"]][:12]
    if args.get("groupBy"):
        clean["groupBy"] = [column(name) for name in args["groupBy"]][:3]
    for item in args.get("aggregates") or []:
        if not isinstance(item, dict) or item.get("fn") not in AGG_FNS:
            raise ValueError(f"toplama geçersiz: {item}")
        clean.setdefault("aggregates", []).append({"column": column(item.get("column")), "fn": item["fn"]})
    if args.get("sort"):
        sort = args["sort"]
        direction = sort.get("dir", sort.get("direction", "desc")) if isinstance(sort, dict) else None
        if direction not in ("asc", "desc"):
            raise ValueError(f"sıralama geçersiz: {sort}")
        clean["sort"] = {"by": column(sort.get("by")), "dir": direction}  # GAS alanı "dir"
    if args.get("dateColumn"):
        if not PERIOD.match(str(args.get("period") or "")):
            raise ValueError(f"dönem geçersiz: {args.get('period')}")
        clean["dateColumn"], clean["period"] = column(args["dateColumn"]), args["period"]
    if args.get("limit") is not None:
        clean["limit"] = max(1, min(int(args["limit"]), 50))
    if args.get("headerRow"):
        clean["headerRow"] = int(args["headerRow"])
    if not clean:
        raise ValueError("boş sorgu")
    group_by = currency_group_by(known, clean.get("aggregates", []), clean.get("groupBy", []))
    if group_by:
        clean["groupBy"] = group_by
    return clean


def currency_group_by(headers, aggregates: list, group_by: list) -> list:
    """Farklı para birimleri toplanmaz: tutar toplayan/ortalayan sorguya para birimi kırılımı eklenir."""
    currency = next((h for h in headers if re.search(r"para birimi|currency", fold(h))), None)  # "PARA BİRİMİ" dahil
    money = re.compile(r"tutar|fiyat|bedel|amount|odeme|maliyet|ucret")
    group_by = list(group_by or [])
    if currency and fold(currency) not in {fold(g) for g in group_by} and any(
            isinstance(a, dict) and a.get("fn") in ("sum", "avg") and money.search(fold(a.get("column")))
            for a in aggregates or []):
        group_by = [currency, *group_by][:3]
    return group_by


def parse_recipes(text: str, headers: list[str]) -> tuple[list[dict], list[str]]:
    try:
        data = json.loads(str(text or "").strip().removeprefix("```json").removesuffix("```").strip())
    except ValueError:
        return [], ["model JSON döndürmedi"]
    recipes, rejected = [], []
    for raw in data[:RECIPES_PER_TAB] if isinstance(data, list) else []:
        question = str((raw or {}).get("question") or "").strip()[:160] if isinstance(raw, dict) else ""
        try:
            if not question:
                raise ValueError("soru yok")
            recipes.append({"question": question, "args": validate_args(raw.get("args") or {}, headers)})
        except (ValueError, TypeError) as error:
            rejected.append(f"{question[:60] or '?'}: {error}")
    return recipes, rejected


_SCHEMA = """
CREATE TABLE IF NOT EXISTS query_recipes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    spreadsheet_id TEXT NOT NULL,
    sheet_name TEXT NOT NULL,
    question TEXT NOT NULL,
    tool TEXT NOT NULL DEFAULT 'sheet_table_query',
    args_json TEXT NOT NULL,
    status TEXT NOT NULL,
    matched_rows INTEGER,
    failure TEXT,
    fingerprint TEXT,
    verified_at REAL,
    created_at REAL NOT NULL,
    UNIQUE (spreadsheet_id, sheet_name, question)
);
"""


class RecipeStore:
    def __init__(self, db_path: Path | str = DATABASE_PATH):
        self.db_path = Path(db_path)
        with database_connection(self.db_path) as connection:
            connection.executescript(_SCHEMA)

    def save(self, spreadsheet_id: str, sheet_name: str, recipe: dict, *, status: str, matched_rows: int | None,
             failure: str | None, fingerprint: str | None) -> None:
        with database_connection(self.db_path) as connection:
            connection.execute(
                "INSERT INTO query_recipes (spreadsheet_id, sheet_name, question, args_json, status, matched_rows,"
                " failure, fingerprint, verified_at, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT (spreadsheet_id, sheet_name, question) DO UPDATE SET args_json = excluded.args_json,"
                " status = excluded.status, matched_rows = excluded.matched_rows, failure = excluded.failure,"
                " fingerprint = excluded.fingerprint, verified_at = excluded.verified_at",
                (spreadsheet_id, sheet_name, recipe["question"], json.dumps(recipe["args"], ensure_ascii=False), status,
                 matched_rows, (failure or "")[:240] or None, fingerprint, time.time(), time.time()),
            )

    def list(self, spreadsheet_id: str | None = None, *, status: str | None = None) -> list[dict]:
        clauses, args = [], []
        if spreadsheet_id:
            clauses.append("spreadsheet_id = ?")
            args.append(spreadsheet_id)
        if status:
            clauses.append("status = ?")
            args.append(status)
        query = "SELECT * FROM query_recipes" + (" WHERE " + " AND ".join(clauses) if clauses else "")
        with database_connection(self.db_path) as connection:
            rows = connection.execute(query + " ORDER BY spreadsheet_id, sheet_name, id", args).fetchall()
        return [{"id": r["id"], "spreadsheetId": r["spreadsheet_id"], "sheetName": r["sheet_name"],
                 "question": r["question"], "tool": r["tool"], "args": json.loads(r["args_json"]),
                 "status": r["status"], "matchedRows": r["matched_rows"], "failure": r["failure"],
                 "fingerprint": r["fingerprint"], "verifiedAt": r["verified_at"]} for r in rows]

    def tabs_with_recipes(self) -> set[tuple[str, str]]:
        with database_connection(self.db_path) as connection:
            return {(r[0], r[1]) for r in connection.execute("SELECT DISTINCT spreadsheet_id, sheet_name FROM query_recipes")}

    def mark_stale(self, spreadsheet_id: str, sheet_name: str, fingerprint: str | None) -> int:
        with database_connection(self.db_path) as connection:
            return connection.execute(
                "UPDATE query_recipes SET status = 'stale' WHERE spreadsheet_id = ? AND sheet_name = ?"
                " AND COALESCE(fingerprint, '') != COALESCE(?, '') AND status != 'stale'",
                (spreadsheet_id, sheet_name, fingerprint),
            ).rowcount

    def for_chat(self, spreadsheet_id: str, message: str, limit: int = 4) -> list[dict]:
        """Sohbet için doğrulanmış tarifler: Türkçe eklere dayanıklı (5 harflik kök) benzerlik, sekme başına en iyisi."""
        stem = lambda text: {token[:5] for token in tokens(text)}  # noqa: E731 — "hareket" ~ "hareketinin"
        wanted = stem(message)
        best: dict[str, tuple[int, dict]] = {}
        for recipe in self.list(spreadsheet_id, status="verified"):
            score = len(wanted & stem(recipe["question"]))
            if recipe["sheetName"] not in best or score > best[recipe["sheetName"]][0]:
                best[recipe["sheetName"]] = (score, recipe)
        ranked = sorted(best.values(), key=lambda item: -item[0])
        return [{"question": r["question"], "tool": "report_table_query",
                 "args": {"spreadsheetId": r["spreadsheetId"], "sheetName": r["sheetName"], **r["args"]}}
                for _, r in ranked[:limit]]


async def verify(gas, store: RecipeStore, spreadsheet_id: str, sheet_name: str, recipe: dict,
                 fingerprint: str | None) -> str:
    """Tarifi GAS'ta salt okuma ile çalıştırır; yalnızca satır sayısı saklanır."""
    try:
        result = await gas.call("sheet_table_query", {"spreadsheetId": spreadsheet_id, "sheetName": sheet_name,
                                                      **recipe["args"]})
        matched = int((result or {}).get("matchedRows") or 0)
        status = "verified" if matched or (result or {}).get("groups") else "empty"
        store.save(spreadsheet_id, sheet_name, recipe, status=status, matched_rows=matched, failure=None,
                   fingerprint=fingerprint)
        return status
    except Exception as error:  # GAS hatası tarifi "failed" yapar; araç boşluğu kartına gider
        store.save(spreadsheet_id, sheet_name, recipe, status="failed", matched_rows=None,
                   failure=f"{type(error).__name__}: {str(error)[:200]}", fingerprint=fingerprint)
        return "failed"


def tab_profile(db_path: Path | str, spreadsheet_id: str, sheet_name: str) -> tuple[list[dict], str | None]:
    """Sütun başlığı + çıkarılmış tür + boşluk oranı (değer yok) ve sekmenin yapı parmak izi."""
    import sqlite3
    from contextlib import closing
    with closing(sqlite3.connect(db_path, timeout=10)) as connection:
        row = connection.execute(
            "SELECT sheet_id, structural_fingerprint FROM sheet_tab_profiles WHERE spreadsheet_id = ? AND sheet_name = ?",
            (spreadsheet_id, sheet_name),
        ).fetchone()
        if not row:
            return [], None
        columns = []
        for header, profile_json in connection.execute(
            "SELECT header, profile_json FROM sheet_column_profiles WHERE spreadsheet_id = ? AND sheet_id = ?"
            " ORDER BY column_index", (spreadsheet_id, row[0]),
        ):
            profile = json.loads(profile_json or "{}")
            if str(header or "").strip():
                columns.append({"header": header, "type": profile.get("inferredType"),
                                "emptyRate": profile.get("emptyRate")})
    return columns, row[1]


async def generate_for_tab(agent, gas, store: RecipeStore, source: dict, tab: dict, loop=None) -> dict:
    """Bir sekme için tarif üretir ve doğrular; çalışmayan tarif araç boşluğu kartı olur."""
    from nora.modules.monitoring.knowledge_notes import KnowledgeStore
    columns, fingerprint = tab_profile(store.db_path, source["spreadsheetId"], tab["name"])
    headers = [column["header"] for column in columns] or [h for h in tab.get("headers") or [] if str(h).strip()]
    if not headers:
        return {"status": "no_profile"}
    notes = KnowledgeStore(store.db_path).hint_texts(source["spreadsheetId"])
    payload = json.dumps({
        "source": source["displayName"], "tab": tab["name"], "rows": tab.get("dataRows"),
        "columns": columns or [{"header": h} for h in headers],
        "notes": [n.get("text") if isinstance(n, dict) else str(n) for n in (notes or [])][:6],
    }, ensure_ascii=False, default=str)
    text = agent.generate_query_recipes(GENERATE_INSTRUCTION, payload)
    if text is None:
        return {"status": "model_unavailable"}
    recipes, rejected = parse_recipes(text, headers)
    outcomes = {"verified": 0, "empty": 0, "failed": 0, "rejected": len(rejected)}
    for recipe in recipes:
        status = await verify(gas, store, source["spreadsheetId"], tab["name"], recipe, fingerprint)
        outcomes[status] += 1
        if status == "failed" and loop is not None:
            failure = next((r["failure"] for r in store.list(source["spreadsheetId"], status="failed")
                            if r["question"] == recipe["question"]), "")
            loop.record_tool_gap(source["displayName"], tab["name"], recipe["question"], failure or "")
    return outcomes
