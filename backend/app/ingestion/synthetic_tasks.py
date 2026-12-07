"""Reproducible, clearly synthetic work items for the demonstration dataset.

The roadmap asks for overruns that are "linked to module activity and contributor
concentration". The earlier generator drew overruns at random, so no model could ever learn
anything from the features. Here the chance of an overrun depends on:

- the module's knowledge-risk score on the day the task was opened,
- the size of the estimate, and
- the task type (bugs are harder to estimate),

plus random noise, so the relationship is real but not perfect. Every row is flagged
``is_demo`` and the interface labels it as synthetic.
"""

import math
import random
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

RiskAt = Callable[[str, datetime], float]


def _neutral_risk(_module: str, _when: datetime) -> float:
    return 40.0


def overrun_probability(risk: float, estimate: float, task_type: str, noise: float = 0.0) -> float:
    """Chance that a task overruns its estimate (0..1). Documented so tests can check it."""
    z = -2.4 + 4.2 * (risk / 100) + 2.2 * (min(estimate, 40.0) / 40.0)
    z += 0.8 if task_type == "bug" else 0.0
    z += noise
    return 1 / (1 + math.exp(-z))


def generate_tasks(
    modules: list[str],
    *,
    count: int = 120,
    seed: int = 490,
    risk_at: RiskAt | None = None,
    now: datetime | None = None,
) -> list[dict]:
    """Generate demo tasks without using or implying real issue data."""
    if count < 0:
        raise ValueError("count must be zero or greater")
    if count and not modules:
        raise ValueError("at least one module is required")
    risk_lookup = risk_at or _neutral_risk
    rng = random.Random(seed)  # noqa: S311  # nosec B311
    current = (now or datetime.now(UTC)).replace(microsecond=0)
    rows = []
    for index in range(count):
        module = modules[index % len(modules)]
        task_type = rng.choice(["bug", "feature", "maintenance"])
        estimate = round(rng.uniform(2, 40), 1)
        is_open = index % 4 == 0
        opened = current - timedelta(days=rng.randint(1, 90 if is_open else 700))
        risk = risk_lookup(module, opened)
        chance = overrun_probability(risk, estimate, task_type, rng.gauss(0, 0.3))
        overrun = rng.random() < chance
        multiplier = rng.uniform(1.05, 2.2) if overrun else rng.uniform(0.55, 1.0)
        if is_open:
            # Open work only has the hours logged so far, not a final outcome.
            logged = round(estimate * rng.uniform(0.0, 0.9), 1)
            closed = None
        else:
            logged = round(estimate * multiplier, 1)
            duration = timedelta(days=max(1, round(logged / 5 * rng.uniform(1.1, 2.5))))
            closed = min(current, opened + duration)
        rows.append(
            {
                "external_key": f"DEMO-{index + 1:04d}",
                "title": (
                    f"Sample {rng.choice(['maintenance', 'feature', 'reliability'])} "
                    f"work for {module}"
                ),
                "task_type": task_type,
                "status": "open" if is_open else "done",
                "module": module,
                "estimate_hours": estimate,
                "logged_hours": logged,
                "opened_at": opened,
                "closed_at": closed,
                "is_demo": True,
            }
        )
    return rows
