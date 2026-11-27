import json
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
IDENTITY_PATH = ROOT / "workspace" / "agent_profile.json"
DEFAULT_DISPLAY_NAME = "Nora"


def load_agent_identity() -> dict[str, str]:
    with IDENTITY_PATH.open(encoding="utf-8") as handle:
        identity = json.load(handle)
    if not isinstance(identity, dict):
        raise ValueError("Agent identity must be a JSON object")
    display_name = identity.get("displayName")
    persona = identity.get("persona")
    role = identity.get("role")
    if (
        not isinstance(display_name, str)
        or not re.fullmatch(r"[\w -]{1,40}", display_name, re.UNICODE)
        or not isinstance(persona, str)
        or not persona.strip()
        or not isinstance(role, str)
        or not role.strip()
    ):
        raise ValueError("Agent identity requires a valid name, persona, and role")
    return {
        "displayName": display_name.strip(),
        "persona": persona.strip(),
        "role": role.strip(),
    }
