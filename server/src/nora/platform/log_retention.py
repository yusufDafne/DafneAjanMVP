"""Kök 10 (R6): AI ve GAS istek/yanıt kayıtları için kademeli saklama.

0–7 gün tam kayıt; 7–30 gün yalnızca meta veri (gövdeler boşaltılır); 30 gün sonra silme. Admin'in
"sakla" dediği koşu (run_id) kalıcıdır. `NORA_AI_LOG_RETENTION`: `dry-run` (varsayılan: yalnızca sayar,
hiçbir şey silinmez) | `on` (uygular) | `off`. Silme geri alınamaz; açmak operatör kararıdır.
"""
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from nora.platform.config import DATABASE_PATH

FULL_DAYS = 7
META_DAYS = 30


def mode() -> str:
    value = os.getenv("NORA_AI_LOG_RETENTION", "dry-run").strip().lower()
    return value if value in {"on", "off", "dry-run"} else "dry-run"


def _ensure(connection) -> None:
    connection.execute("CREATE TABLE IF NOT EXISTS ai_exchange_keep (run_id TEXT PRIMARY KEY, kept_at REAL NOT NULL)")


def keep_run(run_id: str, db_path: Path | str = DATABASE_PATH) -> None:
    with closing(sqlite3.connect(db_path, timeout=10)) as connection:
        with connection:
            _ensure(connection)
            connection.execute("INSERT OR REPLACE INTO ai_exchange_keep (run_id, kept_at) VALUES (?, ?)",
                               (run_id, time.time()))


def apply_retention(db_path: Path | str = DATABASE_PATH, *, now: float | None = None,
                    run_mode: str | None = None) -> dict:
    run_mode = run_mode or mode()
    if run_mode == "off":
        return {"mode": "off"}
    now = now or time.time()
    full_cutoff = now - FULL_DAYS * 86400
    meta_cutoff = now - META_DAYS * 86400
    kept = "(run_id IS NULL OR run_id NOT IN (SELECT run_id FROM ai_exchange_keep))"
    statements = {
        "aiStripped": (f"FROM ai_exchanges WHERE created_at < ? AND created_at >= ? AND {kept}"
                       " AND (request_json IS NOT NULL OR response_json IS NOT NULL)", (full_cutoff, meta_cutoff)),
        "aiDeleted": (f"FROM ai_exchanges WHERE created_at < ? AND {kept}", (meta_cutoff,)),
        "gasStripped": ("FROM api_response_logs WHERE occurred_at < ? AND occurred_at >= ?"
                        " AND (request_json IS NOT NULL OR response_json IS NOT NULL)", (full_cutoff, meta_cutoff)),
        "gasDeleted": ("FROM api_response_logs WHERE occurred_at < ?", (meta_cutoff,)),
    }
    result = {"mode": run_mode}
    with closing(sqlite3.connect(db_path, timeout=30)) as connection:
        with connection:
            _ensure(connection)
            for key, (clause, args) in statements.items():
                try:
                    result[key] = connection.execute(f"SELECT COUNT(*) {clause}", args).fetchone()[0]
                    if run_mode != "on" or not result[key]:
                        continue
                    table = clause.split()[1]
                    where = clause.split(" WHERE ", 1)[1]
                    if key.endswith("Stripped"):
                        connection.execute(f"UPDATE {table} SET request_json = NULL, response_json = NULL WHERE {where}", args)
                    else:
                        connection.execute(f"DELETE FROM {table} WHERE {where}", args)
                except sqlite3.OperationalError:
                    result[key] = None  # tablo yok (test/ilk kurulum)
    return result
