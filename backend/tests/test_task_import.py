"""The CSV task connector: Jira-style exports, validation, upserts and the admin route."""

from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app.db.models import Module, Project, RejectedRecord, Task
from app.ingestion.task_import import TaskFileError, parse_datetime, read_tasks
from app.services.tasks import import_tasks

from .conftest import GOOD_PASSWORD

JIRA_EXPORT = """Issue key,Summary,Issue Type,Status,Component/s,Original Estimate,Time Spent,Created,Resolved,Assignee
ORA-1,Fix login redirect,Bug,Done,web,28800,36000,01/Nov/26 09:00 AM,03/Nov/26 05:00 PM,Somebody Real
ORA-2,Add export button,Story,In Progress,core,14400,3600,20/Nov/26 10:30 AM,,Somebody Real
ORA-3,Nothing known,Task,Done,core,,,2026-11-02,,Somebody Real
ORA-4,Unknown area,Task,Open,payments,3600,,2026-11-05,,Somebody Real
"""


@pytest.fixture()
def project(db_session):
    project = Project(name="Real", source_type="git")
    db_session.add(project)
    db_session.flush()
    db_session.add_all([Module(project_id=project.id, name=n) for n in ("core", "web")])
    db_session.commit()
    return project


def test_jira_columns_seconds_and_dates_are_understood():
    rows, errors = read_tasks(JIRA_EXPORT, now=datetime(2026, 12, 7, tzinfo=UTC))
    first = next(row for row in rows if row.key == "ORA-1")
    assert first.task_type == "bug" and first.status == "done"
    assert first.estimate_hours == 8 and first.logged_hours == 10
    assert first.opened_at == datetime(2026, 11, 1, 9, 0, tzinfo=UTC)
    second = next(row for row in rows if row.key == "ORA-2")
    assert second.status == "open" and second.closed_at is None
    assert {e.key: e.reason for e in errors} == {"ORA-3": "Done task has no resolved date"}


def test_assignee_names_are_never_stored(db_session, project):
    import_tasks(db_session, project.id, JIRA_EXPORT)
    db_session.commit()
    stored = " ".join(
        f"{t.title} {t.task_type} {t.status}" for t in db_session.scalars(select(Task))
    )
    assert "Somebody" not in stored


def test_unknown_modules_and_bad_rows_are_recorded(db_session, project):
    result = import_tasks(db_session, project.id, JIRA_EXPORT)
    db_session.commit()
    assert result["created"] == 2
    assert result["rejected_reasons"] == {
        "Done task has no resolved date": 1,
        "Unknown module": 1,
    }
    reasons = {r.reason for r in db_session.scalars(select(RejectedRecord))}
    assert "Unknown module" in reasons


def test_reimport_updates_existing_tasks(db_session, project):
    import_tasks(db_session, project.id, JIRA_EXPORT)
    db_session.commit()
    newer = JIRA_EXPORT.replace(
        "ORA-2,Add export button,Story,In Progress,core,14400,3600,20/Nov/26 10:30 AM,,",
        "ORA-2,Add export button,Story,Done,core,14400,18000,20/Nov/26 10:30 AM,25/Nov/26 10:30 AM,",
    )
    result = import_tasks(db_session, project.id, newer)
    db_session.commit()
    assert result["created"] == 0 and result["updated"] == 2
    task = db_session.scalar(select(Task).where(Task.external_key == "ORA-2"))
    assert task.status == "done" and float(task.logged_hours) == 5.0 and task.is_demo is False


def test_file_paths_map_to_their_module(db_session, project):
    csv = "key,title,status,module,opened_at\nX-1,t,open,core/models/a.py,2026-11-01\n"
    result = import_tasks(db_session, project.id, csv)
    assert result["created"] == 1


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("", "header"),
        ("key,title\nA,b\n", "Missing required column(s): status, opened_at."),
    ],
)
def test_unusable_files_are_refused(text, message):
    with pytest.raises(TaskFileError, match=message.split("(")[0]):
        read_tasks(text)


def test_dates_with_offsets_are_stored_in_utc():
    assert parse_datetime("2026-11-01T10:00:00+05:45") == datetime(2026, 11, 1, 4, 15, tzinfo=UTC)


def test_admin_route_imports_and_refuses_demo_projects(client, make_user, project, db_session):
    make_user("admin@example.com", "admin")
    token = client.post(
        "/auth/login", json={"email": "admin@example.com", "password": GOOD_PASSWORD}
    ).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    ok = client.post(
        f"/admin/projects/{project.id}/tasks/import", headers=headers, json={"csv": JIRA_EXPORT}
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["created"] == 2
    bad = client.post(
        f"/admin/projects/{project.id}/tasks/import", headers=headers, json={"csv": "a,b\n1,2\n"}
    )
    assert bad.status_code == 400
    demo = Project(name="Demo", source_type="demo")
    db_session.add(demo)
    db_session.commit()
    refused = client.post(
        f"/admin/projects/{demo.id}/tasks/import", headers=headers, json={"csv": JIRA_EXPORT}
    )
    assert refused.status_code == 400
