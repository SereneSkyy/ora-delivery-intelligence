"""Every risk threshold in one place.

The dashboard, the alerts, the rule score, the baselines and the model evaluation all read
these values, and the browser receives them from ``GET /meta``, so a level can never mean one
thing on the screen and another in an e-mail.
"""

HIGH_LEVEL = 60.0  # score (0..100) at or above which a module or task is "high"
MEDIUM_LEVEL = 35.0  # score at or above which it is "medium" ("review")

# A module with fewer commits than this is marked "limited data" and capped below "high".
MIN_EVIDENCE_COMMITS = 3
LIMITED_EVIDENCE_CAP = HIGH_LEVEL - 1

# Workload. A module's weight is its recent work divided by the average module's (capped at
# 1). Priority = knowledge risk x (PRIORITY_FLOOR + (1 - PRIORITY_FLOOR) x weight), so a
# module carrying at least an average share keeps its full risk and the smallest keep a
# quarter. Below MINOR_WORK_WEIGHT a module is "minor".
PRIORITY_FLOOR = 0.25
MINOR_WORK_WEIGHT = 0.25
# A contributor is a "key person" when they are the only real expert (bus factor 1) for this
# many busier-than-average modules, or hold this share of all recent work.
KEY_PERSON_SOLE_MODULES = 2
KEY_PERSON_WORK_SHARE = 0.25

# A predicted overrun probability at or above this counts as "will overrun" when measuring
# precision, recall and F1.
CLASSIFICATION_THRESHOLD = 0.5

# The simple baseline: large estimates overrun more often.
BASELINE_LARGE_ESTIMATE_HOURS = 16.0
BASELINE_LARGE_PROBABILITY = 50.0
BASELINE_SMALL_PROBABILITY = 25.0

# A trained model older than this is flagged as due for retraining.
MODEL_STALE_DAYS = 30

# The trained model replaces the rules only if, on the held-out later tasks, it ranks risk
# better than BOTH the rules and the baseline (ROC-AUC) and its probabilities are no less
# accurate than the better of the two (Brier score, with this small tolerance).
MODEL_BRIER_TOLERANCE = 0.01


def level_for(score: float) -> str:
    """Turn a 0..100 score into the label shown on screen."""
    if score >= HIGH_LEVEL:
        return "high"
    if score >= MEDIUM_LEVEL:
        return "medium"
    return "low"


def baseline_probability(estimate_hours: float | None) -> float:
    """The estimate-size baseline, as a 0..100 probability."""
    estimate = float(estimate_hours or 0)
    if estimate >= BASELINE_LARGE_ESTIMATE_HOURS:
        return BASELINE_LARGE_PROBABILITY
    return BASELINE_SMALL_PROBABILITY


def model_decision(metrics: dict) -> dict:
    """Decide whether a trained model may score tasks, with a reason a manager can read.

    ``metrics`` holds the "model", "rules" and "baseline" results on the same held-out tasks.
    Runs saved before the rules were evaluated alongside the model keep their old behaviour.
    """
    model, rules, baseline = metrics.get("model"), metrics.get("rules"), metrics.get("baseline")
    if not (model and rules and baseline):
        return {"use_model": True, "reason": "Saved before the model was compared with the rules."}
    auc = model.get("roc_auc")
    if auc is None:
        return {
            "use_model": False,
            "reason": "The test period had only one kind of outcome, so the model could not be "
            "checked. The transparent rules are used instead.",
        }
    best_auc = max(rules.get("roc_auc") or 0.0, baseline.get("roc_auc") or 0.0)
    briers = [value for value in (rules.get("brier"), baseline.get("brier")) if value is not None]
    best_brier = min(briers) if briers else None
    if auc <= best_auc:
        return {
            "use_model": False,
            "reason": f"On later tasks the model ranked risk no better than simpler methods "
            f"(ROC-AUC {auc:.2f} vs {best_auc:.2f}). The transparent rules are used instead.",
        }
    brier = model.get("brier")
    if best_brier is not None and brier is not None and brier > best_brier + MODEL_BRIER_TOLERANCE:
        return {
            "use_model": False,
            "reason": f"The model ranked risk better but its probabilities were less accurate "
            f"(Brier {brier:.3f} vs {best_brier:.3f}). The transparent rules are used instead.",
        }
    return {
        "use_model": True,
        "reason": f"The model beat the rules and the baseline on later tasks "
        f"(ROC-AUC {auc:.2f} vs {best_auc:.2f}).",
    }


def public_policy() -> dict:
    """The values the browser needs to colour and label scores."""
    return {
        "high_level": HIGH_LEVEL,
        "medium_level": MEDIUM_LEVEL,
        "classification_threshold": CLASSIFICATION_THRESHOLD,
        "baseline_large_estimate_hours": BASELINE_LARGE_ESTIMATE_HOURS,
        "model_stale_days": MODEL_STALE_DAYS,
    }
