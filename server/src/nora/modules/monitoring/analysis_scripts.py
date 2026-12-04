"""GAS analiz betikleri: ham veri çekmek yerine GAS içinde hesaplanan küçük sonuçları hafızaya yazar.

Betik seçimi sekme profilinden yapılır (sekme adından değil): tarih serisi varsa `matrix_summary`,
yoksa yeterince uzun tablolar için `long_table_summary`. Sonuç ham hücre içermez; kaynak dosya
zamanı ve betik sürümü aynıysa yeniden çalıştırılmaz. AI çağrısı yok.
"""
import time

KIND_PREFIX = "analysis:"
SCRIPT_VERSION = 1  # gas_project/src/modules/sheets/analysis_scripts.js ile birlikte yükselt
MIN_LONG_TABLE_ROWS = 1000
MAX_CALLS_PER_RUN = 12
MAX_CONSECUTIVE_FAILURES = 3


def _plan(tab: dict, profile: dict | None) -> tuple[str, dict] | None:
    """(betik, GAS parametreleri); uygun değilse None."""
    if not profile:
        return None
    columns = profile.get("columns", [])
    series = next((c["series"] for c in columns if c.get("series")), None)
    base = {"sheetName": tab["name"]}
    if series:
        return "matrix_summary", {**base, "dateHeaderStartColumn": series["firstColumn"]}
    if tab.get("dataRows", 0) >= MIN_LONG_TABLE_ROWS and not profile.get("columnsTruncated"):
        date_column = next((c["index"] for c in columns if c.get("inferredType") == "date"), None)
        return "long_table_summary", {**base, **({"dateColumn": date_column} if date_column else {})}
    return None


async def run_analysis_session(
    gas, registry, context_index, knowledge, source_ids: list[str], *, now: float | None = None
) -> dict:
    """Uygun sekmeler için analiz betiklerini çalıştırır; sonucu `analysis:<betik>:<sekme>` notu yazar."""
    now = time.time() if now is None else now
    total = {"analyzed": 0, "skipped": 0, "failed": 0, "calls": 0}
    failures = 0
    for sid in source_ids:
        cached = registry.cached_sheet_metadata(sid)
        if not cached:
            continue
        existing = {
            n["kind"]: n["payload"]
            for n in reversed(knowledge.list_notes(subject_id=sid, origin="system", limit=500))
            if n["kind"].startswith(KIND_PREFIX)
        }
        for tab in cached["tabs"]:
            sheet_id = str(tab.get("sheetId") or tab["name"])
            plan = _plan(tab, context_index.get_tab_profile(sid, sheet_id))
            if plan is None:
                continue
            script, params = plan
            kind = f"{KIND_PREFIX}{script}:{sheet_id}"
            modified_at = tab.get("modifiedAt")
            previous = existing.get(kind)
            if (
                previous and modified_at
                and previous.get("modifiedAt") == modified_at
                and previous.get("version") == SCRIPT_VERSION
            ):
                total["skipped"] += 1
                continue
            if total["calls"] >= MAX_CALLS_PER_RUN or failures >= MAX_CONSECUTIVE_FAILURES:
                total["skipped"] += 1
                continue
            total["calls"] += 1
            try:
                result = await gas.call(
                    f"sheet_{script}", {"spreadsheetId": sid, **params}
                )
                knowledge.add_note("tab", sid, kind, {
                    "script": script, "version": SCRIPT_VERSION, "tab": tab["name"],
                    "sheetId": sheet_id, "modifiedAt": modified_at, "analyzedAt": now,
                    "result": result,
                }, "system")
                total["analyzed"] += 1
                failures = 0
            except Exception:
                total["failed"] += 1
                failures += 1
    return {"status": "completed", **total, "aiCalls": 0, "estimatedTokens": 0}


def fact_line(payload: dict) -> str:
    """Ajan bağlamı için tek satırlık, ham hücre içermeyen özet."""
    result = payload["result"]
    if payload["script"] == "matrix_summary":
        layout = result["layout"]
        return (
            f"{payload['tab']}: matris, {result['employeeRows']} satır, "
            f"{layout['dateCount']} günlük tarih serisi ({layout['firstDate']}–{layout['lastDate']}, "
            f"{layout['dateStartColumn']}. sütundan), son dolu gün {result['lastFilledDate']}, "
            f"son doluya kadar {result['emptyDaysBeforeLastFilled']} boş gün."
        )
    dates = [
        f"{c['header']} {c['dates']['min']}–{c['dates']['max']}"
        for c in result["columns"] if c.get("dates")
    ][:3]
    return (
        f"{payload['tab']}: uzun tablo, {result['rowsScanned']} satır, "
        f"{result['columnsScanned']} sütun" + (f"; tarih aralığı: {'; '.join(dates)}." if dates else ".")
    )
