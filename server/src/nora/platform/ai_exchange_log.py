"""Tam AI istek/yanıt kaydı, ayar geçmişi ve çalıştırma defteri (agent_runs).

Şema burada `CREATE TABLE IF NOT EXISTS` ile kurulur (migration dosyası yok).
Hassas veri redaksiyonu bilerek ertelendi: istek/yanıt gövdeleri tam saklanır.
"""
import hashlib
import json
import logging
import sqlite3
import time
import uuid
from contextlib import closing
from pathlib import Path
from typing import Any

from nora.adapters.response_serialization import _json_value
from nora.platform.config import DATABASE_PATH
from nora.platform.operation_log import OPERATION_CONTEXT

LOGGER = logging.getLogger(__name__)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS prompt_blobs (
    hash TEXT PRIMARY KEY,
    system_text TEXT,
    tools_json TEXT,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS ai_exchanges (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    prompt_hash TEXT,
    request_json TEXT,
    response_json TEXT,
    status TEXT NOT NULL,
    error_type TEXT,
    error_message TEXT,
    stop_reason TEXT,
    input_tokens INTEGER,
    output_tokens INTEGER,
    duration_ms INTEGER,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ai_exchanges_run ON ai_exchanges (run_id);
CREATE INDEX IF NOT EXISTS idx_ai_exchanges_time ON ai_exchanges (created_at DESC);
CREATE TABLE IF NOT EXISTS ai_provider_settings_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider TEXT NOT NULL,
    enabled INTEGER NOT NULL,
    model_ids_json TEXT NOT NULL,
    changed_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS agent_runs (
    run_id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    trigger TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('running', 'ran', 'skipped', 'failed')),
    skip_reason TEXT,
    error_type TEXT,
    error_message TEXT,
    detail_json TEXT,
    started_at REAL NOT NULL,
    ended_at REAL
);
CREATE INDEX IF NOT EXISTS idx_agent_runs_time ON agent_runs (started_at DESC);
"""


def ensure_schema(db_path: Path | str = DATABASE_PATH) -> None:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=10)) as connection:
        with connection:
            connection.executescript(_SCHEMA)


def _dumps(value: Any) -> str:
    return json.dumps(_json_value(value), ensure_ascii=False, separators=(",", ":"))


def current_run_id() -> str | None:
    context = OPERATION_CONTEXT.get()
    return context[0] if context else None


class AIExchangeStore:
    def __init__(self, db_path: Path | str = DATABASE_PATH):
        self.db_path = Path(db_path)
        ensure_schema(self.db_path)

    def record_exchange(
        self,
        *,
        provider: str,
        model: str,
        system_text: str | None,
        tools: Any,
        messages: Any,
        response: Any = None,
        error: Exception | None = None,
        stop_reason: Any = None,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        duration_ms: int | None = None,
        run_id: str | None = None,
    ) -> None:
        try:
            tools_json = _dumps(tools) if tools else None
            blob = f"{system_text or ''}\n{tools_json or ''}"
            prompt_hash = hashlib.sha256(blob.encode("utf-8")).hexdigest()[:32]
            now = time.time()
            with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
                with connection:
                    connection.execute(
                        "INSERT OR IGNORE INTO prompt_blobs VALUES (?, ?, ?, ?)",
                        (prompt_hash, system_text, tools_json, now),
                    )
                    connection.execute(
                        """
                        INSERT INTO ai_exchanges (
                            run_id, provider, model, prompt_hash, request_json,
                            response_json, status, error_type, error_message,
                            stop_reason, input_tokens, output_tokens,
                            duration_ms, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            run_id or current_run_id(),
                            provider,
                            model,
                            prompt_hash,
                            _dumps(messages),
                            response if isinstance(response, str) or response is None
                            else _dumps(response),
                            "failed" if error else "succeeded",
                            type(error).__name__ if error else None,
                            str(error)[:1000] if error else None,
                            None if stop_reason is None else str(stop_reason),
                            input_tokens,
                            output_tokens,
                            duration_ms,
                            now,
                        ),
                    )
        except Exception as log_error:  # kayıt hatası asıl işi düşürmemeli
            LOGGER.error(
                "Could not persist AI exchange (error_type=%s)",
                type(log_error).__name__,
            )

    def record_provider_setting(
        self, provider: str, enabled: bool, model_ids: list[str]
    ) -> None:
        try:
            with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
                with connection:
                    connection.execute(
                        """
                        INSERT INTO ai_provider_settings_history
                            (provider, enabled, model_ids_json, changed_at)
                        VALUES (?, ?, ?, ?)
                        """,
                        (provider, int(enabled), json.dumps(model_ids), time.time()),
                    )
        except Exception as log_error:
            LOGGER.error(
                "Could not persist AI setting history (error_type=%s)",
                type(log_error).__name__,
            )


class AgentRunLedger:
    def __init__(self, db_path: Path | str = DATABASE_PATH):
        self.db_path = Path(db_path)
        ensure_schema(self.db_path)

    def start(self, kind: str, trigger: str, run_id: str | None = None) -> str:
        run_id = run_id or uuid.uuid4().hex
        self._write(
            "INSERT OR REPLACE INTO agent_runs "
            "(run_id, kind, trigger, status, started_at) "
            "VALUES (?, ?, ?, 'running', ?)",
            (run_id, kind, trigger, time.time()),
        )
        return run_id

    def finish(
        self,
        run_id: str,
        status: str,
        *,
        skip_reason: str | None = None,
        error: Exception | None = None,
        detail: dict | None = None,
    ) -> None:
        self._write(
            """
            UPDATE agent_runs SET status = ?, skip_reason = ?, error_type = ?,
                error_message = ?, detail_json = ?, ended_at = ?
            WHERE run_id = ?
            """,
            (
                status,
                skip_reason,
                type(error).__name__ if error else None,
                str(error)[:1000] if error else None,
                _dumps(detail) if detail else None,
                time.time(),
                run_id,
            ),
        )

    def recent(self, *, kind: str | None = None, since_seconds: int = 86400,
               limit: int = 100) -> list[dict]:
        where, params = ["started_at >= ?"], [time.time() - since_seconds]
        if kind:
            where.append("kind = ?")
            params.append(kind)
        params.append(max(1, min(int(limit), 500)))
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                f"SELECT * FROM agent_runs WHERE {' AND '.join(where)} "
                "ORDER BY started_at DESC LIMIT ?",
                params,
            ).fetchall()
        return [dict(row) for row in rows]

    def exchanges(self, run_id: str) -> list[dict]:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                "SELECT * FROM ai_exchanges WHERE run_id = ? ORDER BY id",
                (run_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def _write(self, sql: str, params: tuple) -> None:
        try:
            with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
                with connection:
                    connection.execute(sql, params)
        except Exception as log_error:
            LOGGER.error(
                "Could not persist agent run (error_type=%s)",
                type(log_error).__name__,
            )


def ledgered(kind: str, noteworthy=None):
    """Async run_once benzeri fonksiyonu `agent_runs` defterine yazar.

    `noteworthy(result)` False dönerse (ör. boşta tarama) satır yazılmaz.
    Sonuç sözlüğündeki `status` değerine göre ran/skipped/failed seçilir.
    """
    import functools

    def decorator(function):
        @functools.wraps(function)
        async def wrapper(*args, **kwargs):
            ledger = AgentRunLedger()
            run_id = ledger.start(kind, "loop")
            token = OPERATION_CONTEXT.set((run_id, "background"))
            try:
                result = await function(*args, **kwargs)
            except Exception as error:
                ledger.finish(run_id, "failed", error=error)
                raise
            finally:
                OPERATION_CONTEXT.reset(token)
            status = result.get("status") if isinstance(result, dict) else None
            if noteworthy is not None and not noteworthy(result):
                ledger._write("DELETE FROM agent_runs WHERE run_id = ?", (run_id,))
            elif str(status).lower() in {"failed"}:
                ledger.finish(run_id, "failed", detail=result)
            elif str(status).lower() in {"skipped", "already_reviewed"}:
                ledger.finish(
                    run_id, "skipped", skip_reason=str(status).lower(), detail=result
                )
            else:
                ledger.finish(run_id, "ran", detail=result)
            return result

        return wrapper

    return decorator
