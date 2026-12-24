"""Kök 07: denetim aboneliği ve gece denetiminin kime gideceği.

- Alıcılar Nora'nın kendi tablolarından gelir (abonelik + admin'in varsayılan aboneleri); tahmini kişi
  eşlemesi (`notify_contacts` bayrağı) artık yalnızca öneridir, gönderim yapmaz.
- Kişi başına günde en çok bir özet; kota darsa sıralama admin → yönetici → diğer; kısılan alıcı
  ertesi gün önce gelir (`digest_deferrals`).
- Eylem bağlantısı yalnızca admin'in girdiği şablondan (catalog_links); serbest URL üretilmez.
"""
from __future__ import annotations

import time
from pathlib import Path
from urllib.parse import quote, urlencode

from nora.modules.catalog import fold
from nora.platform.config import DATABASE_PATH
from nora.platform.database.connection import database_connection

CADENCES = ("daily", "weekly")
MANAGER_MARKERS = ("mudur", "yonetici", "sef", "koordinator", "manager", "direktor")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS subscriptions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL,
    check_id TEXT NOT NULL,
    project TEXT NOT NULL DEFAULT '',
    cadence TEXT NOT NULL DEFAULT 'daily',
    channel TEXT NOT NULL DEFAULT 'email',
    origin TEXT NOT NULL DEFAULT 'user',
    active INTEGER NOT NULL DEFAULT 1,
    created_at REAL NOT NULL,
    UNIQUE (email, check_id, project)
);
CREATE TABLE IF NOT EXISTS digest_deferrals (
    email TEXT PRIMARY KEY,
    deferred_at REAL NOT NULL
);
"""


class SubscriptionStore:
    def __init__(self, db_path: Path | str = DATABASE_PATH):
        self.db_path = Path(db_path)
        with database_connection(self.db_path) as connection:
            connection.executescript(_SCHEMA)

    def subscribe(self, email: str, check_id: str, *, project: str = "", cadence: str = "daily",
                  origin: str = "user") -> dict:
        if "@" not in str(email or ""):
            raise ValueError("Abonelik için kişi kaydında e-posta gerekli")
        if cadence not in CADENCES:
            raise ValueError(f"Sıklık: {', '.join(CADENCES)}")
        with database_connection(self.db_path) as connection:
            connection.execute(
                "INSERT INTO subscriptions (email, check_id, project, cadence, origin, active, created_at)"
                " VALUES (?, ?, ?, ?, ?, 1, ?) ON CONFLICT (email, check_id, project) DO UPDATE SET"
                " cadence = excluded.cadence, active = 1",
                (email.lower(), check_id, project, cadence, origin, time.time()),
            )
        return {"email": email.lower(), "checkId": check_id, "project": project, "cadence": cadence}

    def unsubscribe(self, email: str, check_id: str | None = None, project: str | None = None) -> int:
        query, args = "UPDATE subscriptions SET active = 0 WHERE email = ?", [email.lower()]
        if check_id:
            query, args = query + " AND check_id = ?", args + [check_id]
        if project is not None:
            query, args = query + " AND project = ?", args + [project]
        with database_connection(self.db_path) as connection:
            return connection.execute(query, args).rowcount

    def list(self, email: str | None = None, *, active_only: bool = True) -> list[dict]:
        clauses, args = [], []
        if email:
            clauses.append("email = ?")
            args.append(email.lower())
        if active_only:
            clauses.append("active = 1")
        query = "SELECT * FROM subscriptions" + (" WHERE " + " AND ".join(clauses) if clauses else "")
        with database_connection(self.db_path) as connection:
            rows = connection.execute(query + " ORDER BY email, check_id", args).fetchall()
        return [{"email": r["email"], "checkId": r["check_id"], "project": r["project"], "cadence": r["cadence"],
                 "origin": r["origin"]} for r in rows]

    def recipients(self, check_id: str, project: str, *, weekday: int | None = None) -> set[str]:
        weekday = time.localtime().tm_wday if weekday is None else weekday
        return {
            item["email"] for item in self.list()
            if item["checkId"] == check_id and item["project"] in ("", project)
            and (item["cadence"] == "daily" or weekday == 0)
        }

    def deferred(self) -> set[str]:
        with database_connection(self.db_path) as connection:
            return {r[0] for r in connection.execute("SELECT email FROM digest_deferrals")}

    def set_deferred(self, emails: list[str], served: list[str]) -> None:
        with database_connection(self.db_path) as connection:
            connection.executemany("DELETE FROM digest_deferrals WHERE email = ?", [(e,) for e in served])
            connection.executemany("INSERT OR REPLACE INTO digest_deferrals (email, deferred_at) VALUES (?, ?)",
                                   [(e, time.time()) for e in emails])


def recipient_rank(email: str, people: list[dict], admin_email: str, deferred: set[str]) -> tuple:
    """Kota darken sıra: dünden kısılan → admin → yönetici → diğer."""
    person = next((p for p in people if (p.get("email") or "").lower() == email), None)
    title = fold((person or {}).get("title") or "")
    tier = 0 if email == admin_email.lower() or (person or {}).get("isAdmin") else (
        1 if any(marker in title for marker in MANAGER_MARKERS) else 2)
    return (0 if email in deferred else 1, tier, email)


def build_action_link(link: dict, values: dict | None = None) -> dict:
    """Ön doldurma yalnızca Google Forms entry.* alanlarına; bilinmeyen alan reddedilir."""
    values = values or {}
    fields = link.get("prefillFields") or {}
    unknown = sorted(set(values) - set(fields))
    if unknown:
        raise ValueError(f"Şablonda olmayan alan: {', '.join(unknown)} (tanımlı: {', '.join(fields) or 'yok'})")
    url = link["url"]
    if values:
        query = urlencode({fields[name]: str(value)[:500] for name, value in values.items()}, quote_via=quote)
        url = f"{url}{'&' if '?' in url else '?'}usp=pp_url&{query}"
    return {"title": link["title"], "url": url,
            "note": "Formu/ekranı hazırladım; gönder düğmesine sizin basmanız gerekiyor. Nora kaydı kendisi yapmaz."}
