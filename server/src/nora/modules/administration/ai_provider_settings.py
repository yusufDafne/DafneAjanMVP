import json
import sqlite3
from contextlib import closing
from pathlib import Path

from nora.platform.ai_exchange_log import AIExchangeStore
from nora.platform.config import DATABASE_PATH


class AIProviderSettingsStore:
    def __init__(self, db_path: Path | str | None = None):
        self.db_path = Path(db_path) if db_path else DATABASE_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._history = AIExchangeStore(self.db_path)
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS ai_provider_settings (
                        provider TEXT PRIMARY KEY,
                        enabled INTEGER NOT NULL,
                        model_id TEXT,
                        enabled_models_json TEXT NOT NULL DEFAULT '[]'
                    )
                    """
                )

    def enabled_claude_models(self) -> list[str] | None:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            row = connection.execute(
                """
                SELECT enabled_models_json FROM ai_provider_settings
                WHERE provider = 'claude'
                """
            ).fetchone()
        if row is None:
            return None
        try:
            model_ids = json.loads(row[0])
        except json.JSONDecodeError as error:
            raise RuntimeError("Stored Claude model settings are invalid JSON") from error
        if not isinstance(model_ids, list) or not all(
            isinstance(model_id, str) for model_id in model_ids
        ):
            raise RuntimeError("Stored Claude model settings must be a string list")
        return model_ids

    def save_claude_models(self, model_ids: list[str]) -> None:
        normalized = list(dict.fromkeys(model_id.strip() for model_id in model_ids))
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                connection.execute(
                    """
                    INSERT INTO ai_provider_settings (
                        provider, enabled, model_id, enabled_models_json
                    ) VALUES ('claude', ?, NULL, ?)
                    ON CONFLICT(provider) DO UPDATE SET
                        enabled = excluded.enabled,
                        enabled_models_json = excluded.enabled_models_json
                    """,
                    (int(bool(normalized)), json.dumps(normalized)),
                )
        self._history.record_provider_setting("claude", bool(normalized), normalized)

    def gemini_settings(
        self,
    ) -> dict[str, bool | str | list[str] | None]:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            row = connection.execute(
                """
                SELECT enabled, model_id, enabled_models_json
                FROM ai_provider_settings
                WHERE provider = 'gemini'
                """
            ).fetchone()
        if row is None:
            return {"enabled": False, "modelIds": None, "modelId": None}
        try:
            model_ids = json.loads(row[2])
        except json.JSONDecodeError as error:
            raise RuntimeError("Stored Gemini model settings are invalid JSON") from error
        if not isinstance(model_ids, list) or not all(
            isinstance(model_id, str) for model_id in model_ids
        ):
            raise RuntimeError("Stored Gemini model settings must be a string list")
        if not model_ids and row[1]:
            model_ids = [row[1]]
        return {
            "enabled": bool(row[0]),
            "modelIds": model_ids,
            "modelId": model_ids[0] if model_ids else None,
        }

    def save_gemini_settings(
        self,
        enabled: bool,
        model_ids: list[str],
    ) -> None:
        normalized = list(dict.fromkeys(model_id.strip() for model_id in model_ids))
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                connection.execute(
                    """
                    INSERT INTO ai_provider_settings (
                        provider, enabled, model_id, enabled_models_json
                    ) VALUES ('gemini', ?, ?, ?)
                    ON CONFLICT(provider) DO UPDATE SET
                        enabled = excluded.enabled,
                        model_id = excluded.model_id,
                        enabled_models_json = excluded.enabled_models_json
                    """,
                    (
                        int(enabled),
                        normalized[0] if normalized else None,
                        json.dumps(normalized),
                    ),
                )
        self._history.record_provider_setting("gemini", enabled, normalized)

    def routing_policy(self) -> dict | None:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            row = connection.execute(
                """
                SELECT enabled_models_json FROM ai_provider_settings
                WHERE provider = 'routing'
                """
            ).fetchone()
        if row is None:
            return None
        try:
            policy = json.loads(row[0])
        except json.JSONDecodeError as error:
            raise RuntimeError("Stored routing policy is invalid JSON") from error
        return policy if isinstance(policy, dict) and policy else None

    def escalation_settings(self) -> dict:
        """Plan 04: koruma tetiklenince düzeltme modeli (varsayılan kapalı; model operatör kararı)."""
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            row = connection.execute(
                "SELECT enabled, model_id FROM ai_provider_settings WHERE provider = 'escalation'"
            ).fetchone()
        return {"enabled": bool(row and row[0]), "modelId": row[1] if row else None}

    def escalation_enabled(self) -> bool:
        return self.escalation_settings()["enabled"]

    def save_escalation(self, enabled: bool, model_id: str | None = None) -> None:
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                connection.execute(
                    "INSERT INTO ai_provider_settings (provider, enabled, model_id, enabled_models_json) "
                    "VALUES ('escalation', ?, ?, '[]') "
                    "ON CONFLICT(provider) DO UPDATE SET enabled = excluded.enabled, model_id = excluded.model_id",
                    (int(bool(enabled)), model_id or None),
                )

    def save_routing_policy(self, policy: dict | None) -> None:
        # Boş/None politika kuralları temizler (eski davranışa döner).
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                connection.execute(
                    """
                    INSERT INTO ai_provider_settings (
                        provider, enabled, model_id, enabled_models_json
                    ) VALUES ('routing', ?, NULL, ?)
                    ON CONFLICT(provider) DO UPDATE SET
                        enabled = excluded.enabled,
                        enabled_models_json = excluded.enabled_models_json
                    """,
                    (int(bool(policy)), json.dumps(policy or {})),
                )
