"""Kök 10: kişi bazında denetim izi (içeriksiz) ve KVKK talepleri (verilerim / unut, admin onaylı).

audit_events: kim (kişi kaydı ya da 'tanınmayan'), hangi araç, hangi kaynak, izinli mi reddedildi mi.
Mesaj, cevap ya da hücre değeri yazılmaz.
"""
from __future__ import annotations

import json
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from nora.platform.config import DATABASE_PATH
from nora.platform.database.connection import database_connection

_SCHEMA = """
CREATE TABLE IF NOT EXISTS audit_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    resource TEXT NOT NULL DEFAULT '',
    decision TEXT NOT NULL,
    at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_audit_events_user ON audit_events (user_id, at);
"""


class AuditStore:
    def __init__(self, db_path: Path | str = DATABASE_PATH):
        self.db_path = Path(db_path)
        with database_connection(self.db_path) as connection:
            connection.executescript(_SCHEMA)

    def record(self, *, user: dict | None, admin: bool, action: str, resource: str = "", decision: str = "allowed"):
        try:
            with database_connection(self.db_path) as connection:
                connection.execute(
                    "INSERT INTO audit_events (user_id, actor, action, resource, decision, at) VALUES (?, ?, ?, ?, ?, ?)",
                    ((user or {}).get("id"), "admin" if admin else ("user" if user else "unrecognized"),
                     action[:80], resource[:120], decision[:20], time.time()),
                )
        except sqlite3.Error:  # denetim izi yazılamazsa sohbet durmaz
            pass

    def list(self, *, user_id: int | None = None, limit: int = 100) -> list[dict]:
        query, args = "SELECT * FROM audit_events", []
        if user_id is not None:
            query, args = query + " WHERE user_id = ?", [user_id]
        with database_connection(self.db_path) as connection:
            rows = connection.execute(query + " ORDER BY id DESC LIMIT ?", (*args, limit)).fetchall()
        return [{"userId": r["user_id"], "actor": r["actor"], "action": r["action"], "resource": r["resource"],
                 "decision": r["decision"], "at": r["at"]} for r in rows]


def _table_exists(connection, name: str) -> bool:
    return bool(connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone())


def export_user_data(db_path: Path | str, user: dict) -> dict:
    """'Verilerim': kişi kaydı, kişi hafızası, denetim izi (içeriksiz) ve abonelikler."""
    memory_key = f"user:{user['id']}"
    result = {"person": {k: user[k] for k in ("name", "email", "title", "status", "scopes", "notes")}}
    with closing(sqlite3.connect(db_path, timeout=10)) as connection:
        connection.row_factory = sqlite3.Row
        if _table_exists(connection, "ip_memory_messages"):
            result["memory"] = [dict(r) for r in connection.execute(
                "SELECT role, content, created_at FROM ip_memory_messages WHERE memory_key = ? ORDER BY id",
                (memory_key,))]
        if _table_exists(connection, "audit_events"):
            result["audit"] = [dict(r) for r in connection.execute(
                "SELECT action, resource, decision, at FROM audit_events WHERE user_id = ? ORDER BY id DESC LIMIT 500",
                (user["id"],))]
        if _table_exists(connection, "subscriptions") and user.get("email"):
            result["subscriptions"] = [dict(r) for r in connection.execute(
                "SELECT check_id, project, cadence, active FROM subscriptions WHERE email = ?", (user["email"],))]
    return json.loads(json.dumps(result, default=str))


def forget_user_data(db_path: Path | str, user: dict) -> dict:
    """'Unut': kişi hafızası ve abonelikler silinir, alışkanlık notları boşaltılır; denetim izi kalır."""
    removed = {}
    with closing(sqlite3.connect(db_path, timeout=10)) as connection:
        with connection:
            if _table_exists(connection, "ip_memory_messages"):
                removed["memory"] = connection.execute(
                    "DELETE FROM ip_memory_messages WHERE memory_key = ?", (f"user:{user['id']}",)).rowcount
            if _table_exists(connection, "subscriptions") and user.get("email"):
                removed["subscriptions"] = connection.execute(
                    "DELETE FROM subscriptions WHERE email = ?", (user["email"],)).rowcount
            if _table_exists(connection, "nora_users"):
                connection.execute("UPDATE nora_users SET notes_json = '[]', updated_at = ? WHERE id = ?",
                                   (time.time(), user["id"]))
    return removed
