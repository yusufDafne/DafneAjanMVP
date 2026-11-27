import re


_INTERNAL_ADDRESS = re.compile(
    r"[A-Z0-9.!#$%&'*+/=?^_`{|}~-]+@dafneconstruction\.com",
    re.IGNORECASE,
)


def validate_internal_recipients(to: str) -> str:
    if not isinstance(to, str):
        raise ValueError("Alıcı adresi metin olmalıdır")
    recipients = [address.strip() for address in to.split(",")]
    if not recipients or any(not _INTERNAL_ADDRESS.fullmatch(address) for address in recipients):
        raise ValueError("Yalnızca @dafneconstruction.com adreslerine gönderim yapılabilir")
    return ", ".join(recipients)


def validate_internal_email(to: str, subject: str, body: str) -> dict[str, str]:
    recipients = validate_internal_recipients(to)
    return {
        "to": recipients,
        **validate_email_content(subject, body),
    }


def validate_email_content(subject: str, body: str) -> dict[str, str]:
    if not isinstance(subject, str) or not subject.strip() or len(subject) > 255:
        raise ValueError("E-posta konusu boş olamaz ve 255 karakteri aşamaz")
    if "\r" in subject or "\n" in subject:
        raise ValueError("E-posta konusu satır sonu içeremez")
    if not isinstance(body, str) or not body.strip() or len(body) > 50000:
        raise ValueError("E-posta gövdesi boş olamaz ve 50000 karakteri aşamaz")
    return {
        "subject": subject.strip(),
        "body": body,
    }
