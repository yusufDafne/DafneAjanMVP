from datetime import datetime
from email.utils import parsedate_to_datetime


INDEX_RETRY_BASE_SECONDS = 60
INDEX_RETRY_MAX_SECONDS = 15 * 60
DAILY_QUOTA_RETRY_SECONDS = 24 * 60 * 60


def index_rate_limit_delay(error: Exception, attempt: int) -> int | None:
    local_retry_after = getattr(error, "retry_after_seconds", None)
    if (
        isinstance(local_retry_after, int)
        and not isinstance(local_retry_after, bool)
        and local_retry_after > 0
    ):
        return min(DAILY_QUOTA_RETRY_SECONDS, local_retry_after)
    response = getattr(error, "response", None)
    status_code = getattr(response, "status_code", None)
    message = str(error).casefold()
    rate_limited = status_code == 429 or any(
        marker in message
        for marker in (
            "resource_exhausted",
            "rate limit",
            "too many requests",
            "quota exceeded",
            "quota has been exceeded",
            "service invoked too many times",
            "quota-eligible models",
            "locally tracked rpm/tpm/rpd capacity",
            "http 429",
        )
    )
    if not rate_limited:
        return None

    if any(
        marker in message
        for marker in (
            "per day",
            "per_day",
            "requests/day",
            "daily quota",
            "daily limit",
            "for one day",
        )
    ):
        return DAILY_QUOTA_RETRY_SECONDS

    retry_after = response.headers.get("Retry-After") if response else None
    if retry_after:
        try:
            return max(1, min(DAILY_QUOTA_RETRY_SECONDS, int(float(retry_after))))
        except ValueError:
            try:
                retry_at = parsedate_to_datetime(retry_after)
                seconds = int(
                    (retry_at - datetime.now(retry_at.tzinfo)).total_seconds()
                )
                return max(1, min(DAILY_QUOTA_RETRY_SECONDS, seconds))
            except (TypeError, ValueError, OverflowError):
                pass

    return min(
        INDEX_RETRY_MAX_SECONDS,
        INDEX_RETRY_BASE_SECONDS * (2 ** min(max(attempt - 1, 0), 8)),
    )
