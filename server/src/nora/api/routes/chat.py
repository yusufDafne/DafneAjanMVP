import hashlib

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from nora.platform.auth.request_context import client_ip_context
from nora.api.dependencies import (
    client_ip_from_request,
    get_services,
    is_admin_request,
)
from nora.api.schemas.requests import ChatFeedbackRequest, ChatRequest
from nora.api.services import AppServices
from nora.modules.administration.admin_access import (
    sanitize_admin_access_details,
)
from nora.modules.conversations.agent_engine import sanitize_public_answer
from nora.modules.conversations.table_briefings import welcome_payload
from nora.modules.conversations.turn_signals import TurnSignalStore


router = APIRouter()


@router.get("/briefing/welcome")
async def briefing_welcome(request: Request, services: AppServices = Depends(get_services)):
    """Sayfa açılışı karşılaması (tüm kullanıcılar): selam, direktifler, tablo adları, örnek sorular.

    Yönetici örnekleri yalnızca admin isteğine döner.
    """
    return welcome_payload(
        services.agent.admin_registry, services.agent.table_briefings,
        admin=is_admin_request(request),
    )


@router.post("/chat/feedback")
async def chat_feedback(request: ChatFeedbackRequest, services: AppServices = Depends(get_services)):
    """👍/👎 (Plan 05, tüm kullanıcılar). turnId tek başına yetki değildir: tur aynı oturuma ait olmalı."""
    store = TurnSignalStore(services.agent.admin_registry.db_path)
    if not store.record_feedback(request.turn_id, request.session_id, request.rating, request.note):
        raise HTTPException(status_code=404, detail="Tur bulunamadı")
    return {"ok": True}


@router.post("/chat")
async def chat(
    request: ChatRequest,
    http_request: Request,
    services: AppServices = Depends(get_services),
):
    client_ip = client_ip_from_request(http_request)
    is_admin = is_admin_request(http_request)
    maintenance = services.maintenance_store.status()
    if not is_admin and maintenance["active"]:
        services.client_usage_store.record(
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
    if not services.agent.model_router.has_enabled_models:
        message = "AI kullanılamıyor: etkin bir Claude veya Gemini modeli yok."
        services.client_usage_store.record(
            client_ip,
            len(request.message),
            len(message),
        )
        return JSONResponse(
            status_code=503,
            content={"aiUnavailable": True, "answer": message},
        )
    context_token = client_ip_context.set(client_ip)
    try:
        memory_key = None
        if client_ip:
            memory_key = "ip-sha256:" + hashlib.sha256(
                client_ip.encode("utf-8")
            ).hexdigest()
        result = await services.agent.chat(
            request.message,
            request.session_id,
            memory_key=memory_key,
            public_user=not is_admin,
            self_patch_enabled=is_admin and maintenance["active"],
            admin_user=is_admin,
        )
    finally:
        client_ip_context.reset(context_token)
    services.client_usage_store.record(
        client_ip,
        len(request.message),
        len(str(result.get("answer", ""))),
    )
    if not is_admin:
        result["answer"] = sanitize_public_answer(result.get("answer", ""))
        result = {key: value for key, value in result.items() if key != "trace"}
    return sanitize_admin_access_details(result)
