import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from nora.platform.config import DATABASE_PATH


DEFAULT_CONVERSATION_DB = DATABASE_PATH
MAX_CONTEXT_TURNS = 4
MAX_CONTEXT_CHARS = 6000
# Aktif konuşmada geçmiş ipucu kelime aranmadan eklenir (2026-12-25: "bu maili yusufa at" hiçbir ipucuna
# uymadı, Nora bir önceki turda yazdığı taslağı görmedi). Daha eski tur yalnızca ipucuyla gelir.
ACTIVE_SESSION_SECONDS = 60 * 60
MAX_STORED_MESSAGE_CHARS = 12000
CONTEXT_TTL_SECONDS = 30 * 24 * 60 * 60
IP_MEMORY_TTL_SECONDS = 30 * 24 * 60 * 60
IP_MEMORY_TURNS = 6
IP_MEMORY_CHARS = 3000
IP_MEMORY_MAX_STORED_CHARS = 4000
IP_MEMORY_CUES = (
    "hatırla",
    "hatırlıyor",
    "hatırlıyorsun",
    "mail atmış",
    "mail göndermiş",
    "e-posta atmış",
    "e-posta göndermiş",
    "önceki",
    "daha önce",
    "ne yaptık",
    "ne yaptın",
    "hangi",
    "kimin",
)

ACCESS_SCOPE_RESOURCE_CUES = (
    "hangi dosya",
    "hangi drive",
    "hangi sheet",
    "hangi tablo",
    "hangi e-tablo",
)
ACCESS_SCOPE_PERMISSION_CUES = (
    "erişim",
    "erişebili",
    "açabili",
    "okuyabili",
)

CONTEXT_CUES = (
    "bunu",
    "buna",
    "bundan",
    "bunun",
    "bunlar",
    "bunları",
    "bunlara",
    "bunların",
    "şunu",
    "şuna",
    "şundan",
    "şunun",
    "şunları",
    "onu",
    "ona",
    "ondan",
    "onun",
    "onları",
    "önceki",
    "yukarıdaki",
    "az önce",
    "aynısı",
    "aynı şekilde",
    "bu cevap",
    "bu yanıt",
    "mail at",
    "maili",
    "bu mail",
    "taslağı",
    "e-posta at",
    "mail gönder",
    "e-posta gönder",
    "ilet",
    "gönder",
    "kaç para",
    "ne kadar",
    "peki",
    "devam et",
    "daha kısa",
    "daha detaylı",
)


def needs_conversation_context(message: str) -> bool:
    folded = " ".join((message or "").casefold().split())
    return any(
        re.search(rf"(?<!\w){re.escape(cue)}(?!\w)", folded)
        for cue in CONTEXT_CUES
    )


def is_access_scope_question(message: str) -> bool:
    folded = " ".join((message or "").casefold().split())
    return (
        any(cue in folded for cue in ACCESS_SCOPE_RESOURCE_CUES)
        and any(cue in folded for cue in ACCESS_SCOPE_PERMISSION_CUES)
    )


class ConversationStore:
    def __init__(self, db_path: Path | str | None = None):
        self.db_path = Path(db_path) if db_path else DEFAULT_CONVERSATION_DB
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            with connection:
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS conversation_messages (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        session_id TEXT NOT NULL,
                        role TEXT NOT NULL CHECK(role IN ('user', 'model')),
                        content TEXT NOT NULL,
                        created_at REAL NOT NULL
                    )
                    """
                )
                connection.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_conversation_session
                    ON conversation_messages (session_id, id)
                    """
                )
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS ip_memory_messages (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        memory_key TEXT NOT NULL,
                        role TEXT NOT NULL CHECK(role IN ('user', 'model')),
                        content TEXT NOT NULL,
                        created_at REAL NOT NULL
                    )
                    """
                )
                connection.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_ip_memory_key
                    ON ip_memory_messages (memory_key, id)
                    """
                )

    def add_turn(
        self,
        session_id: str,
        user_message: str,
        assistant_message: str,
    ) -> None:
        now = time.time()
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                connection.executemany(
                    """
                    INSERT INTO conversation_messages
                        (session_id, role, content, created_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (
                        (
                            session_id,
                            "user",
                            self._bounded_text(user_message),
                            now,
                        ),
                        (
                            session_id,
                            "model",
                            self._bounded_text(assistant_message),
                            now,
                        ),
                    ),
                )
                connection.execute(
                    "DELETE FROM conversation_messages WHERE created_at < ?",
                    (now - CONTEXT_TTL_SECONDS,),
                )
                connection.execute(
                    """
                    DELETE FROM conversation_messages
                    WHERE session_id = ? AND id NOT IN (
                        SELECT id FROM conversation_messages
                        WHERE session_id = ?
                        ORDER BY id DESC
                        LIMIT 20
                    )
                    """,
                    (session_id, session_id),
                )

    def recent_context(
        self,
        session_id: str,
        current_message: str,
    ) -> list[dict[str, str]]:
        if is_access_scope_question(current_message):  # eski erişim cevabı yeni soruya karışmasın
            return []
        now = time.time()
        retention_cutoff = now - CONTEXT_TTL_SECONDS
        cutoff = (
            retention_cutoff
            if needs_conversation_context(current_message)
            else now - ACTIVE_SESSION_SECONDS
        )

        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                connection.execute(
                    "DELETE FROM conversation_messages WHERE created_at < ?",
                    (retention_cutoff,),
                )
                rows = connection.execute(
                    """
                    SELECT role, content
                    FROM conversation_messages
                    WHERE session_id = ? AND created_at >= ?
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (session_id, cutoff, MAX_CONTEXT_TURNS * 2),
                ).fetchall()

        remaining = MAX_CONTEXT_CHARS
        selected = []
        for role, content in rows:
            if remaining <= 0:
                break
            bounded = content[:remaining]
            if bounded:
                selected.append({"role": role, "content": bounded})
                remaining -= len(bounded)
        selected.reverse()
        return selected

    def add_ip_memory_turn(
        self,
        memory_key: str,
        user_message: str,
        assistant_message: str,
    ) -> None:
        if not memory_key:
            return
        now = time.time()
        cutoff = now - IP_MEMORY_TTL_SECONDS
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS ip_memory_messages (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        memory_key TEXT NOT NULL,
                        role TEXT NOT NULL CHECK(role IN ('user', 'model')),
                        content TEXT NOT NULL,
                        created_at REAL NOT NULL
                    )
                    """
                )
                connection.executemany(
                    """
                    INSERT INTO ip_memory_messages
                        (memory_key, role, content, created_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (
                        (
                            memory_key,
                            "user",
                            self._bounded_memory_text(user_message),
                            now,
                        ),
                        (
                            memory_key,
                            "model",
                            self._bounded_memory_text(assistant_message),
                            now,
                        ),
                    ),
                )
                connection.execute(
                    "DELETE FROM ip_memory_messages WHERE created_at < ?",
                    (cutoff,),
                )
                connection.execute(
                    """
                    DELETE FROM ip_memory_messages
                    WHERE memory_key = ? AND id NOT IN (
                        SELECT id FROM ip_memory_messages
                        WHERE memory_key = ?
                        ORDER BY id DESC
                        LIMIT ?
                    )
                    """,
                    (memory_key, memory_key, IP_MEMORY_TURNS * 2),
                )

    def recent_ip_memory(
        self,
        memory_key: str,
        current_message: str,
    ) -> list[dict[str, str]]:
        if not memory_key:
            return []
        if is_access_scope_question(current_message):
            return []
        folded = " ".join((current_message or "").casefold().split())
        if not any(cue in folded for cue in IP_MEMORY_CUES):
            return []
        cutoff = time.time() - IP_MEMORY_TTL_SECONDS
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.execute(
                "DELETE FROM ip_memory_messages WHERE created_at < ?",
                (cutoff,),
            )
            rows = connection.execute(
                """
                SELECT role, content
                FROM ip_memory_messages
                WHERE memory_key = ? AND created_at >= ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (memory_key, cutoff, IP_MEMORY_TURNS * 2),
            ).fetchall()

        remaining = IP_MEMORY_CHARS
        selected = []
        for role, content in reversed(rows):
            if remaining <= 0:
                break
            bounded = content[:remaining]
            if bounded:
                selected.append({"role": role, "content": bounded})
                remaining -= len(bounded)
        return selected

    @staticmethod
    def _bounded_memory_text(content: str) -> str:
        text = str(content or "").strip()
        return text[:IP_MEMORY_MAX_STORED_CHARS]

    @staticmethod
    def _bounded_text(content: str) -> str:
        text = str(content or "").strip()
        if len(text) <= MAX_STORED_MESSAGE_CHARS:
            return text
        return text[:MAX_STORED_MESSAGE_CHARS]
