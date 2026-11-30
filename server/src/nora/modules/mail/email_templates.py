import base64
import html
from functools import lru_cache
from pathlib import Path

from nora.modules.conversations.agent_identity import load_agent_identity
from nora.platform.config import STATIC_DIR


AVATAR_PNG = STATIC_DIR / "agent-avatar.png"


@lru_cache(maxsize=1)
def _avatar_base64() -> str:
    if not AVATAR_PNG.is_file():
        raise FileNotFoundError(f"Agent email avatar is missing: {AVATAR_PNG}")
    return base64.b64encode(AVATAR_PNG.read_bytes()).decode("ascii")


def render_agent_email(params: dict) -> dict:
    if not isinstance(params, dict):
        raise ValueError("Email payload must be an object")
    identity = load_agent_identity()
    display_name = identity["displayName"]
    body = str(params.get("body", ""))
    if not body.strip():
        raise ValueError("Email body cannot be empty")

    signature = f"--\n{display_name}\n{identity['role']}"
    plain_body = body.rstrip() + "\n\n" + signature
    if len(plain_body) > 50000:
        raise ValueError("Email body exceeds the limit after adding the signature")

    escaped_body = html.escape(body, quote=True).replace("\r\n", "\n").replace(
        "\n",
        "<br>\n",
    )
    escaped_name = html.escape(display_name, quote=True)
    escaped_role = html.escape(identity["role"], quote=True)
    html_body = (
        '<table role="presentation" cellpadding="0" cellspacing="0" border="0" '
        'style="width:100%;max-width:640px;border-collapse:collapse;'
        'font-family:Arial,Helvetica,sans-serif;color:#24352f;">'
        '<tr><td style="padding:0 0 18px 0;font-size:14px;line-height:1.55;">'
        f"{escaped_body}</td></tr>"
        '<tr><td style="border-top:1px solid #d6e0dc;padding-top:12px;">'
        '<table role="presentation" cellpadding="0" cellspacing="0" border="0" '
        'style="border-collapse:collapse;"><tr>'
        '<td style="padding:0 12px 0 0;vertical-align:middle;">'
        f'<img src="cid:agentAvatar" width="48" height="48" alt="{escaped_name}" '
        'style="display:block;width:48px;height:48px;border:0;border-radius:10px;">'
        '</td><td style="vertical-align:middle;font-size:13px;line-height:1.4;">'
        f'<strong style="font-size:14px;color:#163d34;">{escaped_name}</strong><br>'
        f'<span style="color:#687a73;">{escaped_role}</span>'
        '</td></tr></table></td></tr></table>'
    )
    return {
        **params,
        "body": plain_body,
        "senderName": display_name,
        "htmlBody": html_body,
        "inlineImageBase64": _avatar_base64(),
    }
