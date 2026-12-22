import json
import re
import sqlite3
import time
import unicodedata
from contextlib import closing
from pathlib import Path
from typing import Any

from nora.modules.mail.email_policy import validate_internal_recipients
from nora.platform.config import DATABASE_PATH


CONTACTS_DB = DATABASE_PATH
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
                    email TEXT NOT NULL UNIQUE,
                    title TEXT DEFAULT '',
                    department TEXT DEFAULT '',
                    work_areas_json TEXT DEFAULT '[]',
                    is_temporary INTEGER DEFAULT 0
                )
                """
            )
            contact_columns = {
                row[1]
                for row in connection.execute("PRAGMA table_info(contacts)").fetchall()
            }
            for name, definition in (
                ("title", "TEXT DEFAULT ''"),
                ("department", "TEXT DEFAULT ''"),
                ("work_areas_json", "TEXT DEFAULT '[]'"),
                ("is_temporary", "INTEGER DEFAULT 0"),
            ):
                if name not in contact_columns:
                    connection.execute(
                        f"ALTER TABLE contacts ADD COLUMN {name} {definition}"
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


def _contacts_for_name(name: str, db_path: Path) -> list[dict[str, Any]]:
    normalized = normalize_name(name)
    with closing(sqlite3.connect(db_path)) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            """
            SELECT display_name, email, title, department,
                work_areas_json, is_temporary
            FROM contacts
            WHERE (normalized_name = ? OR normalized_name LIKE ?)
            AND lower(email) LIKE '%@dafneconstruction.com'
            ORDER BY normalized_name, email
            """,
            (normalized, normalized + " %"),
        ).fetchall()
    return [_contact_from_row(row) for row in rows]


def _contact_for_email(email: str, db_path: Path) -> dict[str, Any] | None:
    with closing(sqlite3.connect(db_path)) as connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute(
            """
            SELECT display_name, email, title, department,
                work_areas_json, is_temporary
            FROM contacts
            WHERE lower(email) = lower(?)
            """,
            (email,),
        ).fetchone()
    if row is None:
        return None
    return _contact_from_row(row)


def _contact_from_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "displayName": row["display_name"],
        "email": row["email"],
        "title": row["title"] or "",
        "department": row["department"] or "",
        "workAreas": json.loads(row["work_areas_json"] or "[]"),
        "isTemporary": bool(row["is_temporary"]),
    }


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
    contacts: list[dict[str, Any]],
    db_path: Path | None = None,
) -> list[dict[str, Any]]:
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
        title = _optional_contact_text(contact.get("title"), "Unvan", 120)
        department = _optional_contact_text(
            contact.get("department"),
            "Birim",
            120,
        )
        work_areas = contact.get("workAreas", contact.get("work_areas"))
        if work_areas is not None:
            if not isinstance(work_areas, list) or len(work_areas) > 20:
                raise ValueError("En fazla 20 çalışma alanı girilebilir")
            work_areas = [
                _optional_contact_text(area, "Çalışma alanı", 120)
                for area in work_areas
            ]
            work_areas_json = json.dumps(work_areas, ensure_ascii=False)
        else:
            work_areas_json = None
        is_temporary = contact.get(
            "isTemporary",
            contact.get("is_temporary"),
        )
        if is_temporary is not None and not isinstance(is_temporary, bool):
            raise ValueError("Geçici kişi alanı true veya false olmalıdır")
        validated.append(
            (
                name,
                normalize_name(name),
                email,
                title,
                department,
                work_areas_json,
                int(is_temporary) if is_temporary is not None else None,
            )
        )

    path = Path(db_path) if db_path else CONTACTS_DB
    initialize_contact_store(path)
    with closing(sqlite3.connect(path)) as connection:
        with connection:
            connection.executemany(
                """
                INSERT INTO contacts (
                    display_name, normalized_name, email, title,
                    department, work_areas_json, is_temporary
                ) VALUES (?, ?, ?, COALESCE(?, ''), COALESCE(?, ''),
                    COALESCE(?, '[]'), COALESCE(?, 0))
                ON CONFLICT(email) DO UPDATE SET
                    display_name = excluded.display_name,
                    normalized_name = excluded.normalized_name,
                    title = COALESCE(?, contacts.title),
                    department = COALESCE(?, contacts.department),
                    work_areas_json = COALESCE(?, contacts.work_areas_json),
                    is_temporary = COALESCE(?, contacts.is_temporary)
                """,
                [
                    (
                        *entry,
                        entry[3],
                        entry[4],
                        entry[5],
                        entry[6],
                    )
                    for entry in validated
                ],
            )
    return list_internal_contacts(path)


def list_internal_contacts(db_path: Path | None = None) -> list[dict[str, Any]]:
    path = Path(db_path) if db_path else CONTACTS_DB
    initialize_contact_store(path)
    with closing(sqlite3.connect(path)) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            """
            SELECT display_name, email, title, department,
                work_areas_json, is_temporary
            FROM contacts
            ORDER BY normalized_name, lower(email)
            """
        ).fetchall()
    return [_contact_from_row(row) for row in rows]


def _optional_contact_text(value: Any, label: str, limit: int) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{label} metin olmalıdır")
    clean = value.strip()
    if len(clean) > limit:
        raise ValueError(f"{label} {limit} karakteri aşamaz")
    return clean


def remove_internal_contact(
    email: str,
    db_path: Path | None = None,
) -> bool:
    validated_email = validate_internal_recipients(email)
    if "," in validated_email:
        raise ValueError("Tek bir e-posta adresi gereklidir")
    if validated_email.casefold() == INITIAL_CONTACT[1].casefold():
        raise ValueError("Birincil yönetici kişisi kaldırılamaz")
    path = Path(db_path) if db_path else CONTACTS_DB
    initialize_contact_store(path)
    with closing(sqlite3.connect(path)) as connection:
        with connection:
            cursor = connection.execute(
                "DELETE FROM contacts WHERE lower(email) = lower(?)",
                (validated_email,),
            )
            connection.execute(
                "DELETE FROM contact_profiles WHERE lower(email) = lower(?)",
                (validated_email,),
            )
    return cursor.rowcount > 0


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
                contacts.title, contacts.department,
                contacts.work_areas_json, contacts.is_temporary,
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
        contact = {
            "displayName": row["display_name"],
            "email": row["email"],
            "title": row["title"] or "",
            "department": row["department"] or "",
            "workAreas": json.loads(row["work_areas_json"] or "[]"),
            "isTemporary": bool(row["is_temporary"]),
        }
        if profile.get("isUpperMind") is True:
            upper_mind = contact
        score = 0
        for field, weight in (
            ("interests", 3),
            ("expertise", 2),
            ("responsibilities", 1),
            ("workAreas", 5),
            ("department", 5),
            ("title", 2),
        ):
            if field == "department":
                values = [contact["department"]]
            elif field == "title":
                values = [contact["title"]]
            elif field == "workAreas":
                values = contact["workAreas"]
            else:
                values = profile.get(field, [])
            for value in values:
                normalized_value = normalize_name(value)
                for interest in normalized_interests:
                    # Kısa değer ('ik' → 'tedarik') içerme eşleşmesiyle yanlış yönlendirir.
                    if (
                        interest
                        and len(interest) >= 3
                        and len(normalized_value) >= 3
                        and (
                            interest in normalized_value
                            or normalized_value in interest
                        )
                    ):
                        score += weight
                        break
        if score:
            scored.append((score, contact))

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
