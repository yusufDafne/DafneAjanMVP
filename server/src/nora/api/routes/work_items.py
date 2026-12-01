from datetime import date

from fastapi import APIRouter, Depends, HTTPException, status

from nora.api.dependencies import require_admin
from nora.api.schemas.work_items import (
    ApprovalDecision,
    DevelopmentReviewRequest,
    WorkItemCountsResponse,
    WorkItemStatusResponse,
)
from nora.platform.queue.work_queue import WorkItem, WorkQueue


router = APIRouter(
    prefix="/admin/work-items",
    tags=["admin-work-items"],
    dependencies=[Depends(require_admin)],
)
queue = WorkQueue()


def _status_response(item: WorkItem) -> WorkItemStatusResponse:
    return WorkItemStatusResponse(
        id=item.id,
        kind=item.kind,
        status=item.status,
        priority=item.priority,
        attempts=item.attempts,
        max_attempts=item.max_attempts,
        available_at=item.available_at,
        created_at=item.created_at,
        cancel_requested=item.cancel_requested,
        result=item.result,
    )


@router.get("/status", response_model=WorkItemCountsResponse)
async def work_item_status() -> WorkItemCountsResponse:
    return WorkItemCountsResponse(counts=queue.status_counts())


@router.post(
    "/development-review",
    response_model=WorkItemStatusResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def enqueue_development_review(
    request: DevelopmentReviewRequest,
) -> WorkItemStatusResponse:
    run_date = request.run_date or date.today()
    item = queue.enqueue(
        "development_review",
        {"run_date": run_date.isoformat()},
        priority=5,
        max_attempts=2,
        idempotency_key=f"development-review:{run_date.isoformat()}",
    )
    return _status_response(item)


@router.get("/{item_id}", response_model=WorkItemStatusResponse)
async def get_work_item(item_id: str) -> WorkItemStatusResponse:
    item = queue.get(item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Work item not found")
    return _status_response(item)


@router.post("/{item_id}/approval", response_model=WorkItemStatusResponse)
async def decide_work_item_approval(
    item_id: str,
    decision: ApprovalDecision,
) -> WorkItemStatusResponse:
    if not queue.approve(item_id, decision.approved):
        raise HTTPException(
            status_code=409,
            detail="Work item is not waiting for approval",
        )
    item = queue.get(item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Work item not found")
    return _status_response(item)


@router.delete("/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def cancel_work_item(item_id: str) -> None:
    if not queue.cancel(item_id):
        raise HTTPException(status_code=409, detail="Work item cannot be cancelled")
