import json
import re
import sqlite3
import time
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
INITIAL_PROFILE = {
    "expertise": ["ERP mühendisliği", "backend geliştirme", "yazılım geliştirme"],
    "responsibilities": ["Dafne Mühendislik sistem geliştirmesinden sorumlu"],
    "interests": ["ERP", "backend", "yazılım", "mühendislik sistemleri"],
    "characteristics": [],
    "personalizationInfluence": 0.1,
    "isUpperMind": True,
}
PROFILE_LIST_FIELDS = (
    "expertise",
    "responsibilities",
    "interests",
    "characteristics",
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
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS contact_profiles (
                    email TEXT PRIMARY KEY,
                    profile_json TEXT NOT NULL,
                    updated_at REAL NOT NULL
                )
                """
            )
            connection.execute(
                """
                INSERT OR IGNORE INTO contact_profiles (email, profile_json, updated_at)
                VALUES (?, ?, ?)
                """,
                (
                    email,
                    json.dumps(INITIAL_PROFILE, ensure_ascii=False),
                    time.time(),
                ),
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


def get_contact_profile(
    name_or_email: str,
    db_path: Path | None = None,
) -> dict:
    resolved = resolve_recipient(name_or_email, db_path)
    if resolved["status"] != "resolved":
        return resolved
    path = Path(db_path) if db_path else CONTACTS_DB
    with closing(sqlite3.connect(path)) as connection:
        row = connection.execute(
            "SELECT profile_json FROM contact_profiles WHERE lower(email) = lower(?)",
            (resolved["email"],),
        ).fetchone()
    profile = json.loads(row[0]) if row else {}
    return {
        "status": "resolved",
        **resolved,
        "profile": {
            "expertise": profile.get("expertise", []),
            "responsibilities": profile.get("responsibilities", []),
            "interests": profile.get("interests", []),
            "characteristics": profile.get("characteristics", []),
            "personalizationInfluence": profile.get(
                "personalizationInfluence",
                0.1,
            ),
            "isUpperMind": profile.get("isUpperMind", False),
        },
    }


def save_contact_profile(
    name_or_email: str,
    updates: dict,
    db_path: Path | None = None,
) -> dict:
    if not isinstance(updates, dict):
        raise ValueError("Kişi profili güncellemesi nesne olmalıdır")
    resolved = resolve_recipient(name_or_email, db_path)
    if resolved["status"] != "resolved":
        raise ValueError("Profil güncellemesi için kişi tekil olarak doğrulanmalıdır")
    unknown_fields = set(updates) - {*PROFILE_LIST_FIELDS, "personalizationInfluence"}
    if unknown_fields:
        raise ValueError("Desteklenmeyen kişi profili alanı")

    profile = get_contact_profile(name_or_email, db_path)["profile"]
    for field in PROFILE_LIST_FIELDS:
        if field in updates:
            values = updates[field]
            if (
                not isinstance(values, list)
                or len(values) > 20
                or not all(
                    isinstance(value, str) and 0 < len(value.strip()) <= 120
                    for value in values
                )
            ):
                raise ValueError(f"{field} metinlerden oluşan kısa bir liste olmalıdır")
            profile[field] = list(dict.fromkeys(value.strip() for value in values))
    if "personalizationInfluence" in updates:
        influence = updates["personalizationInfluence"]
        if (
            isinstance(influence, bool)
            or not isinstance(influence, (int, float))
            or not 0 <= influence <= 0.1
        ):
            raise ValueError("Kişiselleştirme etkisi 0 ile 0.1 arasında olmalıdır")
        profile["personalizationInfluence"] = float(influence)

    path = Path(db_path) if db_path else CONTACTS_DB
    with closing(sqlite3.connect(path)) as connection:
        with connection:
            connection.execute(
                """
                INSERT INTO contact_profiles (email, profile_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(email) DO UPDATE SET
                    profile_json = excluded.profile_json,
                    updated_at = excluded.updated_at
                """,
                (
                    resolved["email"],
                    json.dumps(profile, ensure_ascii=False),
                    time.time(),
                ),
            )
    return get_contact_profile(name_or_email, db_path)


def register_internal_contact(
    display_name: str,
    email: str,
    db_path: Path | None = None,
) -> dict:
    validated_email = validate_internal_recipients(email)
    if "," in validated_email:
        raise ValueError("Tek bir e-posta adresi gereklidir")
    name = str(display_name or "").strip()[:120]
    if not name:
        name = validated_email.split("@", 1)[0].replace(".", " ").title()
    path = Path(db_path) if db_path else CONTACTS_DB
    initialize_contact_store(path)
    with closing(sqlite3.connect(path)) as connection:
        with connection:
            connection.execute(
                """
                INSERT OR IGNORE INTO contacts (display_name, normalized_name, email)
                VALUES (?, ?, ?)
                """,
                (name, normalize_name(name), validated_email),
            )
    return get_contact_profile(validated_email, path)


def register_internal_contacts(
    contacts: list[dict[str, str]],
    db_path: Path | None = None,
) -> list[dict[str, str]]:
    if not isinstance(contacts, list) or not 1 <= len(contacts) <= 100:
        raise ValueError("1 ile 100 arasında kişi gereklidir")

    validated = []
    seen_emails = set()
    for contact in contacts:
        if not isinstance(contact, dict):
            raise ValueError("Her kişi adı ve e-posta içermelidir")
        email = validate_internal_recipients(contact.get("email", "")).casefold()
        if "," in email:
            raise ValueError("Her satırda yalnızca bir e-posta adresi kullanın")
        normalized_email = email.casefold()
        if normalized_email in seen_emails:
            raise ValueError("Kişi listesinde yinelenen e-posta adresi var")
        seen_emails.add(normalized_email)

        raw_name = contact.get("displayName", contact.get("display_name", ""))
        if not isinstance(raw_name, str):
            raise ValueError("Kişi adı metin olmalıdır")
        name = raw_name.strip()
        if len(name) > 120:
            raise ValueError("Kişi adı 120 karakteri aşamaz")
        if not name:
            name = email.split("@", 1)[0].replace(".", " ").title()
        validated.append((name, normalize_name(name), email))

    path = Path(db_path) if db_path else CONTACTS_DB
    initialize_contact_store(path)
    with closing(sqlite3.connect(path)) as connection:
        with connection:
            connection.executemany(
                """
                INSERT INTO contacts (display_name, normalized_name, email)
                VALUES (?, ?, ?)
                ON CONFLICT(email) DO UPDATE SET
                    display_name = excluded.display_name,
                    normalized_name = excluded.normalized_name
                """,
                validated,
            )
    return list_internal_contacts(path)


def list_internal_contacts(db_path: Path | None = None) -> list[dict[str, str]]:
    path = Path(db_path) if db_path else CONTACTS_DB
    initialize_contact_store(path)
    with closing(sqlite3.connect(path)) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            """
            SELECT display_name, email
            FROM contacts
            ORDER BY normalized_name, lower(email)
            """
        ).fetchall()
    return [
        {"displayName": row["display_name"], "email": row["email"]}
        for row in rows
    ]


def find_contact_for_interests(
    interests: list[str],
    db_path: Path | None = None,
) -> dict:
    if (
        not isinstance(interests, list)
        or not interests
        or len(interests) > 10
        or not all(isinstance(item, str) and item.strip() for item in interests)
    ):
        raise ValueError("En fazla 10 geçerli ilgi alanı gereklidir")
    path = Path(db_path) if db_path else CONTACTS_DB
    initialize_contact_store(path)
    normalized_interests = [normalize_name(item) for item in interests]
    with closing(sqlite3.connect(path)) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            """
            SELECT contacts.display_name, contacts.email,
                contact_profiles.profile_json
            FROM contacts
            LEFT JOIN contact_profiles
                ON lower(contact_profiles.email) = lower(contacts.email)
            WHERE lower(contacts.email) LIKE '%@dafneconstruction.com'
            ORDER BY lower(contacts.email)
            """
        ).fetchall()

    scored = []
    upper_mind = None
    for row in rows:
        profile = json.loads(row["profile_json"] or "{}")
        if profile.get("isUpperMind") is True:
            upper_mind = {
                "displayName": row["display_name"],
                "email": row["email"],
            }
        score = 0
        for field, weight in (
            ("interests", 3),
            ("expertise", 2),
            ("responsibilities", 1),
        ):
            for value in profile.get(field, []):
                normalized_value = normalize_name(value)
                for interest in normalized_interests:
                    if (
                        interest
                        and len(interest) >= 3
                        and (
                            interest in normalized_value
                            or normalized_value in interest
                        )
                    ):
                        score += weight
                        break
        if score:
            scored.append((score, {
                "displayName": row["display_name"],
                "email": row["email"],
            }))

    scored.sort(key=lambda item: (-item[0], item[1]["email"].casefold()))
    if scored:
        highest_score = scored[0][0]
        top_matches = [item for item in scored if item[0] == highest_score]
        if len(top_matches) == 1:
            return {
                "status": "resolved",
                "contact": top_matches[0][1],
                "matched": True,
            }
    if upper_mind:
        return {
            "status": "resolved",
            "contact": upper_mind,
            "matched": False,
        }
    return {"status": "not_found"}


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
