"""Remaining work against the calendar, and who could help."""

from collections import Counter
from datetime import UTC, date, datetime

from app.analytics.schedule import remaining_work, task_schedule, working_days
from app.ingestion.task_import import read_tasks
from app.services.demo import create_demo_project

from .conftest import GOOD_PASSWORD

MONDAY = datetime(2026, 12, 7, 9, tzinfo=UTC)


def schedule(**overrides):
    values = {
        "estimate": 20.0,
        "logged": 4.0,
        "predicted_effort": None,
        "remaining_estimate": None,
        "due_at": datetime(2026, 12, 11, tzinfo=UTC),  # Friday: 5 working days
        "now": MONDAY,
        "capacity_hours_per_day": 6.0,
        "module": "core",
        "holders": ["A", "B"],
        "shares": {"A": 0.6, "B": 0.4},
        "bus_factor": 2,
    }
    values.update(overrides)
    return task_schedule(**values)


def test_working_days_skip_weekends():
    assert working_days(date(2026, 12, 7), date(2026, 12, 11)) == 5
    assert working_days(date(2026, 12, 7), date(2026, 12, 14)) == 6
    assert working_days(date(2026, 12, 12), date(2026, 12, 13)) == 0
    assert working_days(date(2026, 12, 8), date(2026, 12, 7)) == 0


def test_remaining_prefers_the_assignees_own_estimate():
    assert remaining_work(estimate=20, logged=4, predicted_effort=30, remaining_estimate=3)[0] == 3
    assert (
        remaining_work(estimate=20, logged=4, predicted_effort=30, remaining_estimate=None)[0] == 26
    )
    assert (
        remaining_work(estimate=20, logged=4, predicted_effort=None, remaining_estimate=None)[0]
        == 16
    )
    assert (
        remaining_work(estimate=None, logged=4, predicted_effort=None, remaining_estimate=None)[0]
        is None
    )


def test_on_track_tight_and_likely_late():
    assert schedule()["status"] == "on track"  # 16 h left, 30 h available
    assert schedule(remaining_estimate=26.0)["status"] == "tight"
    late = schedule(remaining_estimate=70.0)
    assert late["status"] == "likely late"
    assert late["hours_available"] == 30
    assert late["extra_people"] == 2  # 70 h needs three people's 30 h
    assert "A (60%)" in late["advice"] and "B (40%)" in late["advice"]


def test_single_expert_module_warns_about_ramp_up():
    late = schedule(remaining_estimate=70.0, holders=["A"], shares={"A": 1.0}, bus_factor=1)
    assert late["ramp_up"] == "high"
    assert "Only A knows core" in late["advice"]
    assert "ramp-up" in late["advice"]


def test_overdue_no_due_date_and_unknown():
    assert schedule(due_at=datetime(2026, 12, 1, tzinfo=UTC))["status"] == "overdue"
    assert schedule(due_at=None)["status"] == "no due date"
    assert schedule(estimate=None)["status"] == "unknown"


def test_budget_warning_at_three_quarters():
    assert schedule(logged=15.0)["warnings"]
    assert "over budget" in schedule(logged=25.0)["warnings"][0]
    assert schedule(logged=10.0)["warnings"] == []


def test_csv_due_date_and_jira_remaining_seconds():
    text = (
        "Issue key,Summary,Status,Created,Due Date,Remaining Estimate\n"
        "A-1,Open one,In Progress,2026-11-01,2026-12-20,7200\n"
        "A-2,Done one,Done,2026-11-01,2026-11-20,3600\n"
    )
    rows, errors = read_tasks(text.replace("Done,2026-11-01,", "Done,2026-11-01,"), now=MONDAY)
    # The done row has no resolved date column, so it is rejected; the open row parses.
    assert [r.key for r in rows] == ["A-1"]
    assert rows[0].due_at == datetime(2026, 12, 20, tzinfo=UTC)
    assert rows[0].remaining_hours == 2
    assert errors and errors[0].key == "A-2"


def _admin_headers(client, make_user):
    make_user(email="admin@example.com", role="admin")
    token = client.post(
        "/auth/login", json={"email": "admin@example.com", "password": GOOD_PASSWORD}
    ).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_demo_tasks_carry_a_schedule_and_capacity_is_editable(client, db_session, make_user):
    project = create_demo_project(db_session, name="Demo", task_count=400)
    db_session.commit()
    headers = _admin_headers(client, make_user)
    url = f"/projects/{project['id']}/tasks/at-risk?include_low=true"
    statuses = Counter(
        task["schedule"]["status"] for task in client.get(url, headers=headers).json()
    )
    assert statuses["no due date"] and statuses["on track"]
    late = statuses["likely late"] + statuses["overdue"]
    assert late > 0
    overview = client.get(f"/projects/{project['id']}/overview", headers=headers).json()
    assert overview["summary"]["likely_late_tasks"] == late

    assert client.get("/admin/settings", headers=headers).json()["capacity_hours_per_day"] == 6
    saved = client.put("/admin/settings", json={"capacity_hours_per_day": 3}, headers=headers)
    assert saved.status_code == 200
    assert saved.json()["capacity_hours_per_day"] == 3
    after = Counter(task["schedule"]["status"] for task in client.get(url, headers=headers).json())
    assert after["likely late"] >= statuses["likely late"]
    assert client.put("/admin/settings", json={}, headers=headers).status_code == 422
    too_many = client.put("/admin/settings", json={"capacity_hours_per_day": 20}, headers=headers)
    assert too_many.status_code == 422
