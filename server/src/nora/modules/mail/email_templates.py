import base64
import html
import re
from functools import lru_cache
from pathlib import Path

from nora.modules.conversations.agent_identity import load_agent_identity
from nora.platform.config import STATIC_DIR


AVATAR_PNG = STATIC_DIR / "agent-avatar.png"
INLINE_MARKDOWN = re.compile(
    r"\[([^\]]+)\]\((https?://[^\s)]+)\)"
    r"|\*\*(.+?)\*\*|__(.+?)__|~~(.+?)~~|`([^`]+)`"
    r"|(?<!\*)\*([^*\n]+)\*|(?<!_)_([^_\n]+)_"
)
HEADING_MARKDOWN = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$")
LIST_MARKDOWN = re.compile(r"^\s{0,3}([-*+])\s+(.+?)\s*$")
ORDERED_LIST_MARKDOWN = re.compile(r"^\s{0,3}\d+[.)]\s+(.+?)\s*$")
TABLE_ROW = re.compile(r"^\s*\|.*\|\s*$")
TABLE_SEPARATOR = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")
NUMERIC_CELL = re.compile(r"^[-+]?[\d.,]+\s*%?$")
# <style> kaldıran istemcilerde inline stiller yeterli; media query yalnızca dar ekranda sıkılaştırır.
RESPONSIVE_STYLE = (
    "<style>@media only screen and (max-width:600px){"
    ".nora-outer{padding:12px 6px !important}"
    ".nora-card{padding:20px 16px 14px !important;font-size:14px !important}"
    ".nora-table td,.nora-table th{padding:5px 6px !important;font-size:12px !important}"
    "}</style>"
)
_CELL_STYLE = "padding:7px 9px;border-bottom:1px solid #e3ebe7;vertical-align:top;word-break:break-word;"
# HTML gövde için markdown çiziminin inline stilleri (html_presenter etikete ekler).
EMAIL_STYLES = {
    "p": "margin:0 0 16px;line-height:1.7;color:#34443f;",
    "h3": "margin:24px 0 10px;color:#183f35;font-size:19px;line-height:1.3;font-weight:700;",
    "h4": "margin:20px 0 8px;color:#183f35;font-size:17px;line-height:1.3;font-weight:700;",
    "h5": "margin:16px 0 8px;color:#183f35;font-size:15px;line-height:1.3;font-weight:700;",
    "ul": "margin:0 0 16px;padding-left:24px;color:#34443f;line-height:1.7;",
    "ol": "margin:0 0 16px;padding-left:24px;color:#34443f;line-height:1.7;",
    "li": "padding:2px 0;",
    "table": "width:100%;border-collapse:collapse;font-size:13px;line-height:1.45;"
             "border:1px solid #e3ebe7;margin:0 0 16px;",
    "th": _CELL_STYLE + "background-color:#eef4f1;color:#183f35;font-weight:700;text-align:left;",
    "td": _CELL_STYLE + "color:#34443f;",
    "a": "color:#176b57;text-decoration:underline;",
    "code": "padding:2px 5px;background-color:#f1f5f3;border-radius:4px;font-family:Consolas,monospace;",
}


def _table_cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def _render_table_html(header: list[str], rows: list[list[str]]) -> str:
    cell = "padding:7px 9px;border-bottom:1px solid #e3ebe7;vertical-align:top;word-break:break-word;"
    head = "".join(
        f'<th align="left" style="{cell}background-color:#eef4f1;color:#183f35;'
        f'font-weight:700;">{_render_inline_markdown(value)}</th>'
        for value in header
    )
    body = []
    for row in rows:
        row = (row + [""] * len(header))[: len(header)]
        body.append("<tr>" + "".join(
            f'<td align="{"right" if NUMERIC_CELL.match(value) else "left"}" '
            f'style="{cell}color:#34443f;">{_render_inline_markdown(value)}</td>'
            for value in row
        ) + "</tr>")
    return (
        '<div style="width:100%;overflow-x:auto;margin:0 0 16px;">'
        '<table class="nora-table" role="table" width="100%" cellpadding="0" cellspacing="0" '
        'style="width:100%;border-collapse:collapse;font-size:13px;line-height:1.45;'
        'border:1px solid #e3ebe7;">'
        f"<thead><tr>{head}</tr></thead><tbody>{''.join(body)}</tbody></table></div>"
    )


def _render_inline_markdown(text: str) -> str:
    parts = []
    position = 0
    for match in INLINE_MARKDOWN.finditer(text):
        parts.append(html.escape(text[position:match.start()], quote=True))
        if match.group(1) is not None:
            label = html.escape(match.group(1), quote=True)
            url = html.escape(match.group(2), quote=True)
            parts.append(
                f'<a href="{url}" style="color:#176b57;text-decoration:underline;">'
                f"{label}</a>"
            )
        elif match.group(3) is not None or match.group(4) is not None:
            value = match.group(3) or match.group(4)
            parts.append(f"<strong>{html.escape(value, quote=True)}</strong>")
        elif match.group(5) is not None:
            parts.append(f"<del>{html.escape(match.group(5), quote=True)}</del>")
        elif match.group(6) is not None:
            parts.append(
                '<code style="padding:2px 5px;background-color:#f1f5f3;'
                'border-radius:4px;font-family:Consolas,monospace;">'
                f"{html.escape(match.group(6), quote=True)}</code>"
            )
        else:
            value = match.group(7) or match.group(8)
            parts.append(f"<em>{html.escape(value, quote=True)}</em>")
        position = match.end()
    parts.append(html.escape(text[position:], quote=True))
    return "".join(parts)


def _render_markdown_html(body: str) -> str:
    blocks = []
    paragraph = []
    list_type = None

    def close_list() -> None:
        nonlocal list_type
        if list_type:
            blocks.append(f"</{list_type}>")
            list_type = None

    def flush_paragraph() -> None:
        if paragraph:
            content = "<br>\n".join(
                _render_inline_markdown(line) for line in paragraph
            )
            blocks.append(
                '<p style="margin:0 0 16px;line-height:1.7;color:#34443f;">'
                f"{content}</p>"
            )
            paragraph.clear()

    lines = body.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    index = 0
    while index < len(lines):
        line = lines[index]
        index += 1
        if (
            TABLE_ROW.match(line)
            and index < len(lines)
            and TABLE_SEPARATOR.match(lines[index])
        ):
            flush_paragraph()
            close_list()
            header = _table_cells(line)
            rows = []
            index += 1
            while index < len(lines) and TABLE_ROW.match(lines[index]):
                rows.append(_table_cells(lines[index]))
                index += 1
            blocks.append(_render_table_html(header, rows))
            continue
        heading = HEADING_MARKDOWN.match(line)
        unordered_item = LIST_MARKDOWN.match(line)
        ordered_item = ORDERED_LIST_MARKDOWN.match(line)
        if not line.strip():
            flush_paragraph()
            close_list()
            continue
        if heading:
            flush_paragraph()
            close_list()
            level = len(heading.group(1))
            size = max(17, 25 - (level * 2))
            blocks.append(
                f'<h{level} style="margin:24px 0 10px;color:#183f35;'
                f'font-size:{size}px;line-height:1.3;font-weight:700;">'
                f"{_render_inline_markdown(heading.group(2))}</h{level}>"
            )
            continue
        if unordered_item or ordered_item:
            flush_paragraph()
            next_type = "ul" if unordered_item else "ol"
            if list_type != next_type:
                close_list()
                list_type = next_type
                blocks.append(
                    f'<{list_type} style="margin:0 0 16px;padding-left:24px;'
                    'color:#34443f;line-height:1.7;">'
                )
            item = unordered_item.group(2) if unordered_item else ordered_item.group(1)
            blocks.append(
                f'<li style="padding:2px 0;">{_render_inline_markdown(item)}</li>'
            )
            continue
        close_list()
        paragraph.append(line)
    flush_paragraph()
    close_list()
    return "\n".join(blocks)


def _markdown_to_plain_text(body: str) -> str:
    text = "\n".join(
        line for line in body.split("\n")
        if not ("|" in line and TABLE_SEPARATOR.match(line))
    )
    text = re.sub(r"^\s{0,3}#{1,6}\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"^\s{0,3}[-*+]\s+", "- ", text, flags=re.MULTILINE)
    text = re.sub(r"^\s{0,3}\d+[.)]\s+", "- ", text, flags=re.MULTILINE)

    def remove_markdown(match: re.Match) -> str:
        return next(group for group in match.groups() if group is not None)

    return INLINE_MARKDOWN.sub(remove_markdown, text)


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

    from nora.modules.conversations import html_presenter

    if html_presenter.looks_html(body):  # model HTML yazdıysa aynı beyaz liste, e-posta stilleri sunucudan
        plain_text = html_presenter.html_to_text(body)
        formatted_body = html_presenter.to_html(body, EMAIL_STYLES)
    else:
        plain_text = _markdown_to_plain_text(body)
        formatted_body = _render_markdown_html(body)
    signature = f"--\n{display_name}\n{identity['role']}"
    plain_body = plain_text.rstrip() + "\n\n" + signature
    if len(plain_body) > 50000:
        raise ValueError("Email body exceeds the limit after adding the signature")

    escaped_name = html.escape(display_name, quote=True)
    escaped_role = html.escape(identity["role"], quote=True)
    html_body = (
        '<!doctype html><html><head><meta name="viewport" '
        'content="width=device-width,initial-scale=1">'
        f'{RESPONSIVE_STYLE}</head><body style="margin:0;padding:0;'
        'background-color:#f2f6f4;font-family:Arial,Helvetica,sans-serif;'
        'color:#24352f;">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        'border="0" style="width:100%;border-collapse:collapse;'
        'background-color:#f2f6f4;">'
        '<tr><td class="nora-outer" align="center" style="padding:36px 14px;">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        'border="0" style="width:100%;max-width:640px;border-collapse:separate;'
        'border-spacing:0;background-color:#ffffff;border:1px solid #e1e9e5;'
        'border-radius:14px;overflow:hidden;">'
        '<tr><td style="padding:19px 28px;background-color:#173f35;'
        'font-size:12px;line-height:1.4;letter-spacing:1.4px;'
        'font-weight:700;color:#ffffff;">NORA'
        '<span style="font-weight:400;color:#c5d8d0;">&nbsp;&nbsp;|&nbsp;&nbsp;'
        'DAFNE CONSTRUCTION</span></td></tr>'
        '<tr><td class="nora-card" style="padding:30px 32px 22px;font-size:15px;line-height:1.7;">'
        f"{formatted_body}</td></tr>"
        '<tr><td style="padding:18px 32px 24px;border-top:1px solid #e7eeea;'
        'background-color:#fbfcfb;">'
        '<table role="presentation" cellpadding="0" cellspacing="0" border="0" '
        'style="border-collapse:collapse;"><tr>'
        '<td style="padding:0 13px 0 0;vertical-align:middle;">'
        f'<img src="cid:agentAvatar" width="44" height="44" alt="{escaped_name}" '
        'style="display:block;width:44px;height:44px;border:0;border-radius:50%;">'
        '</td><td style="vertical-align:middle;font-size:13px;line-height:1.4;">'
        f'<strong style="font-size:14px;color:#183f35;">{escaped_name}</strong><br>'
        f'<span style="color:#687a73;">{escaped_role}</span>'
        '</td></tr></table></td></tr></table></td></tr></table>'
        '</body></html>'
    )
    if len(html_body) > 120000:
        raise ValueError("HTML email body exceeds the delivery limit")
    return {
        **params,
        "body": plain_body,
        "senderName": display_name,
        "htmlBody": html_body,
        "inlineImageBase64": _avatar_base64(),
    }
