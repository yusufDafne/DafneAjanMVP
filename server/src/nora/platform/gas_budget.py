"""Kök 02: tüketici GAS kullanımının yumuşak bütçesi (son 24 saat, api_response_logs 'gas' kayıtları).

Google tüketici hesabında web app çağrı sayısı için açık bir üst sınır yok; ama toplam çalışma süresi ve
eşzamanlılık kotası var. Bu yüzden Nora kendi bütçesini tutar: %80'de gece ağır işleri (profil, ilişki
keşfi) ertelenir, sohbet ve kritik uyarı etkilenmez. Sınırlar ortam değişkeniyle ayarlanır.
"""
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from nora.platform.config import DATABASE_PATH

HEAVY_JOB_RATIO = 0.8


def _limit(name: str, default: int) -> int:
    try:
        return max(1, int(os.getenv(name, str(default))))
    except ValueError:
        return default


def usage(db_path: Path | str = DATABASE_PATH, now: float | None = None) -> dict:
    since = (now or time.time()) - 86400
    try:
        with closing(sqlite3.connect(db_path, timeout=10)) as connection:
            calls, millis = connection.execute(
                "SELECT COUNT(*), COALESCE(SUM(duration_ms), 0) FROM api_response_logs"
                " WHERE component = 'gas' AND occurred_at >= ?", (since,),
            ).fetchone()
    except sqlite3.OperationalError:
        calls, millis = 0, 0
    call_limit = _limit("NORA_GAS_DAILY_CALLS", 4000)
    seconds_limit = _limit("NORA_GAS_DAILY_SECONDS", 21600)
    seconds = round((millis or 0) / 1000)
    ratio = max(calls / call_limit, seconds / seconds_limit)
    return {"calls": calls, "callLimit": call_limit, "seconds": seconds, "secondsLimit": seconds_limit,
            "ratio": round(ratio, 3)}


def heavy_jobs_allowed(db_path: Path | str = DATABASE_PATH) -> bool:
    return usage(db_path)["ratio"] < HEAVY_JOB_RATIO
