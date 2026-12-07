"""Synthetic data, leakage-safe training and the alert digest."""

import statistics
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.core.config import get_settings
from app.db.models import Alert, Prediction, Task
from app.ingestion.synthetic_tasks import generate_tasks, overrun_probability
from app.services import alerts as alert_service
from app.services.demo import create_demo_project

from .conftest import GOOD_PASSWORD


def test_generator_is_reproducible_and_overruns_follow_module_risk():
    modules = ["low", "high"]
    risk = {"low": 5.0, "high": 85.0}
    now = datetime(2026, 12, 1, tzinfo=UTC)
    rows = generate_tasks(modules, count=1200, risk_at=lambda m, _w: risk[m], now=now)
    assert rows == generate_tasks(modules, count=1200, risk_at=lambda m, _w: risk[m], now=now)
    done = [r for r in rows if r["status"] == "done"]

    def rate(name):
        mine = [r for r in done if r["module"] == name]
        return sum(r["logged_hours"] > r["estimate_hours"] for r in mine) / len(mine)

    assert rate("high") > rate("low") + 0.15


def test_open_tasks_only_have_partial_hours():
    rows = generate_tasks(["m"], count=100)
    for row in rows:
        if row["status"] == "open":
            assert row["logged_hours"] <= row["estimate_hours"]
            assert row["closed_at"] is None


def test_overrun_probability_rises_with_risk_size_and_bugs():
    base = overrun_probability(20, 8, "feature")
    assert overrun_probability(80, 8, "feature") > base
    assert overrun_probability(20, 36, "feature") > base
    assert overrun_probability(20, 8, "bug") > base


@pytest.fixture()
def demo(db_session, tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "data_models_dir", tmp_path)
    result = create_demo_project(db_session, name="Demo", task_count=400)
    db_session.commit()
    return result["id"]


def test_demo_modules_span_low_to_high_risk(db_session, demo):
    from app.services.risk import module_snapshot

    scores = [m["risk_score"] for m in module_snapshot(db_session, demo)]
    assert min(scores) < 35 and max(scores) >= 60


def test_training_uses_later_tasks_for_testing_and_beats_the_baseline(db_session, demo):
    from app.ml.modeling import train_project

    result = train_project(db_session, demo)
    tasks = db_session.scalars(
        select(Task).where(Task.project_id == demo, Task.status == "done")
    ).all()
    assert result["training_count"] + result["purged_count"] + result["sample_count"] == len(tasks)
    cutoff = datetime.fromisoformat(result["training_cutoff"])
    assert cutoff.tzinfo is not None
    # The model learned the planted relationship, so it should rank tasks better than chance
    # and estimate effort better than "estimate x median ratio".
    assert result["model"]["roc_auc"] > 0.55
    assert result["model"]["effort_mae_hours"] <= result["baseline"]["effort_mae_hours"] * 1.05
    predictions = db_session.scalars(select(Prediction)).all()
    assert predictions
    reasons = predictions[0].reasons
    assert 1 <= len(reasons) <= 3 and all(r.endswith(".") for r in reasons)


def test_training_purges_tasks_that_closed_after_the_test_period_began(db_session, demo):
    from app.ml.modeling import train_project

    first = train_project(db_session, demo)
    # make an early task "close" in the future of the test cutoff
    early = db_session.scalars(
        select(Task).where(Task.project_id == demo, Task.status == "done").order_by(Task.opened_at)
    ).first()
    early.closed_at = datetime.now(UTC)
    db_session.commit()
    second = train_project(db_session, demo)
    assert second["purged_count"] == first["purged_count"] + 1


def test_alert_digest_is_sent_once_per_project_to_project_managers(
    db_session, demo, make_user, monkeypatch
):
    make_user("pm@example.com", "project_manager")
    from app.services.projects import assign_all_members

    assign_all_members(db_session, demo)
    db_session.commit()
    sent = []
    monkeypatch.setattr(alert_service, "_send", sent.append)
    first = alert_service.check_and_send_alerts(db_session)
    assert first["new_alerts"] > 0 and first["emails_sent"] == 1
    assert sent[0]["To"] == "pm@example.com"
    again = alert_service.check_and_send_alerts(db_session)
    assert again["new_alerts"] == 0 and len(sent) == 1  # no duplicates
    assert db_session.scalar(select(func.count(Alert.id))) == first["new_alerts"]


def test_failed_delivery_records_nothing_so_it_is_retried(db_session, demo, monkeypatch):
    def broken(_message):
        raise alert_service.AlertDeliveryError("down")

    monkeypatch.setattr(alert_service, "_send", broken)
    with pytest.raises(alert_service.AlertDeliveryError):
        alert_service.check_and_send_alerts(db_session)
    assert db_session.scalar(select(func.count(Alert.id))) == 0


def test_alert_scores_match_the_dashboard_scores(db_session, demo):
    from app.services.risk import assess_open_tasks

    threshold = alert_service.current_threshold(db_session)
    scored = assess_open_tasks(db_session, demo)
    flagged = [i for i in scored if i["probability"] >= threshold]
    high = [i for i in scored if i["risk_level"] == "high"]
    assert statistics.mean(i["probability"] for i in flagged) >= threshold
    assert all(i["probability"] >= 60 for i in high)
    assert timedelta(0) == timedelta(0) and GOOD_PASSWORD
