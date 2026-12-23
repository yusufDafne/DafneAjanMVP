from datetime import datetime

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query

from nora.adapters.google_apps_script.mcp_bridge import gas
from nora.api.dependencies import get_services, require_admin
from nora.api.schemas.requests import GmailReviewReplyRequest
from nora.api.services import AppServices
from nora.modules.mail.mail_budget import MailBudgetExceeded, mail_budget


router = APIRouter()


async def _reserve_admin_send() -> None:
    """Admin onaylı gönderim de kotayı paylaşır; taslak kilitlenmeden önce kontrol edilir (Plan 07)."""
    try:
        await mail_budget.reserve("reply")
    except MailBudgetExceeded as error:
        raise HTTPException(
            status_code=429,
            detail="Günlük e-posta kotası kritik uyarılara ayrıldı; gönderimi kota yenilenince tekrar deneyin.",
        ) from error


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

    def serialize_request(item: dict) -> dict:
        status = item["work_status"] or item["mail_status"]
        review = (
            services.scheduled_mail_store.get_review_request(item["message_id"])
            if status == "NEEDS_REVIEW"
            else None
        )
        return {
            "messageId": item["message_id"],
            "fromName": item["from_name"],
            "fromEmail": item["from_email"],
            "subject": item["subject"],
            "receivedAt": item["received_at"],
            "status": status,
            "reviewAvailable": bool(review and review["body"].strip()),
            "deferredReason": item["deferred_reason"],
            "nextProcessAt": as_local_iso(item["next_process_at"]),
            "acknowledgementStatus": item["acknowledgement_status"],
            "acknowledgedAt": as_local_iso(item["acknowledged_at"]),
            "startedAt": as_local_iso(item["started_at"]),
            "completedAt": as_local_iso(item["completed_at"]),
            "outcome": item["outcome"],
        }

    return {
        "requests": [serialize_request(item) for item in requests]
    }


@router.get(
    "/gmail/requests/{message_id}",
    dependencies=[Depends(require_admin)],
)
async def gmail_review_request(
    message_id: str,
    services: AppServices = Depends(get_services),
):
    request = services.scheduled_mail_store.get_review_request(message_id)
    if request is None:
        raise HTTPException(
            status_code=404,
            detail="Internal message is not awaiting admin review",
        )
    if not request["body"].strip():
        raise HTTPException(
            status_code=410,
            detail="Message body is no longer available for review",
        )
    return {
        "messageId": request["message_id"],
        "fromName": request["from_name"],
        "fromEmail": request["from_email"],
        "subject": request["subject"],
        "receivedAt": request["received_at"],
        "body": request["body"],
        "outcome": request["outcome"],
    }


@router.post(
    "/gmail/requests/{message_id}/reply",
    dependencies=[Depends(require_admin)],
)
async def reply_to_gmail_review_request(
    message_id: str,
    request: GmailReviewReplyRequest,
    services: AppServices = Depends(get_services),
):
    try:
        draft = services.scheduled_mail_store.create_review_reply_draft(
            message_id,
            request.subject,
            request.body,
        )
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    await _reserve_admin_send()
    try:
        claimed = services.scheduled_mail_store.claim_draft_send(
            draft["approval_id"]
        )
        result = await gas.call(
            "gmail_send_email",
            {
                "to": claimed["to_email"],
                "subject": claimed["subject"],
                "body": claimed["body"],
                "replyToMessageId": claimed["message_id"],
                "threadId": claimed["thread_id"],
            },
        )
        if not isinstance(result, dict) or result.get("sent") is not True:
            raise RuntimeError("GAS did not confirm email delivery")
        services.scheduled_mail_store.mark_review_reply_sent(
            draft["approval_id"]
        )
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
        {"to": claimed["to_email"], "subject": claimed["subject"]},
    )
    return {
        "sent": True,
        "to": claimed["to_email"],
        "subject": claimed["subject"],
        "threadId": claimed["thread_id"],
        **result,
    }


@router.post(
    "/gmail/requests/{message_id}/dismiss",
    dependencies=[Depends(require_admin)],
)
async def dismiss_gmail_review_request(
    message_id: str,
    services: AppServices = Depends(get_services),
):
    try:
        services.scheduled_mail_store.dismiss_review_request(message_id)
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    return {"dismissed": True}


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
    services: AppServices = Depends(get_services),
):
    await _reserve_admin_send()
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
                "threadId": draft["thread_id"],
            },
        )
        if not isinstance(result, dict) or result.get("sent") is not True:
            raise RuntimeError("GAS did not confirm email delivery")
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
