"""Araç geliştirme takvimi (operatör, 2026-12-25): her araç gece fikir üretimine vadesi gelince girer.

Vadesi gelen araç `tool:<ad>` keşif sinyali olur. O gece araca dayanan fikir çıkarsa araç "verimli"dir,
aralık temel değere döner; çıkmazsa ertesi gece doygunluk adımı sayılır ve aralık katsayıyla uzar.
Biçimlendirme gibi çabuk doyan araçların profili ("fast") daha hızlı uzar ve daha geç üst sınıra ulaşır.
Yalnızca araç adı ve sayılar tutulur; içerik yok.
"""
import hashlib
import re
import sqlite3
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

from nora.modules.conversations import html_presenter

# profil: (temel gün, büyüme katsayısı, üst sınır gün)
PROFILES = {"fast": (7, 3, 120), "normal": (7, 2, 60)}
# Kodla çalışan, model çağırmayan araçlar da takvimdedir; doygunluğu çabuk olanlar burada işaretlenir.
TOOL_PROFILES = {html_presenter.TOOL_NAME: "fast"}
MAX_DUE = 3
_TOOL_NAME = re.compile(r"^[a-z_][a-z0-9_]{0,60}$")


def _days(day: str, count: int) -> str:
    return (date.fromisoformat(day) + timedelta(days=count)).isoformat()


class ToolCadenceStore:
    def __init__(self, db_path: Path | str):
        self.db_path = Path(db_path)
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection, connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS tool_dev_cadence (tool TEXT PRIMARY KEY, interval_days INTEGER NOT NULL, "
                "next_due_on TEXT NOT NULL, idle_streak INTEGER NOT NULL DEFAULT 0, offered_on TEXT)"
            )

    def due(self, day: str, usage: dict[str, dict]) -> list[dict]:
        """Bu gece gözden geçirilecek araçlar (en çok MAX_DUE); usage: araç → {uses, errors}."""
        tools = {name: usage.get(name, {}) for name in {*usage, *TOOL_PROFILES} if _TOOL_NAME.match(name)}
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection, connection:
            rows = {row[0]: row for row in connection.execute("SELECT * FROM tool_dev_cadence")}
            for name in tools:
                if name not in rows:  # ilk görülen aracı temel aralığa yay, hepsi aynı gece gelmesin
                    base = PROFILES[TOOL_PROFILES.get(name, "normal")][0]
                    offset = int(hashlib.sha256(name.encode()).hexdigest(), 16) % base
                    connection.execute("INSERT INTO tool_dev_cadence VALUES (?, ?, ?, 0, NULL)",
                                       (name, base, _days(day, offset)))
            # Önceki gece önerilip fikir çıkmayan araç: doygunluk adımı, aralık uzar.
            for name, interval, _due, idle, offered in connection.execute(
                "SELECT * FROM tool_dev_cadence WHERE offered_on IS NOT NULL AND offered_on < ?", (day,)
            ).fetchall():
                _base, growth, cap = PROFILES[TOOL_PROFILES.get(name, "normal")]
                longer = min(cap, interval * growth)
                connection.execute(
                    "UPDATE tool_dev_cadence SET interval_days = ?, next_due_on = ?, idle_streak = ?, offered_on = NULL "
                    "WHERE tool = ?", (longer, _days(day, longer), idle + 1, name))
            due = [row for row in connection.execute(
                "SELECT * FROM tool_dev_cadence WHERE next_due_on <= ?", (day,)) if row[0] in tools]
            due.sort(key=lambda row: (-int(tools[row[0]].get("errors") or 0), row[2], row[0]))
            due = due[:MAX_DUE]
            connection.executemany("UPDATE tool_dev_cadence SET offered_on = ? WHERE tool = ?",
                                   [(day, row[0]) for row in due])
        return [
            {"tool": name, "saturation": TOOL_PROFILES.get(name, "normal"), "intervalDays": interval,
             "idleStreak": idle, "uses": int(tools[name].get("uses") or 0),
             "errors": int(tools[name].get("errors") or 0)}
            for name, interval, _due, idle, _offered in due
        ]

    def record_outcome(self, day: str, signals: list[str]) -> None:
        """Üretilen fikir `tool:<ad>` sinyaline dayanıyorsa araç verimli: aralık temel değere döner."""
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection, connection:
            for signal in signals or []:
                if not str(signal).startswith("tool:"):
                    continue
                name = str(signal)[5:]
                base = PROFILES[TOOL_PROFILES.get(name, "normal")][0]
                connection.execute(
                    "UPDATE tool_dev_cadence SET interval_days = ?, next_due_on = ?, idle_streak = 0, offered_on = NULL "
                    "WHERE tool = ?", (base, _days(day, base), name))

    def all(self) -> list[dict]:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            return [{"tool": r[0], "intervalDays": r[1], "nextDueOn": r[2], "idleStreak": r[3], "offeredOn": r[4]}
                    for r in connection.execute("SELECT * FROM tool_dev_cadence ORDER BY next_due_on, tool")]
