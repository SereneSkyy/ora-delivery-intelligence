"""One place that turns stored data into the numbers the dashboard, alerts and models share.

Every caller goes through these functions, so a task can never be "high risk" on the screen
and fine in an e-mail. A request builds one ``ProjectRisk`` (the commit history is read from
the database once) and reuses it for module scores, task scores and explanations.
"""

import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.analytics.knowledge_risk import module_risk, plain_language_summary
from app.analytics.schedule import task_schedule
from app.analytics.task_risk import rule_effort_hours, score_task
from app.core.risk_policy import (
    KEY_PERSON_SOLE_MODULES,
    KEY_PERSON_WORK_SHARE,
    MINOR_WORK_WEIGHT,
    MODEL_STALE_DAYS,
    PRIORITY_FLOOR,
    level_for,
    model_decision,
)
from app.core.timeutils import as_utc
from app.db.models import Commit, CommitFile, Contributor, ModelRun, Module, Prediction, Task
from app.services.app_settings import current_capacity

HALF_LIFE_DAYS = 365.0  # activity loses half its weight every year
RECENT_WINDOW_DAYS = 90

# (commit id, contributor code, committed at) for one module
History = list[tuple[uuid.UUID, str, datetime]]
# Histories by module id (tasks may have no module, so lookups accept None)
Histories = dict[uuid.UUID | None, History]


def decay(age_days: float) -> float:
    return 0.5 ** (max(0.0, age_days) / HALF_LIFE_DAYS)


def module_histories(db: Session, project_id: uuid.UUID) -> Histories:
    """Every distinct (commit, module) pair. A commit counts once per module, however many
    files it changed there, so one large commit cannot dominate a module."""
    rows = db.execute(
        select(CommitFile.module_id, Commit.id, Contributor.code, Commit.committed_at)
        .join(Commit, Commit.id == CommitFile.commit_id)
        .join(Contributor, Contributor.id == Commit.contributor_id)
        .where(Commit.project_id == project_id, CommitFile.module_id.is_not(None))
        .distinct()
    ).all()
    histories: Histories = defaultdict(list)
    for module_id, commit_id, code, committed_at in rows:
        histories[module_id].append((commit_id, code, as_utc(committed_at)))
    return histories


def weighted_contributions(history: History, *, as_of: datetime) -> dict[str, float]:
    """Recency-weighted activity per contributor code, using only commits up to ``as_of``."""
    contributions: dict[str, float] = defaultdict(float)
    for _, code, when in history:
        if when <= as_of:
            contributions[code] += decay((as_of - when).total_seconds() / 86400)
    return dict(contributions)


def risk_as_of(history: History, when: datetime) -> dict:
    """Module risk using only commits made up to ``when``. Training features, the synthetic
    data generator and the live dashboard all use this one definition."""
    contributions = weighted_contributions(history, as_of=when)
    commit_count = len({commit_id for commit_id, _, made_at in history if made_at <= when})
    return module_risk(contributions, commit_count=commit_count)


def _days_since_other(history: History, risk: dict, now: datetime) -> int | None:
    """Days since anyone other than the lead changed the module (or since it began, if
    nobody else ever has)."""
    if not risk["holders"]:
        return None
    lead = risk["holders"][0]
    past = [when for _, _, when in history if when <= now]
    others = [when for _, code, when in history if code != lead and when <= now]
    if others:
        return (now - max(others)).days
    return (now - min(past)).days if past else None


def _module_row(module: Module, history: History, now: datetime) -> dict:
    risk = risk_as_of(history, now)
    recent = sum(1 for _, _, when in history if 0 <= (now - when).days < RECENT_WINDOW_DAYS)
    days_since_other = _days_since_other(history, risk, now)
    return {
        "id": module.id,
        "name": module.name,
        **risk,
        "commit_count": len({commit_id for commit_id, _, when in history if when <= now}),
        "recent_commits": recent,
        "days_since_other_contributor": days_since_other,
        "summary": plain_language_summary(
            risk, days_since_other=days_since_other, recent_commits=recent
        ),
    }


@dataclass
class ProjectRisk:
    """Everything needed to score one project, computed once per request."""

    project_id: uuid.UUID
    as_of: datetime
    histories: Histories
    modules: list[dict]
    module_names: dict[uuid.UUID | None, str] = field(default_factory=dict)
    people: list[dict] = field(default_factory=list)

    @property
    def scores(self) -> dict[uuid.UUID | None, float]:
        return {item["id"]: item["risk_score"] for item in self.modules}


def load_project_risk(
    db: Session, project_id: uuid.UUID, *, as_of: datetime | None = None
) -> ProjectRisk:
    now = as_of or datetime.now(UTC)
    modules = db.scalars(
        select(Module).where(Module.project_id == project_id).order_by(Module.name)
    ).all()
    histories = module_histories(db, project_id)
    rows = [_module_row(module, histories.get(module.id, []), now) for module in modules]
    contributions = {
        module.id: weighted_contributions(histories.get(module.id, []), as_of=now)
        for module in modules
    }
    people = add_workload(rows, contributions)
    return ProjectRisk(
        project_id=project_id,
        as_of=now,
        histories=histories,
        modules=rows,
        module_names={module.id: module.name for module in modules},
        people=people,
    )


# ---------------------------------------------------------------------- workload
def add_workload(rows: list[dict], contributions: dict) -> list[dict]:
    """Weigh knowledge risk by how much work each module carries, and measure each
    contributor's load. Adds fields to ``rows`` in place; returns people, busiest first.

    Concentration alone is not a problem: one person owning a small, quiet module is normal.
    It matters when the module carries real work, and more so when its lead is also the main
    expert for other busy modules.
    """
    activity = {row["id"]: sum(contributions.get(row["id"], {}).values()) for row in rows}
    total = sum(activity.values())
    active = [row for row in rows if activity[row["id"]] > 0]
    average = total / len(active) if active else 0.0

    per_person: dict[str, float] = defaultdict(float)
    for module_contributions in contributions.values():
        for code, value in module_contributions.items():
            per_person[code] += value

    for row in rows:
        work = activity[row["id"]]
        row["work_share"] = round(work / total, 4) if total else 0.0
        weight = min(1.0, work / average) if average else 0.0
        row["work_level"] = work_level(weight, work)
        row["priority"] = round(
            row["risk_score"] * (PRIORITY_FLOOR + (1 - PRIORITY_FLOOR) * weight), 1
        )
        row["_weight"] = weight

    people: dict[str, dict] = {}
    for code, value in per_person.items():
        people[code] = {
            "code": code,
            "work_share": round(value / total, 4) if total else 0.0,
            "modules_led": 0,
            "busy_modules_led": 0,
            "sole_expert_busy_modules": 0,
            "modules": [],
        }
    for row in rows:
        if not row["holders"]:
            continue
        lead = people.get(row["holders"][0])
        if lead is None:
            continue
        lead["modules_led"] += 1
        busy = row["_weight"] >= 1.0
        lead["busy_modules_led"] += int(busy)
        if busy and row["bus_factor"] == 1 and row["evidence"] == "ok":
            lead["sole_expert_busy_modules"] += 1
            lead["modules"].append(row["name"])
    for person in people.values():
        person["key_person"] = (
            person["sole_expert_busy_modules"] >= KEY_PERSON_SOLE_MODULES
            or person["work_share"] >= KEY_PERSON_WORK_SHARE
        )
    for row in rows:
        lead = people.get(row["holders"][0]) if row["holders"] else None
        row["lead_modules_led"] = lead["modules_led"] if lead else 0
        row["lead_work_share"] = lead["work_share"] if lead else 0.0
        row["summary"] = _with_workload(row)
        del row["_weight"]
    return sorted(
        people.values(),
        key=lambda p: (-p["sole_expert_busy_modules"], -p["work_share"], -p["modules_led"]),
    )


def work_level(weight: float, work: float) -> str:
    if work <= 0:
        return "none"
    if weight >= 1.0:
        return "above average"
    return "below average" if weight >= MINOR_WORK_WEIGHT else "minor"


def _with_workload(row: dict) -> str:
    text = row["summary"]
    share = round(100 * row["work_share"])
    if row["work_level"] == "above average":
        text += f" It carries about {max(share, 1)}% of the project's recent work."
    elif row["work_level"] == "minor":
        text += " It is a small part of the project's work, so this matters less."
    if row["lead_modules_led"] > 1 and row["bus_factor"] == 1:
        text += f" Its lead also leads {row['lead_modules_led'] - 1} other module(s)."
    return text


def module_snapshot(db: Session, project_id: uuid.UUID, *, as_of: datetime | None = None) -> list:
    """Risk, holders and a plain-language sentence for every module of a project."""
    return load_project_risk(db, project_id, as_of=as_of).modules


def module_risk_scores(db: Session, project_id: uuid.UUID) -> dict[uuid.UUID | None, float]:
    return load_project_risk(db, project_id).scores


def module_trend(context: ProjectRisk, *, months: int = 12, limit: int = 15) -> dict:
    """Module risk at the end of each of the last ``months`` months, for the heat map.

    Shows the ``limit`` modules with the highest current priority; the rest are counted.
    """
    end = context.as_of
    points = [end - timedelta(days=30 * offset) for offset in range(months - 1, -1, -1)]
    ranked = sorted(context.modules, key=lambda item: item["priority"], reverse=True)
    shown = [item for item in ranked if item["commit_count"]][:limit]
    rows = []
    for item in shown:
        history = context.histories.get(item["id"], [])
        cells = []
        for point in points:
            risk = risk_as_of(history, point)
            cells.append(None if risk["evidence"] == "none" else risk["risk_score"])
        rows.append({"module": item["name"], "current": item["risk_score"], "scores": cells})
    return {
        "periods": [point.strftime("%Y-%m") for point in points],
        "modules": rows,
        "hidden_modules": max(0, len(context.modules) - len(shown)),
    }


# ---------------------------------------------------------------------- models and tasks
def latest_model_run(db: Session, project_id: uuid.UUID) -> ModelRun | None:
    return db.scalar(
        select(ModelRun)
        .where(ModelRun.project_id == project_id)
        .order_by(ModelRun.trained_at.desc())
        .limit(1)
    )


def model_status(db: Session, run: ModelRun | None) -> dict | None:
    """How old the latest model is and how many tasks finished since it was trained."""
    if run is None:
        return None
    trained_at = as_utc(run.trained_at)
    finished_since = db.scalar(
        select(func.count(Task.id)).where(
            Task.project_id == run.project_id,
            Task.status == "done",
            Task.closed_at > trained_at,
        )
    )
    age_days = max(0, (datetime.now(UTC) - trained_at).days)
    decision = run_decision(run)
    return {
        "model_run_id": run.id,
        "trained_at": trained_at,
        "age_days": age_days,
        "tasks_finished_since": finished_since or 0,
        "stale": age_days > MODEL_STALE_DAYS,
        "in_use": decision["use_model"],
        "decision_reason": decision["reason"],
    }


def run_decision(run: ModelRun) -> dict:
    """Whether this run's model may score tasks (stored at training; derived for older runs)."""
    return run.metrics.get("decision") or model_decision(run.metrics)


def _model_scores(
    db: Session, context: ProjectRisk, run: ModelRun, tasks: Sequence[Task]
) -> dict[uuid.UUID, dict]:
    """Stored predictions from the run, plus live scores for tasks opened after training."""
    stored = {
        row.task_id: {
            "probability": float(row.overrun_probability),
            "predicted_effort_hours": float(row.predicted_effort_hours),
            "reasons": row.reasons,
            "scored_at": row.created_at,
        }
        for row in db.scalars(
            select(Prediction).where(
                Prediction.model_run_id == run.id,
                Prediction.task_id.in_([task.id for task in tasks]),
            )
        )
    }
    missing = [task for task in tasks if task.id not in stored]
    if missing:
        from app.ml.scoring import load_bundle, predict_tasks

        bundle = load_bundle(run)
        if bundle is not None:
            live = predict_tasks(bundle, missing, context.histories, as_of=context.as_of)
            for task, result in zip(missing, live, strict=True):
                stored[task.id] = {**result, "scored_at": context.as_of}
    return stored


def _float(value) -> float | None:
    return None if value is None else float(value)


def assess_tasks(
    db: Session, context: ProjectRisk, tasks: Sequence[Task], *, run: ModelRun | None = None
) -> list[dict]:
    """Score tasks with the trained model when it earned its place on held-out tasks
    (see ``risk_policy.model_decision``); otherwise with the transparent rule set."""
    scores = context.scores
    if run is not None and not run_decision(run)["use_model"]:
        run = None
    model_scores = _model_scores(db, context, run, tasks) if run is not None and tasks else {}
    modules_by_id = {row["id"]: row for row in context.modules}
    capacity = current_capacity(db)
    assessed = []
    for task in tasks:
        result = score_task(task, scores.get(task.module_id, 0.0))
        result.update(
            source="rules",
            predicted_effort_hours=round(
                rule_effort_hours(task.estimate_hours, result["probability"]), 1
            )
            if task.estimate_hours
            else None,
            model_run_id=None,
        )
        trained = model_scores.get(task.id)
        if trained is not None and run is not None:
            result.update(
                probability=trained["probability"],
                predicted_effort_hours=trained["predicted_effort_hours"],
                reasons=trained["reasons"],
                risk_level=level_for(trained["probability"]),
                model_run_id=run.id,
                scored_at=trained["scored_at"],
                source="model",
            )
        if task.status != "done":
            module_row = modules_by_id.get(task.module_id) or {}
            result["schedule"] = task_schedule(
                estimate=_float(task.estimate_hours),
                logged=_float(task.logged_hours),
                predicted_effort=result["predicted_effort_hours"],
                remaining_estimate=_float(task.remaining_hours),
                due_at=as_utc(task.due_at) if task.due_at else None,
                now=context.as_of,
                capacity_hours_per_day=capacity,
                module=module_row.get("name"),
                holders=module_row.get("holders", []),
                shares=module_row.get("shares", {}),
                bus_factor=module_row.get("bus_factor", 0),
            )
        assessed.append(
            {
                "task": task,
                "module": context.module_names.get(task.module_id, "Unassigned"),
                **result,
            }
        )
    return assessed


def assess_open_tasks(
    db: Session, project_id: uuid.UUID, *, context: ProjectRisk | None = None
) -> list[dict]:
    """Score every open task. The dashboard list, the overview count and the alerts all
    call this."""
    context = context or load_project_risk(db, project_id)
    tasks = db.scalars(
        select(Task)
        .where(Task.project_id == project_id, Task.status != "done")
        .order_by(Task.opened_at)
    ).all()
    return assess_tasks(db, context, tasks, run=latest_model_run(db, project_id))
