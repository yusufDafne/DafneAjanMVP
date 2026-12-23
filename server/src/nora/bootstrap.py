import asyncio
import re
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from nora.api.routes import api_v1_router, ui
from nora.api.services import AppServices, build_services
from nora.platform.config import STATIC_DIR
from nora.platform.logging_setup import configure_logging


REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,128}$")


def create_app(services: AppServices | None = None) -> FastAPI:
    app_services = services or build_services()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        configure_logging("api")
        nightly_task = asyncio.create_task(
            app_services.nightly_improvement_worker.run(),
            name="nightly-improvement-review",
        )
        monitor_task = asyncio.create_task(
            app_services.data_quality_monitor.run(),
            name="proactive-data-quality-monitor",
        )
        discovery_task = asyncio.create_task(
            app_services.sheet_discovery_worker.run(),
            name="autonomous-sheet-discovery",
        )
        morning_mail_task = asyncio.create_task(
            app_services.morning_mail_worker.run(),
            name="morning-mail-review",
        )
        session_task = asyncio.create_task(
            app_services.discovery_session.run(),
            name="discovery-session-scheduler",
        )
        try:
            yield
        finally:
            await app_services.discovery_session.stop()
            await app_services.nightly_improvement_worker.stop()
            await app_services.data_quality_monitor.stop()
            await app_services.sheet_discovery_worker.stop()
            await app_services.morning_mail_worker.stop()
            await asyncio.gather(
                nightly_task,
                monitor_task,
                discovery_task,
                morning_mail_task,
                session_task,
                return_exceptions=True,
            )

    application = FastAPI(title="Kurumsal Ajan MVP", lifespan=lifespan)
    application.state.services = app_services
    application.mount(
        "/static",
        StaticFiles(directory=str(STATIC_DIR)),
        name="static",
    )
    application.include_router(ui.router)
    application.include_router(api_v1_router, prefix="/api/v1")

    @application.middleware("http")
    async def add_request_id(request: Request, call_next):
        supplied_id = request.headers.get("X-Request-ID", "")
        request_id = (
            supplied_id
            if REQUEST_ID_PATTERN.fullmatch(supplied_id)
            else uuid.uuid4().hex
        )
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response

    @application.exception_handler(HTTPException)
    async def handle_http_error(request: Request, error: HTTPException):
        message = error.detail if isinstance(error.detail, str) else "Request failed"
        return JSONResponse(
            status_code=error.status_code,
            headers=error.headers,
            content={
                "error": {"code": "http_error", "message": message},
                "detail": error.detail,
                "requestId": getattr(request.state, "request_id", ""),
            },
        )

    @application.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request,
        error: RequestValidationError,
    ):
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "validation_error",
                    "message": "Request validation failed",
                },
                "detail": "Request validation failed",
                "requestId": getattr(request.state, "request_id", ""),
            },
        )

    return application


__all__ = ["create_app"]
