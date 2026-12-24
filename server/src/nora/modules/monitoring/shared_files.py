"""Kök 02/06: Nora hesabıyla paylaşılmış dosyaların listesi ("Yeni paylaşılanlar").

Paylaşım = izin. GAS yalnızca metadata döndürür. Varsayılan (operatör kararı a): admin tek tıkla kaydeder;
dosya kendiliğinden kaydedilmez. Paylaşım listesinde olmamak tek başına iptal sayılmaz (bağlantıyla ya da
paylaşılan Drive'dan erişilen dosya listede görünmez); iptal mevcut metadata/erişim akışıyla doğrulanır.
"""
from __future__ import annotations

import time
from pathlib import Path

from nora.platform.config import DATABASE_PATH
from nora.platform.database.connection import database_connection

STATUSES = ("new", "registered", "ignored", "missing")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS shared_files (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    owner_domain TEXT NOT NULL DEFAULT '',
    last_updated TEXT,
    first_seen REAL NOT NULL,
    last_seen REAL NOT NULL,
    status TEXT NOT NULL
);
"""


class SharedFileStore:
    def __init__(self, db_path: Path | str = DATABASE_PATH):
        self.db_path = Path(db_path)
        with database_connection(self.db_path) as connection:
            connection.executescript(_SCHEMA)

    def sync(self, items: list[dict], registered_ids: set[str], knowledge_ids: set[str] | None = None) -> dict:
        """Listeyi kaydeder; yeni görülenler ve listeden düşen kayıtlı dosyalar döner."""
        now = time.time()
        known_ids = set(registered_ids) | set(knowledge_ids or ())
        seen = set()
        new = []
        with database_connection(self.db_path) as connection:
            existing = {row["id"]: row for row in connection.execute("SELECT * FROM shared_files")}
            for item in items:
                file_id = str(item.get("id") or "").strip()
                if not file_id:
                    continue
                seen.add(file_id)
                status = "registered" if file_id in known_ids else (
                    existing[file_id]["status"] if file_id in existing and existing[file_id]["status"] != "missing"
                    else "new"
                )
                if file_id not in existing and status == "new":
                    new.append({"id": file_id, "name": item.get("name"), "kind": item.get("kind")})
                connection.execute(
                    "INSERT INTO shared_files (id, name, kind, owner_domain, last_updated, first_seen, last_seen, status)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (id) DO UPDATE SET name = excluded.name,"
                    " kind = excluded.kind, owner_domain = excluded.owner_domain,"
                    " last_updated = excluded.last_updated, last_seen = excluded.last_seen, status = excluded.status",
                    (file_id, str(item.get("name") or "")[:200], str(item.get("kind") or "other")[:10],
                     str(item.get("ownerDomain") or "")[:100], item.get("lastUpdated"), now, now, status),
                )
            missing = [file_id for file_id in existing if file_id not in seen and existing[file_id]["status"] != "missing"]
            for file_id in missing:
                connection.execute("UPDATE shared_files SET status = 'missing' WHERE id = ?", (file_id,))
        return {"seen": len(seen), "new": new,
                "missingRegistered": [file_id for file_id in missing if file_id in known_ids]}

    def list(self, status: str | None = None) -> list[dict]:
        query, args = "SELECT * FROM shared_files", []
        if status:
            query, args = query + " WHERE status = ?", [status]
        with database_connection(self.db_path) as connection:
            rows = connection.execute(query + " ORDER BY first_seen DESC", args).fetchall()
        return [{"id": r["id"], "name": r["name"], "kind": r["kind"], "ownerDomain": r["owner_domain"],
                 "lastUpdated": r["last_updated"], "firstSeen": r["first_seen"], "status": r["status"]} for r in rows]

    def get(self, file_id: str) -> dict | None:
        return next((item for item in self.list() if item["id"] == file_id), None)

    def set_status(self, file_id: str, status: str) -> bool:
        if status not in STATUSES:
            raise ValueError(f"Durum: {', '.join(STATUSES)}")
        with database_connection(self.db_path) as connection:
            return connection.execute("UPDATE shared_files SET status = ? WHERE id = ?", (status, file_id)).rowcount > 0
