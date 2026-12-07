"""Small helpers shared by the API and the command line."""

import uuid
from pathlib import Path

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.roles import Role
from app.db.models import (
    Alert,
    Commit,
    CommitFile,
    Contributor,
    ModelRun,
    Module,
    Prediction,
    Project,
    ProjectMember,
    RejectedRecord,
    Task,
    User,
)


class RepoPathError(ValueError):
    """The requested repository folder is not allowed."""


def grant_all_members(db: Session, project_id: uuid.UUID) -> int:
    """Give every active project manager and team lead access to a project.

    Access is denied by default; this runs only when an administrator explicitly asks for it
    (``grant_access_to_all``). Administrators can always see every project.
    """
    people = db.scalars(select(User).where(User.role != Role.ADMIN, User.is_active)).all()
    existing = set(
        db.scalars(select(ProjectMember.user_id).where(ProjectMember.project_id == project_id))
    )
    added = 0
    for person in people:
        if person.id not in existing:
            db.add(ProjectMember(project_id=project_id, user_id=person.id))
            added += 1
    return added


# Kept for older scripts; same behaviour as grant_all_members.
assign_all_members = grant_all_members


def delete_project(db: Session, project: Project) -> dict:
    """Permanently delete a project, all of its data and its model files.

    Rows are removed child-first, so this does not depend on the database enforcing cascades
    (SQLite does not by default). The caller writes the audit entry and commits.
    """
    from app.ml.scoring import forget_bundle

    pid = project.id
    runs = db.scalars(select(ModelRun).where(ModelRun.project_id == pid)).all()
    files_removed = 0
    models_dir = get_settings().models_dir
    for run in runs:
        forget_bundle(run.id)
        path = Path(run.artifact_path)
        # Only ever delete files inside the models folder.
        if path.resolve().parent == models_dir and path.exists():
            path.unlink()
            files_removed += 1
    run_ids = select(ModelRun.id).where(ModelRun.project_id == pid)
    task_ids = select(Task.id).where(Task.project_id == pid)
    commit_ids = select(Commit.id).where(Commit.project_id == pid)
    counts = {
        "tasks": db.scalar(select(func.count()).select_from(Task).where(Task.project_id == pid)),
        "commits": db.scalar(
            select(func.count()).select_from(Commit).where(Commit.project_id == pid)
        ),
    }
    for statement in (
        delete(Prediction).where(Prediction.model_run_id.in_(run_ids)),
        delete(Prediction).where(Prediction.task_id.in_(task_ids)),
        delete(ModelRun).where(ModelRun.project_id == pid),
        delete(Alert).where(Alert.project_id == pid),
        delete(Task).where(Task.project_id == pid),
        delete(CommitFile).where(CommitFile.commit_id.in_(commit_ids)),
        delete(Commit).where(Commit.project_id == pid),
        delete(Contributor).where(Contributor.project_id == pid),
        delete(Module).where(Module.project_id == pid),
        delete(RejectedRecord).where(RejectedRecord.project_id == pid),
        delete(ProjectMember).where(ProjectMember.project_id == pid),
        delete(Project).where(Project.id == pid),
    ):
        db.execute(statement)
    return {**counts, "model_files_removed": files_removed}


def resolve_repo_path(requested: str) -> Path:
    """Turn a user-supplied folder name into a path inside ``data/repos`` or refuse it."""
    root = get_settings().repo_data_dir
    candidate = Path(requested).expanduser()
    repo = (candidate if candidate.is_absolute() else root / candidate).resolve()
    if root not in repo.parents:
        raise RepoPathError("Repository must be inside the local data/repos folder.")
    return repo
