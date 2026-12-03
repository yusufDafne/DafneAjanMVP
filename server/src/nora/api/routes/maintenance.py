from fastapi import APIRouter, Depends, HTTPException

from nora.api.dependencies import get_services, require_admin
from nora.api.schemas.requests import (
    ManualMaintenanceRequest,
    OperationalModeRequest,
    ScheduledMaintenanceRequest,
)
from nora.api.services import AppServices


router = APIRouter()


@router.get("/maintenance/status")
async def public_maintenance_status(
    services: AppServices = Depends(get_services),
):
    status = services.maintenance_store.status()
    return {"active": status["active"], "message": status["message"]}


@router.get("/maintenance", dependencies=[Depends(require_admin)])
async def maintenance_status(services: AppServices = Depends(get_services)):
    return services.maintenance_store.status()


@router.put("/maintenance/manual", dependencies=[Depends(require_admin)])
async def set_manual_maintenance(
    request: ManualMaintenanceRequest,
    services: AppServices = Depends(get_services),
):
    try:
        status = services.maintenance_store.set_manual(
            request.enabled,
            request.message,
        )
        if request.enabled:
            status["activatedAdminFeedbackCount"] = (
                services.agent.capability_store
                .activate_admin_feedback_proposals()
            )
        services.morning_mail_worker.notify_schedule_changed()
        return status
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.put("/maintenance/mode", dependencies=[Depends(require_admin)])
async def set_operational_mode(
    request: OperationalModeRequest,
    services: AppServices = Depends(get_services),
):
    try:
        return services.maintenance_store.set_mode(
            request.mode,
            request.enabled,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.post(
    "/maintenance/windows",
    dependencies=[Depends(require_admin)],
    status_code=201,
)
async def schedule_maintenance(
    request: ScheduledMaintenanceRequest,
    services: AppServices = Depends(get_services),
):
    try:
        status = services.maintenance_store.add_window(
            request.starts_at,
            request.ends_at,
            request.message,
        )
        services.morning_mail_worker.notify_schedule_changed()
        return status
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.delete(
    "/maintenance/windows/{window_id}",
    dependencies=[Depends(require_admin)],
)
async def cancel_maintenance_window(
    window_id: str,
    services: AppServices = Depends(get_services),
):
    if not services.maintenance_store.cancel_window(window_id):
        raise HTTPException(status_code=404, detail="Maintenance window not found")
    services.morning_mail_worker.notify_schedule_changed()
    return services.maintenance_store.status()
