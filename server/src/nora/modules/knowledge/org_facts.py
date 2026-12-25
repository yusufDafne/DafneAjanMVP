"""Admin'in verdiği kurum bilgileri: tüm kullanıcıların sohbetinde geçerli genel bilgi (2026-12-25).

Olay: admin "kullanıcılar sana http://…:7000 adresinden erişiyor, bunu bil" dedi; Nora "kayıt altına
alıyorum" dedi ama hiçbir yere yazmadı; bilgi yalnızca admin oturumunun geçmişinde kaldı, normal
kullanıcının tanıtım isteğinde yoktu. Bu kayıt admin aracıyla (`admin_org_fact`) yazılır ve sınırlı
bir blok olarak herkesin sistem talimatına girer. Aynı anahtar eski bilginin yerine geçer.
Kök 13 (genişletilebilir hafıza) gelince bir hafıza türü olarak kayda bağlanacak.
"""
import re
import time
from datetime import datetime
from pathlib import Path

from nora.modules.conversations.sensitive_mask import mask_text
from nora.platform.config import DATABASE_PATH
from nora.platform.database.connection import database_connection

MAX_FACTS = 30
MAX_FACT_CHARS = 300
MAX_BLOCK_CHARS = 2500
_KEY = re.compile(r"[^a-z0-9_]+")


def _key(value: str) -> str:
    folded = str(value or "").casefold().translate(str.maketrans("çğıöşü", "cgiosu"))
    return _KEY.sub("_", folded).strip("_")[:40]


class OrgFactStore:
    def __init__(self, db_path: Path | str = DATABASE_PATH):
        self.db_path = Path(db_path)
        with database_connection(self.db_path) as connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS org_facts (id INTEGER PRIMARY KEY AUTOINCREMENT, fact_key TEXT NOT NULL, "
                "text TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'active', created_at REAL NOT NULL, "
                "retired_at REAL)"
            )

    def add(self, text: str, key: str = "") -> dict:
        clean = mask_text(" ".join(str(text or "").split()))[0][:MAX_FACT_CHARS]
        if len(clean) < 5:
            raise ValueError("Bilgi metni boş ya da çok kısa")
        fact_key = _key(key) or _key(clean[:40])
        now = time.time()
        with database_connection(self.db_path) as connection:
            replaced = connection.execute(
                "UPDATE org_facts SET status = 'retired', retired_at = ? WHERE fact_key = ? AND status = 'active'",
                (now, fact_key),
            ).rowcount
            cursor = connection.execute(
                "INSERT INTO org_facts (fact_key, text, created_at) VALUES (?, ?, ?)", (fact_key, clean, now))
            active = connection.execute("SELECT COUNT(*) FROM org_facts WHERE status = 'active'").fetchone()[0]
        return {"saved": True, "factId": cursor.lastrowid, "key": fact_key, "replacedPrevious": bool(replaced),
                "text": clean, "activeCount": active,
                **({"warning": f"Etkin bilgi {active}; istemde yalnızca en yeni {MAX_FACTS} kullanılır."}
                   if active > MAX_FACTS else {})}

    def retire(self, fact_id: int) -> bool:
        with database_connection(self.db_path) as connection:
            return connection.execute(
                "UPDATE org_facts SET status = 'retired', retired_at = ? WHERE id = ? AND status = 'active'",
                (time.time(), int(fact_id)),
            ).rowcount > 0

    def active(self, limit: int = MAX_FACTS) -> list[dict]:
        with database_connection(self.db_path) as connection:
            rows = connection.execute(
                "SELECT id, fact_key, text, created_at FROM org_facts WHERE status = 'active' "
                "ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
        return [{"id": r[0], "key": r[1], "text": r[2],
                 "date": datetime.fromtimestamp(r[3]).strftime("%Y-%m-%d")} for r in rows]

    def prompt_block(self) -> str:
        lines, used = [], 0
        for fact in reversed(self.active()):  # eskiden yeniye; önbellek için sıra sabit kalır
            line = f"- {fact['text']} (admin, {fact['date']})"
            if used + len(line) > MAX_BLOCK_CHARS:
                break
            lines.append(line)
            used += len(line)
        if not lines:
            return ""
        return ("\n\n# Kurum bilgileri (admin'in verdiği, tüm kullanıcılar için geçerli)\n"
                "Bu bilgileri ilgili sorularda kullan; kaynağı admin'dir.\n" + "\n".join(lines))
