"""E-posta gönderim bütçesi (Plan 07): GAS kişisel Gmail hesabıyla çalışır, günlük kota ~100.

Kalan kota `system.health` → `mailQuotaRemaining` ile saatte bir okunur (gönderim başına GAS çağrısı
yok); her gönderimde yerel olarak bir azaltılır. Öncelik eşikleri: kritik admin uyarısı her zaman
geçer; cevap/iletim kalan >10, bildirim >20, toplu hatırlatma >30. Kota okunamazsa ("bilinmiyor")
yalnızca critical/reply/forward geçer. Reddedilen gönderim çağıranın mevcut yeniden deneme yoluna
düşer (gelen posta DEFERRED, hatırlatma retry_or_fail).
"""
import logging
import os
import time

LOGGER = logging.getLogger(__name__)

THRESHOLDS = {"critical": 0, "reply": 10, "forward": 10, "notification": 20, "reminder_bulk": 30}
UNKNOWN_ALLOWED = {"critical", "reply", "forward"}
REFRESH_SECONDS = 3600
LOW_QUOTA_ALERT = 20


class MailBudgetExceeded(RuntimeError):
    """Metin "quota" içerir: hatırlatma gönderici bunu geçici hata sayıp yeniden dener."""


class MailBudget:
    def __init__(self, gas=None, *, clock=time.time, alert=None, enabled: bool = True):
        self.enabled = enabled
        self._gas = gas
        self._clock = clock
        self._remaining: int | None = None
        self._checked_at = 0.0
        self._alert = alert  # async callable(remaining): günde bir kez admin'e "kota azaldı"
        self._alerted_day = ""

    def _client(self):
        if self._gas is None:
            from nora.adapters.google_apps_script.mcp_bridge import gas
            self._gas = gas
        return self._gas

    async def remaining(self) -> int | None:
        if self._clock() - self._checked_at >= REFRESH_SECONDS:
            self._checked_at = self._clock()
            try:
                health = await self._client().call("system_health", {})
                value = (health or {}).get("mailQuotaRemaining")
                self._remaining = int(value) if isinstance(value, (int, float)) else None
            except Exception as error:
                LOGGER.warning("Mail quota could not be read (error_type=%s)", type(error).__name__)
                self._remaining = None
        return self._remaining

    async def allows(self, kind: str) -> bool:
        if kind not in THRESHOLDS:
            raise ValueError(f"Unknown mail kind: {kind!r}")
        if not self.enabled:
            return True
        remaining = await self.remaining()
        if remaining is None:
            return kind in UNKNOWN_ALLOWED
        await self._maybe_alert(remaining)
        return kind == "critical" or remaining > THRESHOLDS[kind]

    async def reserve(self, kind: str) -> None:
        """Gönderimden hemen önce çağrılır; izin yoksa MailBudgetExceeded."""
        if not await self.allows(kind):
            raise MailBudgetExceeded(f"Mail quota reserved for higher priority ({kind}, remaining={self._remaining})")
        if self._remaining is not None:
            self._remaining = max(0, self._remaining - 1)

    def status(self) -> dict:
        return {"remaining": self._remaining, "checkedAt": self._checked_at or None}

    async def _maybe_alert(self, remaining: int) -> None:
        day = time.strftime("%Y-%m-%d", time.localtime(self._clock()))
        if self._alert is None or remaining > LOW_QUOTA_ALERT or self._alerted_day == day:
            return
        self._alerted_day = day
        try:
            await self._alert(remaining)
        except Exception:
            LOGGER.exception("Low mail quota alert failed")


# Test süreci NORA_MAIL_BUDGET=off ile kapatır (tests/__init__.py): sağlık çağrısı gerçek GAS'a gitmesin.
mail_budget = MailBudget(enabled=os.getenv("NORA_MAIL_BUDGET", "on") != "off")
