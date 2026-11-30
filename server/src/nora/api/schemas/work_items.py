from datetime import date

from pydantic import BaseModel


class DevelopmentReviewRequest(BaseModel):
    run_date: date | None = None


class WorkItemStatusResponse(BaseModel):
    id: str
    kind: str
    status: str
    priority: int
    attempts: int
    max_attempts: int
    available_at: float
    created_at: float
    cancel_requested: bool


class WorkItemCountsResponse(BaseModel):
    counts: dict[str, int]


class ApprovalDecision(BaseModel):
    approved: bool
