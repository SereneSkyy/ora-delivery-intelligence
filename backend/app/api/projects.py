"""Project and analysis endpoints used by the dashboard.

Every route checks that the signed-in user may see the project (administrators see all;
everyone else only the projects they were given). A project someone may not see answers
404, so its existence is not revealed.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.analytics.knowledge_risk import simulate_leaver
from app.analytics.task_risk import evaluate_tasks
from app.api.deps import get_current_user
from app.core.ratelimit import client_ip
from app.core.risk_policy import HIGH_LEVEL
from app.core.roles import Role
from app.core.timeutils import as_utc
from app.db.models import Module, Prediction, Project, ProjectMember, Task, User
from app.db.session import get_db
from app.schemas.projects import (
    ContributorStat,
    Evaluation,
    LeaverRequest,
    LeaverResult,
    ModuleRisk,
    ModuleTrend,
    Overview,
    PersonLoad,
    ProjectSummary,
    TaskRisk,
)
from app.services.audit import write_audit
from app.services.risk import (
    assess_open_tasks,
    assess_tasks,
    latest_model_run,
    load_project_risk,
    model_status,
    module_trend,
    run_decision,
)

router = APIRouter(tags=["projects"])


def project_for_user(db: Session, project_id: uuid.UUID, user: User) -> Project:
    """The project, if this user may see it; otherwise 404 (never 403, to avoid leaking)."""
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(404, "Project not found.")
    if user.role != Role.ADMIN and db.get(ProjectMember, (project.id, user.id)) is None:
        raise HTTPException(404, "Project not found.")
    return project


def _visible_projects(user: User):
    query = select(Project).order_by(Project.name)
    if user.role != Role.ADMIN:
        query = query.join(ProjectMember).where(ProjectMember.user_id == user.id)
    return query


def _task_out(item: dict) -> dict:
    task: Task = item["task"]
    return {
        **{k: v for k, v in item.items() if k != "task"},
        "id": task.id,
        "key": task.external_key,
        "title": task.title,
        "status": task.status,
        "task_type": task.task_type,
        "estimate_hours": None if task.estimate_hours is None else float(task.estimate_hours),
        "logged_hours": None if task.logged_hours is None else float(task.logged_hours),
        "due_at": as_utc(task.due_at) if task.due_at else None,
        "remaining_estimate_hours": None
        if task.remaining_hours is None
        else float(task.remaining_hours),
    }


LATE = ("likely late", "overdue")


def _is_late(item: dict) -> bool:
    return bool(item.get("schedule")) and item["schedule"]["status"] in LATE


@router.get("/projects", response_model=list[ProjectSummary])
def list_projects(db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> list:
    projects = db.scalars(_visible_projects(user)).all()
    counts = dict(
        db.execute(
            select(Module.project_id, func.count(Module.id))
            .where(Module.project_id.in_([p.id for p in projects]))
            .group_by(Module.project_id)
        ).all()
    )
    return [
        {
            "id": project.id,
            "name": project.name,
            "description": project.description,
            "source_type": project.source_type,
            "module_count": counts.get(project.id, 0),
        }
        for project in projects
    ]


@router.get("/projects/{project_id}/overview", response_model=Overview)
def project_overview(
    project_id: uuid.UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)
) -> dict:
    project = project_for_user(db, project_id, user)
    context = load_project_risk(db, project.id)
    assessed = assess_open_tasks(db, project.id, context=context)
    run = latest_model_run(db, project.id)
    prediction_count = (
        db.scalar(select(func.count(Prediction.id)).where(Prediction.model_run_id == run.id))
        if run
        else 0
    )
    has_demo_tasks = bool(
        db.scalar(select(Task.id).where(Task.project_id == project.id, Task.is_demo).limit(1))
    )
    has_real_tasks = bool(
        db.scalar(select(Task.id).where(Task.project_id == project.id, ~Task.is_demo).limit(1))
    )
    if project.source_type == "demo":
        label = "Synthetic demonstration data"
    elif has_real_tasks:
        label = "Git history metadata and imported tasks"
    else:
        label = "Git history metadata"
    ranked_tasks = sorted(assessed, key=lambda item: item["probability"], reverse=True)
    return {
        "project": {
            "id": project.id,
            "name": project.name,
            "source_type": project.source_type,
            "description": project.description,
        },
        "summary": {
            "module_count": len(context.modules),
            # A hotspot is concentrated knowledge in a module that carries real work.
            "high_risk_modules": sum(m["priority"] >= HIGH_LEVEL for m in context.modules),
            "open_tasks": len(assessed),
            "at_risk_tasks": sum(item["risk_level"] == "high" for item in assessed),
            "review_tasks": sum(item["risk_level"] == "medium" for item in assessed),
            "likely_late_tasks": sum(_is_late(item) for item in assessed),
            "model_predictions": prediction_count or 0,
        },
        "top_modules": sorted(context.modules, key=lambda m: m["priority"], reverse=True)[:6],
        "key_people": [p for p in context.people if p["busy_modules_led"]][:5],
        "top_tasks": [_task_out(item) for item in ranked_tasks[:5]],
        "data_label": label,
        "has_demo_tasks": has_demo_tasks,
        "model": model_status(db, run),
    }


@router.get("/projects/{project_id}/modules", response_model=list[ModuleRisk])
def list_modules(
    project_id: uuid.UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)
) -> list[dict]:
    project_for_user(db, project_id, user)
    return load_project_risk(db, project_id).modules


@router.get("/projects/{project_id}/modules/trend", response_model=ModuleTrend)
def module_risk_trend(
    project_id: uuid.UUID,
    months: int = Query(default=12, ge=3, le=36),
    limit: int = Query(default=15, ge=1, le=50),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    """Module risk at the end of each month: the data behind the heat map."""
    project_for_user(db, project_id, user)
    return module_trend(load_project_risk(db, project_id), months=months, limit=limit)


@router.get("/projects/{project_id}/people", response_model=list[PersonLoad])
def key_person_load(
    project_id: uuid.UUID,
    limit: int = Query(default=20, ge=1, le=200),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[dict]:
    """How much of the project depends on each contributor code, most-depended-on first."""
    project_for_user(db, project_id, user)
    return load_project_risk(db, project_id).people[:limit]


@router.get("/projects/{project_id}/contributors", response_model=list[ContributorStat])
def list_contributors(
    project_id: uuid.UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)
) -> list[dict]:
    """Contributor codes ranked by how many modules they lead (codes only, never names)."""
    project_for_user(db, project_id, user)
    stats: dict[str, dict] = {}
    for module in load_project_risk(db, project_id).modules:
        for rank, code in enumerate(module["holders"]):
            entry = stats.setdefault(code, {"code": code, "modules_led": 0, "modules": 0})
            entry["modules"] += 1
            entry["modules_led"] += int(rank == 0)
    ranked = sorted(stats.values(), key=lambda e: (-e["modules_led"], -e["modules"], e["code"]))
    return ranked[:200]


@router.post("/projects/{project_id}/simulate-leaver", response_model=LeaverResult)
def leaver_simulation(
    project_id: uuid.UUID,
    body: LeaverRequest,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    """What happens to each module if one contributor's knowledge is no longer available."""
    project_for_user(db, project_id, user)
    code = body.contributor_code
    results = []
    for module in load_project_risk(db, project_id).modules:
        if code in module["shares"]:
            simulation = simulate_leaver(
                module["shares"], code, commit_count=module["commit_count"]
            )
            holders = simulation["after"]["holders"]
            results.append(
                {
                    "module": module["name"],
                    **simulation,
                    "next_holder": holders[0] if holders else None,
                }
            )
    if not results:
        raise HTTPException(404, "Contributor code was not found in this project.")
    results.sort(key=lambda item: item["risk_change"], reverse=True)
    write_audit(
        db,
        action="leaver_simulated",
        user_id=user.id,
        ip=client_ip(request),
        target_type="project",
        target_id=str(project_id),
        details={"contributor": code, "modules": len(results)},
    )
    db.commit()
    return {
        "contributor": code,
        "modules_affected": results,
        "summary": {
            "orphaned_modules": sum(item["orphaned"] for item in results),
            "single_holder_modules": sum(item["single_holder_after"] for item in results),
            "modules_affected": len(results),
        },
    }


@router.get("/projects/{project_id}/tasks/at-risk", response_model=list[TaskRisk])
def at_risk_tasks(
    project_id: uuid.UUID,
    include_low: bool = False,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[dict]:
    """Open tasks at medium or high risk (or all open tasks with ``include_low``)."""
    project_for_user(db, project_id, user)
    result = [
        _task_out(item)
        for item in assess_open_tasks(db, project_id)
        if include_low or item["risk_level"] in ("medium", "high") or _is_late(item)
    ]
    return sorted(result, key=lambda row: row["probability"], reverse=True)


@router.get("/projects/{project_id}/tasks/{task_id}", response_model=TaskRisk)
def task_detail(
    project_id: uuid.UUID,
    task_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    """One task with its score, reasons and baseline (open or completed)."""
    project_for_user(db, project_id, user)
    task = db.scalar(select(Task).where(Task.id == task_id, Task.project_id == project_id))
    if task is None:
        raise HTTPException(404, "Task not found.")
    context = load_project_risk(db, project_id)
    # Completed tasks are explained with the rule set: a model prediction is only stored
    # for work that was still open when the model was trained.
    run = latest_model_run(db, project_id) if task.status != "done" else None
    return _task_out(assess_tasks(db, context, [task], run=run)[0])


# Older clients used this path; it returns the same data as task_detail.
@router.get(
    "/projects/{project_id}/tasks/{task_id}/explanation",
    response_model=TaskRisk,
    include_in_schema=False,
)
def task_explanation(
    project_id: uuid.UUID,
    task_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    return task_detail(project_id, task_id, db, user)


@router.get("/models/evaluation", response_model=Evaluation)
def model_evaluation(
    project_id: uuid.UUID | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    """The latest trained model's holdout results, or the rule score's results if no model
    has been trained."""
    if project_id is not None:
        project_for_user(db, project_id, user)
        run = latest_model_run(db, project_id)
        if run is not None:
            return {
                **run.metrics,
                "trained": True,
                "model_run_id": run.id,
                "training_cutoff": run.training_cutoff,
                "trained_at": as_utc(run.trained_at),
                "decision": run_decision(run),
                "note": (
                    "These results use a chronological holdout. Earlier completed tasks trained "
                    "the models; later tasks were reserved for evaluation."
                ),
            }
        projects = [db.get(Project, project_id)]
    else:
        projects = list(db.scalars(_visible_projects(user)).all())
    rows: list[tuple[Task, float]] = []
    for project in projects:
        if project is None:
            continue
        scores = load_project_risk(db, project.id).scores
        done = db.scalars(
            select(Task).where(Task.project_id == project.id, Task.status == "done")
        ).all()
        rows.extend((task, scores.get(task.module_id, 0.0)) for task in done)
    return {**evaluate_tasks(rows), "trained": False, "model_run_id": None}


__all__ = ["project_for_user", "router"]
