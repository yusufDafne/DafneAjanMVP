import json
import logging
import re
import sqlite3
import time
from collections import defaultdict, deque
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from anthropic import APIConnectionError, APIStatusError

from nora.adapters.claude.messages import Content, FunctionCall, Part
from nora.platform.auth.request_context import client_ip_context
from nora.platform.config import DATABASE_PATH, settings
from nora.adapters.response_serialization import serialize_api_response
from nora.platform.ai_exchange_log import AIExchangeStore


LOGGER = logging.getLogger(__name__)
MODEL_CACHE_SECONDS = 600
SIMPLE_GREETINGS = re.compile(
    r"^(?:merhaba|selam|günaydın|iyi akşamlar|teşekkür(?:ler)?|sağ ol|"
    r"sağol|naber|nasılsın)[.!?]*$",
    re.IGNORECASE,
)
SIMPLE_ARITHMETIC = re.compile(
    r"^\d+(?:\s*[+\-*/×÷]\s*\d+)+\s*(?:kaç eder|kaçtır)?[.!?]*$",
    re.IGNORECASE,
)
SIMPLE_DEFINITION = re.compile(
    r"^[\w\s'-]{1,80}\s+(?:ne demek|nedir)[.!?]*$",
    re.IGNORECASE,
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


def classify_request(message: str) -> str:
    text = " ".join((message or "").casefold().split())
    if any(marker in text for marker in COMPLEX_MARKERS) or len(text) > 500:
        return "complex"
    if any(
        pattern.fullmatch(text)
        for pattern in (SIMPLE_GREETINGS, SIMPLE_ARITHMETIC, SIMPLE_DEFINITION)
    ):
        return "simple"
    return "standard"


def estimate_request_tokens(contents: Any, config: Any) -> int:
    def serialize(value: Any):
        model_dump = getattr(value, "model_dump", None)
        if callable(model_dump):
            return model_dump(exclude_none=True)
        if hasattr(value, "__dict__"):
            return vars(value)
        return str(value)

    encoded = json.dumps(
        {"contents": contents, "config": config},
        default=serialize,
        ensure_ascii=False,
    )
    return max(1, (len(encoded) + 3) // 4)


class ClaudeModelRouter:
    def __init__(
        self,
        haiku_model: str | None = None,
        sonnet_model: str | None = None,
        db_path: Path | str | None = None,
    ):
        self.haiku_model = (haiku_model or settings.anthropic_haiku_model).strip()
        self.sonnet_model = (sonnet_model or settings.anthropic_sonnet_model).strip()
        self.db_path = Path(db_path) if db_path else DATABASE_PATH
        self._models: list[dict[str, str]] | None = None
        self._models_expire_at = 0.0
        self._initialize_store()

    @staticmethod
    def classify_request(message: str) -> str:
        return classify_request(message)

    @staticmethod
    def estimate_request_tokens(contents: Any, config: Any) -> int:
        return estimate_request_tokens(contents, config)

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
                        client_ip TEXT,
                        provider TEXT NOT NULL DEFAULT 'anthropic',
                        input_tokens INTEGER,
                        output_tokens INTEGER,
                        response_content TEXT
                    )
                    """
                )
                columns = {
                    row[1]
                    for row in connection.execute("PRAGMA table_info(model_calls)")
                }
                for column, declaration in (
                    ("provider", "TEXT NOT NULL DEFAULT 'gemini'"),
                    ("input_tokens", "INTEGER"),
                    ("output_tokens", "INTEGER"),
                    ("response_content", "TEXT"),
                ):
                    if column not in columns:
                        connection.execute(
                            f"ALTER TABLE model_calls ADD COLUMN {column} {declaration}"
                        )
                connection.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_model_calls_provider_window
                    ON model_calls (provider, model_name, requested_at)
                    """
                )
                connection.execute(
                    "DELETE FROM model_calls WHERE requested_at < ?",
                    (time.time() - 60 * 24 * 60 * 60,),
                )

    def list_models(self, client) -> list[dict[str, Any]]:
        now = time.monotonic()
        if self._models is not None and now < self._models_expire_at:
            return [dict(model) for model in self._models]

        page = client.models.list(limit=1000, lifecycle=["active"])
        models = []
        for item in page:
            model_id = str(getattr(item, "id", "") or "").strip()
            display_name = str(getattr(item, "display_name", "") or model_id).strip()
            if model_id:
                model = {"id": model_id, "displayName": display_name}
                if hasattr(item, "line"):
                    model["line"] = getattr(item, "line")
                models.append(model)
        if not models:
            raise RuntimeError("Anthropic returned no active models for this API key")
        self._models = models
        self._models_expire_at = now + MODEL_CACHE_SECONDS
        return [dict(model) for model in models]

    @staticmethod
    def _family(model: dict[str, Any]) -> str | None:
        if "line" in model:
            line = str(model["line"] or "").casefold()
            return line if line in {"haiku", "sonnet"} else None
        identity = f"{model['id']} {model['displayName']}".casefold()
        if re.search(r"\bhaiku\b", identity):
            return "haiku"
        if re.search(r"\bsonnet\b", identity):
            return "sonnet"
        return None

    def _model_for_family(self, models: list[dict[str, Any]], family: str) -> str:
        configured = self.haiku_model if family == "haiku" else self.sonnet_model
        if configured:
            match = next((model for model in models if model["id"] == configured), None)
            if match is None:
                raise ValueError(
                    f"Configured Anthropic {family} model is not accessible: {configured}"
                )
            if self._family(match) != family:
                raise ValueError(
                    f"Configured Anthropic model does not belong to {family}: {configured}"
                )
            return configured
        return next(
            (model["id"] for model in models if self._family(model) == family),
            "",
        )

    def select_model(self, client, complexity: str) -> str:
        if complexity not in {"simple", "standard", "complex"}:
            raise ValueError(f"Unsupported request complexity: {complexity!r}")
        models = self.list_models(client)
        family = "haiku" if complexity == "simple" else "sonnet"
        selected = self._model_for_family(models, family)
        if selected:
            return selected
        if family == "haiku":
            sonnet = self._model_for_family(models, "sonnet")
            if sonnet:
                LOGGER.info("No accessible Haiku model; routing simple request to Sonnet")
                return sonnet
        raise RuntimeError(f"No accessible Anthropic {family} model is configured")

    def model_family(self, client, model_name: str) -> str | None:
        model = next(
                (item for item in self.list_models(client) if item["id"] == model_name),
                None,
        )
        return self._family(model) if model else None

    @staticmethod
    def _to_anthropic_messages(contents: list[Any]) -> list[dict[str, Any]]:
        messages = []
        pending_tool_ids: dict[str, deque[str]] = defaultdict(deque)
        for content in contents:
            role = str(getattr(content, "role", "user")).casefold()
            anthropic_role = "assistant" if role in {"model", "assistant"} else "user"
            blocks = []
            for part in getattr(content, "parts", []):
                text = getattr(part, "text", None)
                if text is not None:
                    blocks.append({"type": "text", "text": str(text)})
                call = getattr(part, "function_call", None)
                if call is not None:
                    call_name = str(call.name)
                    call_id = str(getattr(call, "id", "") or "")
                    if not call_id:
                        raise ValueError("Anthropic tool call is missing its ID")
                    pending_tool_ids[call_name].append(call_id)
                    blocks.append({
                        "type": "tool_use",
                        "id": call_id,
                        "name": call_name,
                        "input": dict(call.args or {}),
                    })
                result = getattr(part, "function_response", None)
                if result is not None:
                    result_name = str(result.name)
                    ids = pending_tool_ids[result_name]
                    if not ids:
                        raise ValueError(
                            f"Tool result has no matching Anthropic call: {result_name}"
                        )
                    blocks.append({
                        "type": "tool_result",
                        "tool_use_id": ids.popleft(),
                        "content": json.dumps(
                            result.response,
                            ensure_ascii=False,
                            default=str,
                        ),
                    })
            if blocks:
                messages.append({"role": anthropic_role, "content": blocks})
        return messages

    @staticmethod
    def _to_anthropic_tools(config: Any) -> list[dict[str, Any]]:
        tools = []
        for tool in getattr(config, "tools", []) or []:
            for declaration in getattr(tool, "function_declarations", []) or []:
                schema = declaration.parameters or {
                    "type": "object",
                    "properties": {},
                }
                tools.append({
                    "name": declaration.name,
                    "description": declaration.description,
                    "input_schema": schema,
                })
        return tools

    @staticmethod
    def _normalize_response(response):
        parts = []
        text_parts = []
        for block in response.content:
            if block.type == "text":
                parts.append(Part(text=block.text))
                text_parts.append(block.text)
            elif block.type == "tool_use":
                parts.append(
                    Part(
                        function_call=FunctionCall(
                            name=block.name,
                            args=dict(block.input or {}),
                            id=block.id,
                        )
                    )
                )
        usage = getattr(response, "usage", None)
        input_tokens = getattr(usage, "input_tokens", None) if usage else None
        output_tokens = getattr(usage, "output_tokens", None) if usage else None
        total_tokens = (
            input_tokens + output_tokens
            if isinstance(input_tokens, int) and isinstance(output_tokens, int)
            else None
        )
        return SimpleNamespace(
            candidates=[
                SimpleNamespace(content=Content(role="model", parts=parts))
            ],
            text="\n".join(text_parts).strip(),
            usage_metadata=SimpleNamespace(
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                total_token_count=total_tokens,
                cached_tokens=getattr(usage, "cache_read_input_tokens", None) if usage else None,
            ),
            stop_reason=getattr(response, "stop_reason", None),
        )

    def record_usage(
        self,
        model_name: str,
        input_tokens: int | None,
        output_tokens: int | None,
        provider: str = "anthropic",
        response_content: str | None = None,
    ) -> None:
        if provider not in {"anthropic", "gemini"}:
            raise ValueError(f"Unsupported AI usage provider: {provider!r}")
        valid_input = (
            input_tokens
            if isinstance(input_tokens, int)
            and not isinstance(input_tokens, bool)
            and input_tokens >= 0
            else None
        )
        valid_output = (
            output_tokens
            if isinstance(output_tokens, int)
            and not isinstance(output_tokens, bool)
            and output_tokens >= 0
            else None
        )
        total = (
            valid_input + valid_output
            if valid_input is not None and valid_output is not None
            else None
        )
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            with connection:
                connection.execute(
                    """
                    INSERT INTO model_calls (
                        model_name, requested_at, estimated_tokens, actual_tokens,
                        client_ip, provider, input_tokens, output_tokens,
                        response_content
                    ) VALUES (?, ?, 0, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        model_name,
                        time.time(),
                        total,
                        client_ip_context.get(),
                        provider,
                        valid_input,
                        valid_output,
                        response_content,
                    ),
                )
                connection.execute(
                    """
                    DELETE FROM model_calls
                    WHERE requested_at < ?
                    """,
                    (time.time() - 60 * 24 * 60 * 60,),
                )

    def generate_content(
        self,
        client,
        contents: list[Any],
        config: Any,
        complexity: str,
        available_models: set[str] | None = None,
        estimated_tokens: int | None = None,
        model_name: str | None = None,
    ):
        del available_models
        selected_model = model_name or self.select_model(client, complexity)
        system = str(getattr(config, "system_instruction", "") or "")
        if getattr(config, "response_mime_type", None) == "application/json":
            system = (
                system
                + "\n\nReturn only valid JSON. Do not include markdown fences or "
                "text outside the JSON value."
            )
        max_tokens = (
            getattr(config, "max_output_tokens", None)
            or settings.anthropic_max_tokens
        )
        request = {
            "model": selected_model,
            "max_tokens": max_tokens,
            "messages": self._to_anthropic_messages(contents),
        }
        if system:
            request["system"] = system
        tools = self._to_anthropic_tools(config)
        if tools:
            request["tools"] = tools

        exchange_store = AIExchangeStore(self.db_path)
        call_started = time.monotonic()

        def _elapsed_ms() -> int:
            return int((time.monotonic() - call_started) * 1000)

        try:
            try:
                response = client.messages.create(**request)
            except Exception as call_error:
                exchange_store.record_exchange(
                    provider="anthropic",
                    model=request["model"],
                    system_text=system,
                    tools=tools,
                    messages=request["messages"],
                    error=call_error,
                    duration_ms=_elapsed_ms(),
                )
                raise
        except (APIConnectionError, APIStatusError) as error:
            status_code = getattr(error, "status_code", None)
            retryable = status_code in {429, 500, 502, 503, 504} or status_code is None
            if (
                complexity != "simple"
                or model_name is not None
                or self._family(
                    next(
                        (
                            item
                            for item in self.list_models(client)
                            if item["id"] == selected_model
                        ),
                        {"id": selected_model, "displayName": selected_model},
                    )
                )
                != "haiku"
                or not retryable
            ):
                raise
            sonnet_model = self._model_for_family(self.list_models(client), "sonnet")
            if not sonnet_model:
                raise
            selected_model = sonnet_model
            request["model"] = selected_model
            response = client.messages.create(**request)

        usage = getattr(response, "usage", None)
        serialized_response = serialize_api_response(response)
        self.record_usage(
            selected_model,
            getattr(usage, "input_tokens", None) if usage else None,
            getattr(usage, "output_tokens", None) if usage else None,
            response_content=serialized_response,
        )
        exchange_store.record_exchange(
            provider="anthropic",
            model=selected_model,
            system_text=system,
            tools=tools,
            messages=request["messages"],
            response=serialized_response,
            stop_reason=getattr(response, "stop_reason", None),
            input_tokens=getattr(usage, "input_tokens", None) if usage else None,
            output_tokens=getattr(usage, "output_tokens", None) if usage else None,
            duration_ms=_elapsed_ms(),
        )
        return self._normalize_response(response), selected_model

    def usage_summary(
        self,
        now: float | None = None,
        provider: str | None = "anthropic",
    ) -> dict[str, Any]:
        current_time = time.time() if now is None else float(now)
        where = "requested_at >= ?"
        parameters: list[Any] = [current_time - 86400]
        if provider is not None:
            where += " AND provider = ?"
            parameters.append(provider)
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            totals = connection.execute(
                f"""
                SELECT COUNT(*), COALESCE(SUM(input_tokens), 0),
                    COALESCE(SUM(output_tokens), 0),
                    COALESCE(SUM(actual_tokens), 0),
                    COALESCE(SUM(CASE WHEN actual_tokens IS NULL THEN 1 ELSE 0 END), 0)
                FROM model_calls WHERE {where}
                """,
                parameters,
            ).fetchone()
            rows = connection.execute(
                f"""
                SELECT provider, model_name, COUNT(*), COALESCE(SUM(input_tokens), 0),
                    COALESCE(SUM(output_tokens), 0), COALESCE(SUM(actual_tokens), 0)
                FROM model_calls WHERE {where}
                GROUP BY provider, model_name
                ORDER BY SUM(actual_tokens) DESC, provider, model_name
                """,
                parameters,
            ).fetchall()
            provider_rows = connection.execute(
                f"""
                SELECT provider, COUNT(*), COALESCE(SUM(input_tokens), 0),
                    COALESCE(SUM(output_tokens), 0), COALESCE(SUM(actual_tokens), 0)
                FROM model_calls WHERE {where}
                GROUP BY provider ORDER BY provider
                """,
                parameters,
            ).fetchall()
        by_model = [
            {
                "provider": row[0],
                "model": row[1],
                "modelCalls": int(row[2]),
                "inputTokens": int(row[3]),
                "outputTokens": int(row[4]),
                "tokens": int(row[5]),
            }
            for row in rows
        ]
        return {
            "period": "last_24_hours",
            "modelCalls": int(totals[0]),
            "inputTokens": int(totals[1]),
            "outputTokens": int(totals[2]),
            "tokens": int(totals[3]),
            "actualTokens": int(totals[3]),
            "unavailableCalls": int(totals[4]),
            "byModel": by_model,
            "byProvider": [
                {
                    "provider": row[0],
                    "modelCalls": int(row[1]),
                    "inputTokens": int(row[2]),
                    "outputTokens": int(row[3]),
                    "tokens": int(row[4]),
                }
                for row in provider_rows
            ],
            "note": (
                "Provider-reported input/output token counts; local "
                "usage totals do not report account balance or exact billing."
            ),
        }

    def usage_by_client_ip(
        self,
        limit: int = 10,
        now: float | None = None,
        provider: str | None = "anthropic",
    ) -> list[dict[str, int | str]]:
        bounded_limit = max(1, min(int(limit), 50))
        current_time = time.time() if now is None else float(now)
        where = "client_ip IS NOT NULL AND requested_at >= ?"
        parameters: list[Any] = [current_time - 86400]
        if provider is not None:
            where += " AND provider = ?"
            parameters.append(provider)
        parameters.append(bounded_limit)
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            rows = connection.execute(
                f"""
                SELECT provider, client_ip, COUNT(*), COALESCE(SUM(input_tokens), 0),
                    COALESCE(SUM(output_tokens), 0), COALESCE(SUM(actual_tokens), 0),
                    COALESCE(SUM(CASE WHEN actual_tokens IS NULL THEN 1 ELSE 0 END), 0)
                FROM model_calls WHERE {where}
                GROUP BY provider, client_ip
                ORDER BY SUM(actual_tokens) DESC LIMIT ?
                """,
                parameters,
            ).fetchall()
        return [
            {
                "provider": row[0],
                "ip": row[1],
                "modelCalls": int(row[2]),
                "inputTokens": int(row[3]),
                "outputTokens": int(row[4]),
                "tokens": int(row[5]),
                "unavailableCalls": int(row[6]),
            }
            for row in rows
        ]

    def recent_calls(
        self,
        limit: int = 50,
        now: float | None = None,
        provider: str | None = "anthropic",
        since_seconds: int = 24 * 60 * 60,
        include_response_content: bool = False,
    ) -> list[dict[str, Any]]:
        bounded_limit = max(1, min(int(limit), 50))
        current_time = time.time() if now is None else float(now)
        bounded_since = max(60, min(int(since_seconds), 60 * 24 * 60 * 60))
        where = "requested_at >= ?"
        parameters: list[Any] = [current_time - bounded_since]
        if provider is not None:
            where += " AND provider = ?"
            parameters.append(provider)
        parameters.append(bounded_limit)
        response_column = ", response_content" if include_response_content else ""
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                f"""
                SELECT id, provider, model_name, requested_at, input_tokens, output_tokens,
                    actual_tokens, client_ip{response_column}
                FROM model_calls WHERE {where}
                ORDER BY requested_at DESC, id DESC
                LIMIT ?
                """,
                parameters,
            ).fetchall()
        calls = []
        for row in rows:
            call = {
                "id": int(row["id"]),
                "provider": row["provider"],
                "model": row["model_name"],
                "requestedAt": float(row["requested_at"]),
                "inputTokens": row["input_tokens"],
                "outputTokens": row["output_tokens"],
                "tokens": row["actual_tokens"],
                "clientIp": row["client_ip"],
            }
            if include_response_content:
                call["responseContent"] = row["response_content"]
            calls.append(call)
        return calls

    def local_usage_snapshot(
        self,
        provider: str | None = "anthropic",
    ) -> dict[str, Any]:
        return {
            "source": (
                "local_ai_usage" if provider is None else f"{provider}_local_usage"
            ),
            "window": "rolling_last_24_hours",
            "models": self.usage_summary(provider=provider)["byModel"],
        }
