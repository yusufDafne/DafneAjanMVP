import re

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from nora.api.dependencies import is_admin_request
from nora.platform.config import STATIC_DIR


router = APIRouter()
ADMIN_PANEL_BLOCK = re.compile(
    r"<!-- ADMIN_PANEL_START -->.*?<!-- ADMIN_PANEL_END -->",
    re.DOTALL,
)


@router.get("/", response_class=HTMLResponse)
async def index(request: Request):
    is_admin = is_admin_request(request)
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    if not is_admin:
        html, replacements = ADMIN_PANEL_BLOCK.subn("", html, count=1)
        if replacements != 1:
            raise RuntimeError("The admin panel template block is missing.")
    return html.replace("__IS_ADMIN__", str(is_admin).lower())
