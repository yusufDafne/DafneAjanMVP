import secrets
import time
from datetime import datetime

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Query

from nora.adapters.google_apps_script.mcp_bridge import gas
from nora.api.dependencies import get_services, require_admin
from nora.api.schemas.requests import GmailSendRequest
from nora.api.services import AppServices
from nora.platform.config import settings


router = APIRouter()


def _require_email_approval_token(token: str | None) -> None:
    expected_token = settings.gmail_send_approval_token
    if not expected_token:
        raise HTTPException(
            status_code=503,
            detail="GMAIL_SEND_APPROVAL_TOKEN is not configured",
        )
    if not token or not secrets.compare_digest(token, expected_token):
        raise HTTPException(status_code=403, detail="Invalid email approval token")


@router.post("/gmail/send")
async def gmail_send(
    request: GmailSendRequest,
    x_gmail_send_token: str | None = Header(default=None),
    services: AppServices = Depends(get_services),
):
    _require_email_approval_token(x_gmail_send_token)
    if not request.approved:
        raise HTTPException(status_code=400, detail="Operator approval is required")
    pending = services.agent.pending_emails.pop(request.approval_id, None)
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
        await services.agent.notify_upper_mind(category, "GAS")
        raise HTTPException(
            status_code=502,
            detail=f"GAS email send failed: {error}",
        ) from error
    services.agent.audit(
        "gmail_send",
        {"to": pending["to"], "subject": pending["subject"]},
    )
    return result


@router.get("/gmail/drafts", dependencies=[Depends(require_admin)])
async def gmail_drafts(services: AppServices = Depends(get_services)):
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
            for draft in services.scheduled_mail_store.list_pending_drafts()
        ]
    }


@router.get("/gmail/requests", dependencies=[Depends(require_admin)])
async def gmail_requests(
    limit: int = Query(default=50, ge=1, le=100),
    services: AppServices = Depends(get_services),
):
    def as_local_iso(timestamp: float | None) -> str | None:
        return (
            datetime.fromtimestamp(timestamp).astimezone().isoformat()
            if timestamp is not None
            else None
        )

    requests = services.scheduled_mail_store.list_inbound_requests(limit)
    return {
        "requests": [
            {
                "messageId": item["message_id"],
                "fromName": item["from_name"],
                "fromEmail": item["from_email"],
                "subject": item["subject"],
                "receivedAt": item["received_at"],
                "status": item["work_status"] or item["mail_status"],
                "deferredReason": item["deferred_reason"],
                "nextProcessAt": as_local_iso(item["next_process_at"]),
                "acknowledgementStatus": item["acknowledgement_status"],
                "acknowledgedAt": as_local_iso(item["acknowledged_at"]),
                "startedAt": as_local_iso(item["started_at"]),
                "completedAt": as_local_iso(item["completed_at"]),
                "outcome": item["outcome"],
            }
            for item in requests
        ]
    }


@router.post("/gmail/scan", dependencies=[Depends(require_admin)])
async def trigger_gmail_scan(services: AppServices = Depends(get_services)):
    try:
        return await services.morning_mail_worker.request_manual_scan()
    except (RuntimeError, ValueError, httpx.HTTPError) as error:
        raise HTTPException(
            status_code=502,
            detail=f"Mail scan failed: {error}",
        ) from error


@router.post(
    "/gmail/drafts/{approval_id}/send",
    dependencies=[Depends(require_admin)],
)
async def send_scheduled_gmail_draft(
    approval_id: str,
    request: GmailSendRequest,
    x_gmail_send_token: str | None = Header(default=None),
    services: AppServices = Depends(get_services),
):
    _require_email_approval_token(x_gmail_send_token)
    if not request.approved:
        raise HTTPException(status_code=400, detail="Operator approval is required")
    try:
        draft = services.scheduled_mail_store.claim_draft_send(approval_id)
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
        services.scheduled_mail_store.mark_draft_sent(approval_id)
    except (RuntimeError, ValueError, httpx.HTTPError) as error:
        category = (
            "service_outage"
            if isinstance(error, httpx.HTTPError)
            else "critical_operation_blocked"
        )
        await services.agent.notify_upper_mind(category, "GAS")
        raise HTTPException(
            status_code=502,
            detail=(
                "Email send result may be uncertain; draft is locked to prevent "
                f"duplicate delivery: {error}"
            ),
        ) from error
    services.agent.audit(
        "scheduled_gmail_send",
        {"to": draft["to_email"], "subject": draft["subject"]},
    )
    return result
