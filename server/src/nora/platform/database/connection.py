from contextlib import contextmanager
import sqlite3
from pathlib import Path
from typing import Iterator

from nora.platform.config import DATABASE_PATH


def connect_db(
    path: str | Path | None = None,
    *,
    timeout: float = 10,
) -> sqlite3.Connection:
    db_path = Path(path) if path is not None else DATABASE_PATH
    if str(db_path) != ":memory:":
        db_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(db_path, timeout=timeout)
    connection.row_factory = sqlite3.Row
    connection.execute(f"PRAGMA busy_timeout = {int(timeout * 1000)}")
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


@contextmanager
def database_connection(
    path: str | Path | None = None,
    *,
    timeout: float = 10,
) -> Iterator[sqlite3.Connection]:
    connection = connect_db(path, timeout=timeout)
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
