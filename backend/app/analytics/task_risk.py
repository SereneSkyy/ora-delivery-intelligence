"""Explainable demo predictions and honest evaluation against simple baselines."""

from collections.abc import Iterable
from typing import Any

from app.core.risk_policy import (
    CLASSIFICATION_THRESHOLD,
    HIGH_LEVEL,
    MEDIUM_LEVEL,
    baseline_probability,
    level_for,
)

__all__ = [
    "HIGH_LEVEL",
    "MEDIUM_LEVEL",
    "evaluate_tasks",
    "level_for",
    "rule_effort_hours",
    "score_task",
]


def rule_effort_hours(estimate_hours, probability: float) -> float:
    """The rule set's effort guess: the estimate, stretched by up to 50% as risk rises."""
    return float(estimate_hours or 0) * (1 + probability / 200)


def score_task(task, module_risk_score: float) -> dict:
    """Estimate overrun likelihood with a small, transparent rule model.

    The prototype has no labelled Ora history, so this intentionally avoids claiming a trained
    machine-learning model. Each feature contributes a documented amount to a 0..100 score.
    """
    estimate = float(task.estimate_hours or 0)
    points = 18.0
    reasons = ["Every new task starts with a modest background risk."]
    if module_risk_score >= HIGH_LEVEL:
        points += 32
        reasons.append("The task belongs to a module where knowledge is concentrated.")
    elif module_risk_score >= MEDIUM_LEVEL:
        points += 18
        reasons.append("The module has some knowledge concentration.")
    if estimate >= 24:
        points += 20
        reasons.append("The estimate is large, so there is more room for unexpected work.")
    elif estimate >= 12:
        points += 10
        reasons.append("The estimate is larger than a short maintenance task.")
    if task.task_type == "bug":
        points += 8
        reasons.append("Bug work can uncover related issues during investigation.")
    if task.is_demo:
        reasons.append("This is synthetic demonstration data, not a real project task.")
    score = round(min(points, 98.0), 1)
    return {
        "probability": score,
        "risk_level": level_for(score),
        "reasons": reasons,
        "baseline_probability": baseline_probability(estimate),
        "is_demo": bool(task.is_demo),
    }


def evaluate_tasks(rows: Iterable[tuple[Any, float]]) -> dict:
    """Compare the explainable score with a fixed baseline on completed tasks."""
    observations = list(rows)
    if not observations:
        return {
            "sample_count": 0,
            "model": {
                "precision": None,
                "recall": None,
                "f1": None,
                "probability_mae": None,
                "effort_mae_hours": None,
            },
            "baseline": {
                "precision": None,
                "recall": None,
                "f1": None,
                "probability_mae": None,
                "effort_mae_hours": None,
            },
            "note": "Complete tasks with estimates and logged hours are needed for evaluation.",
        }

    def metrics(predictions: list[float], actuals: list[int], effort_errors: list[float]) -> dict:
        predicted = [value >= 100 * CLASSIFICATION_THRESHOLD for value in predictions]
        true_positive = sum(p and y for p, y in zip(predicted, actuals, strict=True))
        false_positive = sum(p and not y for p, y in zip(predicted, actuals, strict=True))
        false_negative = sum(not p and y for p, y in zip(predicted, actuals, strict=True))
        precision = (
            true_positive / (true_positive + false_positive)
            if true_positive + false_positive
            else 0
        )
        recall = (
            true_positive / (true_positive + false_negative)
            if true_positive + false_negative
            else 0
        )
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0
        probability_mae = sum(
            abs(p - 100 * y) for p, y in zip(predictions, actuals, strict=True)
        ) / len(actuals)
        return {
            "precision": round(precision, 3),
            "recall": round(recall, 3),
            "f1": round(f1, 3),
            "probability_mae": round(probability_mae, 1),
            "effort_mae_hours": round(sum(effort_errors) / len(effort_errors), 1),
        }

    predictions: list[float] = []
    baseline: list[float] = []
    actuals: list[int] = []
    model_effort_errors: list[float] = []
    baseline_effort_errors: list[float] = []
    for task, risk in observations:
        if task.estimate_hours is None or task.logged_hours is None:
            continue
        probability = score_task(task, risk)["probability"]
        predictions.append(probability)
        baseline.append(baseline_probability(task.estimate_hours))
        actuals.append(int(float(task.logged_hours) > float(task.estimate_hours)))
        estimate = float(task.estimate_hours)
        actual_effort = float(task.logged_hours)
        model_effort_errors.append(abs(rule_effort_hours(estimate, probability) - actual_effort))
        baseline_effort_errors.append(abs(estimate - actual_effort))
    return {
        "sample_count": len(actuals),
        "model": metrics(predictions, actuals, model_effort_errors),
        "baseline": metrics(baseline, actuals, baseline_effort_errors),
        "note": (
            "The rule-based overrun score and estimate-only effort baseline are evaluated on "
            "the same completed tasks. This is not a trained model or proof of future accuracy."
        ),
    }
