"""A trained model scores tasks only when it beat the simpler methods on later tasks."""

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.risk_policy import model_decision
from app.db.models import ModelRun
from app.ml.modeling import train_project
from app.services.demo import create_demo_project
from app.services.risk import assess_open_tasks, latest_model_run, model_status

from .conftest import GOOD_PASSWORD


def metrics(model_auc, model_brier, rules_auc=0.6, baseline_auc=0.55, brier=0.22):
    return {
        "model": {"roc_auc": model_auc, "brier": model_brier},
        "rules": {"roc_auc": rules_auc, "brier": brier},
        "baseline": {"roc_auc": baseline_auc, "brier": brier + 0.01},
    }


def test_model_that_beats_both_comparators_is_used():
    decision = model_decision(metrics(0.70, 0.18))
    assert decision["use_model"] is True
    assert "beat" in decision["reason"]


@pytest.mark.parametrize(
    ("model_auc", "model_brier", "why"),
    [
        (0.21, 0.31, "no better"),  # the Apache Hudi result
        (0.60, 0.18, "no better"),  # a tie with the rules is not enough
        (0.70, 0.30, "less accurate"),  # ranks better, but badly calibrated
        (None, 0.20, "only one kind of outcome"),
    ],
)
def test_model_that_loses_is_not_used(model_auc, model_brier, why):
    decision = model_decision(metrics(model_auc, model_brier))
    assert decision["use_model"] is False
    assert why in decision["reason"]
    assert "rules are used instead" in decision["reason"]


def test_runs_saved_before_the_comparison_keep_working():
    assert model_decision({"model": {"roc_auc": 0.6}})["use_model"] is True


@pytest.fixture()
def trained(db_session, tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "data_models_dir", tmp_path)
    project = create_demo_project(db_session, name="Demo", task_count=400)
    db_session.commit()
    result = train_project(db_session, project["id"])
    return project["id"], result


def test_training_records_its_decision(trained):
    _, result = trained
    assert set(result["decision"]) == {"use_model", "reason"}


def test_scoring_falls_back_to_rules_when_the_model_lost(db_session, trained):
    project_id, _ = trained
    run = db_session.scalar(select(ModelRun).where(ModelRun.project_id == project_id))
    run.metrics = {**run.metrics, "decision": {"use_model": True, "reason": "won"}}
    db_session.commit()
    assert {item["source"] for item in assess_open_tasks(db_session, project_id)} == {"model"}

    run.metrics = {**run.metrics, "decision": {"use_model": False, "reason": "lost"}}
    db_session.commit()
    assessed = assess_open_tasks(db_session, project_id)
    assert {item["source"] for item in assessed} == {"rules"}
    # The rules still give an effort figure, so remaining work can be shown.
    assert all(item["predicted_effort_hours"] for item in assessed if item["task"].estimate_hours)
    status = model_status(db_session, latest_model_run(db_session, project_id))
    assert status["in_use"] is False
    assert status["decision_reason"] == "lost"


def test_api_reports_the_decision(client, db_session, trained, make_user):
    project_id, _ = trained
    make_user(email="admin@example.com", role="admin")
    token = client.post(
        "/auth/login", json={"email": "admin@example.com", "password": GOOD_PASSWORD}
    ).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    overview = client.get(f"/projects/{project_id}/overview", headers=headers).json()
    assert "in_use" in overview["model"]
    evaluation = client.get(f"/models/evaluation?project_id={project_id}", headers=headers).json()
    assert evaluation["decision"]["reason"]
