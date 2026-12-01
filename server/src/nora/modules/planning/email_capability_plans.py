import hashlib
import re
import uuid
from datetime import datetime
from pathlib import Path

from nora.modules.administration.admin_access import sanitize_admin_access_details
from nora.platform.config import WORKSPACE_DIR


class EmailCapabilityPlanStore:
    def __init__(self, plans_dir: Path | None = None):
        self.plans_dir = plans_dir or WORKSPACE_DIR / "agentic_plans"

    def save(self, message_id: str, plan: dict) -> Path:
        if (
            not isinstance(message_id, str)
            or not message_id.strip()
            or len(message_id) > 200
        ):
            raise ValueError("message_id must be a non-empty bounded string")
        if not isinstance(plan, dict):
            raise ValueError("Email capability plan must be an object")
        title = _bounded_plan_text(plan.get("title"), "title", 160)
        rationale = _bounded_plan_text(plan.get("rationale"), "rationale", 800)
        scope = _bounded_plan_text(plan.get("boundedScope"), "boundedScope", 1200)
        criteria = plan.get("acceptanceCriteria")
        if not isinstance(criteria, list) or not 1 <= len(criteria) <= 8:
            raise ValueError("Email capability plan needs one to eight criteria")
        criteria_text = [
            _bounded_plan_text(item, "acceptanceCriteria", 240)
            for item in criteria
        ]
        date_key = datetime.now().astimezone().date().isoformat()
        identifier = hashlib.sha256(message_id.encode("utf-8")).hexdigest()[:12]
        slug = re.sub(r"[^a-z0-9]+", "-", title.casefold()).strip("-")[:48]
        path = self.plans_dir / f"{date_key}-email-gap-{identifier}-{slug or 'task'}.md"
        content = (
            f"# {title}\n\n"
            f"**Tarih:** {date_key}\n"
            "**Kaynak:** Kurum içi gelen e-posta\n\n"
            "## Gerekçe\n"
            f"{rationale}\n\n"
            "## Sınırlı kapsam\n"
            f"{scope}\n\n"
            "## Kabul ölçütleri\n"
            + "".join(f"- [ ] {item}\n" for item in criteria_text)
            + "\nBu plan yalnızca üst-agent incelemesi içindir; uygulama yetkisi vermez.\n"
        )
        self.plans_dir.mkdir(parents=True, exist_ok=True)
        temporary_path = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
        temporary_path.write_text(content, encoding="utf-8")
        temporary_path.replace(path)
        return path


def _bounded_plan_text(value, field: str, limit: int) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
        raise ValueError(f"{field} must be a non-empty bounded string")
    text = sanitize_admin_access_details(value.strip())
    text = re.sub(
        r"(?i)\b(api[_ -]?key|token|password|secret|parola|şifre)\s*[:=]\s*\S+",
        r"\1=[gizlendi]",
        text,
    )
    text = re.sub(
        r"\b[A-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b",
        "[e-posta adresi çıkarıldı]",
        text,
        flags=re.I,
    )
    return text
