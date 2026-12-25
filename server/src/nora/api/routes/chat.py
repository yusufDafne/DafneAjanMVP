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
    ADMIN_IP,
    sanitize_admin_access_details,
)
from nora.modules.administration.people_store import PeopleStore
from nora.modules.conversations.agent_engine import sanitize_public_answer
from nora.modules.conversations.html_presenter import to_html
from nora.modules.conversations.table_briefings import welcome_payload
from nora.modules.conversations.turn_signals import TurnSignalStore, device_tag


router = APIRouter()
EVAL_CLIENTS = {str(ADMIN_IP), "127.0.0.1", "::1"}
ADMIN_NAME = "Yusuf Akçakaya"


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
    # Kök 08: değerlendirme koşusu yalnızca bu makineden (admin cihazı ya da loopback) kabul edilir.
    eval_mode = http_request.headers.get("x-nora-eval") == "1" and client_ip in EVAL_CLIENTS
    maintenance = services.maintenance_store.status()
    if not is_admin and maintenance["active"] and not eval_mode:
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
        # Kök 01: kişi kaydından tanıma (cihaz/IP eşlemesi); hafıza kişiye bağlı, tanınmayana kalıcı hafıza yok.
        user = None
        if not eval_mode:
            people = PeopleStore(services.agent.admin_registry.db_path)
            user = people.by_device(client_ip)
            if user is None and is_admin:
                user = people.ensure_admin(ADMIN_NAME, client_ip)
            if user:
                people.touch(user["id"])
        memory_key = f"user:{user['id']}" if user else None
        result = await services.agent.chat(
            request.message,
            request.session_id,
            memory_key=memory_key,
            public_user=not is_admin,
            self_patch_enabled=is_admin and maintenance["active"],
            admin_user=is_admin,
            user=user,
            eval_mode=eval_mode,
            device=None if eval_mode else device_tag(client_ip),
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
    result = sanitize_admin_access_details(result)
    # Biçimli yanıt (html_yanit): istemci yalnızca bu sunucu temizliğinden geçmiş HTML'i çizer.
    result["answerHtml"] = to_html(result.get("answer") or "")
    return result
