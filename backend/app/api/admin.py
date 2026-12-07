"""Administrator tools for users, project access, data, models, settings and alerts.

Every route requires the administrator role, and every change is written to the audit log.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import require_roles
from app.core.config import get_settings
from app.core.ratelimit import RateLimiter, client_ip
from app.core.roles import Role
from app.core.security import hash_password
from app.core.timeutils import utcnow
from app.db.models import (
    Alert,
    AuditLog,
    Project,
    ProjectMember,
    RefreshToken,
    RejectedRecord,
    Task,
    User,
)
from app.db.session import get_db
from app.ingestion.git_import import GitImportError
from app.ingestion.task_import import TaskFileError
from app.ml.modeling import train_project
from app.schemas.admin import (
    AdminUserOut,
    AlertCheckResult,
    AlertOut,
    AuditEntry,
    DemoProjectRequest,
    GitImportRequest,
    GitImportResult,
    MemberOut,
    MembersSaved,
    ProjectCreated,
    ProjectMembersUpdate,
    RejectedSummary,
    SettingsOut,
    SettingsUpdate,
    TaskImportRequest,
    TaskImportResult,
    TrainResult,
    UserCreate,
    UserUpdate,
)
from app.services.alerts import AlertDeliveryError, check_and_send_alerts
from app.services.app_settings import current_capacity, current_threshold, save_setting
from app.services.audit import write_audit
from app.services.demo import create_demo_project
from app.services.importer import import_git_project
from app.services.projects import RepoPathError, resolve_repo_path
from app.services.tasks import import_tasks

router = APIRouter(prefix="/admin", tags=["admin"])
admin_user = require_roles(Role.ADMIN)
settings = get_settings()
training_limiter = RateLimiter(max_calls=10, window_seconds=3600)
import_limiter = RateLimiter(max_calls=20, window_seconds=3600)


def _project_or_404(db: Session, project_id: uuid.UUID) -> Project:
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(404, "Project not found.")
    return project


def _name_is_free(db: Session, name: str) -> str:
    name = name.strip()
    if db.scalar(select(Project.id).where(Project.name == name)):
        raise HTTPException(409, "A project with that name already exists.")
    return name


@router.get("/ping")
def ping(user: User = Depends(admin_user)) -> dict[str, str]:
    return {"message": "Administrator access confirmed.", "user": user.full_name}


# ------------------------------------------------------------------ users and access
@router.get("/users", response_model=list[AdminUserOut])
def users(db: Session = Depends(get_db), _: User = Depends(admin_user)) -> list[User]:
    return list(db.scalars(select(User).order_by(User.created_at, User.email)))


@router.post("/users", status_code=201, response_model=AdminUserOut)
def create_user(
    body: UserCreate,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(admin_user),
) -> User:
    email = body.email.strip().lower()
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(409, "A user with that e-mail already exists.")
    user = User(
        email=email,
        full_name=body.full_name.strip(),
        role=body.role,
        password_hash=hash_password(body.password),
    )
    db.add(user)
    db.flush()
    write_audit(
        db,
        action="user_created",
        user_id=actor.id,
        ip=client_ip(request),
        target_type="user",
        target_id=str(user.id),
        details={"role": body.role},
    )
    db.commit()
    return user


@router.patch("/users/{user_id}", response_model=AdminUserOut)
def update_user(
    user_id: uuid.UUID,
    body: UserUpdate,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(admin_user),
) -> User:
    """Enable/disable an account or change its role. Every change is audited."""
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(404, "User not found.")
    losing_admin = user.role == Role.ADMIN and (
        body.is_active is False or (body.role is not None and body.role != Role.ADMIN)
    )
    if losing_admin:
        other_admins = db.scalar(
            select(func.count(User.id)).where(
                User.role == Role.ADMIN, User.is_active, User.id != user.id
            )
        )
        if not other_admins:
            raise HTTPException(409, "At least one active administrator must remain.")
    changes: dict = {}
    if body.is_active is not None and body.is_active != user.is_active:
        user.is_active = body.is_active
        changes["is_active"] = body.is_active
        if not body.is_active:  # end every session of a disabled account
            for token in db.scalars(
                select(RefreshToken).where(
                    RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None)
                )
            ):
                token.revoked_at = utcnow()
    if body.role is not None and body.role != user.role:
        user.role = body.role
        changes["role"] = body.role
        if body.role == Role.ADMIN:  # administrators see everything; drop stale memberships
            db.execute(delete(ProjectMember).where(ProjectMember.user_id == user.id))
    if changes:
        write_audit(
            db,
            action="user_updated",
            user_id=actor.id,
            ip=client_ip(request),
            target_type="user",
            target_id=str(user.id),
            details=changes,
        )
        db.commit()
    return user


@router.get("/projects/{project_id}/members", response_model=list[MemberOut])
def project_members(
    project_id: uuid.UUID, db: Session = Depends(get_db), _: User = Depends(admin_user)
) -> list[dict]:
    _project_or_404(db, project_id)
    assigned = set(
        db.scalars(select(ProjectMember.user_id).where(ProjectMember.project_id == project_id))
    )
    people = db.scalars(select(User).where(User.role != Role.ADMIN).order_by(User.email))
    return [
        {
            **AdminUserOut.model_validate(p, from_attributes=True).model_dump(),
            "assigned": p.id in assigned,
        }
        for p in people
    ]


@router.put("/projects/{project_id}/members", response_model=MembersSaved)
def update_project_members(
    project_id: uuid.UUID,
    body: ProjectMembersUpdate,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(admin_user),
) -> dict:
    _project_or_404(db, project_id)
    emails = {email.strip().lower() for email in body.emails}
    people = db.scalars(select(User).where(User.email.in_(emails), User.role != Role.ADMIN)).all()
    if {person.email for person in people} != emails:
        raise HTTPException(
            400, "One or more selected accounts do not exist or cannot be assigned."
        )
    db.execute(delete(ProjectMember).where(ProjectMember.project_id == project_id))
    db.add_all(ProjectMember(project_id=project_id, user_id=person.id) for person in people)
    write_audit(
        db,
        action="project_members_updated",
        user_id=actor.id,
        ip=client_ip(request),
        target_type="project",
        target_id=str(project_id),
        details={"member_count": len(people)},
    )
    db.commit()
    return {"assigned_count": len(people)}


# ------------------------------------------------------------------ settings
@router.get("/settings", response_model=SettingsOut)
def get_admin_settings(_: User = Depends(admin_user), db: Session = Depends(get_db)) -> dict:
    return {
        "alert_threshold": current_threshold(db),
        "capacity_hours_per_day": current_capacity(db),
        "alert_recipient": settings.alert_recipient,
        "mailbox_url": settings.mailbox_url,
    }


@router.put("/settings", response_model=SettingsUpdate)
def update_admin_settings(
    body: SettingsUpdate,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(admin_user),
) -> dict:
    changed = body.model_dump(exclude_none=True)
    if not changed:
        raise HTTPException(422, "Send at least one setting to change.")
    for key, value in changed.items():
        save_setting(db, key, value)
    write_audit(
        db,
        action="settings_updated",
        user_id=actor.id,
        ip=client_ip(request),
        details=changed,
    )
    db.commit()
    return {
        "alert_threshold": current_threshold(db),
        "capacity_hours_per_day": current_capacity(db),
    }


# ------------------------------------------------------------------ data
@router.post("/demo-project", status_code=201, response_model=ProjectCreated)
def create_demo(
    body: DemoProjectRequest,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(admin_user),
) -> dict:
    name = _name_is_free(db, body.name)
    result = create_demo_project(
        db, name=name, task_count=body.task_count, grant_access_to_all=body.grant_access_to_all
    )
    write_audit(
        db,
        action="demo_project_created",
        user_id=actor.id,
        ip=client_ip(request),
        target_type="project",
        target_id=str(result["id"]),
        details={"task_count": body.task_count, "members_granted": result["members_granted"]},
    )
    db.commit()
    return result


@router.post("/ingest", status_code=201, response_model=GitImportResult)
def import_git_repository(
    body: GitImportRequest,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(admin_user),
) -> dict:
    import_limiter.check(str(actor.id))
    try:
        repo = resolve_repo_path(body.repo_path)
    except RepoPathError as exc:
        raise HTTPException(400, str(exc)) from exc
    name = _name_is_free(db, body.name)
    try:
        result = import_git_project(
            db,
            name=name,
            repo=repo,
            months=body.months,
            pseudonym_key=settings.pseudonym_key,
            grant_access_to_all=body.grant_access_to_all,
        )
        write_audit(
            db,
            action="git_imported",
            user_id=actor.id,
            ip=client_ip(request),
            target_type="project",
            target_id=str(result["id"]),
            details={
                "commits": result["commits_imported"],
                "rejected": result["rejected_records"],
                "members_granted": result["members_granted"],
            },
        )
        db.commit()
    except GitImportError as exc:
        db.rollback()
        raise HTTPException(400, str(exc)) from exc
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "The import conflicted with existing data.") from exc
    return result


@router.post("/projects/{project_id}/tasks/import", response_model=TaskImportResult)
def import_project_tasks(
    project_id: uuid.UUID,
    body: TaskImportRequest,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(admin_user),
) -> dict:
    """Create or update tasks from a CSV export (for example from Jira). Re-uploading a newer
    export updates statuses, hours and dates of tasks with the same key."""
    project = _project_or_404(db, project_id)
    if project.source_type == "demo":
        raise HTTPException(400, "Real tasks cannot be mixed into a demonstration project.")
    import_limiter.check(str(actor.id))
    try:
        result = import_tasks(db, project_id, body.csv)
    except TaskFileError as exc:
        db.rollback()
        raise HTTPException(400, str(exc)) from exc
    write_audit(
        db,
        action="tasks_imported",
        user_id=actor.id,
        ip=client_ip(request),
        target_type="project",
        target_id=str(project_id),
        details={k: result[k] for k in ("created", "updated", "rejected")},
    )
    db.commit()
    return result


@router.get("/projects/{project_id}/rejected", response_model=RejectedSummary)
def rejected_summary(
    project_id: uuid.UUID, db: Session = Depends(get_db), _: User = Depends(admin_user)
) -> dict:
    _project_or_404(db, project_id)
    rows = db.execute(
        select(RejectedRecord.reason, func.count())
        .where(RejectedRecord.project_id == project_id)
        .group_by(RejectedRecord.reason)
    ).all()
    return {"total": sum(count for _, count in rows), "reasons": dict(rows)}


@router.post("/train", response_model=TrainResult)
def train_models(
    project_id: uuid.UUID,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(admin_user),
) -> dict:
    _project_or_404(db, project_id)
    training_limiter.check(str(actor.id))
    try:
        result = train_project(db, project_id)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    write_audit(
        db,
        action="models_trained",
        user_id=actor.id,
        ip=client_ip(request),
        target_type="project",
        target_id=str(project_id),
        details={"test_rows": result["sample_count"], "model_run_id": str(result["model_run_id"])},
    )
    db.commit()
    return result


# ------------------------------------------------------------------ alerts and audit
@router.post("/alerts/check", response_model=AlertCheckResult)
def check_alerts(
    request: Request, db: Session = Depends(get_db), actor: User = Depends(admin_user)
) -> dict:
    try:
        result = check_and_send_alerts(db)
    except AlertDeliveryError as exc:
        db.rollback()
        raise HTTPException(503, str(exc)) from exc
    write_audit(
        db, action="alerts_checked", user_id=actor.id, ip=client_ip(request), details=result
    )
    db.commit()
    return {**result, "mailbox_url": settings.mailbox_url}


@router.get("/alerts", response_model=list[AlertOut])
def list_alerts(
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    _: User = Depends(admin_user),
) -> list[dict]:
    rows = db.execute(
        select(Alert, Project.name, Task.external_key, Task.title)
        .join(Project, Alert.project_id == Project.id)
        .join(Task, Alert.task_id == Task.id)
        .order_by(Alert.sent_at.desc())
        .limit(limit)
    ).all()
    return [
        {
            "id": alert.id,
            "project": project_name,
            "task_key": key,
            "title": title,
            "risk_score": float(alert.risk_score),
            "sent_at": alert.sent_at,
        }
        for alert, project_name, key, title in rows
    ]


@router.get("/audit", response_model=list[AuditEntry])
def audit_log(
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    _: User = Depends(admin_user),
) -> list[dict]:
    """Recent security and administration events (newest first)."""
    rows = db.execute(
        select(AuditLog, User.email)
        .join(User, AuditLog.user_id == User.id, isouter=True)
        .order_by(AuditLog.id.desc())
        .limit(limit)
    ).all()
    return [
        {
            "id": entry.id,
            "at": entry.created_at,
            "action": entry.action,
            "user": email,
            "ip": entry.ip_address,
            "details": entry.details,
        }
        for entry, email in rows
    ]
