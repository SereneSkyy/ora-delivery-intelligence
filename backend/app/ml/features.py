"""Model inputs for one task, computed only from what was known at a given moment.

Training uses the moment the task was opened; scoring an open task uses "now". Every value
comes from the module's commit history up to that moment, so no future information leaks in.
"""

from datetime import datetime

from app.core.timeutils import as_utc
from app.db.models import Task
from app.services.risk import History, risk_as_of

FEATURE_VERSION = 2
RECENT_DAYS = 90
MAX_QUIET_DAYS = 365  # "nobody else touched it" is capped at one year

# Readable names for the model card and the evaluation page.
FEATURE_LABELS: dict[str, str] = {
    "estimate_hours": "Estimate size (hours)",
    "module_risk_score": "Module knowledge risk",
    "bus_factor": "People needed for the module",
    "recent_commits_90d": "Module changes in the last 90 days",
    "contributor_count": "People who have worked on the module",
    "days_since_other_contributor": "Days since anyone but the lead changed the module",
    "task_type": "Task type",
}


def history_features(history: History, when: datetime) -> dict:
    """Knowledge and activity signals for one module as of ``when``."""
    knowledge = risk_as_of(history, when)
    past = [(code, made_at) for _, code, made_at in history if made_at <= when]
    lead = knowledge["holders"][0] if knowledge["holders"] else None
    others = [made_at for code, made_at in past if code != lead]
    quiet = (when - max(others)).days if others else MAX_QUIET_DAYS
    return {
        "module_risk_score": knowledge["risk_score"],
        "bus_factor": knowledge["bus_factor"],
        "recent_commits_90d": sum(1 for _, made_at in past if (when - made_at).days < RECENT_DAYS),
        "contributor_count": len({code for code, _ in past}),
        "days_since_other_contributor": min(MAX_QUIET_DAYS, max(0, quiet)),
    }


def task_features(task: Task, history: History, *, as_of: datetime | None = None) -> dict:
    """Inputs known when the task was opened (or at ``as_of`` for open tasks being scored)."""
    when = as_of or as_utc(task.opened_at)
    return {
        "estimate_hours": float(task.estimate_hours or 0),
        **history_features(history, when),
        "task_type": task.task_type,
    }
