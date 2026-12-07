"""Access control per role, and proof that no real names reach any API response."""

import json

import pytest

from app.core.config import get_settings

from .conftest import GOOD_PASSWORD
from .test_git_import import commit, git


def token_for(client, email):
    r = client.post("/auth/login", json={"email": email, "password": GOOD_PASSWORD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture()
def world(client, make_user, tmp_path, monkeypatch):
    repos = tmp_path / "repos"
    repo = repos / "demo"
    repo.mkdir(parents=True)
    git(repo, "init", "-q")
    for i in range(6):
        commit(repo, "Zebulon Quimby", "zebulon.quimby@secret-corp.example", [f"core/a{i}.py"])
    commit(repo, "Yara Xu", "yara.xu@secret-corp.example", ["core/b.py", "web/x.py"])
    commit(repo, "Yara Xu", "yara.xu@secret-corp.example", ["core/c.py"])
    monkeypatch.setattr(get_settings(), "data_repos_dir", repos)
    make_user("admin@example.com", "admin")
    make_user("pm@example.com", "project_manager")
    make_user("lead@example.com", "team_lead")
    admin = token_for(client, "admin@example.com")
    imported = client.post(
        "/admin/ingest",
        headers=admin,
        json={"name": "Real", "repo_path": "demo", "months": 1, "grant_access_to_all": True},
    )
    assert imported.status_code == 201, imported.text
    return {"admin": admin, "pid": imported.json()["id"], "import": imported.json()}


def test_git_import_through_the_api_finds_modules_and_people(world):
    result = world["import"]
    assert result["commits_imported"] == 8
    assert result["contributors_pseudonymized"] == 2
    assert result["modules_found"] == 2  # core, web


def test_no_real_names_or_emails_appear_in_any_response(client, world):
    headers = world["admin"]
    pid = world["pid"]
    responses = [world["import"]]
    for path in (
        "/projects",
        f"/projects/{pid}/overview",
        f"/projects/{pid}/modules",
        f"/projects/{pid}/contributors",
        f"/projects/{pid}/tasks/at-risk",
        "/admin/audit",
        f"/admin/projects/{pid}/rejected",
        "/models/evaluation?project_id=" + pid,
    ):
        r = client.get(path, headers=headers)
        assert r.status_code == 200, (path, r.text)
        responses.append(r.json())
    code = client.get(f"/projects/{pid}/contributors", headers=headers).json()[0]["code"]
    sim = client.post(
        f"/projects/{pid}/simulate-leaver", headers=headers, json={"contributor_code": code}
    )
    responses.append(sim.json())
    blob = json.dumps(responses, default=str).lower()
    for secret in ("zebulon", "quimby", "yara", "secret-corp"):
        assert secret not in blob


def test_leaver_simulation_flags_orphaned_module(client, world):
    headers, pid = world["admin"], world["pid"]
    codes = [c["code"] for c in client.get(f"/projects/{pid}/contributors", headers=headers).json()]
    reports = []
    for code in codes:
        r = client.post(
            f"/projects/{pid}/simulate-leaver", headers=headers, json={"contributor_code": code}
        ).json()
        reports.append(r)
    # "web" was only ever touched by one person, so removing that person orphans it.
    assert any(r["summary"]["orphaned_modules"] >= 1 for r in reports)
    for r in reports:
        for item in r["modules_affected"]:
            if item["orphaned"]:
                assert item["after"]["risk_score"] == 100.0
                assert item["risk_change"] > 0


ENDPOINTS = [
    ("get", "/admin/users", {"admin"}),
    ("get", "/admin/audit", {"admin"}),
    ("get", "/admin/settings", {"admin"}),
    ("post", "/admin/alerts/check", {"admin"}),
]


@pytest.mark.parametrize(("method", "path", "allowed"), ENDPOINTS)
def test_admin_endpoints_by_role(client, world, method, path, allowed):
    roles = {"admin": world["admin"], "project_manager": None, "team_lead": None}
    roles["project_manager"] = token_for(client, "pm@example.com")
    roles["team_lead"] = token_for(client, "lead@example.com")
    for role, headers in roles.items():
        r = getattr(client, method)(path, headers=headers)
        if role in allowed:
            assert r.status_code in (200, 503), (role, r.text)
        else:
            assert r.status_code == 403
    assert getattr(client, method)(path).status_code == 401


def test_team_lead_sees_only_assigned_projects(client, world):
    lead = token_for(client, "lead@example.com")
    pid = world["pid"]
    assert client.get(f"/projects/{pid}/modules", headers=lead).status_code == 200
    client.put(f"/admin/projects/{pid}/members", headers=world["admin"], json={"emails": []})
    assert client.get(f"/projects/{pid}/modules", headers=lead).status_code == 404
    assert client.get("/projects", headers=lead).json() == []


def test_last_administrator_cannot_be_disabled_and_disabled_users_cannot_sign_in(client, world):
    users = client.get("/admin/users", headers=world["admin"]).json()
    admin_id = next(u["id"] for u in users if u["role"] == "admin")
    lead_id = next(u["id"] for u in users if u["role"] == "team_lead")
    blocked = client.patch(
        f"/admin/users/{admin_id}", headers=world["admin"], json={"is_active": False}
    )
    assert blocked.status_code == 409
    ok = client.patch(f"/admin/users/{lead_id}", headers=world["admin"], json={"is_active": False})
    assert ok.status_code == 200
    r = client.post("/auth/login", json={"email": "lead@example.com", "password": GOOD_PASSWORD})
    assert r.status_code == 401


def test_leaver_use_is_written_to_the_audit_log(client, world):
    headers, pid = world["admin"], world["pid"]
    code = client.get(f"/projects/{pid}/contributors", headers=headers).json()[0]["code"]
    client.post(
        f"/projects/{pid}/simulate-leaver", headers=headers, json={"contributor_code": code}
    )
    actions = [e["action"] for e in client.get("/admin/audit", headers=headers).json()]
    assert "leaver_simulated" in actions and "git_imported" in actions


def test_import_outside_the_repos_folder_is_refused(client, world, tmp_path):
    r = client.post(
        "/admin/ingest",
        headers=world["admin"],
        json={"name": "Escape", "repo_path": str(tmp_path), "months": 1},
    )
    assert r.status_code == 400
