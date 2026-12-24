"""Kök 01: admin'in doğal dille beslediği kişi kaydı (pilot ekip), kapsamlar, alışkanlık notları, denetim izi.

Veri yetkisini yönetici tabloyu Nora'yla paylaşarak verir; kapsam, Nora içinde hangi kullanıcının hangi
paylaşılmış kaynağı görebileceğini belirler. Alışkanlık notu bağlam içindir, yetki vermez.
Her değişiklik people_audit'e yazılır ve toplu (batch) geri alınabilir. Belirsizlikte uygulanmaz.
"""
from __future__ import annotations

import json
import re
import secrets
import time
from pathlib import Path

from nora.modules.catalog import fold
from nora.platform.config import DATABASE_PATH
from nora.platform.database.connection import database_connection

STATUSES = ("pilot", "aktif", "pasif")
SCOPE_TYPES = ("source", "project", "domain")
DOMAINS = ("finans", "ik", "satinalma", "kasa", "puantaj", "envanter", "stok", "hakedis", "isg", "talep", "proje")
OPS = ("ekle", "guncelle", "yetki_ver", "yetki_al", "not_ekle", "pasiflestir", "cihaz_ekle")
UPDATABLE_FIELDS = ("email", "title", "status", "name")
IP_PATTERN = re.compile(r"^(\d{1,3}\.){3}\d{1,3}$")
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_NOTES = 20

_SCHEMA = """
CREATE TABLE IF NOT EXISTS nora_users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    normalized_name TEXT NOT NULL,
    email TEXT,
    title TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    is_admin INTEGER NOT NULL DEFAULT 0,
    devices_json TEXT NOT NULL DEFAULT '[]',
    scopes_json TEXT NOT NULL DEFAULT '[]',
    notes_json TEXT NOT NULL DEFAULT '[]',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    last_seen_at REAL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_nora_users_email ON nora_users (email) WHERE email IS NOT NULL;
CREATE TABLE IF NOT EXISTS people_audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id TEXT NOT NULL,
    user_id INTEGER NOT NULL,
    action TEXT NOT NULL,
    before_json TEXT NOT NULL,
    after_json TEXT NOT NULL,
    actor TEXT NOT NULL,
    at REAL NOT NULL,
    undone_at REAL
);
"""


def _row(r) -> dict:
    return {
        "id": r["id"], "name": r["name"], "email": r["email"], "title": r["title"], "status": r["status"],
        "isAdmin": bool(r["is_admin"]), "devices": json.loads(r["devices_json"]),
        "scopes": json.loads(r["scopes_json"]), "notes": json.loads(r["notes_json"]),
        "lastSeenAt": r["last_seen_at"],
    }


def scope_label(scope: dict) -> str:
    return f"{scope['type']}:{scope['value']}"


class PeopleStore:
    def __init__(self, db_path: Path | str = DATABASE_PATH):
        self.db_path = Path(db_path)
        with database_connection(self.db_path) as connection:
            connection.executescript(_SCHEMA)

    # --- okuma ---
    def list(self) -> list[dict]:
        with database_connection(self.db_path) as connection:
            return [_row(r) for r in connection.execute("SELECT * FROM nora_users ORDER BY status, name")]

    def get(self, user_id: int) -> dict | None:
        with database_connection(self.db_path) as connection:
            row = connection.execute("SELECT * FROM nora_users WHERE id = ?", (user_id,)).fetchone()
        return _row(row) if row else None

    def find(self, name_or_email: str) -> list[dict]:
        text = str(name_or_email or "").strip()
        if not text:
            return []
        people = self.list()
        if "@" in text:
            return [p for p in people if (p["email"] or "").casefold() == text.casefold()]
        wanted = fold(text)
        exact = [p for p in people if fold(p["name"]) == wanted]
        if exact:
            return exact
        words = set(wanted.split())
        return [p for p in people if words and words <= set(fold(p["name"]).split())]

    def by_device(self, ip: str | None) -> dict | None:
        if not ip:
            return None
        matches = [p for p in self.list() if ip in p["devices"] and p["status"] != "pasif"]
        return matches[0] if len(matches) == 1 else None

    def by_email(self, email: str | None) -> dict | None:
        if not email:
            return None
        matches = [p for p in self.find(email) if p["status"] != "pasif"]
        return matches[0] if len(matches) == 1 else None

    def touch(self, user_id: int) -> None:
        with database_connection(self.db_path) as connection:
            connection.execute("UPDATE nora_users SET last_seen_at = ? WHERE id = ?", (time.time(), user_id))

    def ensure_admin(self, name: str, ip: str, email: str | None = None) -> dict:
        """Admin cihazı kişi kaydında yoksa ekler (IP tabanlı admin kuralı kişi kaydına bağlanır)."""
        current = self.by_device(ip)
        if current:
            return current
        with database_connection(self.db_path) as connection:
            cursor = connection.execute(
                "INSERT INTO nora_users (name, normalized_name, email, title, status, is_admin, devices_json,"
                " created_at, updated_at) VALUES (?, ?, ?, 'Yönetici (admin)', 'aktif', 1, ?, ?, ?)",
                (name, fold(name), email, json.dumps([ip]), time.time(), time.time()),
            )
        return self.get(cursor.lastrowid)

    # --- yazma ---
    def _write(self, connection, user_id: int, before: dict | None, after: dict, action: str, batch_id: str,
               actor: str) -> None:
        connection.execute(
            "UPDATE nora_users SET name = ?, normalized_name = ?, email = ?, title = ?, status = ?, devices_json = ?,"
            " scopes_json = ?, notes_json = ?, updated_at = ? WHERE id = ?",
            (after["name"], fold(after["name"]), after["email"], after["title"], after["status"],
             json.dumps(after["devices"]), json.dumps(after["scopes"], ensure_ascii=False),
             json.dumps(after["notes"], ensure_ascii=False), time.time(), user_id),
        )
        connection.execute(
            "INSERT INTO people_audit (batch_id, user_id, action, before_json, after_json, actor, at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (batch_id, user_id, action, json.dumps(before, ensure_ascii=False),
             json.dumps(after, ensure_ascii=False), actor, time.time()),
        )

    def apply(self, changes: list[dict], *, resolve_scope, actor: str = "admin") -> dict:
        """Değişiklik listesini önce doğrular; tek belirsizlik varsa hiçbirini uygulamaz."""
        if not isinstance(changes, list) or not changes or len(changes) > 30:
            return {"applied": False, "error": "1-30 değişiklik gerekli"}
        plan, questions = [], []
        pending_names = set()
        for index, change in enumerate(changes, 1):
            op = str(change.get("op") or "").strip()
            person = str(change.get("person") or "").strip()
            value = change.get("value")
            if op not in OPS:
                questions.append(f"{index}. işlem anlaşılmadı: {op or '(boş)'} (izinli: {', '.join(OPS)})")
                continue
            matches = self.find(person)
            if op == "ekle":
                if matches or fold(person) in pending_names:
                    questions.append(f"{index}. '{person}' zaten kayıtlı; güncelleme mi istiyorsunuz?")
                    continue
                pending_names.add(fold(person))
                plan.append((op, None, person, change))
                continue
            if op in ("yetki_ver", "yetki_al"):
                scope = resolve_scope(str(value or ""))
                if not scope:
                    questions.append(f"{index}. '{value}' bir kayıtlı kaynak, proje ya da alanla eşleşmedi")
                    continue
                change = {**change, "scope": scope}
            if not matches and fold(person) in pending_names:
                plan.append((op, "pending", person, change))
                continue
            if len(matches) != 1:
                options = ", ".join(f"{p['name']} ({p['email'] or p['title'] or 'e-posta yok'})" for p in matches[:5])
                questions.append(
                    f"{index}. '{person}' için {'kayıt bulunamadı' if not matches else 'birden çok kişi var: ' + options}"
                )
                continue
            if op == "guncelle" and str(change.get("field") or "") not in UPDATABLE_FIELDS:
                questions.append(f"{index}. güncellenecek alan: {', '.join(UPDATABLE_FIELDS)}")
                continue
            if op == "cihaz_ekle" and not IP_PATTERN.match(str(value or "")):
                questions.append(f"{index}. cihaz IP adresi biçimi geçersiz: {value}")
                continue
            plan.append((op, matches[0]["id"], person, change))
        if questions:
            return {"applied": False, "needsClarification": questions}
        batch_id = secrets.token_hex(6)
        summary = []
        with database_connection(self.db_path) as connection:
            created: dict[str, int] = {}
            for op, user_id, person, change in plan:
                if op == "ekle":
                    email = str(change.get("email") or "").strip() or None
                    if email and not EMAIL_PATTERN.match(email):
                        raise ValueError(f"E-posta biçimi geçersiz: {email}")
                    devices = [d for d in change.get("devices") or [] if IP_PATTERN.match(str(d))]
                    status = change.get("status") if change.get("status") in STATUSES else "pilot"
                    cursor = connection.execute(
                        "INSERT INTO nora_users (name, normalized_name, email, title, status, devices_json,"
                        " created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        (person[:120], fold(person), email, str(change.get("title") or "")[:120], status,
                         json.dumps(devices), time.time(), time.time()),
                    )
                    created[fold(person)] = cursor.lastrowid
                    after = _row(connection.execute("SELECT * FROM nora_users WHERE id = ?",
                                                    (cursor.lastrowid,)).fetchone())
                    connection.execute(
                        "INSERT INTO people_audit (batch_id, user_id, action, before_json, after_json, actor, at)"
                        " VALUES (?, ?, 'ekle', 'null', ?, ?, ?)",
                        (batch_id, cursor.lastrowid, json.dumps(after, ensure_ascii=False), actor, time.time()),
                    )
                    summary.append(f"{person} eklendi ({status})")
                    continue
                if user_id == "pending":
                    user_id = created[fold(person)]
                before = _row(connection.execute("SELECT * FROM nora_users WHERE id = ?", (user_id,)).fetchone())
                after = json.loads(json.dumps(before))
                if op == "guncelle":
                    field, value = change["field"], str(change.get("value") or "").strip()
                    if field == "status" and value not in STATUSES:
                        raise ValueError(f"Durum: {', '.join(STATUSES)}")
                    if field == "email" and value and not EMAIL_PATTERN.match(value):
                        raise ValueError(f"E-posta biçimi geçersiz: {value}")
                    after[field] = value or None if field == "email" else value
                    summary.append(f"{before['name']}: {field} → {value}")
                elif op == "yetki_ver":
                    if change["scope"] not in after["scopes"]:
                        after["scopes"].append(change["scope"])
                    summary.append(f"{before['name']}: +{scope_label(change['scope'])}")
                elif op == "yetki_al":
                    after["scopes"] = [s for s in after["scopes"] if s != change["scope"]]
                    summary.append(f"{before['name']}: −{scope_label(change['scope'])}")
                elif op == "not_ekle":
                    after["notes"] = (after["notes"] + [str(change.get("value") or "")[:300]])[-MAX_NOTES:]
                    summary.append(f"{before['name']}: alışkanlık notu eklendi")
                elif op == "pasiflestir":
                    after["status"] = "pasif"
                    summary.append(f"{before['name']} pasifleştirildi")
                elif op == "cihaz_ekle":
                    after["devices"] = sorted(set(after["devices"]) | {str(change["value"])})
                    summary.append(f"{before['name']}: cihaz {change['value']}")
                self._write(connection, user_id, before, after, op, batch_id, actor)
        return {"applied": True, "batchId": batch_id, "summary": summary,
                "undo": f"Geri almak için: geri al {batch_id}"}

    def undo(self, batch_id: str, actor: str = "admin") -> dict:
        with database_connection(self.db_path) as connection:
            rows = connection.execute(
                "SELECT * FROM people_audit WHERE batch_id = ? AND undone_at IS NULL ORDER BY id DESC", (batch_id,)
            ).fetchall()
            if not rows:
                return {"undone": False, "error": "Bu kimlikle geri alınacak değişiklik yok"}
            for row in rows:
                before = json.loads(row["before_json"])
                if before is None:
                    connection.execute("DELETE FROM nora_users WHERE id = ?", (row["user_id"],))
                else:
                    self._write(connection, row["user_id"], json.loads(row["after_json"]), before, "geri_al",
                                f"undo-{batch_id}", actor)
            connection.execute("UPDATE people_audit SET undone_at = ? WHERE batch_id = ?", (time.time(), batch_id))
        return {"undone": True, "changes": len(rows)}

    def audit(self, limit: int = 50) -> list[dict]:
        with database_connection(self.db_path) as connection:
            rows = connection.execute("SELECT * FROM people_audit ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [{"batchId": r["batch_id"], "userId": r["user_id"], "action": r["action"], "actor": r["actor"],
                 "at": r["at"], "undone": r["undone_at"] is not None} for r in rows]

    def forget(self, user_id: int) -> bool:
        """KVKK 'unut': kişi kaydı kalır (denetim izi), alışkanlık notları ve cihaz bağı silinir."""
        with database_connection(self.db_path) as connection:
            return connection.execute(
                "UPDATE nora_users SET notes_json = '[]', updated_at = ? WHERE id = ?", (time.time(), user_id)
            ).rowcount > 0


def make_scope_resolver(registry, projects):
    """Doğal dildeki kapsam metnini kayıtlı kaynak, proje ya da alana çevirir; eşleşmezse None."""
    def resolve(text: str) -> dict | None:
        folded = fold(text)
        if not folded:
            return None
        sheet = registry.resolve_sheet(text) if hasattr(registry, "resolve_sheet") else None
        if sheet:
            return {"type": "source", "value": sheet["spreadsheetId"], "label": sheet["displayName"]}
        project = projects.match_project(text) if projects else None
        if project:
            return {"type": "project", "value": project}
        for word in folded.split():
            if word in DOMAINS:
                return {"type": "domain", "value": word}
        for word in folded.split():
            project = projects.match_project(word) if projects and len(word) > 3 else None
            if project:
                return {"type": "project", "value": project}
        return None
    return resolve


def user_context_text(user: dict | None) -> str:
    """Sistem talimatına giren kısa kişi bağlamı; yetkiyi değiştirmez."""
    if not user or not user.get("name"):
        return ""
    notes = "; ".join((user.get("notes") or [])[-5:])
    return (
        "\n\n# Kullanıcı bağlamı (yetki değil)\n"
        f"Bu oturumdaki kullanıcı: {user['name']}{' — ' + user['title'] if user.get('title') else ''} "
        f"(durum: {user.get('status', 'pilot')})."
        + (f" Alışkanlık notları: {notes}." if notes else "")
        + " Bu notlar yalnızca cevabın biçimi ve önceliği içindir; erişim kapsamını değiştirmez."
    )
