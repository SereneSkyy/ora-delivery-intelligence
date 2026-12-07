"""Small, deterministic knowledge-risk calculations suitable for API, CLI and tests.

Terms used here (kept deliberately simple so a manager can follow them):

- *contribution*: how much recorded activity a contributor code has in a module. The service
  layer weights recent activity more than old activity (half-life of one year).
- *share*: a contributor's contribution divided by the module's total.
- *bus factor* ("people needed"): how many of the largest contributors it takes to account for
  at least 80% of the module's activity.
- *risk score* (0..100): 65% from how few people are needed, 35% from how concentrated the
  shares are (sum of squared shares). A module nobody is left to maintain scores 100.
"""

from collections.abc import Mapping

from app.core.risk_policy import LIMITED_EVIDENCE_CAP, MIN_EVIDENCE_COMMITS

COVERAGE_TARGET = 0.8
MAX_PEOPLE_FOR_SCORE = 5

__all__ = [
    "LIMITED_EVIDENCE_CAP",
    "MIN_EVIDENCE_COMMITS",
    "module_risk",
    "orphaned_result",
    "plain_language_summary",
    "simulate_leaver",
]


def module_risk(contributions: Mapping[str, float], *, commit_count: int | None = None) -> dict:
    """Calculate authorship concentration, bus factor and an explainable 0..100 score.

    ``commit_count`` (optional) is the number of distinct commits behind the contributions. When
    it is known and very small, the result is marked ``evidence="limited"`` and capped below the
    "high" level, because one old commit does not show that knowledge is concentrated.
    """
    valid = {key: max(0.0, float(value)) for key, value in contributions.items()}
    total = sum(valid.values())
    if total <= 0:
        return {
            "bus_factor": 0,
            "risk_score": 0.0,
            "shares": {},
            "holders": [],
            "orphaned": False,
            "evidence": "none",
        }
    shares = {key: value / total for key, value in valid.items() if value > 0}
    ranked = sorted(shares.items(), key=lambda item: (-item[1], item[0]))
    cumulative = 0.0
    bus_factor = 0
    for _, share in ranked:
        bus_factor += 1
        cumulative += share
        if cumulative >= COVERAGE_TARGET - 1e-9:
            break
    concentration = sum(share * share for share in shares.values())
    people_term = 1 - min(bus_factor, MAX_PEOPLE_FOR_SCORE) / MAX_PEOPLE_FOR_SCORE
    risk_score = round(100 * (0.65 * people_term + 0.35 * concentration), 1)
    evidence = "ok"
    if commit_count is not None and commit_count < MIN_EVIDENCE_COMMITS:
        evidence = "limited"
        risk_score = min(risk_score, LIMITED_EVIDENCE_CAP)
    return {
        "bus_factor": bus_factor,
        "risk_score": risk_score,
        "shares": {code: round(share, 4) for code, share in ranked},
        "holders": [code for code, _ in ranked],
        "orphaned": False,
        "evidence": evidence,
    }


def orphaned_result() -> dict:
    """What a module looks like when every contributor to it has been removed.

    Nobody is left who has touched the code, which is the worst case: score 100.
    """
    return {
        "bus_factor": 0,
        "risk_score": 100.0,
        "shares": {},
        "holders": [],
        "orphaned": True,
        "evidence": "ok",
    }


def simulate_leaver(
    contributions: Mapping[str, float], contributor: str, *, commit_count: int | None = None
) -> dict:
    """Recalculate module risk after removing one contributor ("what if this person leaves").

    If the contributor was the only person who ever worked on the module it becomes
    *orphaned* (risk 100), not "risk 0".
    """
    before = module_risk(contributions, commit_count=commit_count)
    remaining = {key: value for key, value in contributions.items() if key != contributor}
    after = module_risk(remaining, commit_count=commit_count)
    if before["holders"] and not after["holders"]:
        after = orphaned_result()
    return {
        "contributor": contributor,
        "before": before,
        "after": after,
        "risk_change": round(after["risk_score"] - before["risk_score"], 1),
        "orphaned": after["orphaned"],
        "single_holder_after": after["bus_factor"] == 1 and not after["orphaned"],
    }


def plain_language_summary(
    risk: dict, *, days_since_other: int | None = None, recent_commits: int | None = None
) -> str:
    """One sentence a project manager can read without knowing what a bus factor is."""
    if risk.get("orphaned"):
        return "No remaining contributor has worked on this module."
    holders = risk["holders"]
    if not holders:
        return "No recorded activity in the selected period."
    people = risk["bus_factor"]
    lead_share = round(100 * risk["shares"][holders[0]])
    if people == 1:
        text = f"Only 1 person accounts for about {lead_share}% of recent activity."
    else:
        text = f"{people} people account for about 80% of recent activity."
    if days_since_other is not None and people == 1 and days_since_other >= 90:
        text += f" Nobody else has changed it in {days_since_other} days."
    if recent_commits is not None and recent_commits == 0:
        text += " It has not changed recently."
    if risk.get("evidence") == "limited":
        text += " History is short, so treat this as indicative."
    return text
