"""Hata → kullanıcıya açık Türkçe mesaj (Plan 07: zarif bozulma).

Ham hata metni kullanıcıya gösterilmez; tür `degraded:<tür>` sinyali olarak tur kaydına düşer.
"""
import httpx

MESSAGES = {
    "gas_timeout": "Google tarafı şu an yavaş yanıt veriyor; tablo okuması zamanında bitmedi. "
                   "Birkaç dakika sonra tekrar deneyin ya da soruyu daha dar bir tarih aralığıyla sorun.",
    "gas_busy": "Google tarafında yoğunluk var. Birkaç dakika sonra tekrar deneyin.",
    "ai_busy": "Yapay zekâ servisi şu an yoğun ya da kota sınırında. Birkaç dakika sonra tekrar deneyin.",
    "mail_quota": "Günlük e-posta kotası azaldığı için e-posta şu an gönderilemiyor; kota yenilenince tekrar deneyin.",
}
GENERIC = "İsteğinizi şu anda tamamlayamadım. Lütfen biraz sonra yeniden deneyin."
_BUSY_MARKERS = ("429", "quota", "resource_exhausted", "rate limit", "rate_limit", "overloaded",
                 "503", "502", "504", "temporarily", "unavailable")


def classify(error: BaseException) -> str | None:
    from nora.adapters.google_apps_script.mcp_bridge import GasRemoteError
    from nora.adapters.provider_model_router import TRANSPORT_ERRORS
    from nora.modules.mail.mail_budget import MailBudgetExceeded

    if isinstance(error, MailBudgetExceeded):
        return "mail_quota"
    # Gemini SDK'nın (httpx2) bağlantı/zaman aşımı hataları AI tarafıdır; GAS sanılmaz.
    if isinstance(error, TRANSPORT_ERRORS) and not isinstance(error, httpx.HTTPError):
        return "ai_busy"
    cause = error.__cause__
    if isinstance(error, RuntimeError) and isinstance(cause, TRANSPORT_ERRORS) and not isinstance(cause, httpx.HTTPError):
        return "ai_busy"  # "All models for this route are unavailable" zinciri
    if isinstance(error, httpx.TimeoutException):
        return "gas_timeout"
    text = str(error).casefold()
    busy = any(marker in text for marker in _BUSY_MARKERS)
    if isinstance(error, (GasRemoteError, httpx.HTTPError)):
        return "gas_busy" if busy or isinstance(error, httpx.TransportError) else None
    return "ai_busy" if busy else None


def user_message(error: BaseException) -> tuple[str, str | None]:
    kind = classify(error)
    return MESSAGES.get(kind, GENERIC), kind
