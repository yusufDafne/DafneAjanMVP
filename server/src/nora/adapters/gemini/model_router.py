import logging
import json
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from nora.platform.auth.request_context import client_ip_context
from nora.platform.config import DATABASE_PATH, PROJECT_ROOT, settings
from nora.platform.operation_log import OperationEventStore


ROOT = PROJECT_ROOT
DEFAULT_USAGE_DB = DATABASE_PATH
LOGGER = logging.getLogger(__name__)


class ModelCapacityError(RuntimeError):
    def __init__(self, retry_after_seconds: int):
        super().__init__(
            "No Gemini model has enough locally tracked RPM/TPM/RPD capacity "
            f"for this request; retry after approximately "
            f"{retry_after_seconds} seconds"
        )
        self.retry_after_seconds = retry_after_seconds


DEFAULT_MODEL_LIMITS = {
    "gemini-3.5-flash-lite": {"rpm": 15, "tpm": 250000, "rpd": 500},
    "gemini-4-neon": {"rpm": 0, "tpm": 0, "rpd": 0},
    "gemini-4-hydrogen": {"rpm": 5, "tpm": 250000, "rpd": 20},
    "gemini-4-carbon": {"rpm": 0, "tpm": 0, "rpd": 0},
    "gemini-4-argon": {"rpm": 0, "tpm": 0, "rpd": 0},
    "gemini-3.8-flash": {"rpm": 5, "tpm": 250000, "rpd": 20},
    "gemini-3.7-flash": {"rpm": 0, "tpm": 0, "rpd": 0},
    "gemini-3.6-flash": {"rpm": 5, "tpm": 250000, "rpd": 20},
    "gemini-3.5-flash": {"rpm": 0, "tpm": 0, "rpd": 0},
    "gemini-3.1-flash-lite": {"rpm": 15, "tpm": 250000, "rpd": 500},
    "gemini-3.1-pro": {"rpm": 0, "tpm": 0, "rpd": 0},
    "gemini-3-flash": {"rpm": 5, "tpm": 250000, "rpd": 20},
    "gemini-2-flash": {"rpm": 0, "tpm": 0, "rpd": 0},
    "gemini-2-flash-lite": {"rpm": 0, "tpm": 0, "rpd": 0},
    "gemini-2.5-flash": {"rpm": 0, "tpm": 0, "rpd": 0},
    "gemini-2.5-flash-lite": {"rpm": 10, "tpm": 250000, "rpd": 20},
    "gemini-2.5-pro": {"rpm": 0, "tpm": 0, "rpd": 0},
}

MODEL_ORDER = {
    "simple": (
        "gemini-3.5-flash-lite",
        "gemini-3.1-flash-lite",
        "gemini-2.5-flash-lite",
        "gemini-3.8-flash",
        "gemini-3.6-flash",
        "gemini-4-hydrogen",
    ),
    "standard": (
        "gemini-3.5-flash-lite",
        "gemini-3.1-flash-lite",
        "gemini-2.5-flash-lite",
        "gemini-3.8-flash",
        "gemini-3.6-flash",
        "gemini-4-hydrogen",
    ),
    "complex": (
        "gemini-4-hydrogen",
        "gemini-3.8-flash",
        "gemini-3.6-flash",
        "gemini-3.5-flash-lite",
        "gemini-3.1-flash-lite",
        "gemini-2.5-flash-lite",
    ),
}

SIMPLE_MARKERS = (
    "merhaba",
    "selam",
    "günaydın",
    "iyi akşamlar",
    "teşekkür",
    "sağ ol",
    "sağol",
    "naber",
    "nasılsın",
)
COMPLEX_MARKERS = (
    "analiz et",
    "karşılaştır",
    "değerlendir",
    "strateji",
    "planla",
    "kök neden",
    "ayrıntılı",
    "detaylı analiz",
    "trend",
    "öngörü",
    "optimize",
)


def normalize_model_name(name: str) -> str:
    normalized = str(name or "").strip().casefold()
    if normalized.startswith("models/"):
        normalized = normalized[len("models/"):]
    return normalized


def classify_request(message: str) -> str:
    text = " ".join((message or "").casefold().split())
    if any(marker in text for marker in COMPLEX_MARKERS) or len(text) > 500:
        return "complex"
    if len(text) <= 100 and any(marker in text for marker in SIMPLE_MARKERS):
        return "simple"
    return "standard"


def estimate_request_tokens(contents, config) -> int:
    def serialize(value):
        model_dump = getattr(value, "model_dump", None)
        if callable(model_dump):
            return model_dump(exclude_none=True)
        return str(value)

    encoded = json.dumps(
        {"contents": contents, "config": config},
        default=serialize,
        ensure_ascii=False,
    )
    return max(1, (len(encoded) + 3) // 4 + 512)


class GeminiModelRouter:
    def __init__(
        self,
        preferred_model: str = "gemini-3.5-flash-lite",
        db_path: Path | str | None = None,
    ):
        self.preferred_model = normalize_model_name(preferred_model)
        self.db_path = Path(db_path) if db_path else DEFAULT_USAGE_DB
        self.operation_store = OperationEventStore(self.db_path)
        self.limits = self._load_limits()
        configured_models = settings.gemini_enabled_models.strip()
        if configured_models:
            names = [
                normalize_model_name(item)
                for item in configured_models.split(",")
                if item.strip()
            ]
            unknown = [name for name in names if name not in self.limits]
            if unknown:
                raise ValueError(
                    "GEMINI_ENABLED_MODELS contains models without quota limits: "
                    + ", ".join(unknown)
                )
            self.enabled_models = list(dict.fromkeys(names))
        else:
            self.enabled_models = [
                name
                for name, limits in self.limits.items()
                if all(limits[key] > 0 for key in ("rpm", "tpm", "rpd"))
            ]
        self._initialize_store()

    def _load_limits(self) -> dict[str, dict[str, int]]:
        limits = {
            name: dict(model_limits)
            for name, model_limits in DEFAULT_MODEL_LIMITS.items()
        }
        raw_overrides = settings.gemini_model_quotas_json.strip()
        if not raw_overrides:
            return limits

        try:
            overrides = json.loads(raw_overrides)
        except json.JSONDecodeError as error:
            raise ValueError("GEMINI_MODEL_QUOTAS_JSON must contain valid JSON") from error
        if not isinstance(overrides, dict):
            raise ValueError("GEMINI_MODEL_QUOTAS_JSON must be a model-to-limits object")

        for raw_name, raw_limits in overrides.items():
            name = normalize_model_name(raw_name)
            if not isinstance(raw_limits, dict):
                raise ValueError(f"Quota limits for {name} must be an object")
            model_limits = limits.setdefault(name, {"rpm": 0, "tpm": 0, "rpd": 0})
            for key in ("rpm", "tpm", "rpd"):
                value = raw_limits.get(key, model_limits[key])
                if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                    raise ValueError(f"{name}.{key} must be a non-negative integer")
                model_limits[key] = value
        return limits

    def _initialize_store(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS model_calls (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        model_name TEXT NOT NULL,
                        requested_at REAL NOT NULL,
                        estimated_tokens INTEGER NOT NULL,
                        actual_tokens INTEGER,
                        client_ip TEXT
                    )
                    """
                )
                columns = {
                    row[1]
                    for row in connection.execute("PRAGMA table_info(model_calls)")
                }
                if "client_ip" not in columns:
                    connection.execute(
                        "ALTER TABLE model_calls ADD COLUMN client_ip TEXT"
                    )
                connection.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_model_calls_window
                    ON model_calls (model_name, requested_at)
                    """
                )
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS model_cooldowns (
                        model_name TEXT PRIMARY KEY,
                        blocked_until REAL NOT NULL,
                        reason TEXT NOT NULL
                    )
                    """
                )

    def candidates(
        self,
        complexity: str,
        available_models: set[str] | None = None,
    ) -> list[str]:
        tier = complexity if complexity in MODEL_ORDER else "standard"
        ordered = list(MODEL_ORDER[tier])
        if tier == "standard" and self.preferred_model in ordered:
            ordered.remove(self.preferred_model)
            ordered.insert(0, self.preferred_model)
        for name in self.enabled_models:
            if name not in ordered:
                ordered.append(name)

        candidates = []
        for name in ordered:
            if name not in self.enabled_models:
                continue
            limits = self.limits[name]
            if not all(limits[key] > 0 for key in ("rpm", "tpm", "rpd")):
                continue
            if available_models is not None and name not in available_models:
                continue
            candidates.append(name)
        return candidates

    def reserve(self, model_name: str, estimated_tokens: int) -> int | None:
        model = normalize_model_name(model_name)
        limits = self.limits.get(model)
        if not limits or model not in self.enabled_models:
            return None

        now = time.time()
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                blocked = connection.execute(
                    "SELECT blocked_until FROM model_cooldowns WHERE model_name = ?",
                    (model,),
                ).fetchone()
                if blocked and blocked[0] > now:
                    connection.rollback()
                    return None

                minute_usage = connection.execute(
                    """
                    SELECT COUNT(*), COALESCE(SUM(COALESCE(actual_tokens, estimated_tokens)), 0)
                    FROM model_calls
                    WHERE model_name = ? AND requested_at >= ?
                    """,
                    (model, now - 60),
                ).fetchone()
                daily_count = connection.execute(
                    """
                    SELECT COUNT(*)
                    FROM model_calls
                    WHERE model_name = ? AND requested_at >= ?
                    """,
                    (model, now - 86400),
                ).fetchone()[0]
                if (
                    minute_usage[0] >= limits["rpm"]
                    or minute_usage[1] + estimated_tokens > limits["tpm"]
                    or daily_count >= limits["rpd"]
                ):
                    connection.rollback()
                    return None

                cursor = connection.execute(
                    """
                    INSERT INTO model_calls
                        (model_name, requested_at, estimated_tokens, client_ip)
                    VALUES (?, ?, ?, ?)
                    """,
                    (
                        model,
                        now,
                        max(1, estimated_tokens),
                        client_ip_context.get(),
                    ),
                )
                connection.execute(
                    "DELETE FROM model_calls WHERE requested_at < ?",
                    (now - 86400,),
                )
                connection.commit()
                return int(cursor.lastrowid)
            except Exception:
                connection.rollback()
                raise

    def record_actual_tokens(self, request_id: int, token_count: int | None) -> None:
        if token_count is None or token_count < 0:
            return
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                connection.execute(
                    "UPDATE model_calls SET actual_tokens = ? WHERE id = ?",
                    (token_count, request_id),
                )

    def block_model(self, model_name: str, seconds: int, reason: str) -> None:
        model = normalize_model_name(model_name)
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                connection.execute(
                    """
                    INSERT INTO model_cooldowns (model_name, blocked_until, reason)
                    VALUES (?, ?, ?)
                    ON CONFLICT(model_name) DO UPDATE SET
                        blocked_until = excluded.blocked_until,
                        reason = excluded.reason
                    """,
                    (model, time.time() + seconds, reason[:120]),
                )

    def _local_capacity_retry_after(
        self,
        candidates: list[str],
        estimated_tokens: int,
    ) -> int:
        now = time.time()
        available_at = []
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            for model in candidates:
                limits = self.limits.get(model)
                if not limits or estimated_tokens > limits["tpm"]:
                    continue
                cooldown = connection.execute(
                    "SELECT blocked_until FROM model_cooldowns WHERE model_name = ?",
                    (model,),
                ).fetchone()
                rows = connection.execute(
                    """
                    SELECT requested_at,
                        COALESCE(actual_tokens, estimated_tokens) AS tokens
                    FROM model_calls
                    WHERE model_name = ? AND requested_at >= ?
                    ORDER BY requested_at
                    """,
                    (model, now - 86400),
                ).fetchall()
                minute_rows = [
                    (requested_at, tokens)
                    for requested_at, tokens in rows
                    if requested_at >= now - 60
                ]
                retry_at = max(
                    now,
                    float(cooldown[0]) if cooldown else now,
                )
                if len(minute_rows) >= limits["rpm"]:
                    index = len(minute_rows) - limits["rpm"]
                    retry_at = max(retry_at, minute_rows[index][0] + 60)
                minute_tokens = sum(tokens for _, tokens in minute_rows)
                if minute_tokens + estimated_tokens > limits["tpm"]:
                    remaining_tokens = minute_tokens
                    for requested_at, tokens in minute_rows:
                        remaining_tokens -= tokens
                        retry_at = max(retry_at, requested_at + 60)
                        if remaining_tokens + estimated_tokens <= limits["tpm"]:
                            break
                if len(rows) >= limits["rpd"]:
                    index = len(rows) - limits["rpd"]
                    retry_at = max(retry_at, rows[index][0] + 86400)
                available_at.append(retry_at)
        if not available_at:
            return 86400
        return max(1, min(86400, int(min(available_at) - now + 0.999)))

    def usage(self, model_name: str, now: float | None = None) -> dict[str, int]:
        model = normalize_model_name(model_name)
        current_time = time.time() if now is None else now
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            minute = connection.execute(
                """
                SELECT COUNT(*), COALESCE(SUM(COALESCE(actual_tokens, estimated_tokens)), 0)
                FROM model_calls
                WHERE model_name = ? AND requested_at >= ?
                """,
                (model, current_time - 60),
            ).fetchone()
            day_count = connection.execute(
                """
                SELECT COUNT(*)
                FROM model_calls
                WHERE model_name = ? AND requested_at >= ?
                """,
                (model, current_time - 86400),
            ).fetchone()[0]
        return {
            "requestsPerMinute": int(minute[0]),
            "tokensPerMinute": int(minute[1]),
            "requestsPer24Hours": int(day_count),
        }

    def usage_summary(self, now: float | None = None) -> dict[str, int | str]:
        current_time = time.time() if now is None else float(now)
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            totals = connection.execute(
                """
                SELECT
                    COUNT(*),
                    COALESCE(SUM(COALESCE(actual_tokens, estimated_tokens)), 0),
                    COALESCE(SUM(actual_tokens), 0),
                    COALESCE(SUM(CASE WHEN actual_tokens IS NULL THEN 1 ELSE 0 END), 0)
                FROM model_calls
                WHERE requested_at >= ?
                """,
                (current_time - 86400,),
            ).fetchone()
        return {
            "period": "last_24_hours",
            "modelCalls": int(totals[0]),
            "tokens": int(totals[1]),
            "actualTokens": int(totals[2]),
            "estimatedCalls": int(totals[3]),
            "note": (
                "Gemini usage_metadata actual token counts when available; "
                "otherwise local request estimates."
            ),
        }

    def local_capacity_snapshot(self) -> dict:
        models = []
        for model in self.enabled_models:
            limits = self.limits[model]
            usage = self.usage(model)
            models.append({
                "model": model,
                "rpmRemaining": max(
                    0,
                    limits["rpm"] - usage["requestsPerMinute"],
                ),
                "tpmRemaining": max(
                    0,
                    limits["tpm"] - usage["tokensPerMinute"],
                ),
                "rpdRemaining": max(
                    0,
                    limits["rpd"] - usage["requestsPer24Hours"],
                ),
                "rpmLimit": limits["rpm"],
                "tpmLimit": limits["tpm"],
                "rpdLimit": limits["rpd"],
            })
        return {
            "source": "local_router_estimate",
            "window": "rolling_local_usage",
            "models": models,
        }

    def usage_by_client_ip(
        self,
        limit: int = 10,
        now: float | None = None,
    ) -> list[dict[str, int | str]]:
        bounded_limit = max(1, min(int(limit), 50))
        current_time = time.time() if now is None else float(now)
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            rows = connection.execute(
                """
                SELECT
                    client_ip,
                    COUNT(*),
                    COALESCE(SUM(COALESCE(actual_tokens, estimated_tokens)), 0),
                    COALESCE(SUM(actual_tokens), 0),
                    COALESCE(SUM(CASE WHEN actual_tokens IS NULL THEN 1 ELSE 0 END), 0)
                FROM model_calls
                WHERE client_ip IS NOT NULL AND requested_at >= ?
                GROUP BY client_ip
                ORDER BY SUM(COALESCE(actual_tokens, estimated_tokens)) DESC
                LIMIT ?
                """,
                (current_time - 86400, bounded_limit),
            ).fetchall()
        return [
            {
                "ip": row[0],
                "modelCalls": int(row[1]),
                "tokens": int(row[2]),
                "actualTokens": int(row[3]),
                "estimatedCalls": int(row[4]),
            }
            for row in rows
        ]

    def generate_content(
        self,
        client,
        contents,
        config,
        complexity: str,
        available_models: set[str] | None,
        estimated_tokens: int,
    ):
        started = time.monotonic()
        try:
            result = self._generate_content(
                client,
                contents,
                config,
                complexity,
                available_models,
                estimated_tokens,
            )
        except Exception as error:
            self._record_model_operation("failed", started, error=error)
            raise
        self._record_model_operation("succeeded", started)
        return result

    def _record_model_operation(
        self,
        status: str,
        started: float,
        *,
        error: Exception | None = None,
    ) -> None:
        try:
            self.operation_store.record(
                "gemini",
                "generate_content",
                status,
                duration_ms=max(
                    0,
                    int((time.monotonic() - started) * 1000),
                ),
                error_type=type(error).__name__ if error else None,
            )
        except Exception as log_error:
            LOGGER.error(
                "Could not persist Gemini operation event (error_type=%s)",
                type(log_error).__name__,
            )

    def _generate_content(
        self,
        client,
        contents,
        config,
        complexity: str,
        available_models: set[str] | None,
        estimated_tokens: int,
    ):
        candidates = self.candidates(complexity, available_models)
        if not candidates:
            raise RuntimeError(
                "No Gemini models are both available from the API and enabled "
                "with positive RPM/TPM/RPD limits"
            )

        last_retryable_error = None
        attempted = []
        for model in candidates:
            request_id = self.reserve(model, estimated_tokens)
            if request_id is None:
                continue
            attempted.append(model)
            try:
                response = client.models.generate_content(
                    model=model,
                    contents=contents,
                    config=config,
                )
            except Exception as error:
                cooldown = self._fallback_cooldown(error)
                if cooldown is None:
                    raise
                reason = "quota" if cooldown >= 60 else "temporary service/model error"
                self.block_model(model, cooldown, reason)
                last_retryable_error = error
                continue

            usage = getattr(response, "usage_metadata", None)
            tokens = getattr(usage, "total_token_count", None) if usage else None
            if isinstance(tokens, int):
                self.record_actual_tokens(request_id, tokens)
            return response, model

        if last_retryable_error:
            raise RuntimeError(
                "All quota-eligible Gemini models failed or reached a rate limit; "
                f"attempted {', '.join(attempted)}"
            ) from last_retryable_error
        raise ModelCapacityError(
            self._local_capacity_retry_after(candidates, estimated_tokens)
        )

    @staticmethod
    def _fallback_cooldown(error: Exception) -> int | None:
        status = getattr(error, "status_code", None) or getattr(error, "code", None)
        try:
            status = int(status)
        except (TypeError, ValueError):
            status = None
        message = str(error).casefold()
        if status == 429 or "resource_exhausted" in message or "rate limit" in message:
            if any(term in message for term in ("per day", "per_day", "requests/day", "daily")):
                return 86400
            return 60
        if status in {500, 502, 503, 504}:
            return 30
        if status in {400, 404} and any(
            term in message
            for term in ("not found", "unsupported", "function calling", "tool calling")
        ):
            return 3600
        return None

    def describe_models(self, remote_models: list[dict]) -> list[dict]:
        remote_by_name = {
            normalize_model_name(item.get("name", "")): item
            for item in remote_models
            if isinstance(item, dict)
            and "image" not in normalize_model_name(item.get("name", ""))
        }
        names = set(self.limits) | set(remote_by_name)
        result = []
        for name in sorted(names):
            limits = self.limits.get(name, {"rpm": 0, "tpm": 0, "rpd": 0})
            remote = remote_by_name.get(name)
            local = self.usage(name)
            enabled = name in self.enabled_models
            if remote is None:
                reason = "API anahtarı model listesinde yok"
            elif not all(limits[key] > 0 for key in ("rpm", "tpm", "rpd")):
                reason = "Yapılandırılmış ücretsiz kota yok"
            elif not enabled:
                reason = "GEMINI_ENABLED_MODELS ile devre dışı"
            else:
                reason = "Routable"
            result.append({
                "name": name,
                "displayName": (
                    remote.get("displayName")
                    if remote and remote.get("displayName")
                    else name
                ),
                "supportedActions": remote.get("supportedActions", []) if remote else [],
                "limits": limits,
                "localUsage": local,
                "routable": reason == "Routable",
                "reason": reason,
            })
        return result
