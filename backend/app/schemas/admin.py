"""Shapes of the administrator requests and responses."""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.core.roles import ROLE_PATTERN

EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


class UserCreate(BaseModel):
    email: str = Field(min_length=5, max_length=254, pattern=EMAIL_PATTERN)
    full_name: str = Field(min_length=2, max_length=120)
    role: str = Field(pattern=ROLE_PATTERN)
    password: str = Field(min_length=12, max_length=256)


class UserUpdate(BaseModel):
    is_active: bool | None = None
    role: str | None = Field(default=None, pattern=ROLE_PATTERN)


class AdminUserOut(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str
    role: str
    is_active: bool
    last_login_at: datetime | None = None


class MemberOut(AdminUserOut):
    assigned: bool


class ProjectMembersUpdate(BaseModel):
    emails: list[str] = Field(max_length=500)


class MembersSaved(BaseModel):
    assigned_count: int


class SettingsUpdate(BaseModel):
    """Change one or both settings; omitted ones keep their value."""

    alert_threshold: int | None = Field(default=None, ge=30, le=95)
    capacity_hours_per_day: float | None = Field(default=None, ge=1, le=12)


# Older name, kept so existing imports keep working.
ThresholdUpdate = SettingsUpdate


class SettingsOut(BaseModel):
    alert_threshold: int
    capacity_hours_per_day: float
    alert_recipient: str
    mailbox_url: str


class AccessChoice(BaseModel):
    grant_access_to_all: bool = Field(
        default=False,
        description=(
            "Give every active project manager and team lead access. Off by default: "
            "access is denied until an administrator grants it."
        ),
    )


class DemoProjectRequest(AccessChoice):
    name: str = Field(default="Django Demo", min_length=2, max_length=120)
    task_count: int = Field(default=400, ge=30, le=1000)


class GitImportRequest(AccessChoice):
    name: str = Field(min_length=2, max_length=120)
    repo_path: str = Field(min_length=1, max_length=500)
    months: int = Field(default=36, ge=1, le=60)


class ProjectCreated(BaseModel):
    id: uuid.UUID
    name: str
    source_type: str
    module_count: int
    task_count: int | None = None
    members_granted: int = 0


class GitImportResult(BaseModel):
    id: uuid.UUID
    name: str
    commits_imported: int
    modules_found: int
    contributors_pseudonymized: int
    rejected_records: int
    rejected_reasons: dict[str, int]
    truncated: bool
    data_label: str
    members_granted: int = 0


class TaskImportRequest(BaseModel):
    csv: str = Field(min_length=1, max_length=8_000_000, description="CSV text, UTF-8.")


class TaskImportResult(BaseModel):
    created: int
    updated: int
    rejected: int
    rejected_reasons: dict[str, int]
    rejected_examples: list[dict[str, str]]


class RejectedSummary(BaseModel):
    total: int
    reasons: dict[str, int]


class TrainResult(BaseModel):
    model_config = {"extra": "allow"}

    model_run_id: uuid.UUID
    sample_count: int
    training_count: int
    purged_count: int
    model: dict[str, Any]
    baseline: dict[str, Any]


class AlertCheckResult(BaseModel):
    threshold: int
    new_alerts: int
    emails_sent: int
    failed_projects: int
    mailbox_url: str


class AlertOut(BaseModel):
    id: uuid.UUID
    project: str
    task_key: str
    title: str
    risk_score: float
    sent_at: datetime


class AuditEntry(BaseModel):
    id: int
    at: datetime
    action: str
    user: str | None
    ip: str | None
    details: dict[str, Any] | None
