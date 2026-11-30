import hashlib
import uuid
from datetime import datetime, timedelta, timezone

from nora.modules.contacts.contact_store import resolve_recipient
from nora.modules.mail.email_policy import validate_internal_email
from nora.modules.work.reminder_scheduler import LocalReminderScheduler, ReminderStore


MIN_DELAY_MINUTES = 1
MAX_DELAY_MINUTES = 525600
MAX_REMINDER_LENGTH = 2000

reminder_store = ReminderStore()
reminder_scheduler: LocalReminderScheduler | None = None


def set_reminder_scheduler(scheduler: LocalReminderScheduler) -> None:
    global reminder_scheduler
    reminder_scheduler = scheduler


async def schedule_reminder(
    recipient_name: str,
    delay_minutes: int,
    message: str,
    idempotency_key: str | None = None,
) -> dict:
    if (
        isinstance(delay_minutes, bool)
        or not isinstance(delay_minutes, int)
        or not MIN_DELAY_MINUTES <= delay_minutes <= MAX_DELAY_MINUTES
    ):
        raise ValueError(
            f"Hatırlatma süresi {MIN_DELAY_MINUTES} ile {MAX_DELAY_MINUTES} "
            "dakika arasında bir tam sayı olmalıdır"
        )
    if not isinstance(message, str) or not message.strip():
        raise ValueError("Hatırlatma mesajı boş olamaz")
    if len(message) > MAX_REMINDER_LENGTH:
        raise ValueError("Hatırlatma mesajı 2000 karakteri aşamaz")

    recipient = resolve_recipient(recipient_name)
    if recipient["status"] != "resolved":
        return recipient

    email = validate_internal_email(
        recipient["email"],
        "Hatırlatma",
        (
            f"Merhaba {recipient['displayName']},\n\n"
            f"{message.strip()}\n\n"
            "Bu otomatik bir hatırlatmadır."
        ),
    )
    run_at = datetime.now(timezone.utc) + timedelta(minutes=delay_minutes)
    if not idempotency_key:
        idempotency_key = uuid.uuid4().hex

    record = reminder_store.enqueue(
        run_at=run_at.timestamp(),
        idempotency_key=idempotency_key,
        recipient=email["to"],
        subject=email["subject"],
        body=email["body"],
    )
    if reminder_scheduler:
        reminder_scheduler.notify_new_task()

    return {
        "status": "scheduled",
        "recipient": recipient["displayName"],
        "email": recipient["email"],
        "runAtIso": datetime.fromtimestamp(
            record["runAt"],
            tz=timezone.utc,
        ).isoformat(),
        "taskId": record["id"],
        "delayMinutes": delay_minutes,
        "duplicate": record["duplicate"],
    }
