import os
import httpx
from dotenv import load_dotenv
from pathlib import Path

from email_templates import render_agent_email

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

try:
    from mcp.server.fastmcp import FastMCP
except ImportError:
    FastMCP = None

GAS_WEBAPP_URL = os.getenv("GAS_WEBAPP_URL", "")
GAS_SECRET_KEY = os.getenv("GAS_SECRET_KEY", "")


class GasClient:
    async def call(self, action: str, params: dict | None = None) -> dict:
        if not GAS_WEBAPP_URL:
            raise RuntimeError("GAS_WEBAPP_URL is not configured")
        request_params = params or {}
        if action == "gmail_send_email":
            request_params = render_agent_email(request_params)
        async with httpx.AsyncClient(timeout=60.0, follow_redirects=True) as client:
            response = await client.post(
                GAS_WEBAPP_URL,
                json={
                    "secret": GAS_SECRET_KEY,
                    "action": action,
                    "params": request_params,
                },
            )
            response.raise_for_status()
            payload = response.json()
        if payload.get("status") != "ok":
            raise RuntimeError(payload.get("error") or payload.get("data") or "GAS request failed")
        return payload.get("data")


gas = GasClient()

async def list_gemini_models_impl() -> list:
    """List Gemini models available to this API key that support generateContent."""
    api_key = os.getenv("GEMINI_API_KEY", "")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not configured")

    try:
        from google import genai
    except ImportError as error:
        raise RuntimeError("google-genai package is not installed") from error

    client = genai.Client(api_key=api_key)
    models = []
    for model in client.models.list():
        name = getattr(model, "name", "") or ""
        if "gemini" not in name.lower():
            continue
        supported = getattr(model, "supported_actions", None)
        if supported is None:
            supported = getattr(model, "supported_methods", None)
        supported_text = [str(action) for action in (supported or [])]
        if supported_text and not any(
            "generateContent" in action or "generate_content" in action
            for action in supported_text
        ):
            continue
        models.append({
            "name": name,
            "displayName": getattr(model, "display_name", "") or "",
            "description": getattr(model, "description", "") or "",
            "supportedActions": supported_text,
        })
    return models


if FastMCP:
    mcp = FastMCP("kurumsal-ajan-mvp")

    @mcp.tool()
    async def list_gemini_models() -> list:
        """List Gemini models available to this API key that support generateContent."""
        return await list_gemini_models_impl()

    @mcp.tool()
    async def ping() -> dict:
        return await gas.call("ping")

    @mcp.tool()
    async def drive_search_files(query: str, limit: int = 20) -> list:
        """Search only the two approved spreadsheet names in the Drive root."""
        return await gas.call("drive_search_files", {"query": query, "limit": limit})

    @mcp.tool()
    async def sheet_get_metadata(spreadsheetId: str) -> list:
        return await gas.call("sheet_get_metadata", {"spreadsheetId": spreadsheetId})

    @mcp.tool()
    async def sheet_read_range(spreadsheetId: str, sheetName: str, rangeA1: str) -> list:
        return await gas.call(
            "sheet_read_range",
            {"spreadsheetId": spreadsheetId, "sheetName": sheetName, "rangeA1": rangeA1},
        )

    @mcp.tool()
    async def procurement_get_latest() -> dict:
        """Get the latest dated procurement records from the Data_Proc source tab."""
        return await gas.call("procurement_get_latest")

    @mcp.tool()
    async def sheet_analyze_large_csv(spreadsheetId: str, sheetName: str) -> dict:
        import pandas as pd
        import io

        csv_text = await gas.call(
            "sheet_export_csv",
            {"spreadsheetId": spreadsheetId, "sheetName": sheetName},
        )
        frame = pd.read_csv(io.StringIO(csv_text))
        return {
            "rows": len(frame),
            "columns": len(frame.columns),
            "columnNames": list(frame.columns),
            "description": frame.describe(include="all").fillna("").to_dict(),
        }

    @mcp.tool()
    async def gmail_search_threads(query: str, maxResults: int = 10) -> list:
        return await gas.call("gmail_search_threads", {"query": query, "maxResults": maxResults})

    @mcp.tool()
    async def update_memory_log(note: str) -> dict:
        base = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        path = os.path.join(base, "workspace", "MEMORY_LOG.md")
        with open(path, "a", encoding="utf-8") as handle:
            handle.write("\n- " + note + "\n")
        return {"updated": True}

    @mcp.tool()
    async def create_escalation_ticket(problem: str, errorLog: str = "") -> dict:
        base = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        folder = os.path.join(base, "workspace", "escalations")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, "yardim_paketi.md")
        prompt = (
            "Sorunu çözmek için üst düzey bir modele şu bağlamı aktar:\n\n"
            f"PROBLEM:\n{problem}\n\nHATA LOGU:\n{errorLog}\n"
        )
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("# Geliştirici & Üst Model Yardım Paketi\n\n")
            handle.write(prompt)
        return {"path": path, "prompt": prompt}

    if __name__ == "__main__":
        mcp.run(transport="stdio")

