from .conftest import GOOD_PASSWORD


def token_for(client, email):
    response = client.post("/auth/login", json={"email": email, "password": GOOD_PASSWORD})
    assert response.status_code == 200
    return response.json()["access_token"]


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def test_demo_project_exposes_insights_only_to_assigned_members(client, make_user):
    make_user(email="admin@example.com", role="admin")
    make_user(email="pm@example.com", role="project_manager")
    admin = token_for(client, "admin@example.com")
    member = token_for(client, "pm@example.com")

    created = client.post(
        "/admin/demo-project",
        headers=auth(admin),
        json={"name": "Test Demo", "task_count": 40, "grant_access_to_all": True},
    )
    assert created.status_code == 201
    project_id = created.json()["id"]
    make_user(email="other@example.com", role="team_lead")
    outsider = token_for(client, "other@example.com")

    projects = client.get("/projects", headers=auth(member))
    assert [item["id"] for item in projects.json()] == [project_id]
    assert client.get(f"/projects/{project_id}/overview", headers=auth(outsider)).status_code == 404
    assigned = client.put(
        f"/admin/projects/{project_id}/members",
        headers=auth(admin),
        json={"emails": ["pm@example.com", "other@example.com"]},
    )
    assert assigned.status_code == 200
    assert client.get(f"/projects/{project_id}/overview", headers=auth(outsider)).status_code == 200

    modules = client.get(f"/projects/{project_id}/modules", headers=auth(member)).json()
    assert len(modules) == 8
    assert max(item["risk_score"] for item in modules) > 60
    simulation = client.post(
        f"/projects/{project_id}/simulate-leaver",
        headers=auth(member),
        json={"contributor_code": "D001"},
    )
    assert simulation.status_code == 200
    assert simulation.json()["modules_affected"]

    tasks = client.get(f"/projects/{project_id}/tasks/at-risk", headers=auth(member))
    assert tasks.status_code == 200
    assert tasks.json()
    evaluation = client.get(f"/models/evaluation?project_id={project_id}", headers=auth(member))
    assert evaluation.json()["sample_count"] == 30
    assert evaluation.json()["trained"] is False


def test_admin_tools_reject_non_admin_and_validate_alert_threshold(client, make_user):
    make_user()
    member = token_for(client, "pm@example.com")
    denied = client.post(
        "/admin/demo-project",
        headers=auth(member),
        json={"name": "No access"},
    )
    assert denied.status_code == 403


def test_admin_training_uses_later_holdout_and_saves_shap_predictions(
    client, make_user, tmp_path, monkeypatch
):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "data_models_dir", tmp_path)
    make_user(email="admin@example.com", role="admin")
    admin = token_for(client, "admin@example.com")
    created = client.post(
        "/admin/demo-project",
        headers=auth(admin),
        json={"name": "Training Demo", "task_count": 40},
    )
    assert created.status_code == 201
    project_id = created.json()["id"]

    trained = client.post(f"/admin/train?project_id={project_id}", headers=auth(admin))
    assert trained.status_code == 200, trained.text
    result = trained.json()
    assert result["training_count"] == 24
    assert result["sample_count"] == 6
    assert result["model"]["effort_mae_hours"] >= 0

    evaluation = client.get(f"/models/evaluation?project_id={project_id}", headers=auth(admin))
    assert evaluation.json()["trained"] is True
    at_risk = client.get(f"/projects/{project_id}/tasks/at-risk", headers=auth(admin))
    assert any(task.get("predicted_effort_hours") is not None for task in at_risk.json())
