from datetime import datetime

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    message: str
    session_id: str | None = Field(default=None, max_length=128)


class ChatFeedbackRequest(BaseModel):
    turn_id: int = Field(alias="turnId", ge=1)
    session_id: str = Field(alias="sessionId", min_length=1, max_length=128)
    rating: str = Field(pattern=r"^(up|down)$")
    note: str = Field(default="", max_length=1000)


class AIProviderSettingsRequest(BaseModel):
    enabled_claude_models: list[str] = Field(
        alias="enabledClaudeModels",
        max_length=20,
    )
    gemini_enabled: bool = Field(alias="geminiEnabled")
    gemini_model_ids: list[str] = Field(
        default_factory=list,
        alias="geminiEnabledModelIds",
        max_length=20,
    )
    gemini_model_id: str | None = Field(
        default=None,
        alias="geminiModelId",
        max_length=200,
    )
    # None: mevcut kural korunur; {}: kurallar temizlenir.
    routing: dict | None = None
    escalate_on_signal: bool | None = Field(default=None, alias="escalateOnSignal")
    escalation_model: str | None = Field(default=None, alias="escalationModel", max_length=200)


class ClaspDeployRequest(BaseModel):
    approved: bool


class GmailReviewReplyRequest(BaseModel):
    subject: str = Field(min_length=1, max_length=255)
    body: str = Field(min_length=1, max_length=6000)


class ManualMaintenanceRequest(BaseModel):
    enabled: bool
    message: str | None = Field(default=None, max_length=500)


class ScheduledMaintenanceRequest(BaseModel):
    starts_at: datetime
    ends_at: datetime
    message: str | None = Field(default=None, max_length=500)


class OperationalModeRequest(BaseModel):
    mode: str = Field(min_length=1, max_length=20)
    enabled: bool


class AdminPlanRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    rationale: str = Field(min_length=1, max_length=1000)
    bounded_scope: str = Field(min_length=1, max_length=3000)
    acceptance_criteria: list[str] = Field(min_length=1, max_length=10)


class AdminRegressionDecisionRequest(BaseModel):
    candidate_id: str = Field(pattern=r"^[0-9a-f]{12}$")
    action: str = Field(pattern=r"^(add|ignore)$")
    expect: list[str] = Field(default_factory=list, max_length=10)
    forbid: list[str] = Field(default_factory=list, max_length=10)


class AdminIdeaRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=4000)


class AdminSheetRequest(BaseModel):
    spreadsheet_id: str = Field(min_length=20, max_length=128)
    description: str = Field(default="", max_length=2000)
    business_unit: str = Field(default="", max_length=120)
    owner_name: str = Field(default="", max_length=120)
    owner_email: str = Field(default="", max_length=320)


class AdminSheetInfoRequest(BaseModel):
    description: str = Field(min_length=1, max_length=2000)
    business_unit: str = Field(default="", max_length=120)
    owner_name: str = Field(default="", max_length=120)
    owner_email: str = Field(default="", max_length=320)


class AdminContactEntry(BaseModel):
    display_name: str = Field(default="", max_length=120)
    email: str = Field(min_length=1, max_length=320)
    title: str | None = Field(default=None, max_length=120)
    department: str | None = Field(default=None, max_length=120)
    work_areas: list[str] | None = Field(default=None, max_length=20)
    is_temporary: bool | None = None


class AdminContactImportRequest(BaseModel):
    contacts: list[AdminContactEntry] = Field(min_length=1, max_length=100)


class AdminCapabilityRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    domain: str = Field(min_length=1, max_length=100)
    instructions: str = Field(min_length=1, max_length=4000)


class DirectiveUpdateRequest(BaseModel):
    content: str


class AdminHintEditRequest(BaseModel):
    text: str = Field(min_length=1, max_length=600)


class AdminHintRequest(BaseModel):
    spreadsheet_id: str = Field(alias="spreadsheetId", max_length=128)
    text: str = Field(min_length=1, max_length=600)
    tab: str | None = Field(default=None, max_length=100)
    review_after_days: int | None = Field(default=None, alias="reviewAfterDays", ge=1, le=3650)


class AdminReportCheckRequest(BaseModel):
    id: str = Field(min_length=3, max_length=61)
    title: str = Field(min_length=1, max_length=120)
    description: str = Field(min_length=1, max_length=600)
    action: str = Field(min_length=1, max_length=40)
    params: dict
    rule: dict
    interests: list[str] = Field(default_factory=list, max_length=10)
    exclude_projects: list[str] = Field(default_factory=list, alias="excludeProjects", max_length=20)
    severity: str = Field(default="medium", max_length=10)

    model_config = {"populate_by_name": True}


class AdminReportCheckFlagsRequest(BaseModel):
    enabled: bool | None = None
    notify_contacts: bool | None = Field(default=None, alias="notifyContacts")

    model_config = {"populate_by_name": True}
