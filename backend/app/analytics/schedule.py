"""Is an open task likely to be finished on time, and who could help?

Plain arithmetic, so a manager can check every number:

- **Remaining work**: the assignee's own remaining estimate when the tracker has one,
  otherwise the predicted total effort minus the time already logged.
- **Time available**: working days (Monday to Friday) from today to the due date, times the
  team's productive hours per day. This assumes one person working on the task full time.
- **Likely late**: more remaining work than time available. The shortfall, divided by the
  time one person has, is the extra help needed *before* anyone learns the code.
- **Who could help**: the people who already know the task's module. If only one person
  does, anyone else needs ramp-up time first (Brooks's law: adding people to late work can
  make it later), so the advice is to pair early or move the date.
"""

import math
from datetime import date, datetime, timedelta

BUDGET_WARNING = 0.75  # warn once three quarters of the estimate has been logged
TIGHT_SHARE = 0.8  # "tight" when the remaining work needs over 80% of the time available
HELPER_LIMIT = 3


def working_days(start: date, end: date) -> int:
    """Monday-to-Friday days from ``start`` to ``end``, both included (0 if end < start)."""
    if end < start:
        return 0
    days = (end - start).days + 1
    full_weeks, extra = divmod(days, 7)
    count = full_weeks * 5
    for offset in range(extra):
        if (start + timedelta(days=full_weeks * 7 + offset)).weekday() < 5:
            count += 1
    return count


def remaining_work(
    *,
    estimate: float | None,
    logged: float | None,
    predicted_effort: float | None,
    remaining_estimate: float | None,
) -> tuple[float | None, str]:
    """Hours of work left on an open task, and where the figure comes from."""
    if remaining_estimate is not None:
        return round(remaining_estimate, 1), "the assignee's remaining estimate"
    spent = logged or 0.0
    if predicted_effort:
        return round(max(0.0, predicted_effort - spent), 1), "predicted effort minus time logged"
    if estimate:
        return round(max(0.0, estimate - spent), 1), "estimate minus time logged"
    return None, "no estimate"


def task_schedule(
    *,
    estimate: float | None,
    logged: float | None,
    predicted_effort: float | None,
    remaining_estimate: float | None,
    due_at: datetime | None,
    now: datetime,
    capacity_hours_per_day: float,
    module: str | None,
    holders: list[str],
    shares: dict[str, float],
    bus_factor: int,
) -> dict:
    remaining, basis = remaining_work(
        estimate=estimate,
        logged=logged,
        predicted_effort=predicted_effort,
        remaining_estimate=remaining_estimate,
    )
    warnings: list[str] = []
    budget_used = None
    if estimate:
        budget_used = round(100 * (logged or 0.0) / estimate)
        if (logged or 0.0) > estimate:
            warnings.append(f"Already {budget_used}% of the estimate: over budget.")
        elif budget_used >= 100 * BUDGET_WARNING:
            warnings.append(f"{budget_used}% of the estimate is used and the task is still open.")
    if predicted_effort and (logged or 0.0) >= predicted_effort and remaining_estimate is None:
        warnings.append("Time logged has reached the predicted effort; ask how much is left.")

    days_left = hours_available = None
    extra_people = 0
    if due_at is None:
        status = "no due date"
    else:
        today, due = now.date(), due_at.date()
        days_left = working_days(today, due)
        hours_available = round(days_left * capacity_hours_per_day, 1)
        if due < today:
            status = "overdue"
        elif remaining is None:
            status = "unknown"
        elif remaining > hours_available:
            status = "likely late"
            per_person = hours_available or capacity_hours_per_day
            extra_people = max(1, math.ceil(remaining / per_person) - 1)
        elif remaining > TIGHT_SHARE * hours_available:
            status = "tight"
        else:
            status = "on track"

    experts = [
        {"code": code, "share": round(shares.get(code, 0.0), 3)}
        for code in holders[:HELPER_LIMIT]
        if shares.get(code, 0.0) >= 0.05
    ]
    return {
        "remaining_hours": remaining,
        "remaining_basis": basis,
        "budget_used_pct": budget_used,
        "due_at": due_at,
        "working_days_left": days_left,
        "hours_available": hours_available,
        "capacity_hours_per_day": capacity_hours_per_day,
        "status": status,
        "extra_people": extra_people,
        "experts": experts,
        "ramp_up": "none known" if not module else ("low" if bus_factor >= 2 else "high"),
        "warnings": warnings,
        "advice": _advice(
            status, remaining, hours_available, extra_people, module, experts, bus_factor
        ),
    }


def _advice(status, remaining, available, extra_people, module, experts, bus_factor) -> str:
    if status == "no due date":
        head = (
            f"About {remaining:g} h of work left. Add a due date to check it against the calendar."
            if remaining is not None
            else "Add an estimate and a due date to check this task against the calendar."
        )
        return head
    if status == "unknown":
        return "There is a due date but no estimate, so remaining work cannot be judged."
    if status == "overdue":
        head = "The due date has passed."
    elif status == "likely late":
        head = (
            f"Likely late: about {remaining:g} h of work left but about {available:g} h of "
            f"working time before the due date. Roughly {extra_people} more person-equivalent "
            "would be needed, before any learning time."
        )
    elif status == "tight":
        return (
            f"Tight: about {remaining:g} h left with about {available:g} h available. "
            "Check progress at the next stand-up."
        )
    else:
        return f"On track: about {remaining:g} h left with about {available:g} h available."
    if not module:
        return head + " The task has no module, so the app cannot say who knows the code."
    names = ", ".join(f"{e['code']} ({round(100 * e['share'])}%)" for e in experts)
    if bus_factor >= 2 and names:
        return (
            head + f" Help is quickest from people who already know {module}: {names}. "
            "If one of them is already on the task, ask the next."
        )
    lead = experts[0]["code"] if experts else "one person"
    return (
        head + f" Only {lead} knows {module} well, so anyone else needs ramp-up time first. "
        "Pair a helper with them early, or agree a later date; adding people at the last "
        "minute often slows work down."
    )
