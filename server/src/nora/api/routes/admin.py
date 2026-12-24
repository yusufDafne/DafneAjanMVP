import re
import secrets
import time
from pathlib import Path

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi import Path as PathParam
from fastapi.responses import JSONResponse, PlainTextResponse

from nora.adapters.google_apps_script.clasp_manager import deploy_with_approval
from nora.adapters.google_apps_script.mcp_bridge import (
    gas,
    list_claude_models_impl,
)
from nora.api.dependencies import get_services, require_admin
from nora.api.schemas.requests import (
    AIProviderSettingsRequest,
    AdminCapabilityRequest,
    AdminContactImportRequest,
    AdminHintEditRequest,
    AdminHintRequest,
    AdminIdeaRequest,
    AdminPlanRequest,
    AdminRegressionDecisionRequest,
    AdminReportCheckFlagsRequest,
    AdminReportCheckRequest,
    AdminSheetInfoRequest,
    AdminSheetRequest,
    ClaspDeployRequest,
    DirectiveUpdateRequest,
)
from nora.api.services import AppServices
from nora.modules.administration.admin_access import ADMIN_IP
from nora.modules.conversations.table_briefings import export_markdown
from nora.modules.conversations.regressions import RegressionRunStore, decide_candidate, pending_candidates
from nora.modules.conversations.turn_signals import TurnSignalStore
from nora.modules.contacts.contact_store import (
    list_internal_contacts,
    remove_internal_contact,
    register_internal_contacts,
)
from nora.modules.monitoring.drive_inventory import DriveInventoryStore
from nora.modules.reports.project_sources import ProjectSourceStore, sync_from_registry
from nora.modules.reports.report_checks import ReportCheckStore
from nora.platform.config import (
    DIRECTIVES_DIR,
    WORKSPACE_DIR,
    settings,
)
from nora.modules.monitoring.knowledge_notes import KnowledgeStore
from nora.platform.ai_exchange_log import AgentRunLedger
from nora.platform.operation_log import OperationEventStore


router = APIRouter()


@router.get("/admin/operations", dependencies=[Depends(require_admin)])
async def operation_history(
    limit: int = Query(default=100, ge=1, le=500),
    hours: int = Query(default=24, ge=1, le=2160),
    include_responses: bool = Query(default=False, alias="includeResponses"),
    response_hours: int = Query(default=24, ge=1, le=1440, alias="responseHours"),
    response_status: str | None = Query(
        default=None,
        alias="responseStatus",
        pattern="^(succeeded|failed)$",
    ),
    response_operation: str | None = Query(
        default=None,
        alias="responseOperation",
        pattern=r"^[A-Za-z0-9_.:-]{1,80}$",
    ),
    status_filter: str | None = Query(
        default=None,
        alias="status",
        pattern="^(started|succeeded|failed|stopped)$",
    ),
    mode: str | None = Query(default=None, pattern="^(day|nightly|legacy_unknown|background)$"),
    run_id: str | None = Query(default=None, alias="runId"),
    component: str | None = Query(default=None),
    date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    services: AppServices = Depends(get_services),
):
    operation_store = OperationEventStore()
    since_seconds = hours * 60 * 60
    summary = operation_store.summary(since_seconds=since_seconds)
    heartbeat = next(
        (
            item
            for item in summary["byOperation"]
            if item["component"] == "worker"
            and item["operation"] == "heartbeat"
        ),
        None,
    )
    heartbeat_age = (
        max(0, int(time.time() - heartbeat["lastOccurredAt"]))
        if heartbeat
        else None
    )
    result = {
        "retentionDays": 90,
        "apiResponseRetentionDays": 60,
        "windowHours": hours,
        "summary": summary,
        "events": operation_store.recent(
            limit=limit,
            since_seconds=since_seconds,
            status=status_filter,
            mode=mode,
            run_id=run_id,
            component=component,
            date=date,
        ),
        "workerHeartbeat": {
            "status": (
                "healthy"
                if heartbeat_age is not None and heartbeat_age <= 180
                else "stale"
                if heartbeat_age is not None
                else "missing"
            ),
            "ageSeconds": heartbeat_age,
        },
        "inboundMailProcessing": (
            services.scheduled_mail_store.stale_processing_summary()
        ),
        "mailQueue": {
            **services.scheduled_mail_store.status(),
            "workerRunning": services.morning_mail_worker.running,
        },
    }
    if include_responses:
        result["apiResponses"] = operation_store.recent_api_responses(
            limit=min(limit, 100),
            since_seconds=response_hours * 60 * 60,
            status=response_status,
            operation=response_operation,
        )
    return result


@router.post("/admin/hints", dependencies=[Depends(require_admin)])
async def add_admin_hint(
    body: AdminHintRequest,
    services: AppServices = Depends(get_services),
):
    spreadsheet_id = body.spreadsheet_id.strip()
    if not services.agent.admin_registry.get_sheet(spreadsheet_id):
        raise HTTPException(status_code=404, detail="Kaynak kayıtlı değil")
    note_id = KnowledgeStore().add_hint(
        spreadsheet_id, body.text, tab=body.tab, review_after_days=body.review_after_days
    )
    services.agent.admin_registry.mark_source_dirty(spreadsheet_id)
    return {"noteId": note_id}


@router.put("/admin/hints/{note_id}", dependencies=[Depends(require_admin)])
async def edit_admin_hint(
    note_id: int,
    body: AdminHintEditRequest,
    services: AppServices = Depends(get_services),
):
    store = KnowledgeStore()
    subject = store.hint_subject(note_id)
    if not store.update_hint(note_id, body.text):
        raise HTTPException(status_code=404, detail="Not bulunamadı")
    if subject:
        services.agent.admin_registry.mark_source_dirty(subject)
    return {"noteId": note_id}


@router.post("/admin/quality-findings/{finding_id}/valid", dependencies=[Depends(require_admin)])
async def mark_quality_finding_valid(finding_id: int):
    if not KnowledgeStore().mark_finding_valid(finding_id):
        raise HTTPException(status_code=404, detail="Bulgu bulunamadı")
    return {"findingId": finding_id, "status": "valid"}


@router.get("/admin/knowledge", dependencies=[Depends(require_admin)])
async def list_knowledge(
    spreadsheet_id: str | None = Query(default=None, alias="spreadsheetId"),
    kind: str | None = Query(default=None, pattern=r"^[A-Za-z0-9_.:-]{1,80}$"),
    origin: str | None = Query(default=None, pattern="^(admin|ai|system)$"),
    limit: int = Query(default=50, ge=1, le=200),
):
    store = KnowledgeStore()
    return {
        "depth": (
            store.source_depth(spreadsheet_id) if spreadsheet_id else None
        ),
        "notes": store.list_notes(
            subject_id=spreadsheet_id, kind=kind, origin=origin, limit=limit
        ),
    }


@router.get("/admin/briefings", dependencies=[Depends(require_admin)])
async def list_table_briefings(
    spreadsheet_id: str | None = Query(default=None, alias="spreadsheetId"),
    limit: int = Query(default=200, ge=1, le=1000),
    services: AppServices = Depends(get_services),
):
    """Kullanıcıların anlattığı tablo bilgileri (doğrulanmamış beyan) ve tablo başına sayılar."""
    store = services.agent.table_briefings
    return {"briefings": store.list(spreadsheet_id, limit), "counts": store.counts()}


@router.get(
    "/admin/briefings/export",
    dependencies=[Depends(require_admin)],
    response_class=PlainTextResponse,
)
async def export_table_briefings(services: AppServices = Depends(get_services)):
    """Daha güçlü bir modele verilecek düz metin döküm: tablo → konu → beyanlar."""
    return export_markdown(
        services.agent.table_briefings, services.agent.admin_registry
    )


@router.get("/admin/runs", dependencies=[Depends(require_admin)])
async def agent_runs(
    kind: str | None = Query(default=None, pattern=r"^[A-Za-z0-9_.:-]{1,80}$"),
    hours: int = Query(default=24, ge=1, le=2160),
    limit: int = Query(default=100, ge=1, le=500),
):
    return {
        "runs": AgentRunLedger().recent(
            kind=kind,
            since_seconds=hours * 3600,
            limit=limit,
        )
    }


# seans türü -> iş türleri; panelde "keşif ve kalite" / "fikir" olarak gösterilir
SESSION_KINDS = {
    "discovery": (
        "sheet_template_index", "knowledge_deepen", "knowledge_quality", "knowledge_analysis", "source_onboarding",
        "report_audit",
    ),
    "idea": ("idea_generation",),
}


@router.get("/admin/session-activity", dependencies=[Depends(require_admin)])
async def session_activity():
    """Canlı akış kartı için: aktif seans ve son 10 seans kaydı (yalnızca durum/süre)."""
    ledger = AgentRunLedger()
    kind_session = {k: s for s, kinds in SESSION_KINDS.items() for k in kinds}
    runs = [
        r for r in ledger.recent(since_seconds=24 * 3600, limit=500)
        if r["kind"] in kind_session
    ][:10]
    now = time.time()
    return {
        # 2 saatten eski "running" kaydı çökmüş sayılır, spinner göstermez
        "active": sorted({
            kind_session[r["kind"]] for r in runs
            if r["status"] == "running" and now - r["started_at"] < 7200
        }),
        "runs": [
            {
                "session": kind_session[r["kind"]], "kind": r["kind"],
                "status": r["status"], "startedAt": r["started_at"],
                "endedAt": r["ended_at"], "skipReason": r["skip_reason"],
                "errorType": r["error_type"],
            }
            for r in runs
        ],
    }


@router.get("/admin/turns", dependencies=[Depends(require_admin)])
async def recent_turns(
    limit: int = Query(50, ge=1, le=200),
    services: AppServices = Depends(get_services),
):
    """Son sohbet turları (Plan 02): etiket, araç, sinyal, model, token, süre; cevap metni yok."""
    return {"turns": TurnSignalStore(services.agent.admin_registry.db_path).recent_turns(limit)}


@router.get("/admin/regressions", dependencies=[Depends(require_admin)])
async def regression_candidates(services: AppServices = Depends(get_services)):
    """Gerileme seti kartı (Plan 01): onay bekleyen gece adayları ve son koşular."""
    return {
        "candidates": pending_candidates(WORKSPACE_DIR / "eval"),
        "runs": RegressionRunStore(services.agent.admin_registry.db_path).recent(5),
    }


@router.post("/admin/regressions", dependencies=[Depends(require_admin)])
async def decide_regression_candidate(request: AdminRegressionDecisionRequest):
    if request.action == "add" and not any(item.strip() for item in request.expect):
        raise HTTPException(status_code=422, detail="Sete eklemek için en az bir beklenti gerekir")
    if not decide_candidate(WORKSPACE_DIR / "eval", request.candidate_id, request.action,
                            expect=[item[:200] for item in request.expect],
                            forbid=[item[:200] for item in request.forbid]):
        raise HTTPException(status_code=404, detail="Aday bulunamadı")
    return {"ok": True}


@router.get("/admin/runs/{run_id}/exchanges", dependencies=[Depends(require_admin)])
async def agent_run_exchanges(
    run_id: str = PathParam(pattern=r"^[A-Za-z0-9_.:-]{1,100}$"),
):
    return {"exchanges": AgentRunLedger().exchanges(run_id)}


@router.get("/status", dependencies=[Depends(require_admin)])
async def status(services: AppServices = Depends(get_services)):
    ping = None
    upper_mind_notification = None
    latest_review = services.agent.development_ideas.latest_review()
    client_usage = services.client_usage_store.summary(limit=None)
    admin_ip = str(ADMIN_IP)
    for ranking in ("recent", "mostActive"):
        client_usage[ranking] = [
            item for item in client_usage[ranking] if item["ip"] != admin_ip
        ]
    ai_usage = services.agent.model_router.usage_summary()
    ai_recent_calls = services.agent.model_router.recent_calls(limit=50)
    try:
        ping = await gas.call("ping")
    except Exception as error:
        ping = {"ok": False, "error": str(error)}
        upper_mind_notification = await services.agent.notify_upper_mind(
            "service_outage",
            "GAS",
        )
    return {
        "gas": ping,
        "claudeConfigured": bool(settings.anthropic_api_key),
        "aiAvailable": services.agent.model_router.has_enabled_models,
        "model": services.agent.active_model_name or services.agent.model_name,
        "reminders": {
            "scheduler": "local",
            "workerRunning": services.reminder_store.is_worker_running(),
            "pendingByStatus": services.reminder_store.status_counts(),
        },
        "nightlyReview": {
            "workerRunning": services.nightly_improvement_worker.running,
            "openIdeaCount": services.agent.development_ideas.open_count(),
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
        "sheetDiscovery": services.sheet_discovery_worker.status(),
        "dataQualityMonitor": services.data_quality_monitor.status(),
        "morningMail": {
            "workerRunning": services.morning_mail_worker.running,
            "scanWindow": "24/7",
            "pollIntervalMinutes": "0-23 random (30-second minimum)",
            "processingWindow": "Her gün 08:30–19:00 (sunucu yerel saati)",
            "draftPlanningTime": "08:30 daily safety pass",
            "sendingPolicy": "verified_internal_recipient_direct_send",
            **services.scheduled_mail_store.status(),
            **services.morning_mail_worker.status(),
        },
        "maintenance": services.maintenance_store.status(),
        "usage": {
            "aiLast24Hours": ai_usage,
            "aiRecentCalls": ai_recent_calls,
            "claudeLast24Hours": ai_usage,
            "claudeRecentCalls": ai_recent_calls,
            "claudeByIpLast24Hours": (
                services.agent.model_router.usage_by_client_ip()
            ),
            "chatByIp": client_usage,
        },
        "upperMindNotification": upper_mind_notification,
    }


@router.get("/admin/claude/recent-calls", dependencies=[Depends(require_admin)])
async def recent_claude_calls(
    hours: int = Query(default=24, ge=1, le=1440),
    include_response_content: bool = Query(
        default=False,
        alias="includeResponseContent",
    ),
    services: AppServices = Depends(get_services),
):
    return {
        "calls": services.agent.model_router.recent_calls(
            limit=50,
            since_seconds=hours * 60 * 60,
            include_response_content=include_response_content,
        )
    }


@router.get("/admin/ai/recent-calls", dependencies=[Depends(require_admin)])
async def recent_ai_calls(
    hours: int = Query(default=24, ge=1, le=1440),
    include_response_content: bool = Query(
        default=False,
        alias="includeResponseContent",
    ),
    services: AppServices = Depends(get_services),
):
    return {
        "calls": services.agent.model_router.recent_calls(
            limit=50,
            since_seconds=hours * 60 * 60,
            include_response_content=include_response_content,
        )
    }


@router.get("/admin/ai-providers", dependencies=[Depends(require_admin)])
async def ai_provider_settings(services: AppServices = Depends(get_services)):
    return services.agent.model_router.provider_configuration()


@router.put("/admin/ai-providers", dependencies=[Depends(require_admin)])
async def update_ai_provider_settings(
    body: AIProviderSettingsRequest,
    services: AppServices = Depends(get_services),
):
    try:
        gemini_model_ids = body.gemini_model_ids or (
            [body.gemini_model_id] if body.gemini_model_id else []
        )
        return services.agent.model_router.update_provider_configuration(
            enabled_claude_models=body.enabled_claude_models,
            gemini_enabled=body.gemini_enabled,
            gemini_model_ids=gemini_model_ids,
            routing=body.routing,
            escalate_on_signal=body.escalate_on_signal,
            escalation_model=body.escalation_model,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.post(
    "/sheet-discovery/run",
    dependencies=[Depends(require_admin)],
    status_code=202,
)
async def start_sheet_template_index(
    ai_review: bool = True,
    ai_intensity: str = "medium",
    full_refresh: bool = False,
    services: AppServices = Depends(get_services),
):
    if ai_intensity not in {"low", "medium", "high"}:
        raise HTTPException(
            status_code=422,
            detail="ai_intensity must be low, medium, or high",
        )
    item = services.work_queue.enqueue(
        "sheet_template_index",
        {
            "requestedBy": "admin-api",
            "driveInventoryRunId": secrets.token_hex(16),
            "aiReview": ai_review,
            "aiIntensity": ai_intensity,
            "fullRefresh": full_refresh,
        },
        priority=2,
        max_attempts=3,
    )
    return {
        "jobId": item.id,
        "status": item.status,
        "statusUrl": f"/api/v1/admin/work-items/{item.id}",
    }


@router.get("/sheet-discovery", dependencies=[Depends(require_admin)])
async def sheet_discovery_status(services: AppServices = Depends(get_services)):
    context_index = services.sheet_discovery_worker.context_index
    return {
        **services.sheet_discovery_worker.status(),
        "findings": services.sheet_discovery_worker.store.list_findings(limit=50),
        "contextFindings": (
            services.sheet_discovery_worker.context_index.list_findings(limit=50)
        ),
        "driveInventory": DriveInventoryStore().latest_summary(),
        "discoveryMetrics": context_index.discovery_metrics(),
        "latestJob": services.work_queue.latest("sheet_template_index"),
        "nextManualStrategy": context_index.get_discovery_strategy("manual"),
        "latestNightlyStrategy": context_index.get_discovery_strategy("nightly"),
        "localUsage": services.agent.model_router.local_usage_snapshot(),
    }


@router.get("/development-ideas", dependencies=[Depends(require_admin)])
async def development_idea_status(services: AppServices = Depends(get_services)):
    ideas = services.agent.development_ideas
    return {
        "openIdeas": ideas.open_ideas(limit=10),
        "latestReview": ideas.latest_review(),
    }


@router.get("/development-reviews", dependencies=[Depends(require_admin)])
async def development_review_history(services: AppServices = Depends(get_services)):
    return {
        "reviews": services.agent.development_ideas.review_history(limit=10)
    }


@router.get("/agentic-plans", dependencies=[Depends(require_admin)])
async def agentic_plans():
    folder = WORKSPACE_DIR / "agentic_plans"
    if not folder.is_dir():
        return []
    return [
        {"name": path.name, "content": path.read_text(encoding="utf-8")}
        for path in sorted(folder.glob("*.md"), reverse=True)[:10]
    ]


@router.get("/review-plan-feed", dependencies=[Depends(require_admin)])
async def review_plan_feed(services: AppServices = Depends(get_services)):
    items = []
    for idea in services.agent.development_ideas.review_history(limit=30):
        run_date = idea.get("run_date")
        idea_details = (idea.get("ideas") or [{}])[0]
        content = f"## Fikir\n\n{idea.get('description', '')}"
        if idea.get("review_status"):
            content += (
                "\n\n## Son değerlendirme\n\n"
                f"{idea.get('report', '')}"
            )
        items.append(
            {
                "type": "review",
                "typeLabel": "Geliştirme fikri",
                "source": idea.get("source", "development-idea"),
                "status": idea.get("idea_status", "UNKNOWN"),
                "date": run_date,
                "title": idea_details.get("title", "Başlıksız fikir"),
                "model": idea.get("model_name"),
                "ideaModel": idea.get("idea_model"),
                "ideaCount": 1,
                "ideas": idea.get("ideas", []),
                "content": content,
                "filename": idea.get("filename"),
            }
        )

    plan_directories = (
        (
            WORKSPACE_DIR / "agentic_plans",
            "plan",
            "Gece değerlendirmesi",
            "Gece agentic planı",
        ),
        (
            settings.project_root / "AgentPlans",
            "plan",
            "Sheet keşfi / veri kalitesi",
            "Sheet bulgusu planı",
        ),
    )
    for folder, item_type, default_source, type_label in plan_directories:
        if not folder.is_dir():
            continue
        paths = sorted(folder.glob("*.md"), key=lambda path: path.name, reverse=True)
        if folder.name == "AgentPlans":
            archive = folder / "UygulananPlanlar.md"
            paths = [path for path in paths if path != archive][:10]
            if archive.is_file():
                archive_content = archive.read_text(encoding="utf-8")
                items.append(
                    {
                        "type": "archive",
                        "typeLabel": "Uygulanmış plan geçmişi",
                        "source": "Sheet keşfi / doğrulanmış geçmiş",
                        "status": "ARCHIVE",
                        "date": None,
                        "title": "UygulananPlanlar.md",
                        "content": archive_content,
                    }
                )
        else:
            paths = paths[:10]

        for path in paths:
            content = path.read_text(encoding="utf-8")
            title = next(
                (line[2:].strip() for line in content.splitlines() if line.startswith("# ")),
                path.stem,
            )
            date_match = re.search(
                r"^\*\*Tarih:\*\*\s*(\d{4}-\d{2}-\d{2})\s*$",
                content,
                flags=re.MULTILINE,
            )
            source_match = re.search(
                r"^\*\*Kaynak:\*\*\s*(.+?)\s*$",
                content,
                flags=re.MULTILINE,
            )
            items.append(
                {
                    "type": item_type,
                    "typeLabel": type_label,
                    "source": source_match.group(1) if source_match else default_source,
                    "status": "PENDING_REVIEW",
                    "date": date_match.group(1) if date_match else None,
                    "title": title,
                    "content": content,
                }
            )

    items.sort(
        key=lambda item: (
            item.get("date") or "",
            item["type"] != "archive",
            item.get("title") or "",
        ),
        reverse=True,
    )
    return {"items": items}


@router.get("/admin/plans", dependencies=[Depends(require_admin)])
async def list_admin_plans(services: AppServices = Depends(get_services)):
    return {"plans": services.agent.admin_registry.list_plans()}


@router.post("/admin/plans", dependencies=[Depends(require_admin)])
async def assign_admin_plan(
    body: AdminPlanRequest,
    services: AppServices = Depends(get_services),
):
    try:
        plan = services.agent.admin_registry.assign_plan(
            body.title,
            body.rationale,
            body.bounded_scope,
            body.acceptance_criteria,
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return {"plan": plan}


@router.post(
    "/admin/plans/{plan_id}/complete",
    dependencies=[Depends(require_admin)],
)
async def complete_admin_plan(
    plan_id: str,
    services: AppServices = Depends(get_services),
):
    try:
        plan = services.agent.admin_registry.complete_plan(plan_id)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    if plan is None:
        raise HTTPException(status_code=404, detail="Plan bulunamadı")
    return {"plan": plan}


@router.post("/admin/ideas", dependencies=[Depends(require_admin)])
async def add_admin_idea(
    body: AdminIdeaRequest,
    services: AppServices = Depends(get_services),
):
    try:
        idea = services.agent.development_ideas.add_idea(
            body.title,
            body.description,
            source="admin-panel",
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return {"idea": idea}


@router.get("/admin/sheets", dependencies=[Depends(require_admin)])
async def list_admin_sheets(services: AppServices = Depends(get_services)):
    return {
        "sheets": services.agent.admin_registry.list_sheets(
            limit=5,
            newest_first=True,
        )
    }


@router.get("/admin/memory-sources", dependencies=[Depends(require_admin)])
async def list_memory_sources(services: AppServices = Depends(get_services)):
    """Tüm kayıtlı tablolar + sekmeleri + admin hafıza notları (hafıza kartı)."""
    registry, store = services.agent.admin_registry, KnowledgeStore()
    sources, offset = [], 0
    while batch := registry.list_sheets(limit=100, offset=offset):
        for sheet in batch:
            sid = sheet["spreadsheetId"]
            cached = registry.cached_sheet_metadata(sid)
            findings = store.open_findings(sid)
            sources.append({
                **sheet,
                **registry.sheet_owner(sid),
                "tabs": [
                    {k: t.get(k) for k in ("name", "rows", "columns")}
                    for t in (cached["tabs"] if cached else [])
                ],
                "findings": [f for f in findings if not f.get("noteId")],
                "notes": [
                    {"id": n["id"], "text": n["payload"].get("text", ""),
                     "tab": n["payload"].get("tab"),
                     "updatedAt": n["updated_at"] or n["created_at"],
                     "finding": next(
                         (f for f in findings if f.get("noteId") == n["id"]), None)}
                    for n in store.list_notes(
                        subject_id=sid, kind="hint", origin="admin", limit=200
                    )
                ],
            })
        offset += 100
    return {"sources": sources}


@router.post("/admin/sheets", dependencies=[Depends(require_admin)])
async def register_admin_sheet(
    body: AdminSheetRequest,
    services: AppServices = Depends(get_services),
):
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
        sheet = services.agent.admin_registry.register_sheet(
            spreadsheet_id,
            inspection["spreadsheetName"],
            body.description.strip()
            or f"{inspection['spreadsheetName'].strip()} (yalnızca ID ile eklendi)",
            business_unit=body.business_unit,
            owner_name=body.owner_name,
            owner_email=body.owner_email,
            tabs=inspection["tabs"],
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return {"sheet": sheet, "tabs": inspection["tabs"]}


@router.delete(
    "/admin/sheets/{spreadsheet_id}",
    dependencies=[Depends(require_admin)],
)
async def remove_admin_sheet(
    spreadsheet_id: str,
    services: AppServices = Depends(get_services),
):
    if not services.agent.admin_registry.remove_sheet(spreadsheet_id):
        raise HTTPException(status_code=404, detail="Kayıtlı Sheet bulunamadı")
    return {"removed": True}


@router.put(
    "/admin/sheets/{spreadsheet_id}/info",
    dependencies=[Depends(require_admin)],
)
async def update_admin_sheet_info(
    spreadsheet_id: str,
    body: AdminSheetInfoRequest,
    services: AppServices = Depends(get_services),
):
    try:
        services.agent.admin_registry.update_sheet_info(
            spreadsheet_id,
            body.description,
            body.business_unit,
            body.owner_name,
            body.owner_email,
        )
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    return {"updated": True}


@router.get("/admin/contacts", dependencies=[Depends(require_admin)])
async def admin_contacts():
    return {"contacts": list_internal_contacts()}


@router.post("/admin/contacts", dependencies=[Depends(require_admin)])
async def add_admin_contacts(body: AdminContactImportRequest):
    entries = [
        {
            "displayName": contact.display_name,
            "email": contact.email,
            "title": contact.title,
            "department": contact.department,
            "workAreas": contact.work_areas,
            "isTemporary": contact.is_temporary,
        }
        for contact in body.contacts
    ]
    try:
        contacts = register_internal_contacts(entries)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return {"contacts": contacts}


@router.delete(
    "/admin/contacts/{email}",
    dependencies=[Depends(require_admin)],
)
async def delete_admin_contact(email: str):
    try:
        removed = remove_internal_contact(email)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    if not removed:
        raise HTTPException(status_code=404, detail="Kişi bulunamadı")
    return {"removed": True}


@router.get("/admin/capabilities", dependencies=[Depends(require_admin)])
async def list_admin_capabilities(services: AppServices = Depends(get_services)):
    return {
        "capabilities": services.agent.capability_store.list_capabilities(
            limit=100,
        )
    }


@router.post("/admin/capabilities", dependencies=[Depends(require_admin)])
async def create_admin_capability(
    body: AdminCapabilityRequest,
    services: AppServices = Depends(get_services),
):
    try:
        capability = services.agent.capability_store.create_active(
            body.title,
            body.domain,
            body.instructions,
            source="admin",
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return {"capability": capability}


@router.post(
    "/admin/capabilities/{capability_id}/activate",
    dependencies=[Depends(require_admin)],
)
async def activate_admin_capability(
    capability_id: str,
    services: AppServices = Depends(get_services),
):
    try:
        capability = services.agent.capability_store.set_status(
            capability_id,
            "ACTIVE",
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    if capability is None:
        raise HTTPException(status_code=404, detail="Yetkinlik önerisi bulunamadı")
    return {"capability": capability}


@router.post(
    "/admin/capabilities/{capability_id}/disable",
    dependencies=[Depends(require_admin)],
)
async def disable_admin_capability(
    capability_id: str,
    services: AppServices = Depends(get_services),
):
    try:
        capability = services.agent.capability_store.set_status(
            capability_id,
            "DISABLED",
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    if capability is None:
        raise HTTPException(status_code=404, detail="Yetkinlik bulunamadı")
    return {"capability": capability}


@router.get("/claude/models", dependencies=[Depends(require_admin)])
async def claude_models(services: AppServices = Depends(get_services)):
    if not settings.anthropic_api_key:
        return JSONResponse({"error": "ANTHROPIC_API_KEY ayarlanmadı"}, status_code=400)
    try:
        models = await list_claude_models_impl()
        return {
            "models": models,
            "usageScope": (
                "Yerel sayaç Anthropic yanıtlarının token kullanımını izler; "
                "hesap bakiyesi ve faturalama Anthropic Console'da görüntülenir."
            ),
        }
    except Exception as error:
        return JSONResponse({"error": str(error)}, status_code=502)


@router.get("/directives", dependencies=[Depends(require_admin)])
async def directives():
    return {
        path.name: path.read_text(encoding="utf-8")
        for path in DIRECTIVES_DIR.glob("*.md")
    }


@router.put("/directives/{name}", dependencies=[Depends(require_admin)])
async def update_directive(name: str, body: DirectiveUpdateRequest):
    if name not in {
        "CONSTITUTION.md",
        "CAPABILITIES_GAS.md",
        "ESCALATION_PROTOCOL.md",
    }:
        return JSONResponse(
            {"error": "Bilinen bir direktif dosyası değil"},
            status_code=400,
        )
    path: Path = DIRECTIVES_DIR / name
    path.write_text(body.content.strip() + "\n", encoding="utf-8")
    return {"updated": True}


@router.get("/escalations", dependencies=[Depends(require_admin)])
async def escalations():
    folder = WORKSPACE_DIR / "escalations"
    return [
        {"name": path.name, "content": path.read_text(encoding="utf-8")}
        for path in sorted(folder.glob("*.md"))
    ]


@router.post("/clasp/deploy")
def clasp_deploy(
    body: ClaspDeployRequest,
    x_clasp_deploy_token: str | None = Header(default=None),
    _admin: None = Depends(require_admin),
):
    deploy_token = settings.clasp_deploy_token
    if not deploy_token:
        raise HTTPException(
            status_code=503,
            detail="CLASP_DEPLOY_TOKEN is not configured",
        )
    if not x_clasp_deploy_token or not secrets.compare_digest(
        x_clasp_deploy_token,
        deploy_token,
    ):
        raise HTTPException(status_code=403, detail="Invalid deployment token")
    if not body.approved:
        raise HTTPException(status_code=400, detail="Operator approval is required")
    result = deploy_with_approval(approved=True)
    if not result["success"]:
        raise HTTPException(status_code=502, detail=result)
    return result


# Proje raporları: denetim kataloğu (veri) ve proje × rol kaynakları.
@router.get("/admin/report-checks", dependencies=[Depends(require_admin)])
async def list_report_checks(services: AppServices = Depends(get_services)):
    return {"checks": ReportCheckStore(services.agent.admin_registry.db_path).list()}


@router.post("/admin/report-checks", dependencies=[Depends(require_admin)])
async def save_report_check(body: AdminReportCheckRequest, services: AppServices = Depends(get_services)):
    try:
        check = ReportCheckStore(services.agent.admin_registry.db_path).save(
            body.model_dump(by_alias=True), origin="admin",
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return {"check": check}


@router.post("/admin/report-checks/{check_id}/flags", dependencies=[Depends(require_admin)])
async def set_report_check_flags(
    check_id: str, body: AdminReportCheckFlagsRequest, services: AppServices = Depends(get_services),
):
    check = ReportCheckStore(services.agent.admin_registry.db_path).set_flags(
        check_id, enabled=body.enabled, notify_contacts=body.notify_contacts,
    )
    if not check:
        raise HTTPException(status_code=404, detail="Denetim bulunamadı")
    return {"check": check}


@router.get("/admin/project-sources", dependencies=[Depends(require_admin)])
async def list_project_sources(services: AppServices = Depends(get_services)):
    return {"sources": ProjectSourceStore(services.agent.admin_registry.db_path).rows()}


@router.post("/admin/project-sources/sync", dependencies=[Depends(require_admin)])
async def sync_project_sources(services: AppServices = Depends(get_services)):
    registry = services.agent.admin_registry
    return await sync_from_registry(gas, registry, ProjectSourceStore(registry.db_path))
