"""Arka plan işleri (keşif, fikir, gece incelemesi) için sağlayıcı tercihi.

"gemini" ise yönlendirici yalnızca Gemini kullanır; Gemini kapalıysa veya
hepsi başarısızsa Claude'a sessizce düşmek yerine hata verir (ücretli
sağlayıcıda token yakmamak için).
"""
from contextlib import contextmanager
from contextvars import ContextVar

AI_PROVIDER_PREFERENCE: ContextVar[str | None] = ContextVar(
    "nora_ai_provider_preference",
    default=None,
)


@contextmanager
def prefer_gemini():
    token = AI_PROVIDER_PREFERENCE.set("gemini")
    try:
        yield
    finally:
        AI_PROVIDER_PREFERENCE.reset(token)


def gemini_only(function):
    """Async fonksiyonu Gemini-only bağlamında çalıştırır."""
    import functools

    @functools.wraps(function)
    async def wrapper(*args, **kwargs):
        with prefer_gemini():
            return await function(*args, **kwargs)

    return wrapper
