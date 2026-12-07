"""Model freshness, evaluation detail, artifact retention and a no-signal sanity check."""

import random
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.db.models import ModelRun, Module, Task
from app.ml.modeling import train_project
from app.services.demo import create_demo_project
from app.services.risk import assess_open_tasks


@pytest.fixture()
def demo(db_session, tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "data_models_dir", tmp_path)
    result = create_demo_project(db_session, name="Demo", task_count=400)
    db_session.commit()
    return result["id"]


def test_evaluation_reports_every_comparator_and_the_model_card(db_session, demo):
    result = train_project(db_session, demo)
    for block in ("model", "rules", "baseline"):
        metrics = result[block]
        assert {"precision", "recall", "f1", "roc_auc", "brier", "confusion"} <= set(metrics)
        confusion = metrics["confusion"]
        assert sum(confusion.values()) == result["sample_count"]
    features = [item["feature"] for item in result["feature_importance"]]
    assert "module_risk_score" in features and "task_type" in features
    assert result["rolling_origin"]["model_roc_auc"]["mean"] > 0.5
    card = result["model_card"]
    assert card["data_source"] == "synthetic demo tasks"
    assert card["training_window"]["to"] == result["training_cutoff"]


def test_tasks_opened_after_training_still_get_model_scores(db_session, demo):
    train_project(db_session, demo)
    module = db_session.scalars(select(Module).where(Module.project_id == demo)).first()
    late = Task(
        project_id=demo,
        module_id=module.id,
        external_key="LATE-1",
        title="Opened after training",
        task_type="bug",
        status="open",
        estimate_hours=Decimal("30"),
        logged_hours=Decimal("0"),
        opened_at=datetime.now(UTC),
        is_demo=True,
    )
    db_session.add(late)
    db_session.commit()
    scored = {item["task"].external_key: item for item in assess_open_tasks(db_session, demo)}
    assert scored["LATE-1"]["source"] == "model"
    assert scored["LATE-1"]["predicted_effort_hours"] is not None
    assert all(item["source"] == "model" for item in scored.values())


def test_missing_model_file_falls_back_to_rules(db_session, demo):
    train_project(db_session, demo)
    run = db_session.scalars(select(ModelRun)).one()
    from app.ml.scoring import forget_bundle

    Path(run.artifact_path).unlink()
    forget_bundle(run.id)
    module = db_session.scalars(select(Module).where(Module.project_id == demo)).first()
    db_session.add(
        Task(
            project_id=demo,
            module_id=module.id,
            external_key="LATE-2",
            title="t",
            task_type="feature",
            status="open",
            estimate_hours=Decimal("4"),
            opened_at=datetime.now(UTC),
            is_demo=True,
        )
    )
    db_session.commit()
    scored = {item["task"].external_key: item for item in assess_open_tasks(db_session, demo)}
    assert scored["LATE-2"]["source"] == "rules"


def test_only_the_newest_model_files_are_kept(db_session, demo, tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "model_artifacts_to_keep", 2)
    for _ in range(3):
        train_project(db_session, demo)
    files = list(Path(tmp_path).glob("*.joblib"))
    assert len(files) == 2
    newest = db_session.scalars(select(ModelRun).order_by(ModelRun.trained_at.desc())).first()
    assert Path(newest.artifact_path).is_file()


def test_shuffled_outcomes_give_no_signal(db_session, demo):
    """Sanity check: if outcomes are unrelated to the inputs, the model must not look good.
    Guards against leakage or a bug that would let the model 'see' the answer."""
    done = db_session.scalars(
        select(Task).where(Task.project_id == demo, Task.status == "done")
    ).all()
    hours = [t.logged_hours for t in done]
    random.Random(7).shuffle(hours)
    for task, logged in zip(done, hours, strict=True):
        task.logged_hours = logged
        task.estimate_hours = Decimal("10")  # remove the estimate-size signal as well
    db_session.commit()
    result = train_project(db_session, demo)
    assert result["model"]["roc_auc"] < 0.68
