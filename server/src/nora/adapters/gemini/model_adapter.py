from types import SimpleNamespace
from typing import Any
from uuid import uuid4

from nora.adapters.claude.messages import Content, FunctionCall, Part
from nora.adapters.response_serialization import serialize_api_response
from nora.platform.config import settings
from nora.platform.operation_log import OPERATION_CONTEXT


GEMINI_CALL_TIMEOUT_MS = 60_000
# Canlı sohbette kullanıcı bekler: flash-lite normalde ~1,5 sn; 25 sn+ "başarılı" çağrılar ~90 token
# üretiyordu, yani takılmaydı (2026-12-25: 61 sn ReadTimeout sonrası yedek → kullanıcı mesajı yeniden gönderdi).
CHAT_CALL_TIMEOUT_MS = 30_000


def call_timeout_ms() -> int:
    """Canlı sohbet turunda 30 sn, arka plan ve e-posta işlerinde 60 sn."""
    context = OPERATION_CONTEXT.get()
    if context and str(context[0]).startswith("chat-") and context[1] == "day":
        return CHAT_CALL_TIMEOUT_MS
    return GEMINI_CALL_TIMEOUT_MS


def normalize_model_name(name: str) -> str:
    normalized = str(name or "").strip()
    if normalized.startswith("models/"):
        return normalized.removeprefix("models/")
    return normalized


class GeminiModelAdapter:
    @staticmethod
    def _client():
        if not settings.gemini_api_key:
            raise RuntimeError("GEMINI_API_KEY is not configured")
        try:
            from google import genai
        except ImportError as error:
            raise RuntimeError("google-genai package is not installed") from error
        # Plan 07: tek çağrı en çok 60 sn; aşılırsa httpx zaman aşımı yönlendiricide geçici hata sayılır
        # ve sıradaki modele geçilir (2026-12-23: yedek model 174 ve 264 sn askıda kaldı).
        return genai.Client(api_key=settings.gemini_api_key, http_options={"timeout": call_timeout_ms()})

    def list_models(self) -> list[dict[str, str]]:
        if not settings.gemini_model_ids:
            return []
        client = self._client()
        allowed_models = set(settings.gemini_model_ids)
        models = []
        for item in client.models.list():
            model_id = normalize_model_name(getattr(item, "name", ""))
            if not model_id.startswith("gemini-"):
                continue
            if allowed_models and model_id not in allowed_models:
                continue
            display_name = str(
                getattr(item, "display_name", None) or model_id
            )
            identity = f"{model_id} {display_name}".casefold()
            if any(
                modality in identity
                for modality in (
                    "audio",
                    "banana",
                    "embedding",
                    "image",
                    "tts",
                    "veo",
                    "video",
                )
            ):
                continue
            actions = getattr(item, "supported_actions", None)
            if actions and "generateContent" not in actions:
                continue
            models.append({
                "id": model_id,
                "displayName": display_name,
            })
        return models

    @staticmethod
    def _to_gemini_contents(contents: list[Any]) -> list[dict[str, Any]]:
        converted = []
        for content in contents:
            role = str(getattr(content, "role", "user")).casefold()
            parts = []
            for part in getattr(content, "parts", []):
                text = getattr(part, "text", None)
                if text is not None:
                    parts.append({"text": str(text)})
                call = getattr(part, "function_call", None)
                if call is not None:
                    item = {
                        "function_call": {
                            "name": str(call.name),
                            "args": dict(call.args or {}),
                        }
                    }
                    signature = getattr(part, "thought_signature", None)
                    if signature:
                        item["thought_signature"] = signature
                    parts.append(item)
                result = getattr(part, "function_response", None)
                if result is not None:
                    parts.append({
                        "function_response": {
                            "name": str(result.name),
                            "response": dict(result.response or {}),
                        }
                    })
            if parts:
                converted.append({
                    "role": "model" if role in {"assistant", "model"} else "user",
                    "parts": parts,
                })
        return converted

    @staticmethod
    def _generation_config(config: Any) -> dict[str, Any]:
        values = {}
        system_instruction = getattr(config, "system_instruction", None)
        if system_instruction:
            values["system_instruction"] = str(system_instruction)
        temperature = getattr(config, "temperature", None)
        if temperature is not None:
            values["temperature"] = temperature
        max_output_tokens = getattr(config, "max_output_tokens", None)
        if max_output_tokens is not None:
            values["max_output_tokens"] = max_output_tokens
        response_mime_type = getattr(config, "response_mime_type", None)
        if response_mime_type:
            values["response_mime_type"] = response_mime_type
        # Araçlar iletilmezse model çağrıyı gerçek function_call yerine metin olarak yazar.
        declarations = []
        for tool in getattr(config, "tools", None) or []:
            for declaration in getattr(tool, "function_declarations", None) or []:
                item = {
                    "name": declaration.name,
                    "description": declaration.description,
                }
                if declaration.parameters:
                    item["parameters_json_schema"] = declaration.parameters
                declarations.append(item)
        if declarations:
            values["tools"] = [{"function_declarations": declarations}]
        return values

    def generate_content(
        self,
        model_name: str,
        contents: list[Any],
        config: Any,
    ):
        client = self._client()
        response = client.models.generate_content(
            model=normalize_model_name(model_name),
            contents=self._to_gemini_contents(contents),
            config=self._generation_config(config),
        )
        response_parts = []
        text_parts = []
        candidates = getattr(response, "candidates", None) or []
        if candidates:
            content = getattr(candidates[0], "content", None)
            for index, part in enumerate(getattr(content, "parts", []) or []):
                text = getattr(part, "text", None)
                if text is not None:
                    response_parts.append(Part(text=str(text)))
                    text_parts.append(str(text))
                function_call = getattr(part, "function_call", None)
                if function_call is not None:
                    response_parts.append(
                        Part(
                            function_call=FunctionCall(
                                name=str(function_call.name),
                                args=dict(function_call.args or {}),
                                id=f"gemini-{uuid4().hex}-{index}",
                            ),
                            thought_signature=getattr(part, "thought_signature", None),
                        )
                    )

        usage = getattr(response, "usage_metadata", None)
        input_tokens = getattr(usage, "prompt_token_count", None) if usage else None
        output_tokens = (
            getattr(usage, "candidates_token_count", None) if usage else None
        )
        total_tokens = getattr(usage, "total_token_count", None) if usage else None
        return SimpleNamespace(
            candidates=[
                SimpleNamespace(
                    content=Content(role="model", parts=response_parts)
                )
            ],
            text="\n".join(text_parts).strip(),
            usage_metadata=SimpleNamespace(
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                total_token_count=total_tokens,
                cached_tokens=getattr(usage, "cached_content_token_count", None) if usage else None,
            ),
            stop_reason=(
                getattr(candidates[0], "finish_reason", None) if candidates else None
            ),
            response_content=serialize_api_response(response),
        )
