"""Deleting a project removes every row and model file it owns, and nothing else."""

from pathlib import Path

from sqlalchemy import func, select

from app.cli import main
from app.core.config import get_settings
from app.db import models
from app.ml.modeling import train_project
from app.services.demo import create_demo_project
from app.services.projects import delete_project

PROJECT_TABLES = [
    models.Module,
    models.Contributor,
    models.Commit,
    models.Task,
    models.ModelRun,
    models.RejectedRecord,
    models.ProjectMember,
    models.Alert,
]


def count(db, table, project_id=None):
    query = select(func.count()).select_from(table)
    if project_id is not None:
        query = query.where(table.project_id == project_id)
    return db.scalar(query)


def test_delete_project_removes_its_data_and_model_files_only(
    db_session, make_user, tmp_path, monkeypatch
):
    monkeypatch.setattr(get_settings(), "data_models_dir", tmp_path)
    make_user()
    gone = create_demo_project(db_session, name="Gone", task_count=200, grant_access_to_all=True)
    kept = create_demo_project(db_session, name="Kept", task_count=60)
    db_session.commit()
    train_project(db_session, gone["id"])
    artifact = Path(db_session.scalar(select(models.ModelRun.artifact_path)))
    assert artifact.exists()
    kept_counts = {t: count(db_session, t, kept["id"]) for t in PROJECT_TABLES}

    project = db_session.get(models.Project, gone["id"])
    result = delete_project(db_session, project)
    db_session.commit()

    assert result["model_files_removed"] == 1
    assert not artifact.exists()
    assert db_session.get(models.Project, gone["id"]) is None
    for table in PROJECT_TABLES:
        assert count(db_session, table, gone["id"]) == 0, table.__name__
        assert count(db_session, table, kept["id"]) == kept_counts[table], table.__name__
    assert count(db_session, models.Prediction) == 0
    assert count(db_session, models.CommitFile) == db_session.scalar(
        select(func.count())
        .select_from(models.CommitFile)
        .join(models.Commit)
        .where(models.Commit.project_id == kept["id"])
    )


def test_cli_requires_the_name_twice(db_session, monkeypatch, capsys):
    monkeypatch.setattr("app.cli.SessionLocal", lambda: _NoClose(db_session))
    create_demo_project(db_session, name="Keep me", task_count=40)
    db_session.commit()

    assert main(["delete-project", "--name", "Keep me", "--confirm", "keep me"]) == 1
    assert "Not deleted" in capsys.readouterr().out
    assert db_session.scalar(select(models.Project).where(models.Project.name == "Keep me"))

    assert main(["delete-project", "--name", "Keep me", "--confirm", "Keep me"]) == 0
    assert db_session.scalar(select(models.Project).where(models.Project.name == "Keep me")) is None
    entry = db_session.scalar(
        select(models.AuditLog).where(models.AuditLog.action == "project_deleted")
    )
    assert entry.details["name"] == "Keep me"


class _NoClose:
    """Use the test session as a context manager without closing it."""

    def __init__(self, session):
        self.session = session

    def __enter__(self):
        return self.session

    def __exit__(self, *exc):
        return False
