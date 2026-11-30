import asyncio
import hashlib
import ipaddress
import os
import re
import secrets
import time
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
import httpx
from pydantic import BaseModel, Field

from admin_access import ADMIN_IP, sanitize_admin_access_details
from agent_engine import AgentEngine, sanitize_public_answer
from autonomous_jobs import NightlyImprovementWorker
from client_usage import ClientUsageStore
from contact_store import (
    initialize_contact_store,
    list_internal_contacts,
    register_internal_contacts,
)
from mcp_bridge import gas, list_gemini_models_impl
from clasp_manager import deploy_with_approval
from maintenance_mode import MaintenanceStore
from model_router import client_ip_context
from reminder_scheduler import LocalReminderScheduler, deliver_reminder_via_gas
from reminders import reminder_store, set_reminder_scheduler
from scheduled_mail import MorningMailWorker, ScheduledMailStore
from system_monitor import ProactiveDataQualityMonitor


ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

reminder_scheduler = LocalReminderScheduler(deliver_reminder_via_gas)
set_reminder_scheduler(reminder_scheduler)
scheduled_mail_store = ScheduledMailStore()
maintenance_store = MaintenanceStore()
client_usage_store = ClientUsageStore()


@asynccontextmanager
async def lifespan(app: FastAPI):
    reminder_task = asyncio.create_task(
        reminder_scheduler.run(),
        name="local-reminder-scheduler",
    )
    nightly_task = asyncio.create_task(
        nightly_improvement_worker.run(),
        name="nightly-improvement-review",
    )
    monitor_task = asyncio.create_task(
        data_quality_monitor.run(),
        name="proactive-data-quality-monitor",
    )
    morning_mail_task = asyncio.create_task(
        morning_mail_worker.run(),
        name="morning-mail-review",
    )
    try:
        yield
    finally:
        await nightly_improvement_worker.stop()
        await data_quality_monitor.stop()
        await morning_mail_worker.stop()
        await reminder_scheduler.stop()
        await asyncio.gather(
            reminder_task,
            nightly_task,
            monitor_task,
            morning_mail_task,
            return_exceptions=True,
        )


app = FastAPI(title="Kurumsal Ajan MVP", lifespan=lifespan)
agent = AgentEngine()
initialize_contact_store()
development_ideas = agent.development_ideas
nightly_improvement_worker = NightlyImprovementWorker(
    development_ideas,
    agent.review_development_ideas,
    agent.notify_upper_mind,
)
data_quality_monitor = ProactiveDataQualityMonitor(
    gas,
    agent.notify_data_quality_contact,
)
morning_mail_worker = MorningMailWorker(
    gas,
    scheduled_mail_store,
    agent.draft_inbound_email_reply,
    agent.development_ideas,
)

STATIC = Path(__file__).resolve().parent / "static"
app.mount("/static", StaticFiles(directory=str(STATIC)), name="static")
ADMIN_PANEL_BLOCK = re.compile(
    r"<!-- ADMIN_PANEL_START -->.*?<!-- ADMIN_PANEL_END -->",
    re.DOTALL,
)


class ChatRequest(BaseModel):
    message: str
    session_id: str | None = Field(default=None, max_length=128)


class ClaspDeployRequest(BaseModel):
    approved: bool


class GmailSendRequest(BaseModel):
    approval_id: str
    approved: bool


class ManualMaintenanceRequest(BaseModel):
    enabled: bool
    message: str | None = Field(default=None, max_length=500)


class ScheduledMaintenanceRequest(BaseModel):
    starts_at: datetime
    ends_at: datetime
    message: str | None = Field(default=None, max_length=500)


class AdminPlanRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    rationale: str = Field(min_length=1, max_length=1000)
    bounded_scope: str = Field(min_length=1, max_length=3000)
    acceptance_criteria: list[str] = Field(min_length=1, max_length=10)


class AdminIdeaRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=4000)


class AdminSheetRequest(BaseModel):
    spreadsheet_id: str = Field(min_length=20, max_length=128)
    description: str = Field(min_length=1, max_length=2000)


class AdminContactEntry(BaseModel):
    display_name: str = Field(default="", max_length=120)
    email: str = Field(min_length=1, max_length=320)


class AdminContactImportRequest(BaseModel):
    contacts: list[AdminContactEntry] = Field(min_length=1, max_length=100)


def client_ip_from_request(request: Request) -> str | None:
    if request.client is None:
        return None
    try:
        address = ipaddress.ip_address(request.client.host)
    except ValueError:
        return None
    if address.version == 6 and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return str(address)


def is_admin_request(request: Request) -> bool:
    return client_ip_from_request(request) == str(ADMIN_IP)


def require_admin(request: Request) -> None:
    # Use the transport peer address; never trust a caller-supplied forwarding header.
    if not is_admin_request(request):
        raise HTTPException(status_code=403, detail="Yalnızca yönetici cihazı erişebilir.")


@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    is_admin = is_admin_request(request)
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    if not is_admin:
        html, replacements = ADMIN_PANEL_BLOCK.subn("", html, count=1)
        if replacements != 1:
            raise RuntimeError("The admin panel template block is missing.")
    return html.replace("__IS_ADMIN__", str(is_admin).lower())


@app.post("/api/chat")
async def chat(request: ChatRequest, http_request: Request):
    client_ip = client_ip_from_request(http_request)
    if not is_admin_request(http_request):
        maintenance = maintenance_store.status()
        if maintenance["active"]:
            client_usage_store.record(
                client_ip,
                len(request.message),
                len(maintenance["message"]),
            )
            return JSONResponse(
                status_code=503,
                content={
                    "maintenance": True,
                    "answer": maintenance["message"],
                },
            )
    context_token = client_ip_context.set(client_ip)
    try:
        memory_key = None
        if client_ip:
            memory_key = "ip-sha256:" + hashlib.sha256(
                client_ip.encode("utf-8")
            ).hexdigest()
        result = await agent.chat(
            request.message,
            request.session_id,
            memory_key=memory_key,
            public_user=not is_admin_request(http_request),
        )
    finally:
        client_ip_context.reset(context_token)
    client_usage_store.record(
        client_ip,
        len(request.message),
        len(str(result.get("answer", ""))),
    )
    if not is_admin_request(http_request):
        result["answer"] = sanitize_public_answer(result.get("answer", ""))
        result = {key: value for key, value in result.items() if key != "trace"}
    result = sanitize_admin_access_details(result)
    return result


@app.get("/api/maintenance/status")
async def public_maintenance_status():
    status = maintenance_store.status()
    return {"active": status["active"], "message": status["message"]}


@app.get("/api/maintenance", dependencies=[Depends(require_admin)])
async def maintenance_status():
    return maintenance_store.status()


@app.put("/api/maintenance/manual", dependencies=[Depends(require_admin)])
async def set_manual_maintenance(request: ManualMaintenanceRequest):
    try:
        return maintenance_store.set_manual(request.enabled, request.message)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@app.post(
    "/api/maintenance/windows",
    dependencies=[Depends(require_admin)],
    status_code=201,
)
async def schedule_maintenance(request: ScheduledMaintenanceRequest):
    try:
        return maintenance_store.add_window(
            request.starts_at,
            request.ends_at,
            request.message,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@app.delete(
    "/api/maintenance/windows/{window_id}",
    dependencies=[Depends(require_admin)],
)
async def cancel_maintenance_window(window_id: str):
    if not maintenance_store.cancel_window(window_id):
        raise HTTPException(status_code=404, detail="Maintenance window not found")
    return maintenance_store.status()


@app.get("/api/status", dependencies=[Depends(require_admin)])
async def status():
    ping = None
    upper_mind_notification = None
    latest_review = development_ideas.latest_review()
    try:
        ping = await gas.call("ping")
    except Exception as error:
        ping = {"ok": False, "error": str(error)}
        upper_mind_notification = await agent.notify_upper_mind(
            "service_outage",
            "GAS",
        )
    return {
        "gas": ping,
        "geminiConfigured": bool(os.getenv("GEMINI_API_KEY")),
        "model": agent.active_model_name or agent.model_name,
        "preferredModel": agent.model_name,
        "enabledModels": agent.model_router.enabled_models,
        "reminders": {
            "scheduler": "local",
            "workerRunning": reminder_scheduler.running,
            "pendingByStatus": reminder_store.status_counts(),
        },
        "nightlyReview": {
            "workerRunning": nightly_improvement_worker.running,
            "openIdeaCount": development_ideas.open_count(),
            "latest": (
                {
                    key: latest_review[key]
                    for key in (
                        "run_date",
                        "status",
                        "model_name",
                        "idea_count",
                        "completed_at",
                    )
                }
                if latest_review
                else None
            ),
        },
        "dataQualityMonitor": data_quality_monitor.status(),
        "morningMail": {
            "workerRunning": morning_mail_worker.running,
            "scanWindow": "24/7",
            "pollIntervalMinutes": "0-23 random (30-second minimum)",
            "draftPlanningTime": "08:30",
            "sendingPolicy": "operator_approval_required",
            **scheduled_mail_store.status(),
            **morning_mail_worker.status(),
        },
        "maintenance": maintenance_store.status(),
        "usage": {
            "geminiLast24Hours": agent.model_router.usage_summary(),
            "geminiByIpLast24Hours": agent.model_router.usage_by_client_ip(),
            "chatByIp": client_usage_store.summary(),
        },
        "upperMindNotification": upper_mind_notification,
    }


@app.get("/api/development-ideas", dependencies=[Depends(require_admin)])
async def development_idea_status():
    return {
        "openIdeas": development_ideas.open_ideas(limit=10),
        "latestReview": development_ideas.latest_review(),
    }


@app.get("/api/development-reviews", dependencies=[Depends(require_admin)])
async def development_review_history():
    return {"reviews": development_ideas.review_history(limit=10)}


@app.get("/api/agentic-plans", dependencies=[Depends(require_admin)])
async def agentic_plans():
    folder = ROOT / "workspace" / "agentic_plans"
    if not folder.is_dir():
        return []
    return [
        {
            "name": path.name,
            "content": path.read_text(encoding="utf-8"),
        }
        for path in sorted(folder.glob("*.md"), reverse=True)[:10]
    ]


@app.get("/api/admin/plans", dependencies=[Depends(require_admin)])
async def list_admin_plans():
    return {"plans": agent.admin_registry.list_plans()}


@app.post("/api/admin/plans", dependencies=[Depends(require_admin)])
async def assign_admin_plan(body: AdminPlanRequest):
    try:
        plan = agent.admin_registry.assign_plan(
            body.title,
            body.rationale,
            body.bounded_scope,
            body.acceptance_criteria,
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return {"plan": plan}


@app.post(
    "/api/admin/plans/{plan_id}/complete",
    dependencies=[Depends(require_admin)],
)
async def complete_admin_plan(plan_id: str):
    try:
        plan = agent.admin_registry.complete_plan(plan_id)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    if plan is None:
        raise HTTPException(status_code=404, detail="Plan bulunamadı")
    return {"plan": plan}


@app.post("/api/admin/ideas", dependencies=[Depends(require_admin)])
async def add_admin_idea(body: AdminIdeaRequest):
    try:
        idea = development_ideas.add_idea(
            body.title,
            body.description,
            source="admin-panel",
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return {"idea": idea}


@app.get("/api/admin/sheets", dependencies=[Depends(require_admin)])
async def list_admin_sheets():
    return {"sheets": agent.admin_registry.list_sheets()}


@app.post("/api/admin/sheets", dependencies=[Depends(require_admin)])
async def register_admin_sheet(body: AdminSheetRequest):
    spreadsheet_id = body.spreadsheet_id.strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{20,128}", spreadsheet_id):
        raise HTTPException(status_code=400, detail="Geçerli bir Spreadsheet ID girin")
    try:
        inspection = await gas.call(
            "sheet_inspect_by_id",
            {
                "spreadsheetId": spreadsheet_id,
                "approvedSpreadsheetIds": [spreadsheet_id],
            },
        )
    except (RuntimeError, ValueError, httpx.HTTPError) as error:
        raise HTTPException(
            status_code=502,
            detail=f"Sheet erişimi doğrulanamadı: {error}",
        ) from error
    if (
        not isinstance(inspection, dict)
        or inspection.get("spreadsheetId") != spreadsheet_id
        or not isinstance(inspection.get("spreadsheetName"), str)
        or not inspection["spreadsheetName"].strip()
        or not isinstance(inspection.get("tabs"), list)
    ):
        raise HTTPException(
            status_code=502,
            detail="GAS beklenen Sheet kimliği ve metadata yanıtını döndürmedi",
        )
    try:
        sheet = agent.admin_registry.register_sheet(
            spreadsheet_id,
            inspection["spreadsheetName"],
            body.description,
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return {"sheet": sheet, "tabs": inspection["tabs"]}


@app.delete(
    "/api/admin/sheets/{spreadsheet_id}",
    dependencies=[Depends(require_admin)],
)
async def remove_admin_sheet(spreadsheet_id: str):
    if not agent.admin_registry.remove_sheet(spreadsheet_id):
        raise HTTPException(status_code=404, detail="Kayıtlı Sheet bulunamadı")
    return {"removed": True}


@app.get("/api/admin/contacts", dependencies=[Depends(require_admin)])
async def admin_contacts():
    return {"contacts": list_internal_contacts()}


@app.post("/api/admin/contacts", dependencies=[Depends(require_admin)])
async def add_admin_contacts(body: AdminContactImportRequest):
    entries = [
        {"displayName": contact.display_name, "email": contact.email}
        for contact in body.contacts
    ]
    try:
        contacts = register_internal_contacts(entries)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return {"contacts": contacts}


@app.get("/api/gemini/models", dependencies=[Depends(require_admin)])
async def gemini_models():
    if not os.getenv("GEMINI_API_KEY", ""):
        return JSONResponse({"error": "GEMINI_API_KEY ayarlanmadı"}, status_code=400)
    try:
        models = await list_gemini_models_impl()
        return {
            "models": agent.model_router.describe_models(models),
            "usageScope": (
                "Yerel sayaç yalnızca bu ajan örneğinin kullanımlarını ölçer; "
                "harici API kullanımları gerçek kota hatasında anlaşılır."
            ),
        }
    except Exception as error:
        return JSONResponse({"error": str(error)}, status_code=502)


@app.get("/api/directives", dependencies=[Depends(require_admin)])
async def directives():
    result = {}
    for path in (ROOT / "directives").glob("*.md"):
        result[path.name] = path.read_text(encoding="utf-8")
    return result


@app.put("/api/directives/{name}", dependencies=[Depends(require_admin)])
async def update_directive(name: str, body: dict):
    if name not in {"CONSTITUTION.md", "CAPABILITIES_GAS.md", "ESCALATION_PROTOCOL.md"}:
        return JSONResponse({"error": "Bilinen bir direktif dosyası değil"}, status_code=400)
    path = ROOT / "directives" / name
    content = str(body.get("content", "")).strip()
    path.write_text(content + "\n", encoding="utf-8")
    return {"updated": True}


@app.get("/api/escalations", dependencies=[Depends(require_admin)])
async def escalations():
    folder = ROOT / "workspace" / "escalations"
    return [
        {"name": path.name, "content": path.read_text(encoding="utf-8")}
        for path in sorted(folder.glob("*.md"))
    ]


@app.post("/api/clasp/deploy")
def clasp_deploy(
    body: ClaspDeployRequest,
    x_clasp_deploy_token: str | None = Header(default=None),
    _admin: None = Depends(require_admin),
):
    deploy_token = os.getenv("CLASP_DEPLOY_TOKEN", "")
    if not deploy_token:
        raise HTTPException(
            status_code=503,
            detail="CLASP_DEPLOY_TOKEN is not configured",
        )
    if not x_clasp_deploy_token or not secrets.compare_digest(
        x_clasp_deploy_token, deploy_token
    ):
        raise HTTPException(status_code=403, detail="Invalid deployment token")
    if not body.approved:
        raise HTTPException(status_code=400, detail="Operator approval is required")
    result = deploy_with_approval(approved=True)
    if not result["success"]:
        raise HTTPException(status_code=502, detail=result)
    return result


@app.post("/api/gmail/send")
async def gmail_send(
    request: GmailSendRequest,
    x_gmail_send_token: str | None = Header(default=None),
):
    send_token = os.getenv("GMAIL_SEND_APPROVAL_TOKEN", "")
    if not send_token:
        raise HTTPException(
            status_code=503,
            detail="GMAIL_SEND_APPROVAL_TOKEN is not configured",
        )
    if not x_gmail_send_token or not secrets.compare_digest(
        x_gmail_send_token, send_token
    ):
        raise HTTPException(status_code=403, detail="Invalid email approval token")
    if not request.approved:
        raise HTTPException(status_code=400, detail="Operator approval is required")

    pending = agent.pending_emails.pop(request.approval_id, None)
    if pending is None:
        raise HTTPException(status_code=404, detail="Email draft not found or expired")
    if pending["expiresAt"] <= time.time():
        raise HTTPException(status_code=410, detail="Email draft expired")
    try:
        result = await gas.call(
            "gmail_send_email",
            {
                "to": pending["to"],
                "subject": pending["subject"],
                "body": pending["body"],
                "approved": True,
            },
        )
    except (RuntimeError, httpx.HTTPError) as error:
        category = (
            "service_outage"
            if isinstance(error, httpx.HTTPError)
            else "critical_operation_blocked"
        )
        await agent.notify_upper_mind(category, "GAS")
        raise HTTPException(status_code=502, detail=f"GAS email send failed: {error}") from error
    agent.audit("gmail_send", {"to": pending["to"], "subject": pending["subject"]})
    return result


@app.get("/api/gmail/drafts", dependencies=[Depends(require_admin)])
async def gmail_drafts():
    return {
        "drafts": [
            {
                "approvalId": draft["approval_id"],
                "to": draft["to_email"],
                "subject": draft["subject"],
                "body": draft["body"],
                "status": draft["status"],
                "createdAt": draft["created_at"],
            }
            for draft in scheduled_mail_store.list_pending_drafts()
        ]
    }


@app.post("/api/gmail/scan", dependencies=[Depends(require_admin)])
async def trigger_gmail_scan():
    try:
        return await morning_mail_worker.request_manual_scan()
    except (RuntimeError, ValueError, httpx.HTTPError) as error:
        raise HTTPException(
            status_code=502,
            detail=f"Mail scan failed: {error}",
        ) from error


@app.post("/api/gmail/drafts/{approval_id}/send")
async def send_scheduled_gmail_draft(
    approval_id: str,
    request: GmailSendRequest,
    x_gmail_send_token: str | None = Header(default=None),
    _admin: None = Depends(require_admin),
):
    send_token = os.getenv("GMAIL_SEND_APPROVAL_TOKEN", "")
    if not send_token:
        raise HTTPException(
            status_code=503,
            detail="GMAIL_SEND_APPROVAL_TOKEN is not configured",
        )
    if not x_gmail_send_token or not secrets.compare_digest(
        x_gmail_send_token, send_token
    ):
        raise HTTPException(status_code=403, detail="Invalid email approval token")
    if not request.approved:
        raise HTTPException(status_code=400, detail="Operator approval is required")
    try:
        draft = scheduled_mail_store.claim_draft_send(approval_id)
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    try:
        result = await gas.call(
            "gmail_send_email",
            {
                "to": draft["to_email"],
                "subject": draft["subject"],
                "body": draft["body"],
                "replyToMessageId": draft["message_id"],
                "approved": True,
            },
        )
        scheduled_mail_store.mark_draft_sent(approval_id)
    except (RuntimeError, ValueError, httpx.HTTPError) as error:
        category = (
            "service_outage"
            if isinstance(error, httpx.HTTPError)
            else "critical_operation_blocked"
        )
        await agent.notify_upper_mind(category, "GAS")
        raise HTTPException(
            status_code=502,
            detail=(
                "Email send result may be uncertain; draft is locked to prevent "
                f"duplicate delivery: {error}"
            ),
        ) from error
    agent.audit(
        "scheduled_gmail_send",
        {"to": draft["to_email"], "subject": draft["subject"]},
    )
    return result

