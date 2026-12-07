"""Knowledge risk weighted by the amount of work, and key-person load."""

from app.analytics.knowledge_risk import module_risk, plain_language_summary
from app.services.risk import add_workload


def rows_for(modules: dict[str, dict[str, float]]):
    """Build module rows the way the risk service does, from {name: {code: activity}}."""
    rows, contributions = [], {}
    for name, activity in modules.items():
        risk = module_risk(activity, commit_count=50)
        rows.append({"id": name, "name": name, **risk, "summary": plain_language_summary(risk)})
        contributions[name] = activity
    people = add_workload(rows, contributions)
    return {row["name"]: row for row in rows}, {p["code"]: p for p in people}


def test_one_owner_of_a_small_module_matters_less_than_of_a_busy_one():
    rows, _ = rows_for(
        {
            "core": {"A": 90.0, "B": 2.0},  # busy, one owner
            "config": {"C": 2.0},  # tiny, one owner
            "api": {"A": 20.0, "B": 20.0, "C": 20.0, "D": 20.0},
        }
    )
    # Same concentration, very different amounts of work.
    assert rows["core"]["risk_score"] > 80 and rows["config"]["risk_score"] > 80
    assert rows["config"]["work_level"] == "minor"
    assert rows["core"]["work_level"] == "above average"
    assert rows["core"]["priority"] == rows["core"]["risk_score"]
    assert rows["config"]["priority"] < 0.3 * rows["config"]["risk_score"]
    assert "matters less" in rows["config"]["summary"]
    assert "% of the project's recent work" in rows["core"]["summary"]
    assert abs(sum(row["work_share"] for row in rows.values()) - 1) < 0.01


def test_key_person_is_the_only_expert_for_several_busy_modules():
    rows, people = rows_for(
        {
            "core": {"A": 100.0},
            "db": {"A": 100.0, "B": 2.0},
            "ui": {"B": 30.0, "C": 30.0, "D": 30.0},
            "docs": {"C": 20.0, "D": 20.0},
        }
    )
    assert people["A"]["key_person"] is True
    assert people["A"]["sole_expert_busy_modules"] == 2
    assert sorted(people["A"]["modules"]) == ["core", "db"]
    assert people["C"]["key_person"] is False
    assert rows["core"]["lead_modules_led"] == 2
    assert "also leads 1 other module" in rows["core"]["summary"]


def test_people_are_ordered_by_how_much_depends_on_them():
    _, people = rows_for(
        {
            "a": {"X": 10.0},
            "b": {"X": 10.0},
            "c": {"Y": 10.0, "Z": 10.0, "W": 10.0},
        }
    )
    assert next(iter(people)) == "X"


def test_modules_without_activity_are_safe():
    rows, people = rows_for({"empty": {}})
    assert rows["empty"]["priority"] == 0
    assert rows["empty"]["work_level"] == "none"
    assert people == {}
