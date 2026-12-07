"""Access defaults, new endpoints and the time-zone fix."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.timeutils import utcnow
from app.db.models import AuditLog, RefreshToken
from app.ingestion.git_import import iter_commits
from app.services.maintenance import purge_expired

from .conftest import GOOD_PASSWORD
from .test_git_import import git


def headers_for(client, email):
    token = client.post("/auth/login", json={"email": email, "password": GOOD_PASSWORD}).json()
    return {"Authorization": f"Bearer {token['access_token']}"}


@pytest.fixture()
def people(client, make_user, tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "data_models_dir", tmp_path)
    make_user("admin@example.com", "admin")
    make_user("pm@example.com", "project_manager")
    return {
        "admin": headers_for(client, "admin@example.com"),
        "pm": headers_for(client, "pm@example.com"),
    }


def make_demo(client, admin, **extra):
    r = client.post(
        "/admin/demo-project", headers=admin, json={"name": "Demo", "task_count": 60, **extra}
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_new_projects_are_private_until_access_is_granted(client, people):
    created = make_demo(client, people["admin"])
    assert created["members_granted"] == 0
    assert client.get("/projects", headers=people["pm"]).json() == []
    pid = created["id"]
    assert client.get(f"/projects/{pid}/overview", headers=people["pm"]).status_code == 404


def test_granting_access_to_all_is_explicit(client, people):
    created = make_demo(client, people["admin"], grant_access_to_all=True)
    assert created["members_granted"] == 1
    assert [p["id"] for p in client.get("/projects", headers=people["pm"]).json()] == [
        created["id"]
    ]


def test_overview_trend_task_detail_and_meta(client, people):
    pid = make_demo(client, people["admin"])["id"]
    admin = people["admin"]
    overview = client.get(f"/projects/{pid}/overview", headers=admin).json()
    assert overview["has_demo_tasks"] is True and overview["model"] is None
    assert len(overview["top_tasks"]) <= 5
    trend = client.get(f"/projects/{pid}/modules/trend?months=6", headers=admin).json()
    assert len(trend["periods"]) == 6
    assert all(len(row["scores"]) == 6 for row in trend["modules"])
    task = overview["top_tasks"][0]
    detail = client.get(f"/projects/{pid}/tasks/{task['id']}", headers=admin)
    assert detail.status_code == 200 and detail.json()["key"] == task["key"]
    meta = client.get("/meta").json()
    assert meta["risk_policy"]["high_level"] == 60


def test_leaver_result_names_the_next_knowledge_holder(client, people):
    pid = make_demo(client, people["admin"])["id"]
    result = client.post(
        f"/projects/{pid}/simulate-leaver",
        headers=people["admin"],
        json={"contributor_code": "D001"},
    ).json()
    assert any(item["next_holder"] for item in result["modules_affected"])
    bad = client.post(
        f"/projects/{pid}/simulate-leaver",
        headers=people["admin"],
        json={"contributor_code": "<script>"},
    )
    assert bad.status_code == 422


def test_overview_reports_model_age_after_training(client, people):
    pid = make_demo(client, people["admin"])["id"]
    assert client.post(f"/admin/train?project_id={pid}", headers=people["admin"]).status_code == 200
    model = client.get(f"/projects/{pid}/overview", headers=people["admin"]).json()["model"]
    assert model["age_days"] == 0 and model["stale"] is False
    evaluation = client.get(f"/models/evaluation?project_id={pid}", headers=people["admin"]).json()
    assert evaluation["trained"] is True and evaluation["rules"] is not None


def test_admin_can_change_a_role_and_unknown_projects_give_404(client, people):
    users = client.get("/admin/users", headers=people["admin"]).json()
    pm = next(u for u in users if u["role"] == "project_manager")
    changed = client.patch(
        f"/admin/users/{pm['id']}", headers=people["admin"], json={"role": "team_lead"}
    )
    assert changed.status_code == 200 and changed.json()["role"] == "team_lead"
    missing = "00000000-0000-0000-0000-000000000000"
    assert (
        client.get(f"/admin/projects/{missing}/rejected", headers=people["admin"]).status_code
        == 404
    )


def test_csp_allows_no_inline_styles_or_scripts(client):
    policy = client.get("/health").headers["Content-Security-Policy"]
    assert "unsafe-inline" not in policy


def test_commits_in_a_local_time_zone_are_stored_in_utc(tmp_path):
    repo = tmp_path / "r"
    repo.mkdir()
    git(repo, "init", "-q")
    (repo / "a.py").write_text("x")
    git(repo, "add", ".")
    stamp = "2026-12-01T10:00:00+05:45"
    git(
        repo,
        "-c", "user.name=A", "-c", "user.email=a@x.example",
        "commit", "-q", "-m", "c",
        env={"GIT_AUTHOR_DATE": stamp, "GIT_COMMITTER_DATE": stamp},
    )  # fmt: skip
    (item,) = iter_commits(repo, since=datetime(2026, 11, 1, tzinfo=UTC))
    assert item["committed_at"] == datetime(2026, 12, 1, 4, 15, tzinfo=UTC)
    assert item["committed_at"].utcoffset() == timedelta(0)


def test_purge_removes_expired_tokens_and_old_audit_entries(db_session, make_user):
    user = make_user()
    old = utcnow() - timedelta(days=400)
    db_session.add_all(
        [
            RefreshToken(user_id=user.id, token_hash="a" * 64, expires_at=old),
            RefreshToken(
                user_id=user.id, token_hash="b" * 64, expires_at=utcnow() + timedelta(days=1)
            ),
            AuditLog(action="old", created_at=old),
            AuditLog(action="new"),
        ]
    )
    db_session.commit()
    result = purge_expired(db_session)
    assert result == {"refresh_tokens_deleted": 1, "audit_entries_deleted": 1}
    assert [a.action for a in db_session.scalars(select(AuditLog))] == ["new"]
