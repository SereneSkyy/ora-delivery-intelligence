"""Shapes of the project, module, task and model responses (the API contract)."""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

RiskLevel = Literal["low", "medium", "high"]
Evidence = Literal["none", "limited", "ok"]


class ProjectSummary(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None
    source_type: str
    module_count: int


class RiskResult(BaseModel):
    bus_factor: int
    risk_score: float
    shares: dict[str, float]
    holders: list[str]
    orphaned: bool
    evidence: Evidence


class ModuleRisk(RiskResult):
    id: uuid.UUID
    name: str
    commit_count: int
    recent_commits: int
    days_since_other_contributor: int | None
    summary: str
    work_share: float = Field(description="Share (0..1) of the project's recent work.")
    work_level: Literal["none", "minor", "below average", "above average"]
    priority: float = Field(description="Knowledge risk weighted by the module's work (0..100).")
    lead_modules_led: int
    lead_work_share: float


class PersonLoad(BaseModel):
    """How much of the project depends on one contributor code. A team planning signal for
    spreading knowledge, never a performance rating."""

    code: str
    work_share: float
    modules_led: int
    busy_modules_led: int
    sole_expert_busy_modules: int
    modules: list[str] = Field(description="Busy modules where this code is the only expert.")
    key_person: bool


class ModelStatus(BaseModel):
    model_run_id: uuid.UUID
    trained_at: datetime
    age_days: int
    tasks_finished_since: int
    stale: bool
    in_use: bool = Field(description="False when the model lost to the rules or the baseline.")
    decision_reason: str


class OverviewCounts(BaseModel):
    module_count: int
    high_risk_modules: int
    open_tasks: int
    at_risk_tasks: int
    review_tasks: int
    likely_late_tasks: int = 0
    model_predictions: int


class ProjectInfo(BaseModel):
    id: uuid.UUID
    name: str
    source_type: str
    description: str | None


class Overview(BaseModel):
    project: ProjectInfo
    summary: OverviewCounts
    top_modules: list[ModuleRisk]
    key_people: list[PersonLoad]
    top_tasks: list["TaskRisk"]
    data_label: str
    has_demo_tasks: bool
    model: ModelStatus | None


class TrendRow(BaseModel):
    module: str
    current: float
    scores: list[float | None]


class ModuleTrend(BaseModel):
    periods: list[str]
    modules: list[TrendRow]
    hidden_modules: int


class ContributorStat(BaseModel):
    code: str
    modules_led: int
    modules: int


class LeaverRequest(BaseModel):
    contributor_code: str = Field(min_length=2, max_length=12, pattern=r"^[A-Za-z0-9_-]+$")


class LeaverModule(BaseModel):
    module: str
    contributor: str
    before: RiskResult
    after: RiskResult
    risk_change: float
    orphaned: bool
    single_holder_after: bool
    next_holder: str | None = Field(
        default=None, description="Who would hold the most knowledge afterwards (handover lead)."
    )


class LeaverSummary(BaseModel):
    orphaned_modules: int
    single_holder_modules: int
    modules_affected: int


class LeaverResult(BaseModel):
    contributor: str
    modules_affected: list[LeaverModule]
    summary: LeaverSummary


class Expert(BaseModel):
    code: str
    share: float


class TaskSchedule(BaseModel):
    """Remaining work against the calendar, and who could help (see analytics/schedule.py)."""

    remaining_hours: float | None
    remaining_basis: str
    budget_used_pct: int | None
    due_at: datetime | None
    working_days_left: int | None
    hours_available: float | None
    capacity_hours_per_day: float
    status: Literal["no due date", "unknown", "overdue", "likely late", "tight", "on track"]
    extra_people: int
    experts: list[Expert]
    ramp_up: Literal["none known", "low", "high"]
    warnings: list[str]
    advice: str


class TaskRisk(BaseModel):
    id: uuid.UUID
    key: str
    title: str
    status: str
    task_type: str
    module: str
    estimate_hours: float | None
    logged_hours: float | None
    probability: float
    risk_level: RiskLevel
    reasons: list[str]
    baseline_probability: float
    predicted_effort_hours: float | None
    source: Literal["model", "rules"]
    model_run_id: uuid.UUID | None
    scored_at: datetime | None = None
    is_demo: bool
    due_at: datetime | None = None
    remaining_estimate_hours: float | None = None
    schedule: TaskSchedule | None = None


class Evaluation(BaseModel):
    """Model or rule-score evaluation. Metric blocks are open-ended so new measures can be
    added without breaking older clients."""

    trained: bool
    model_run_id: uuid.UUID | None
    sample_count: int
    model: dict[str, Any]
    baseline: dict[str, Any]
    rules: dict[str, Any] | None = None
    note: str
    training_count: int | None = None
    purged_count: int | None = None
    training_cutoff: datetime | None = None
    trained_at: datetime | None = None
    feature_importance: list[dict[str, Any]] | None = None
    rolling_origin: dict[str, Any] | None = None
    model_card: dict[str, Any] | None = None
    evaluation_method: str | None = None
    decision: dict[str, Any] | None = None


class Meta(BaseModel):
    app: str
    version: str
    environment: str
    risk_policy: dict[str, float | int]


Overview.model_rebuild()
