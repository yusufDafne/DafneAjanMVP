import json

from anthropic import Anthropic

from nora.adapters.claude.model_router import ClaudeModelRouter
from nora.platform.config import settings


def test_claude_api() -> dict:
    if not settings.anthropic_api_key:
        raise RuntimeError(
            "ANTHROPIC_API_KEY is missing; set it in the project .env file."
        )

    client = Anthropic(api_key=settings.anthropic_api_key)
    router = ClaudeModelRouter()
    model = router.select_model(client, "simple")
    if router.model_family(client, model) != "haiku":
        raise RuntimeError(
            "No active Haiku model is available to this API key; "
            "refusing to send the test request to another model family."
        )
    response = client.messages.create(
        model=model,
        max_tokens=300,
        messages=[
            {
                "role": "user",
                "content": "Merhaba, kısaca kendini tanıt.",
            }
        ],
    )
    usage = response.usage
    router.record_usage(
        model,
        getattr(usage, "input_tokens", None),
        getattr(usage, "output_tokens", None),
    )
    text = "\n".join(
        block.text for block in response.content if block.type == "text"
    )
    input_tokens = getattr(usage, "input_tokens", None)
    output_tokens = getattr(usage, "output_tokens", None)
    return {
        "model": model,
        "response": text,
        "usage": {
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": (
                input_tokens + output_tokens
                if isinstance(input_tokens, int)
                and isinstance(output_tokens, int)
                else None
            ),
        },
    }


if __name__ == "__main__":
    print(json.dumps(test_claude_api(), ensure_ascii=False, indent=2))
