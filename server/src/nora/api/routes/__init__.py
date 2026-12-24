"""Versioned HTTP route modules."""
from fastapi import APIRouter

from nora.api.routes import admin, chat, mail, maintenance, root_admin, ui, work_items


api_v1_router = APIRouter()
api_v1_router.include_router(chat.router)
api_v1_router.include_router(maintenance.router)
api_v1_router.include_router(admin.router)
api_v1_router.include_router(root_admin.router)
api_v1_router.include_router(mail.router)
api_v1_router.include_router(work_items.router)


__all__ = ["api_v1_router", "ui"]
