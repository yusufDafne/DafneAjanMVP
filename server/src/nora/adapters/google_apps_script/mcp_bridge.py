import asyncio
import json
import logging
import re
import time
import uuid
from typing import Any, TypedDict

import httpx

from nora.modules.mail.email_templates import render_agent_email
from nora.modules.administration.admin_registry import AdminRegistryStore
from nora.platform import policy
from nora.platform.operation_log import OperationEventStore
from nora.platform.config import WORKSPACE_DIR, settings


LOGGER = logging.getLogger(__name__)
SPREADSHEET_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{20,128}$")


class GasRequest(TypedDict):
    version: int
    action: str
    requestId: str
    params: dict[str, Any]


class GasError(TypedDict):
    code: str
    type: str
    message: str


class GasRemoteError(RuntimeError):
    def __init__(
        self,
        message: str,
        code: str | None = None,
        error_type: str | None = None,
        request_id: str | None = None,
    ):
        super().__init__(message)
        self.code = (
            code
            if isinstance(code, str)
            and re.fullmatch(r"[A-Za-z0-9_.:-]{1,80}", code)
            else None
        )
        self.error_type = (
            error_type
            if isinstance(error_type, str)
            and re.fullmatch(r"[A-Za-z0-9_.:-]{1,80}", error_type)
            else None
        )
        self.request_id = request_id


class GasResponse(TypedDict, total=False):
    version: int
    requestId: str
    status: str
    body: Any
    data: Any
    error: GasError | None


GAS_ACTION_NAMES = {
    "ping": "system.ping",
    "system_health": "system.health",
    "system_capabilities": "system.capabilities",
    "sheet_access_check": "sheets.access_check",
    "system_logs_read": "system.logs.read",
    "drive_search_files": "drive.search_files",
    "drive_list_shared_drives": "drive.shared_drives.list",
    "drive_inventory_page": "drive.inventory.page",
    "sheet_get_metadata": "sheets.metadata",
    "sheet_profile_batch": "sheets.profile_batch",
    "sheet_inspect_by_id": "sheets.inspect_by_id",
    "monitor_list_spreadsheets": "monitor.spreadsheets.list",
    "monitor_get_sheet_scopes": "monitor.sheet_scopes.list",
    "monitor_sheet_scope": "monitor.sheet_scope.get",
    "sheet_read_range": "sheets.read_range",
    "sheet_get_date_summary": "sheets.date_summary",
    "sheet_matrix_summary": "sheets.matrix_summary",
    "sheet_long_table_summary": "sheets.long_table_summary",
    "sheet_attendance_describe": "sheets.attendance.describe",
    "sheet_attendance_aggregate": "sheets.attendance.aggregate",
    "sheet_attendance_person": "sheets.attendance.person",
    "procurement_get_latest": "sheets.procurement.latest",
    "procurement_quality_summary": "sheets.procurement.quality_summary",
    "sheet_export_csv": "sheets.export_csv",
    "sheet_table_describe": "sheets.table.describe",
    "sheet_table_query": "sheets.table.query",
    "sheet_table_match": "sheets.table.match",
    "sheet_table_balance": "sheets.table.balance",
    "sheet_key_overlap": "sheets.table.key_overlap",
    "sheet_formula_ratio": "sheets.formula_ratio",
    "drive_shared_files": "drive.shared_files.list",
    "docs_read_text": "docs.read_text",
    "projects_registry_read": "projects.registry.read",
    "create_analysis_spreadsheet": "drive.analysis_spreadsheet.create",
    "create_analysis_document": "drive.analysis_document.create",
    "gmail_search_threads": "gmail.threads.search",
    "gmail_search_inbox": "gmail.inbox.search",
    "gmail_get_messages": "gmail.messages.get",
    "gmail_send_email": "gmail.email.send",
    "gmail_forward_message": "gmail.messages.forward",
    "init_system_sheets": "scheduler.system_sheets.initialize",
    "disable_master_scheduler": "scheduler.master.disable",
    "sheet_event_alert_create": "scheduler.sheet_alert.create",
    "sheet_event_alert_list": "scheduler.sheet_alert.list",
    "sheet_event_alert_cancel": "scheduler.sheet_alert.cancel",
}


try:
    from mcp.server.fastmcp import FastMCP
except ImportError:
    FastMCP = None

GAS_WEBAPP_URL = settings.gas_webapp_url
GAS_SECRET_KEY = settings.gas_secret_key
GAS_LOG_SECRET_KEY = settings.gas_log_secret_key
GAS_LOG_LOOKUP_TIMEOUT_SECONDS = 15.0
GAS_DEFAULT_TIMEOUT_SECONDS = 60.0
GAS_SHEET_METADATA_TIMEOUT_SECONDS = 180.0
GAS_CONNECT_TIMEOUT_SECONDS = 10.0
GAS_READ_RETRY_ACTIONS = {"gmail_search_inbox"}
# Büyük okuma yapan eylemler (metadata + analiz betikleri) uzun zaman aşımı kullanır.
GAS_LONG_ACTIONS = {
    "sheet_access_check",
    "sheet_get_metadata",
    "sheet_matrix_summary",
    "sheet_long_table_summary",
    "sheet_attendance_describe",
    "sheet_attendance_aggregate",
    "sheet_attendance_person",
    "sheet_table_query",
    "sheet_table_match",
    "sheet_table_balance",
    "sheet_key_overlap",
    "sheet_formula_ratio",
    "drive_shared_files",
    "docs_read_text",
}
# Birden çok kaynak okuyan eylemler: iç içe her spreadsheetId kayıt defterinde olmalı.
GAS_MULTI_SOURCE_ACTIONS = {"sheet_table_match", "sheet_table_balance", "sheet_key_overlap"}


def _nested_spreadsheet_ids(params: dict) -> list[str]:
    sides = [params.get("left"), params.get("right"), *(params.get("sources") or [])]
    return [
        str(side.get("spreadsheetId", "")).strip()
        for side in sides
        if isinstance(side, dict)
    ]


class GasClient:
    def __init__(self, operation_store: OperationEventStore | None = None):
        self.operation_store = operation_store

    async def call(self, action: str, params: dict | None = None) -> Any:
        started = time.monotonic()
        operation = GAS_ACTION_NAMES.get(action, "unknown")
        correlation_id = uuid.uuid4().hex
        resource_id = _spreadsheet_resource_id(params)
        last_request_id = correlation_id
        try:
            try:
                result = await self._call(action, params, correlation_id, started)
            except httpx.ReadTimeout:
                if action not in GAS_READ_RETRY_ACTIONS:
                    raise
                # Salt okuma çağrısı: tek seferlik yeniden deneme güvenlidir.
                last_request_id = uuid.uuid4().hex
                result = await self._call(action, params, last_request_id)
        except Exception as error:
            if action != "system_logs_read":
                await self._lookup_gas_log(last_request_id, correlation_id)
            self._record_operation(
                operation,
                "failed",
                started,
                correlation_id,
                resource_id,
                error=error,
            )
            raise
        self._record_operation(
            operation,
            "succeeded",
            started,
            correlation_id,
            resource_id,
        )
        return result

    async def read_logs(
        self,
        *,
        request_id: str | None = None,
        status: str | None = None,
        action: str | None = None,
        since: str | None = None,
        limit: int = 50,
    ) -> list[dict]:
        params = {
            key: value
            for key, value in {
                "requestId": request_id,
                "status": status,
                "action": action,
                "since": since,
                "limit": limit,
            }.items()
            if value is not None
        }
        result = await self.call("system_logs_read", params)
        return result.get("entries", []) if isinstance(result, dict) else []

    async def _lookup_gas_log(self, request_id: str, correlation_id: str) -> None:
        """Başarısız çağrı için GAS log satırını arar; ulaştı mı kaydı bırakır."""
        if not GAS_LOG_SECRET_KEY:
            return
        try:
            entries = await asyncio.wait_for(
                self.read_logs(request_id=request_id, limit=1),
                timeout=GAS_LOG_LOOKUP_TIMEOUT_SECONDS,
            )
            metadata = {
                "requestId": request_id,
                "reachedGas": bool(entries),
                "gasStatus": entries[0]["status"] if entries else None,
                "gasErrorCode": entries[0]["errorCode"] if entries else None,
                "gasDurationMs": entries[0]["durationMs"] if entries else None,
            }
        except Exception as lookup_error:
            metadata = {
                "requestId": request_id,
                "lookupError": type(lookup_error).__name__,
            }
        try:
            if self.operation_store is None:
                self.operation_store = OperationEventStore()
            self.operation_store.record(
                "gas",
                "gas_log.lookup",
                "succeeded",
                correlation_id=correlation_id,
                metadata_json=json.dumps(metadata),
            )
        except Exception as log_error:
            LOGGER.error(
                "Could not persist GAS log lookup (error_type=%s)",
                type(log_error).__name__,
            )

    async def _call(
        self,
        action: str,
        params: dict | None = None,
        request_id: str | None = None,
        started: float | None = None,
    ) -> Any:
        if not GAS_WEBAPP_URL:
            raise RuntimeError("GAS_WEBAPP_URL is not configured")
        if action not in GAS_ACTION_NAMES:
            raise ValueError(f"Unsupported GAS action: {action}")
        request_params = dict(params or {})
        if action in {
            "sheet_get_metadata",
            "sheet_profile_batch",
            "sheet_read_range",
            "sheet_get_date_summary",
            "sheet_matrix_summary",
            "sheet_long_table_summary",
            "sheet_attendance_describe",
            "sheet_attendance_aggregate",
            "sheet_attendance_person",
            "sheet_export_csv",
            "procurement_get_latest",
            "procurement_quality_summary",
            "sheet_table_describe",
            "sheet_table_query",
            "projects_registry_read",
            "sheet_formula_ratio",
        }:
            spreadsheet_id = str(request_params.get("spreadsheetId", "")).strip()
            if not AdminRegistryStore().get_sheet(spreadsheet_id):
                raise ValueError("Spreadsheet ID kayıtlı içerik allowlist'inde değil")
            request_params["approvedSpreadsheetIds"] = [spreadsheet_id]
        if action in GAS_MULTI_SOURCE_ACTIONS:
            nested_ids = _nested_spreadsheet_ids(request_params)
            registry = AdminRegistryStore()
            if not nested_ids or not all(registry.get_sheet(sid) for sid in nested_ids):
                raise ValueError("Spreadsheet ID kayıtlı içerik allowlist'inde değil")
            request_params["approvedSpreadsheetIds"] = sorted(set(nested_ids))
        if action == "sheet_access_check" and not policy.can_check_unregistered_ids():
            # Pilot kapalı (Plan 08): yalnızca kayıtlı kimlikler denetlenir.
            registry = AdminRegistryStore()
            ids = [sid for sid in request_params.get("spreadsheetIds") or [] if registry.get_sheet(str(sid))]
            if not ids:
                raise ValueError("Pilot modu kapalı: erişim kontrolü yalnızca kayıtlı kimliklerle yapılır")
            request_params["spreadsheetIds"] = ids
        if action == "docs_read_text":
            # Kök 06: yalnızca admin'in bilgi kaynağı olarak kaydettiği (paylaşılmış) doküman okunur.
            from nora.modules.knowledge.kb_store import KnowledgeBaseStore
            document_id = str(request_params.get("documentId", "")).strip()
            if not KnowledgeBaseStore().is_registered_doc(document_id):
                raise ValueError("Doküman kayıtlı bilgi kaynakları arasında değil")
            request_params["approvedDocumentIds"] = [document_id]
        if action == "gmail_send_email":
            request_params = render_agent_email(request_params)
        request_id = request_id or uuid.uuid4().hex
        call_started = started if started is not None else time.monotonic()
        request_payload: GasRequest = {
            "version": 1,
            "action": GAS_ACTION_NAMES[action],
            "requestId": request_id,
            "params": request_params,
        }
        timeout = (
            httpx.Timeout(
                GAS_SHEET_METADATA_TIMEOUT_SECONDS,
                connect=GAS_CONNECT_TIMEOUT_SECONDS,
            )
            if action in GAS_LONG_ACTIONS
            else GAS_DEFAULT_TIMEOUT_SECONDS
        )
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
            try:
                response = await client.post(
                    GAS_WEBAPP_URL,
                    json={
                        "secret": (
                            GAS_LOG_SECRET_KEY
                            if action == "system_logs_read"
                            else GAS_SECRET_KEY
                        ),
                        **request_payload,
                    },
                )
            except httpx.RequestError as error:
                self._record_api_response(
                    GAS_ACTION_NAMES[action],
                    request_id,
                    "failed",
                    {
                        "version": 1,
                        "requestId": request_id,
                        "status": "error",
                        "body": None,
                        "error": {
                            "code": "transport_error",
                            "type": type(error).__name__,
                            "message": "GAS response could not be received",
                        },
                    },
                    call_started,
                    request=request_payload,
                    error_type=type(error).__name__,
                    error_code="transport_error",
                )
                raise
            try:
                payload = response.json()
            except ValueError:
                self._record_api_response(
                    GAS_ACTION_NAMES[action],
                    request_id,
                    "failed",
                    {
                        "version": 1,
                        "requestId": request_id,
                        "status": "error",
                        "body": {"rawBody": response.text},
                        "error": {
                            "code": "invalid_response",
                            "type": "protocol",
                            "message": "GAS returned invalid JSON",
                        },
                    },
                    call_started,
                    request=request_payload,
                    http_status=response.status_code,
                    error_type="InvalidJSON",
                    error_code="invalid_response",
                )
                raise RuntimeError("GAS response is not valid JSON")
            if not isinstance(payload, dict):
                payload = {"rawBody": payload}
            envelope_valid = (
                payload.get("version") == 1
                and payload.get("requestId") == request_id
            )
            status = "succeeded" if (
                200 <= response.status_code < 300
                and envelope_valid
                and payload.get("status") == "ok"
                and ("body" in payload or "data" in payload)
            ) else "failed"
            self._record_api_response(
                GAS_ACTION_NAMES[action],
                request_id,
                status,
                payload,
                call_started,
                request=request_payload,
                http_status=response.status_code,
                error_type=(
                    str(payload.get("error", {}).get("type"))
                    if isinstance(payload.get("error"), dict)
                    and payload["error"].get("type")
                    else None
                ),
                error_code=(
                    str(payload.get("error", {}).get("code"))
                    if isinstance(payload.get("error"), dict)
                    and payload["error"].get("code")
                    else None
                ),
            )
            response.raise_for_status()
        if payload.get("version") != 1 or payload.get("requestId") != request_id:
            raise RuntimeError("GAS response envelope does not match the request")
        if payload.get("status") != "ok":
            error = payload.get("error")
            message = error.get("message") if isinstance(error, dict) else None
            code = error.get("code") if isinstance(error, dict) else None
            error_type = error.get("type") if isinstance(error, dict) else None
            raise GasRemoteError(
                message or "GAS request failed",
                code,
                error_type,
                request_id,
            )
        if "body" in payload:
            return payload["body"]
        if "data" in payload:
            return payload["data"]
        raise RuntimeError("GAS success response is missing body")

    def _record_api_response(
        self,
        operation: str,
        request_id: str,
        status: str,
        response: Any,
        started: float,
        *,
        http_status: int | None = None,
        error_type: str | None = None,
        error_code: str | None = None,
        request: Any = None,
    ) -> None:
        try:
            if self.operation_store is None:
                self.operation_store = OperationEventStore()
            self.operation_store.record_api_response(
                operation,
                request_id,
                status,
                json.dumps(response, ensure_ascii=False, separators=(",", ":")),
                duration_ms=max(0, int((time.monotonic() - started) * 1000)),
                http_status=http_status,
                error_type=error_type,
                error_code=error_code,
                request_json=(
                    json.dumps(request, ensure_ascii=False, separators=(",", ":"))
                    if request is not None
                    else None
                ),
            )
        except Exception as log_error:
            LOGGER.error(
                "Could not persist GAS response "
                "(operation=%s, error_type=%s)",
                operation,
                type(log_error).__name__,
            )

    def _record_operation(
        self,
        operation: str,
        status: str,
        started: float,
        correlation_id: str,
        resource_id: str | None,
        *,
        error: Exception | None = None,
    ) -> None:
        http_status = (
            error.response.status_code
            if isinstance(error, httpx.HTTPStatusError)
            else None
        )
        error_code = getattr(error, "code", None) if error else None
        if not isinstance(error_code, str) or not re.fullmatch(
            r"[A-Za-z0-9_.:-]{1,80}",
            error_code,
        ):
            error_code = None
        try:
            if self.operation_store is None:
                self.operation_store = OperationEventStore()
            self.operation_store.record(
                "gas",
                operation,
                status,
                duration_ms=max(
                    0,
                    int((time.monotonic() - started) * 1000),
                ),
                error_type=(
                    getattr(error, "error_type", None) or type(error).__name__
                    if error
                    else None
                ),
                error_code=error_code,
                http_status=http_status,
                correlation_id=correlation_id,
                resource_id=resource_id,
            )
        except Exception as log_error:
            LOGGER.error(
                "Could not persist GAS operation event "
                "(operation=%s, error_type=%s)",
                operation,
                type(log_error).__name__,
            )


gas = GasClient()


def _spreadsheet_resource_id(params: dict | None) -> str | None:
    if not isinstance(params, dict):
        return None
    value = params.get("spreadsheetId")
    if isinstance(value, str) and SPREADSHEET_ID_PATTERN.fullmatch(value.strip()):
        return value.strip()
    return None

async def list_claude_models_impl() -> list:
    """List active allowlisted Claude models available to Nora's API key."""
    api_key = settings.anthropic_api_key
    if not api_key:
        raise RuntimeError("ANTHROPIC_API_KEY is not configured")
    allowed_model_ids = set(settings.anthropic_model_ids)
    if not allowed_model_ids:
        return []

    try:
        from anthropic import Anthropic
    except ImportError as error:
        raise RuntimeError("anthropic package is not installed") from error

    client = Anthropic(api_key=api_key)

    def list_models():
        return [
            {
                "id": model.id,
                "displayName": model.display_name,
                "line": getattr(model, "line", None),
            }
            for model in client.models.list(limit=1000, lifecycle=["active"])
            if model.id in allowed_model_ids
        ]

    return await asyncio.to_thread(list_models)


if FastMCP:
    mcp = FastMCP("kurumsal-ajan-mvp")

    @mcp.tool()
    async def list_claude_models() -> list:
        """List active Claude models available to Nora's Anthropic API key."""
        return await list_claude_models_impl()

    @mcp.tool()
    async def ping() -> dict:
        return await gas.call("ping")

    @mcp.tool()
    async def drive_search_files(query: str = "", limit: int = 20) -> list:
        """Search Drive file names; returns names only, without IDs or file contents."""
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
    async def sheet_get_date_summary(
        spreadsheetId: str,
        sheetName: str,
        mode: str,
        columnIndex: int | None = None,
        headerRow: int = 1,
        dataStartRow: int | None = None,
        dateHeaderStartColumn: int = 1,
    ) -> dict:
        """Return date maxima and counts from an approved sheet without raw rows."""
        return await gas.call(
            "sheet_get_date_summary",
            {
                "spreadsheetId": spreadsheetId,
                "sheetName": sheetName,
                "mode": mode,
                "columnIndex": columnIndex,
                "headerRow": headerRow,
                "dataStartRow": dataStartRow,
                "dateHeaderStartColumn": dateHeaderStartColumn,
            },
        )

    @mcp.tool()
    async def procurement_get_latest(spreadsheetId: str) -> dict:
        """Get latest records from Data_Proc in a registered Sheet only."""
        return await gas.call(
            "procurement_get_latest",
            {"spreadsheetId": spreadsheetId},
        )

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
        path = WORKSPACE_DIR / "MEMORY_LOG.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write("\n- " + note + "\n")
        return {"updated": True}

    @mcp.tool()
    async def create_escalation_ticket(problem: str, errorLog: str = "") -> dict:
        folder = WORKSPACE_DIR / "escalations"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "yardim_paketi.md"
        prompt = (
            "Sorunu çözmek için üst düzey bir modele şu bağlamı aktar:\n\n"
            f"PROBLEM:\n{problem}\n\nHATA LOGU:\n{errorLog}\n"
        )
        with path.open("w", encoding="utf-8") as handle:
            handle.write("# Geliştirici & Üst Model Yardım Paketi\n\n")
            handle.write(prompt)
        return {"path": path, "prompt": prompt}

    if __name__ == "__main__":
        mcp.run(transport="stdio")

