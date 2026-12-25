"""Kök 12 / 2. basamak: bileşik sorgu — birkaç salt okuma tablo sorgusu ve basit hesap tek araç çağrısında.

Model adımları (report_table_query parametreleri + `value`) ve hesapları (`expr`) JSON olarak verir. Her adım GAS'ta
salt okuma çalışır; hesabı Python'un `ast` ağacında yürüyen küçük bir yorumlayıcı yapar: yalnızca sayı, adım/hesap
adı, + - * / ve parantez. eval/exec, öznitelik, çağrı, dosya ve ağ erişimi yoktur. Gruplu adımlar anahtar değerine
(ör. para birimi) göre hizalanır; farklı para birimleri birbirine karışmaz. Sayılar modelin kafasından değil bu
sonuçtan gelir (uydurma sayı denetimi de bunları dayanaklı sayar). `NORA_COMPOSITE_QUERY=off` ile kapanır.
"""
from __future__ import annotations

import ast
import asyncio
import operator
import os
import re
import unicodedata

from nora.modules.catalog import fold
from nora.modules.knowledge.query_recipes import currency_group_by, tab_profile

MAX_STEPS = 4
MAX_COMPUTE = 6
MAX_EXPR = 200
NAME = re.compile(r"^[^\W\d]\w{0,29}$")  # Türkçe harf serbest (yüzde_oran); ast adları NFKC ile karşılaştırılır
VALUE = re.compile(r"^(count|(sum|min|max|avg|count):.+)$", re.S)  # başlıkta satır sonu olabilir
STEP_KEYS = {"project", "role", "spreadsheetId", "sheetName", "headerRow", "filters", "dateColumn", "period",
             "groupBy", "aggregates"}
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
_ALLOWED_NODES = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Constant, ast.Name, ast.Load, ast.Add, ast.Sub,
                  ast.Mult, ast.Div, ast.USub, ast.UAdd)

PROMPT = (
    "İki ya da daha çok sayının farkı, toplamı veya oranı istenirse (kasa giriş − çıkış, iki proje toplamı, durum "
    "yüzdesi, para birimine göre net) sayıları ayrı ayrı alıp kafadan hesaplama: report_composite_query ile adımları "
    "(her biri report_table_query parametreleri + value: count | sum:<sütun> | avg:<sütun> …) ve hesapları "
    "(expr: adım adları, sayılar, + - * /) tek çağrıda ver. Gruplu adımlar anahtar değerine (ör. para birimi) göre "
    "hizalanır; tutar toplamına para birimi kırılımı sistemce eklenir. Ortak alanlar (project, role, spreadsheetId, "
    "sheetName, dateColumn, period, groupBy) üst düzeyde verilirse tüm adımlara uygulanır; period için dateColumn şarttır. "
    "Sonuçtaki sayıları aynen kullan; missing varsa o anahtarda kayıt olmadığını söyle."
)


def enabled() -> bool:
    return os.getenv("NORA_COMPOSITE_QUERY", "on").strip().lower() != "off"


def declaration(types, filters_schema: dict, source_schema: dict):
    step = {
        "type": "object",
        "properties": {
            "id": {"type": "string", "description": "Adım adı (harf/rakam/_; hesapta bu adla anılır), örn. giris."},
            "value": {"type": "string", "description": "Adımın sayısı: count | sum:<sütun> | avg:<sütun> | min:<sütun> "
                      "| max:<sütun>."},
            **source_schema,
            "filters": filters_schema,
            "dateColumn": {"type": "string"},
            "period": {"type": "string"},
            "groupBy": {"type": "array", "items": {"type": "string"},
                        "description": "Hizalama anahtarı (ör. para birimi sütunu); adımlar aynı sayıda sütunla gruplanmalı."},
        },
        "required": ["id", "value", "sheetName"],
    }
    compute = {"type": "object", "properties": {
        "name": {"type": "string"},
        "expr": {"type": "string", "description": "Örn. giris - cikis, geldi / toplam * 100"},
    }, "required": ["name", "expr"]}
    return types.FunctionDeclaration(
        name="report_composite_query",
        description="Birkaç tablo sorgusunun sayısını tek çağrıda alır ve basit hesabı (fark, toplam, oran) sistem "
                    "yapar; gruplu sonuçları anahtar değerine (ör. para birimi) göre hizalar.",
        parameters={"type": "object", "properties": {
            "steps": {"type": "array", "items": step, "description": f"1-{MAX_STEPS} adım."},
            "compute": {"type": "array", "items": compute, "description": f"1-{MAX_COMPUTE} hesap, sırayla."},
        }, "required": ["steps", "compute"]},
    )


def _number(value):
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def step_table(result: dict, value: str) -> dict:
    """GAS sonucu → {"values": {anahtar: sayı}, "labels", "grouped", "fill", "truncated"}.

    Gruplu sonuçta olmayan anahtar, sum/count için 0'dır (o anahtarda kayıt yok); kesik sonuçta ya da
    min/max/avg'de bilinmez (None).
    """
    groups = result.get("groups")
    truncated = isinstance(groups, list) and bool(result.get("truncated"))  # gruplamasızda toplam tüm satırları kapsar
    if isinstance(groups, list):
        values, labels = {}, {}
        for group in groups:
            shown = tuple(str(part).strip() for part in group.get("key") or [])
            key = tuple(fold(part) for part in shown)
            values[key], labels[key] = _number(group.get(value)), shown
        additive = value == "count" or value.startswith(("sum:", "count:"))
        return {"values": values, "labels": labels, "grouped": True, "truncated": truncated,
                "fill": 0.0 if additive and not truncated else None}
    totals = result.get("totals") or {}
    number = _number(totals.get(value, result.get("matchedRows") if value == "count" else None))
    return {"values": {(): number}, "labels": {(): ()}, "grouped": False, "truncated": truncated, "fill": None}


def _check(expr: str, names: set[str]) -> ast.Expression:
    if not isinstance(expr, str) or not expr.strip() or len(expr) > MAX_EXPR:
        raise ValueError(f"expr boş ya da {MAX_EXPR} karakterden uzun")
    try:
        tree = ast.parse(expr.strip(), mode="eval")
    except SyntaxError as error:
        raise ValueError(f"expr çözümlenemedi: {expr[:60]}") from error
    for node in ast.walk(tree):
        if not isinstance(node, _ALLOWED_NODES):
            raise ValueError(f"expr'de izinsiz öğe: {type(node).__name__} (yalnızca sayı, ad, + - * / ve parantez)")
        if isinstance(node, ast.Constant) and _number(node.value) is None:
            raise ValueError("expr'de yalnızca sayı sabiti olabilir")
        if isinstance(node, ast.Name) and node.id not in names:
            raise ValueError(f"expr'de bilinmeyen ad: {node.id}")
    return tree


def _eval(node, env: dict):
    if isinstance(node, ast.Expression):
        return _eval(node.body, env)
    if isinstance(node, ast.Constant):
        return float(node.value)
    if isinstance(node, ast.Name):
        return env[node.id]
    if isinstance(node, ast.UnaryOp):
        value = _eval(node.operand, env)
        return None if value is None else (-value if isinstance(node.op, ast.USub) else value)
    left, right = _eval(node.left, env), _eval(node.right, env)
    if left is None or right is None or (isinstance(node.op, ast.Div) and right == 0):
        return None
    return _OPS[type(node.op)](left, right)


def evaluate(expr: str, tables: dict[str, dict]) -> tuple[dict, dict]:
    """expr'i anahtar başına hesaplar. Döner: (tablo, {anahtar: [eksik adlar]})."""
    tree = _check(expr, set(tables))
    used = sorted({node.id for node in ast.walk(tree) if isinstance(node, ast.Name)})
    grouped = [name for name in used if tables[name]["grouped"]]
    if len({len(next(iter(tables[name]["values"]), ())) for name in grouped if tables[name]["values"]}) > 1:
        raise ValueError(f"gruplu adımlar farklı sayıda sütunla gruplanmış: {', '.join(grouped)}")
    keys = list(dict.fromkeys(key for name in grouped for key in tables[name]["values"])) or [()]
    values, labels, missing = {}, {}, {}
    for key in keys:
        env = {}
        for name in used:
            table = tables[name]
            if not table["grouped"]:
                env[name] = table["values"].get(())
            elif key in table["values"]:
                env[name] = table["values"][key]
                labels.setdefault(key, table["labels"][key])
            else:
                env[name] = table["fill"]
                missing.setdefault(key, []).append(name)
        result = _eval(tree, env)
        values[key] = None if result is None else round(result, 4)
        labels.setdefault(key, ())
    table = {"values": values, "labels": labels, "grouped": bool(grouped), "truncated": False, "fill": None}
    return table, missing


def _label(parts: tuple) -> str:
    return " / ".join(part or "(boş)" for part in parts) or "(boş)"


def _shown(table: dict):
    if not table["grouped"]:
        return table["values"].get(())
    return {_label(table["labels"][key]): value for key, value in table["values"].items()}


async def run_composite(args: dict, *, gas, sources) -> dict:
    from nora.modules.reports.report_tools import _resolve

    steps, computes = args.get("steps"), args.get("compute")
    if not isinstance(steps, list) or not 1 <= len(steps) <= MAX_STEPS:
        raise ValueError(f"steps 1-{MAX_STEPS} adım olmalı")
    if not isinstance(computes, list) or not 1 <= len(computes) <= MAX_COMPUTE:
        raise ValueError(f"compute 1-{MAX_COMPUTE} hesap olmalı")
    shared = {key: args[key] for key in STEP_KEYS if args.get(key) not in (None, "", [])}  # model ortakları üste yazıyor
    db_path = getattr(sources, "db_path", None)
    calls, names = [], set()
    for step in steps:
        step = step if isinstance(step, dict) else {}
        name = unicodedata.normalize("NFKC", str(step.get("id") or ""))
        value = str(step.get("value") or "").strip().replace("\\n", " ")  # modelin düz metin "\n" yazdığı başlık
        if not NAME.match(name) or name in names:
            raise ValueError(f"adım adı geçersiz ya da tekrarlı: {name or '?'}")
        if not VALUE.match(value):
            raise ValueError(f"{name}: value count | sum:<sütun> | avg:<sütun> | min:<sütun> | max:<sütun> olmalı")
        own = {key: step[key] for key in STEP_KEYS if step.get(key) not in (None, "", [])}
        params = {**shared, **own}
        if ("project" in own or "role" in own) and "spreadsheetId" not in own:
            params.pop("spreadsheetId", None)  # adımın kendi projesi üstteki ID'yi ezer
        fn, _, column = value.partition(":")
        if column and not any(isinstance(a, dict) and a.get("fn") == fn and a.get("column") == column
                              for a in params.get("aggregates") or []):
            params["aggregates"] = [*(params.get("aggregates") or []), {"column": column, "fn": fn}]
        params = _resolve(params, sources)
        if db_path:  # farklı para birimleri toplanmasın (1. basamaktaki tarif korumasıyla aynı kural)
            columns = tab_profile(db_path, params["spreadsheetId"], str(params.get("sheetName") or ""))[0]
            if params.get("period") and not params.get("dateColumn"):  # #13: model dateColumn'u sık unutuyor
                dates = [column["header"] for column in columns if column.get("type") == "date"]
                if len(dates) != 1:
                    raise ValueError(f"{name}: period için dateColumn gerekli"
                                     + (f"; tarih sütunları: {', '.join(dates[:8])}" if dates else ""))
                params["dateColumn"] = dates[0]
            params["groupBy"] = currency_group_by([column["header"] for column in columns], params.get("aggregates"),
                                                  params.get("groupBy"))
        if not params.get("groupBy"):
            params.pop("groupBy", None)
            params["limit"] = 1  # yalnızca toplam gerekiyor; satır listesi taşınmasın
        names.add(name)
        calls.append((name, value, params))
    answers = await asyncio.gather(*(gas.call("sheet_table_query", params) for _, _, params in calls),
                                   return_exceptions=True)
    tables, shown_steps = {}, {}
    for (name, value, params), answer in zip(calls, answers):
        if isinstance(answer, Exception):
            raise ValueError(f"{name} adımı çalışmadı ({params.get('sheetName')}): {str(answer)[:240]}")
        answer = answer if isinstance(answer, dict) else {}
        if answer.get("error"):
            raise ValueError(f"{name} adımı çalışmadı ({params.get('sheetName')}): {str(answer['error'])[:240]}")
        tables[name] = step_table(answer, value)
        shown_steps[name] = {"sheetName": params.get("sheetName"), "value": value,
                             "matchedRows": answer.get("matchedRows"), "groupBy": answer.get("groupBy"),
                             **({"dateColumn": params["dateColumn"], "period": params.get("period")}
                                if params.get("dateColumn") else {}),
                             "truncated": tables[name]["truncated"], "result": _shown(tables[name])}
    results, missing = {}, {}
    for item in computes:
        item = item if isinstance(item, dict) else {}
        name = unicodedata.normalize("NFKC", str(item.get("name") or ""))
        if not NAME.match(name) or name in tables:
            raise ValueError(f"hesap adı geçersiz ya da adım/hesap adıyla aynı: {name or '?'}")
        tables[name], gaps = evaluate(str(item.get("expr") or ""), tables)
        results[name] = _shown(tables[name])
        if gaps:
            missing[name] = {_label(tables[name]["labels"][key]): who for key, who in gaps.items()}
    partial = any(table["truncated"] for table in tables.values())
    out = {"steps": shown_steps, "results": results, "truncated": partial,
           "note": "Hesabı sistem yaptı; sayıları bu sonuçtan aynen kullan."}
    if missing:
        out["missing"] = missing
        out["missingNote"] = "Adımda o anahtar için kayıt yok; sum/count 0 sayıldı (kesik sonuçta bilinmez: null)."
    if partial:
        out["truncatedNote"] = "Bir adım kesik döndü (100'den çok grup); eksik anahtarların değeri null."
    return out
