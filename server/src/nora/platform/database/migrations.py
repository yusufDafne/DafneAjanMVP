import sqlite3
from pathlib import Path

from nora.platform.config import DATABASE_PATH, PROJECT_ROOT
from nora.platform.database.connection import connect_db


MIGRATIONS_DIR = PROJECT_ROOT / "server" / "migrations"


def migrate_database(path: str | Path = DATABASE_PATH) -> int:
    connection = connect_db(path)
    try:
        connection.execute("PRAGMA journal_mode = WAL")
        current_version = connection.execute("PRAGMA user_version").fetchone()[0]
        for migration_path in sorted(MIGRATIONS_DIR.glob("[0-9][0-9][0-9][0-9]_*.sql")):
            version = int(migration_path.name[:4])
            if version <= current_version:
                continue
            sql = migration_path.read_text(encoding="utf-8")
            try:
                connection.executescript(
                    f"BEGIN IMMEDIATE;\n{sql}\nPRAGMA user_version = {version};\nCOMMIT;"
                )
            except sqlite3.Error:
                connection.rollback()
                raise
            current_version = version
        return current_version
    finally:
        connection.close()
