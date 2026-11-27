import re
import sqlite3
import unicodedata
from contextlib import closing
from pathlib import Path

from email_policy import validate_internal_recipients


ROOT = Path(__file__).resolve().parent.parent
CONTACTS_DB = ROOT / "workspace" / "contacts.sqlite3"
INITIAL_CONTACT = (
    "Yusuf Akçakaya",
    "yusufakcakaya@dafneconstruction.com",
)


def normalize_name(name: str) -> str:
    lowered = name.casefold().replace("ı", "i")
    decomposed = unicodedata.normalize("NFKD", lowered)
    ascii_name = "".join(
        character
        for character in decomposed
        if not unicodedata.combining(character)
    )
    return " ".join(re.sub(r"[^a-z0-9]+", " ", ascii_name).split())


def _initialize(db_path: Path) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(db_path)) as connection:
        with connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS contacts (
                    id INTEGER PRIMARY KEY,
                    display_name TEXT NOT NULL,
                    normalized_name TEXT NOT NULL,
                    email TEXT NOT NULL UNIQUE
                )
                """
            )
            display_name, email = INITIAL_CONTACT
            connection.execute(
                """
                INSERT OR IGNORE INTO contacts (display_name, normalized_name, email)
                VALUES (?, ?, ?)
                """,
                (display_name, normalize_name(display_name), email),
            )


def initialize_contact_store(db_path: Path | None = None) -> None:
    _initialize(Path(db_path) if db_path else CONTACTS_DB)


def _contacts_for_name(name: str, db_path: Path) -> list[dict[str, str]]:
    normalized = normalize_name(name)
    with closing(sqlite3.connect(db_path)) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            """
            SELECT display_name, email
            FROM contacts
            WHERE (normalized_name = ? OR normalized_name LIKE ?)
            AND lower(email) LIKE '%@dafneconstruction.com'
            ORDER BY normalized_name, email
            """,
            (normalized, normalized + " %"),
        ).fetchall()
    return [
        {"displayName": row["display_name"], "email": row["email"]}
        for row in rows
    ]


def _contact_for_email(email: str, db_path: Path) -> dict[str, str] | None:
    with closing(sqlite3.connect(db_path)) as connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute(
            """
            SELECT display_name, email
            FROM contacts
            WHERE lower(email) = lower(?)
            """,
            (email,),
        ).fetchone()
    if row is None:
        return None
    return {"displayName": row["display_name"], "email": row["email"]}


def resolve_recipient(name_or_email: str, db_path: Path | None = None) -> dict:
    if not isinstance(name_or_email, str) or not name_or_email.strip():
        raise ValueError("Alıcı adı veya e-posta adresi gereklidir")

    raw = name_or_email.strip()
    path = Path(db_path) if db_path else CONTACTS_DB
    initialize_contact_store(path)
    if "@" in raw:
        email = validate_internal_recipients(raw)
        contact = _contact_for_email(email, path)
        if contact:
            return {"status": "resolved", **contact}

        if "," not in email:
            local_part = email.split("@", 1)[0]
            name_query = re.sub(r"[._-]+", " ", local_part)
            matches = _contacts_for_name(name_query, path)
            if len(matches) > 1:
                return {"status": "ambiguous", "options": matches}
            if len(matches) == 1:
                return {"status": "resolved", **matches[0]}

        return {"status": "not_found"}

    normalized = normalize_name(raw)
    if not normalized:
        raise ValueError("Alıcı adı çözümlenemedi")

    matches = _contacts_for_name(normalized, path)
    if len(matches) > 1:
        return {"status": "ambiguous", "options": matches}
    if len(matches) == 1:
        return {"status": "resolved", **matches[0]}

    return {"status": "not_found"}
