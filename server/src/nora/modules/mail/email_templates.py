import base64
import html
import re
from functools import lru_cache
from pathlib import Path

from nora.modules.conversations.agent_identity import load_agent_identity
from nora.platform.config import STATIC_DIR


AVATAR_PNG = STATIC_DIR / "agent-avatar.png"
BOLD_MARKDOWN = re.compile(r"\*\*(.+?)\*\*")


@lru_cache(maxsize=1)
def _avatar_base64() -> str:
    if not AVATAR_PNG.is_file():
        raise FileNotFoundError(f"Agent email avatar is missing: {AVATAR_PNG}")
    return base64.b64encode(AVATAR_PNG.read_bytes()).decode("ascii")


def _render_email_body_html(body: str) -> str:
    parts = []
    position = 0
    for match in BOLD_MARKDOWN.finditer(body):
        parts.append(html.escape(body[position:match.start()], quote=True))
        parts.append(f"<b>{html.escape(match.group(1), quote=True)}</b>")
        position = match.end()
    parts.append(html.escape(body[position:], quote=True))
    return "".join(parts).replace("\r\n", "\n").replace("\r", "\n").replace(
        "\n",
        "<br>\n",
    )


def render_agent_email(params: dict) -> dict:
    if not isinstance(params, dict):
        raise ValueError("Email payload must be an object")
    identity = load_agent_identity()
    display_name = identity["displayName"]
    body = str(params.get("body", ""))
    if not body.strip():
        raise ValueError("Email body cannot be empty")

    plain_text = BOLD_MARKDOWN.sub(r"\1", body)
    signature = f"--\n{display_name}\n{identity['role']}"
    plain_body = plain_text.rstrip() + "\n\n" + signature
    if len(plain_body) > 50000:
        raise ValueError("Email body exceeds the limit after adding the signature")

    formatted_body = _render_email_body_html(body)
    escaped_name = html.escape(display_name, quote=True)
    escaped_role = html.escape(identity["role"], quote=True)
    html_body = (
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        'border="0" style="border-collapse:collapse;'
        'font-family:Arial,Helvetica,sans-serif;color:#24352f;">'
        '<tr><td align="center" style="padding:22px 12px;">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        'border="0" style="width:100%;max-width:640px;background-color:#ffffff;'
        'border:1px solid #dce7e1;border-collapse:collapse;">'
        '<tr><td style="height:4px;background-color:#477b68;'
        'font-size:0;line-height:4px;">&nbsp;</td></tr>'
        '<tr><td style="padding:24px 24px 20px;font-size:14px;line-height:1.65;">'
        f"{formatted_body}</td></tr>"
        '<tr><td style="padding:14px 24px 20px;border-top:1px solid #d6e0dc;">'
        '<table role="presentation" cellpadding="0" cellspacing="0" border="0" '
        'style="border-collapse:collapse;"><tr>'
        '<td style="padding:0 12px 0 0;vertical-align:middle;">'
        f'<img src="cid:agentAvatar" width="48" height="48" alt="{escaped_name}" '
        'style="display:block;width:48px;height:48px;border:0;border-radius:10px;">'
        '</td><td style="vertical-align:middle;font-size:13px;line-height:1.4;">'
        f'<strong style="font-size:14px;color:#163d34;">{escaped_name}</strong><br>'
        f'<span style="color:#687a73;">{escaped_role}</span>'
        '</td></tr></table></td></tr></table></td></tr></table>'
    )
    return {
        **params,
        "body": plain_body,
        "senderName": display_name,
        "htmlBody": html_body,
        "inlineImageBase64": _avatar_base64(),
    }
