"""Turn SHAP values into short sentences a project manager can read."""

from collections.abc import Callable

import numpy as np

MIN_EFFECT = 0.02  # SHAP contributions smaller than this are not worth mentioning
MAX_REASONS = 3


def _verb(up: bool) -> str:
    return "adds" if up else "lowers"


def _estimate(features: dict, up: bool) -> str:
    return f"The {features['estimate_hours']:g} h estimate {_verb(up)} risk."


def _module_risk(features: dict, up: bool) -> str:
    state = "concentrated" if up else "well spread"
    score = features["module_risk_score"]
    return f"Knowledge in this module is {state} (module risk {score:.0f}/100)."


def _bus_factor(features: dict, up: bool) -> str:
    people = features["bus_factor"]
    if up:
        cover = "person covers" if people == 1 else "people cover"
        return f"Only {people} {cover} most of this module."
    return f"{people} people cover most of this module, which lowers risk."


def _recent(features: dict, up: bool) -> str:
    count = features["recent_commits_90d"]
    return f"{count} change(s) to the module in the last 90 days {_verb(up)} risk."


def _contributors(features: dict, up: bool) -> str:
    count = features["contributor_count"]
    return f"{count} people have worked on this module, which {_verb(up)} risk."


def _quiet(features: dict, up: bool) -> str:
    days = features["days_since_other_contributor"]
    if up:
        return f"Nobody besides the main contributor has changed the module in {days} days."
    return f"Another contributor changed the module {days} days ago, which lowers risk."


_SENTENCES: dict[str, Callable[[dict, bool], str]] = {
    "estimate_hours": _estimate,
    "module_risk_score": _module_risk,
    "bus_factor": _bus_factor,
    "recent_commits_90d": _recent,
    "contributor_count": _contributors,
    "days_since_other_contributor": _quiet,
}


def explain(features: dict, shap_values, feature_names: list[str]) -> list[str]:
    """The (up to three) largest SHAP contributions as plain sentences with actual values."""
    values = np.asarray(shap_values)
    if values.ndim > 1:
        values = values[-1]
    reasons: list[str] = []
    for index in np.argsort(np.abs(values))[::-1]:
        amount = float(values[index])
        if abs(amount) < MIN_EFFECT:
            continue
        name = feature_names[index]
        up = amount > 0
        if name.startswith("task_type="):
            kind = name.removeprefix("task_type=")
            if features.get("task_type") != kind:
                continue  # "not a bug" is not a useful reason
            trend = "tends to overrun more" if up else "tends to run closer to estimate"
            text = f"{kind.capitalize()} work {trend}."
        elif name in _SENTENCES and name in features:
            text = _SENTENCES[name](features, up)
        else:
            continue
        reasons.append(text)
        if len(reasons) == MAX_REASONS:
            break
    return reasons or ["No single factor strongly changed the score for this task."]
