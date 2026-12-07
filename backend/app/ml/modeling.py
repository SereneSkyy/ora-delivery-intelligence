"""Time-based model fitting, holdout metrics and SHAP task explanations.

Leakage rules (the paper cites Kapoor & Narayanan on why they matter):
- Features for a task use only commits made before the task was opened.
- Tasks are ordered by when they were opened; the last ~20% are the test set.
- A training task whose outcome was only known *after* the first test task was opened is
  purged, because the model could not have known that outcome at that time.

Besides the single holdout, a rolling-origin check (train on the past, test on the next
slice, repeat) reports how stable the results are, and three comparators are measured on the
same held-out tasks: the trained model, the transparent rule score and the simple baseline.
"""

import logging
import statistics
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analytics.task_risk import rule_effort_hours, score_task
from app.core.config import get_settings
from app.core.risk_policy import CLASSIFICATION_THRESHOLD, baseline_probability, model_decision
from app.core.timeutils import as_utc
from app.db.models import ModelRun, Prediction, Task
from app.ml.explain import explain
from app.ml.features import FEATURE_LABELS, FEATURE_VERSION, task_features
from app.ml.scoring import forget_bundle, positive_column, predict_tasks
from app.services.risk import History, module_histories

logger = logging.getLogger("ora_di.ml")

MIN_TRAINING_ROWS = 24
MIN_TEST_ROWS = 5
TEST_SHARE = 0.2
MIN_ROWS_FOR_ROLLING_CHECK = 100
ROLLING_FOLDS = 4
RANDOM_STATE = 490
HYPERPARAMETERS = {"n_estimators": 60, "learning_rate": 0.05, "max_depth": 2}


def _hours(value: Decimal | None) -> float:
    return float(value or 0)


def _label(task: Task) -> int:
    return int(_hours(task.logged_hours) > _hours(task.estimate_hours))


def _fit(train_matrix, labels: list[int], hours: list[float]):
    from sklearn.ensemble import GradientBoostingClassifier, GradientBoostingRegressor

    classifier = GradientBoostingClassifier(**HYPERPARAMETERS, random_state=RANDOM_STATE)
    regressor = GradientBoostingRegressor(
        **HYPERPARAMETERS, loss="huber", random_state=RANDOM_STATE
    )
    return classifier.fit(train_matrix, labels), regressor.fit(train_matrix, hours)


def _metrics(y_true, probabilities, actual_effort, predicted_effort) -> dict:
    """Classification and effort metrics. ``probabilities`` are 0..1."""
    from sklearn.metrics import (
        brier_score_loss,
        confusion_matrix,
        f1_score,
        mean_absolute_error,
        precision_score,
        recall_score,
        roc_auc_score,
    )

    predicted = [int(p >= CLASSIFICATION_THRESHOLD) for p in probabilities]
    auc = None
    if len(set(y_true)) == 2:
        auc = round(float(roc_auc_score(y_true, probabilities)), 3)
    tn, fp, fn, tp = (int(v) for v in confusion_matrix(y_true, predicted, labels=[0, 1]).ravel())
    return {
        "precision": round(float(precision_score(y_true, predicted, zero_division=0)), 3),
        "recall": round(float(recall_score(y_true, predicted, zero_division=0)), 3),
        "f1": round(float(f1_score(y_true, predicted, zero_division=0)), 3),
        "roc_auc": auc,
        "brier": round(float(brier_score_loss(y_true, probabilities)), 3),
        "probability_mae": round(float(mean_absolute_error(y_true, probabilities)) * 100, 1),
        "effort_mae_hours": round(float(mean_absolute_error(actual_effort, predicted_effort)), 1),
        "confusion": {"tp": tp, "fp": fp, "fn": fn, "tn": tn},
    }


def _split(done: Sequence[Task], start: int, end: int) -> tuple[list[Task], list[Task], int]:
    """Train on tasks before ``start`` (purging late closers), test on ``start:end``."""
    test = list(done[start:end])
    cutoff = as_utc(test[0].opened_at)
    candidates = done[:start]
    train = [t for t in candidates if t.closed_at is None or as_utc(t.closed_at) <= cutoff]
    return train, test, len(candidates) - len(train)


def _rolling_origin(done: Sequence[Task], features: dict[uuid.UUID, dict]) -> dict | None:
    """Repeat train-on-past / test-on-next-slice to show how much the results vary."""
    from sklearn.feature_extraction import DictVectorizer
    from sklearn.metrics import roc_auc_score

    if len(done) < MIN_ROWS_FOR_ROLLING_CHECK:
        return None
    size = len(done) // (ROLLING_FOLDS + 1)
    folds = []
    for fold in range(1, ROLLING_FOLDS + 1):
        train, test, _ = _split(done, fold * size, (fold + 1) * size)
        train_y, test_y = [_label(t) for t in train], [_label(t) for t in test]
        if len(train) < MIN_TRAINING_ROWS or len(set(train_y)) < 2 or len(set(test_y)) < 2:
            continue
        vectorizer = DictVectorizer(sparse=False)
        matrix = vectorizer.fit_transform([features[t.id] for t in train])
        classifier, _ = _fit(matrix, train_y, [_hours(t.logged_hours) for t in train])
        test_matrix = vectorizer.transform([features[t.id] for t in test])
        probs = classifier.predict_proba(test_matrix)[:, positive_column(classifier)]
        baseline = [baseline_probability(_hours(t.estimate_hours)) / 100 for t in test]
        folds.append(
            {
                "train_rows": len(train),
                "test_rows": len(test),
                "model_roc_auc": round(float(roc_auc_score(test_y, probs)), 3),
                "baseline_roc_auc": round(float(roc_auc_score(test_y, baseline)), 3),
            }
        )
    if len(folds) < 2:
        return None

    def summary(key: str) -> dict:
        values = [fold[key] for fold in folds]
        return {"mean": round(statistics.mean(values), 3), "sd": round(statistics.stdev(values), 3)}

    return {
        "folds": folds,
        "model_roc_auc": summary("model_roc_auc"),
        "baseline_roc_auc": summary("baseline_roc_auc"),
    }


def _feature_importance(classifier, matrix, names: list[str]) -> list[dict]:
    """Mean absolute SHAP value per input on the held-out tasks (task types summed)."""
    import numpy as np
    from shap import TreeExplainer

    values = TreeExplainer(classifier).shap_values(matrix)
    if isinstance(values, list):
        values = values[-1]
    elif getattr(values, "ndim", 0) == 3:
        values = values[:, :, -1]
    mean_abs = np.abs(np.asarray(values)).mean(axis=0)
    totals: dict[str, float] = {}
    for name, value in zip(names, mean_abs, strict=True):
        key = name.split("=")[0]
        totals[key] = totals.get(key, 0.0) + float(value)
    ranked = sorted(totals.items(), key=lambda item: item[1], reverse=True)
    return [
        {"feature": key, "label": FEATURE_LABELS.get(key, key), "importance": round(value, 4)}
        for key, value in ranked
    ]


def _prune_artifacts(db: Session, project_id: uuid.UUID, current: uuid.UUID) -> None:
    """Keep the newest model files per project; metrics of older runs stay in the database."""
    keep = max(1, get_settings().model_artifacts_to_keep)
    older = db.scalars(
        select(ModelRun)
        .where(ModelRun.project_id == project_id, ModelRun.id != current)
        .order_by(ModelRun.trained_at.desc())
    ).all()
    root = get_settings().models_dir
    for run in older[keep - 1 :]:
        path = Path(run.artifact_path).resolve()
        if root in path.parents and path.is_file():
            path.unlink()
        forget_bundle(run.id)


def train_project(db: Session, project_id: uuid.UUID) -> dict:
    """Fit classification and effort models, evaluate later tasks, and save predictions."""
    from joblib import dump
    from sklearn.feature_extraction import DictVectorizer

    done = db.scalars(
        select(Task)
        .where(
            Task.project_id == project_id,
            Task.status == "done",
            Task.estimate_hours.is_not(None),
            Task.logged_hours.is_not(None),
            Task.estimate_hours > 0,
        )
        .order_by(Task.opened_at, Task.id)
    ).all()
    if len(done) < MIN_TRAINING_ROWS + MIN_TEST_ROWS:
        raise ValueError(
            f"At least {MIN_TRAINING_ROWS + MIN_TEST_ROWS} completed, estimated tasks are required."
        )
    histories = module_histories(db, project_id)

    def history_for(task: Task) -> History:
        return histories.get(task.module_id, [])

    features = {t.id: task_features(t, history_for(t)) for t in done}
    split_at = min(
        max(int(len(done) * (1 - TEST_SHARE)), MIN_TRAINING_ROWS), len(done) - MIN_TEST_ROWS
    )
    train, test, purged = _split(done, split_at, len(done))
    if len(train) < MIN_TRAINING_ROWS:
        raise ValueError("Too few tasks were closed before the test period began.")
    train_y, test_y = [_label(t) for t in train], [_label(t) for t in test]
    if len(set(train_y)) < 2:
        raise ValueError("The training period needs both overrun and on-time examples.")
    cutoff = as_utc(test[0].opened_at)

    vectorizer = DictVectorizer(sparse=False)
    train_matrix = vectorizer.fit_transform([features[t.id] for t in train])
    test_matrix = vectorizer.transform([features[t.id] for t in test])
    classifier, regressor = _fit(train_matrix, train_y, [_hours(t.logged_hours) for t in train])
    names = vectorizer.get_feature_names_out().tolist()

    probabilities = classifier.predict_proba(test_matrix)[:, positive_column(classifier)]
    actual_effort = [_hours(t.logged_hours) for t in test]

    # Comparators on the SAME held-out tasks.
    median_ratio = statistics.median(
        _hours(t.logged_hours) / _hours(t.estimate_hours) for t in train
    )
    baseline_probs = [baseline_probability(_hours(t.estimate_hours)) / 100 for t in test]
    rule_probs = [
        score_task(t, features[t.id]["module_risk_score"])["probability"] / 100 for t in test
    ]
    metrics = {
        "model": _metrics(test_y, probabilities, actual_effort, regressor.predict(test_matrix)),
        "rules": _metrics(
            test_y,
            rule_probs,
            actual_effort,
            [
                rule_effort_hours(_hours(t.estimate_hours), 100 * p)
                for t, p in zip(test, rule_probs, strict=True)
            ],
        ),
        "baseline": _metrics(
            test_y,
            baseline_probs,
            actual_effort,
            [_hours(t.estimate_hours) * median_ratio for t in test],
        ),
        "sample_count": len(test),
        "training_count": len(train),
        "purged_count": purged,
        "overrun_rate_test": round(sum(test_y) / len(test_y), 3),
        "median_overrun_ratio": round(median_ratio, 3),
        "training_cutoff": cutoff.isoformat(),
        "feature_importance": _feature_importance(classifier, test_matrix, names),
        "rolling_origin": _rolling_origin(done, features),
        "evaluation_method": (
            "Chronological holdout: earlier tasks train the model; later tasks evaluate it. "
            "Training tasks not yet closed when the test period began are purged."
        ),
        "model_card": {
            "algorithm": "Gradient boosting (scikit-learn): classifier for overrun, "
            "Huber-loss regressor for effort",
            "hyperparameters": {**HYPERPARAMETERS, "random_state": RANDOM_STATE},
            "feature_version": FEATURE_VERSION,
            "features": [FEATURE_LABELS[key] for key in FEATURE_LABELS],
            "training_window": {
                "from": as_utc(train[0].opened_at).isoformat(),
                "to": cutoff.isoformat(),
            },
            "test_window": {
                "from": cutoff.isoformat(),
                "to": as_utc(test[-1].opened_at).isoformat(),
            },
            "data_source": "synthetic demo tasks"
            if all(t.is_demo for t in done)
            else "imported task records",
            "classification_threshold": CLASSIFICATION_THRESHOLD,
            "limitations": (
                "Measured on this project's own history only. Synthetic outcomes are generated "
                "from the same signals the model sees, so demo metrics show that the pipeline "
                "works, not real-world accuracy."
                if all(t.is_demo for t in done)
                else "Measured on this project's own history only; re-check after process changes."
            ),
        },
    }
    metrics["decision"] = model_decision(metrics)

    artifact_dir = get_settings().models_dir
    artifact_dir.mkdir(parents=True, exist_ok=True)
    run_id = uuid.uuid4()
    artifact_path = artifact_dir / f"{project_id}-{run_id}.joblib"
    bundle = {
        "vectorizer": vectorizer,
        "classifier": classifier,
        "regressor": regressor,
        "feature_version": FEATURE_VERSION,
    }
    dump(bundle, artifact_path)
    run = ModelRun(
        id=run_id,
        project_id=project_id,
        trained_at=datetime.now(UTC),  # microsecond precision, so "latest run" is unambiguous
        training_cutoff=cutoff,
        training_rows=len(train),
        test_rows=len(test),
        metrics=metrics,
        artifact_path=str(artifact_path),
    )
    db.add(run)
    db.flush()

    open_tasks = db.scalars(
        select(Task).where(Task.project_id == project_id, Task.status != "done")
    ).all()
    scored = predict_tasks(bundle, open_tasks, histories, as_of=datetime.now(UTC))
    for task, result in zip(open_tasks, scored, strict=True):
        db.add(
            Prediction(
                model_run_id=run.id,
                task_id=task.id,
                overrun_probability=result["probability"],
                predicted_effort_hours=result["predicted_effort_hours"],
                reasons=result["reasons"],
            )
        )
    db.flush()
    _prune_artifacts(db, project_id, run.id)
    db.commit()
    logger.info("Trained project %s: run %s on %d tasks", project_id, run_id, len(train))
    return {"model_run_id": run.id, **metrics}


__all__ = ["explain", "task_features", "train_project"]
