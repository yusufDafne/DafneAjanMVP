import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONVERSATION_DB = ROOT / "workspace" / "conversation_context.sqlite3"
MAX_CONTEXT_TURNS = 2
MAX_CONTEXT_CHARS = 5000
MAX_STORED_MESSAGE_CHARS = 12000
CONTEXT_TTL_SECONDS = 30 * 24 * 60 * 60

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
        if not needs_conversation_context(current_message):
            return []

        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                cutoff = time.time() - CONTEXT_TTL_SECONDS
                connection.execute(
                    "DELETE FROM conversation_messages WHERE created_at < ?",
                    (cutoff,),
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

    @staticmethod
    def _bounded_text(content: str) -> str:
        text = str(content or "").strip()
        if len(text) <= MAX_STORED_MESSAGE_CHARS:
            return text
        return text[:MAX_STORED_MESSAGE_CHARS]
