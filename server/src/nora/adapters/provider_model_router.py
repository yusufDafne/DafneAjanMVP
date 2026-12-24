import logging
import os
import time
from dataclasses import replace
from datetime import datetime
from typing import Any

from anthropic import Anthropic
from google.genai.errors import APIError as GeminiAPIError
import httpx

try:  # google-genai 3.x kendi HTTP katmanını (httpx2) kullanıyor; hataları httpx sınıfı değil (2026-12-24)
    import httpx2
except ImportError:
    httpx2 = None

# Zaman aşımı ve bağlantı hataları geçicidir: sıradaki modele geçilir.
TRANSPORT_ERRORS = (httpx.TransportError,) + ((httpx2.TransportError,) if httpx2 else ())

from nora.adapters.claude.messages import Content
from nora.adapters.claude.model_router import ClaudeModelRouter
from nora.adapters.gemini.model_adapter import GeminiModelAdapter
from nora.modules.administration.ai_provider_settings import (
    AIProviderSettingsStore,
)
from nora.platform.ai_exchange_log import AIExchangeStore
from nora.platform.ai_preference import AI_PROVIDER_PREFERENCE
from nora.platform.config import settings


logger = logging.getLogger(__name__)


class AIModelRouter:
    def __init__(
        self,
        claude_router: ClaudeModelRouter | None = None,
        gemini_adapter: GeminiModelAdapter | None = None,
        settings_store: AIProviderSettingsStore | None = None,
    ):
        self.claude = claude_router or ClaudeModelRouter()
        self.gemini = gemini_adapter or GeminiModelAdapter()
        self.settings_store = settings_store or AIProviderSettingsStore(
            self.claude.db_path
        )

    @property
    def has_enabled_claude_models(self) -> bool:
        if not settings.anthropic_api_key or not settings.anthropic_model_ids:
            return False
        allowed_models = set(settings.anthropic_model_ids)
        enabled_models = self.settings_store.enabled_claude_models()
        selected_models = allowed_models if enabled_models is None else (
            allowed_models & set(enabled_models)
        )
        return any(
            ClaudeModelRouter._family({
                "id": model_id,
                "displayName": model_id,
            }) in {"haiku", "sonnet"}
            for model_id in selected_models
        )

    @property
    def has_enabled_gemini_models(self) -> bool:
        if not settings.gemini_api_key or not settings.gemini_model_ids:
            return False
        gemini_settings = self.settings_store.gemini_settings()
        allowed_models = set(settings.gemini_model_ids)
        return any(
            model_id in allowed_models
            for model_id in (gemini_settings["modelIds"] or [])
        )

    @property
    def has_enabled_models(self) -> bool:
        return self.has_enabled_claude_models or self.has_enabled_gemini_models

    def ensure_ai_available(self) -> None:
        if not self.has_enabled_models:
            raise RuntimeError("No enabled AI models are configured")

    def ensure_claude_available(self) -> None:
        if not settings.anthropic_api_key:
            raise RuntimeError("ANTHROPIC_API_KEY is not configured")
        if not self.has_enabled_claude_models:
            raise RuntimeError("All Claude models are disabled")

    @staticmethod
    def _supported_claude_models(
        models: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        allowed_models = set(settings.anthropic_model_ids)
        supported = []
        for model in models:
            if model["id"] not in allowed_models:
                continue
            family = ClaudeModelRouter._family(model)
            if family in {"haiku", "sonnet"}:
                supported.append({
                    "id": model["id"],
                    "displayName": model["displayName"],
                    "family": family,
                })
        return supported

    def _default_claude_model_ids(
        self,
        models: list[dict[str, Any]],
    ) -> list[str]:
        allowed_model_ids = set(settings.anthropic_model_ids)
        allowed_models = [
            model
            for model in models
            if model["id"] in allowed_model_ids
            and ClaudeModelRouter._family(model) in {"haiku", "sonnet"}
        ]
        defaults = []
        for family in ("haiku", "sonnet"):
            model_id = self.claude._model_for_family(allowed_models, family)
            if model_id:
                defaults.append(model_id)
        return defaults

    def _enabled_claude_models(
        self,
        models: list[dict[str, Any]],
    ) -> list[str]:
        stored = self.settings_store.enabled_claude_models()
        selected = (
            self._default_claude_model_ids(models)
            if stored is None
            else stored
        )
        available = {model["id"] for model in self._supported_claude_models(models)}
        return [model_id for model_id in selected if model_id in available]

    def select_claude_model(self, client, complexity: str) -> str:
        if complexity not in {"simple", "standard", "complex"}:
            raise ValueError(f"Unsupported request complexity: {complexity!r}")
        models = self.claude.list_models(client)
        enabled = set(self._enabled_claude_models(models))
        if not enabled:
            raise RuntimeError("No enabled Claude models are accessible")
        families = ("haiku", "sonnet") if complexity == "simple" else (
            "sonnet",
            "haiku",
        )
        for family in families:
            selected = next(
                (
                    model["id"]
                    for model in models
                    if model["id"] in enabled
                    and ClaudeModelRouter._family(model) == family
                ),
                None,
            )
            if selected:
                return selected
        raise RuntimeError("No enabled Haiku or Sonnet model is accessible")

    ROUTING_PERIODS = {
        "business": "Mesai saati",
        "off": "Mesai dışı",
    }
    ROUTING_CATEGORIES = {"simple": "basit", "complex": "kompleks"}

    @staticmethod
    def routing_cell_for(complexity: str, now=None) -> tuple[str, str]:
        # Mesai saati posta işlemesiyle aynı pencereyi kullanır.
        from nora.modules.mail.scheduled_mail import BUSINESS_END, BUSINESS_START

        current = (now or datetime.now().astimezone()).astimezone()
        period = "business" if BUSINESS_START <= current.time() < BUSINESS_END else "off"
        # Mevcut "standard" sınıfı kompleks sayılır: yalnızca açıkça basit olanlar simple.
        return period, "simple" if complexity == "simple" else "complex"

    def enabled_model_ids(self) -> list[str]:
        """Şu an açık olan tüm model kimlikleri (Claude önce, panel sırasıyla)."""
        enabled: list[str] = []
        if self.has_enabled_claude_models:
            allowed = set(settings.anthropic_model_ids)
            stored = self.settings_store.enabled_claude_models()
            enabled += [
                model_id
                for model_id in (stored if stored is not None else settings.anthropic_model_ids)
                if model_id in allowed
            ]
        if self.has_enabled_gemini_models:
            allowed = set(settings.gemini_model_ids)
            enabled += [
                model_id
                for model_id in (self.settings_store.gemini_settings()["modelIds"] or [])
                if model_id in allowed
            ]
        return list(dict.fromkeys(enabled))

    @classmethod
    def validate_routing(cls, routing: dict, enabled_ids: list[str]) -> dict:
        """Mantık hatasında ValueError fırlatır; temiz politikayı döndürür."""
        errors = []
        unknown = set(routing) - set(cls.ROUTING_PERIODS)
        if unknown:
            errors.append("Bilinmeyen çalışma zamanı: " + ", ".join(sorted(unknown)))
        clean: dict = {}
        for period, period_name in cls.ROUTING_PERIODS.items():
            for category, category_name in cls.ROUTING_CATEGORIES.items():
                where = f"{period_name} / {category_name} istek"
                cell = (routing.get(period) or {}).get(category)
                models = list(dict.fromkeys(
                    str(model_id) for model_id in ((cell or {}).get("models") or [])
                ))
                primary = (cell or {}).get("primary")
                if not models:
                    errors.append(f"{where}: en az bir model seçilmeli.")
                    continue
                closed = [model_id for model_id in models if model_id not in enabled_ids]
                if closed:
                    errors.append(
                        f"{where}: açık olmayan model seçilmiş ({', '.join(closed)})."
                    )
                if primary not in models:
                    errors.append(
                        f"{where}: öncelikli model seçilen modellerden biri olmalı."
                    )
                clean.setdefault(period, {})[category] = {
                    "models": models,
                    "primary": primary,
                }
        if errors:
            raise ValueError("Mantık hatası: " + " ".join(errors))
        return clean

    def routed_model_ids(self, complexity: str, now=None) -> list[str] | None:
        """Politikaya göre sıralı aday modeller; politika yoksa/aday yoksa None."""
        policy = self.settings_store.routing_policy()
        if not policy:
            return None
        period, category = self.routing_cell_for(complexity, now)
        cell = (policy.get(period) or {}).get(category) or {}
        enabled = set(self.enabled_model_ids())
        ordered = [cell.get("primary")] + list(cell.get("models") or [])
        candidates = [
            model_id
            for model_id in dict.fromkeys(ordered)
            if model_id in enabled
        ]
        if not candidates:
            logger.warning(
                "Routing cell %s/%s has no enabled model; using default routing",
                period,
                category,
            )
            return None
        return candidates

    def _generate_gemini(self, selected_model: str, contents, config):
        exchange_started = time.monotonic()
        exchange_store = AIExchangeStore(self.claude.db_path)
        exchange_tools = [
            declaration
            for tool in (getattr(config, "tools", None) or [])
            for declaration in (getattr(tool, "function_declarations", None) or [])
        ]
        system_text = str(getattr(config, "system_instruction", "") or "")
        try:
            response = self.gemini.generate_content(
                model_name=selected_model,
                contents=contents,
                config=config,
            )
        except Exception as gemini_error:
            exchange_store.record_exchange(
                provider="gemini",
                model=selected_model,
                system_text=system_text,
                tools=exchange_tools,
                messages=contents,
                error=gemini_error,
                duration_ms=int((time.monotonic() - exchange_started) * 1000),
            )
            raise
        usage = response.usage_metadata
        exchange_store.record_exchange(
            provider="gemini",
            model=selected_model,
            system_text=system_text,
            tools=exchange_tools,
            messages=contents,
            response=getattr(response, "response_content", None),
            stop_reason=getattr(response, "stop_reason", None),
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            duration_ms=int((time.monotonic() - exchange_started) * 1000),
        )
        self.claude.record_usage(
            selected_model,
            usage.input_tokens,
            usage.output_tokens,
            provider="gemini",
            response_content=getattr(response, "response_content", None),
        )
        return response

    def _gemini_candidates(self, complexity: str) -> list[str]:
        routed = self.routed_model_ids(complexity) or []
        selected = self.settings_store.gemini_settings()["modelIds"] or []
        allowed = set(settings.gemini_model_ids)
        return [
            model_id
            for model_id in dict.fromkeys([*routed, *selected])
            if self.model_provider(model_id) == "gemini"
            and (model_id in routed or model_id in allowed)
        ]

    @staticmethod
    def _bypass_thought_signatures(contents):
        """Başka modelin imzası geçersiz olur; Gemini'nin belgelediği atlama imzasını kullan."""
        result = []
        for content in contents:
            parts = [
                replace(part, thought_signature=b"skip_thought_signature_validator")
                if getattr(part, "function_call", None) is not None
                else part
                for part in getattr(content, "parts", [])
            ]
            result.append(Content(role=content.role, parts=parts))
        return result

    def _try_gemini_models(self, models: list[str], contents, config):
        """Sırayla dener; geçici hatada sonrakine geçer. (yanıt, model) ya da (None, hata)."""
        last_error = None
        for selected_model in models:
            try:
                return self._generate_gemini(selected_model, contents, config), selected_model
            except (GeminiAPIError, *TRANSPORT_ERRORS) as error:
                if not self._is_retryable_gemini_error(error):
                    raise
                last_error = error
                logger.warning(
                    "Gemini model %s is unavailable (status %s); trying the "
                    "next selected model",
                    selected_model,
                    getattr(error, "code", "connection"),
                )
        return None, last_error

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
        self.ensure_ai_available()
        gemini_only = AI_PROVIDER_PREFERENCE.get() == "gemini"
        if gemini_only and not self.has_enabled_gemini_models:
            raise RuntimeError(
                "Background work is Gemini-only but no Gemini model is enabled"
            )

        def claude_call(selected_model: str):
            if selected_model not in self._enabled_claude_models(
                self.claude.list_models(client)
            ):
                raise ValueError(f"Claude model is disabled: {selected_model}")
            return self.claude.generate_content(
                client=client,
                contents=contents,
                config=config,
                complexity=complexity,
                available_models=available_models,
                estimated_tokens=estimated_tokens,
                model_name=selected_model,
            )

        # Araç döngüsü aynı modelle sürer; Gemini adı Claude yoluna düşmemeli.
        if model_name and self.model_provider(model_name) == "gemini":
            try:
                return self._generate_gemini(model_name, contents, config), model_name
            except (GeminiAPIError, *TRANSPORT_ERRORS) as error:
                if not self._is_retryable_gemini_error(error):
                    raise
                others = [
                    model_id
                    for model_id in self._gemini_candidates(complexity)
                    if model_id != model_name
                ]
                if not others:
                    raise
                logger.warning(
                    "Gemini model %s is unavailable (status %s) mid-conversation; "
                    "continuing on another model",
                    model_name,
                    getattr(error, "code", "connection"),
                )
                response, outcome = self._try_gemini_models(
                    others, self._bypass_thought_signatures(contents), config
                )
                if response is None:
                    raise RuntimeError(
                        "All enabled Gemini models are unavailable"
                    ) from outcome
                return response, outcome
        if model_name:
            return claude_call(model_name)

        routed = None if gemini_only else self.routed_model_ids(complexity)
        if routed:
            last_error = None
            for selected_model in routed:
                if self.model_provider(selected_model) == "anthropic":
                    return claude_call(selected_model)
                response, outcome = self._try_gemini_models(
                    [selected_model], contents, config
                )
                if response is not None:
                    return response, outcome
                last_error = outcome
            raise RuntimeError(
                "All models for this route are unavailable"
            ) from last_error

        gemini_settings = self.settings_store.gemini_settings()
        use_gemini = (
            self.has_enabled_gemini_models
            and (
                gemini_only
                or not self.has_enabled_claude_models
                or (
                    complexity == "simple"
                    and bool(gemini_settings["enabled"])
                )
            )
        )
        if use_gemini:
            if not settings.gemini_api_key:
                raise RuntimeError(
                    "Gemini is enabled but GEMINI_API_KEY is not configured"
                )
            if not settings.gemini_model_ids:
                raise RuntimeError("GEMINI_ALLOWED_MODEL_IDS is empty")
            allowed_models = set(settings.gemini_model_ids)
            selected_models = [
                model_id
                for model_id in (gemini_settings["modelIds"] or [])
                if model_id in allowed_models
            ]
            if not selected_models:
                raise RuntimeError(
                    "Gemini is enabled without a selected allowed model"
                )
            response, outcome = self._try_gemini_models(
                selected_models, contents, config
            )
            if response is not None:
                return response, outcome
            if gemini_only or not self.has_enabled_claude_models:
                raise RuntimeError(
                    "All enabled Gemini models are unavailable"
                ) from outcome
            logger.warning(
                "All selected Gemini models are unavailable; falling back to "
                "Claude for this request"
            )

        return claude_call(self.select_claude_model(client, complexity))

    @staticmethod
    def _is_retryable_gemini_error(
        error: Exception,
    ) -> bool:
        if isinstance(error, TRANSPORT_ERRORS):
            return True
        return error.code in {404, 408, 429, 500, 502, 503, 504}

    def model_provider(self, model_name: str) -> str:
        return "gemini" if model_name.startswith("gemini-") else "anthropic"

    def model_family(self, client, model_name: str) -> str | None:
        if self.model_provider(model_name) == "gemini":
            return "gemini"
        return self.claude.model_family(client, model_name)

    def list_models(self, client) -> list[dict[str, Any]]:
        return self.claude.list_models(client)

    def usage_summary(self, now: float | None = None) -> dict[str, Any]:
        return self.claude.usage_summary(now=now, provider=None)

    def usage_by_client_ip(
        self,
        limit: int = 10,
        now: float | None = None,
    ) -> list[dict[str, int | str]]:
        return self.claude.usage_by_client_ip(
            limit=limit,
            now=now,
            provider=None,
        )

    def recent_calls(
        self,
        limit: int = 50,
        now: float | None = None,
        since_seconds: int = 24 * 60 * 60,
        include_response_content: bool = False,
    ) -> list[dict[str, Any]]:
        return self.claude.recent_calls(
            limit=limit,
            now=now,
            provider=None,
            since_seconds=since_seconds,
            include_response_content=include_response_content,
        )

    def local_usage_snapshot(self) -> dict[str, Any]:
        return self.claude.local_usage_snapshot(provider=None)

    def provider_configuration(self) -> dict[str, Any]:
        claude_models = []
        claude_enabled: list[str] = []
        if settings.anthropic_api_key:
            client = Anthropic(api_key=settings.anthropic_api_key)
            all_models = self.claude.list_models(client)
            claude_models = self._supported_claude_models(all_models)
            claude_enabled = self._enabled_claude_models(all_models)
        gemini_models = (
            self.gemini.list_models() if settings.gemini_api_key else []
        )
        gemini_settings = self.settings_store.gemini_settings()
        selected_gemini_models = gemini_settings["modelIds"]
        if selected_gemini_models is None and gemini_models:
            selected_gemini_models = [
                next(
                    (
                        model["id"]
                        for model in gemini_models
                        if "flash" in model["id"].casefold()
                    ),
                    gemini_models[0]["id"],
                )
            ]
        available_gemini = {model["id"] for model in gemini_models}
        selected_gemini_models = [
            model_id
            for model_id in (selected_gemini_models or [])
            if model_id in available_gemini
        ]
        return {
            "aiAvailable": self.has_enabled_models,
            "routing": self.settings_store.routing_policy(),
            "escalateOnSignal": self.settings_store.escalation_enabled(),
            "escalationModel": self.settings_store.escalation_settings()["modelId"],
            "claude": {
                "configured": bool(settings.anthropic_api_key),
                "allowlistConfigured": bool(settings.anthropic_model_ids),
                "enabled": bool(claude_enabled),
                "models": [
                    {
                        **model,
                        "enabled": model["id"] in claude_enabled,
                    }
                    for model in claude_models
                ],
            },
            "gemini": {
                "configured": bool(settings.gemini_api_key),
                "allowlistConfigured": bool(settings.gemini_model_ids),
                "enabled": bool(gemini_settings["enabled"]),
                "modelIds": selected_gemini_models,
                "modelId": (
                    selected_gemini_models[0] if selected_gemini_models else None
                ),
                "models": [
                    {
                        **model,
                        "enabled": model["id"] in selected_gemini_models,
                    }
                    for model in gemini_models
                ],
            },
        }

    def update_provider_configuration(
        self,
        enabled_claude_models: list[str],
        gemini_enabled: bool,
        gemini_model_ids: list[str],
        routing: dict | None = None,
        escalate_on_signal: bool | None = None,
        escalation_model: str | None = None,
    ) -> dict[str, Any]:
        claude_models = []
        if settings.anthropic_api_key:
            client = Anthropic(api_key=settings.anthropic_api_key)
            claude_models = self._supported_claude_models(
                self.claude.list_models(client)
            )
        elif enabled_claude_models:
            raise ValueError("ANTHROPIC_API_KEY must be configured to enable Claude")

        available_claude = {model["id"] for model in claude_models}
        unknown_claude = set(enabled_claude_models) - available_claude
        if unknown_claude:
            raise ValueError(
                "Unknown or unsupported Claude model IDs: "
                + ", ".join(sorted(unknown_claude))
            )

        gemini_models = []
        if settings.gemini_api_key:
            gemini_models = self.gemini.list_models()
        elif gemini_enabled:
            raise ValueError("GEMINI_API_KEY must be configured to enable Gemini")

        selected_gemini_models = list(dict.fromkeys(
            model_id.strip()
            for model_id in gemini_model_ids
            if model_id.strip()
        ))
        available_gemini = {model["id"] for model in gemini_models}
        if gemini_enabled:
            if not selected_gemini_models:
                raise ValueError(
                    "Select at least one allowed Gemini model before enabling Gemini"
                )
            unknown_gemini = set(selected_gemini_models) - available_gemini
            if unknown_gemini:
                raise ValueError(
                    "Unknown or disallowed Gemini model IDs: "
                    + ", ".join(sorted(unknown_gemini))
                )
        else:
            selected_gemini_models = [
                model_id
                for model_id in selected_gemini_models
                if model_id in available_gemini
            ]

        # Kayıttan önce doğrulanır: mantık hatasında hiçbir ayar yazılmaz.
        # routing=None mevcut kuralı korur ama yeni model seçimine karşı yine doğrular.
        enabled_ids = list(dict.fromkeys(
            [*enabled_claude_models, *(
                model_id
                for model_id in selected_gemini_models
                if model_id in available_gemini
            )]
        ))
        policy = self.settings_store.routing_policy() if routing is None else routing
        if policy:
            policy = self.validate_routing(policy, enabled_ids)

        self.settings_store.save_claude_models(enabled_claude_models)
        self.settings_store.save_gemini_settings(
            gemini_enabled,
            selected_gemini_models,
        )
        if escalation_model and escalation_model not in enabled_ids:
            raise ValueError("Yükseltme modeli açık modellerden biri olmalı")
        self.settings_store.save_routing_policy(policy)
        if escalate_on_signal is not None:
            current = self.settings_store.escalation_settings()["modelId"]
            self.settings_store.save_escalation(
                escalate_on_signal, escalation_model if escalation_model is not None else current
            )
        return self.provider_configuration()

    def escalation_model(self, current: str | None) -> str | None:
        """Seçili yükseltme modeli (yoksa kompleks hücrede mevcut modelden farklı ilk model).

        Bayrak kapalıysa, model açık değilse ya da mevcut modelle aynıysa None. Sağlayıcılar arası
        geçişte araç geçmişi biçimi farklıdır; yükseltme aynı sağlayıcıda kalır.
        """
        settings_row = self.settings_store.escalation_settings()
        if not (settings_row["enabled"] or os.getenv("NORA_ESCALATE_ON_SIGNAL") == "1") or not current:
            return None
        provider = self.model_provider(current)
        if settings_row["modelId"]:
            candidates = [settings_row["modelId"]] if settings_row["modelId"] in self.enabled_model_ids() else []
        else:
            candidates = self.routed_model_ids("complex") or []
        return next((model_id for model_id in candidates
                     if model_id != current and self.model_provider(model_id) == provider), None)
