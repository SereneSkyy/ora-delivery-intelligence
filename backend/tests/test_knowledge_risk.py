"""Hand-checked numbers for the knowledge-risk maths."""

from app.analytics.knowledge_risk import module_risk, simulate_leaver
from app.ingestion.git_import import module_for_path


def test_bus_factor_is_people_needed_for_80_percent():
    # shares 50/30/20: 50 < 80, 50+30 = 80 -> two people
    result = module_risk({"A": 5, "B": 3, "C": 2})
    assert result["bus_factor"] == 2
    assert result["holders"] == ["A", "B", "C"]
    # 0.65 * (1 - 2/5) + 0.35 * (0.25 + 0.09 + 0.04) = 0.39 + 0.133 = 0.523
    assert result["risk_score"] == 52.3


def test_single_owner_is_high_but_not_maximum():
    result = module_risk({"A": 10})
    assert result["bus_factor"] == 1
    assert result["risk_score"] == 87.0  # 0.65 * 0.8 + 0.35 * 1.0


def test_even_team_is_low_risk():
    # five equal shares: four people are needed for 80%; 0.65 * 0.2 + 0.35 * 0.2 = 0.20
    result = module_risk({c: 1 for c in "ABCDE"})
    assert result["bus_factor"] == 4
    assert result["risk_score"] == 20.0


def test_little_history_is_capped_below_high():
    result = module_risk({"A": 1}, commit_count=1)
    assert result["evidence"] == "limited"
    assert result["risk_score"] < 60


def test_leaver_who_is_not_the_only_holder_changes_risk():
    sim = simulate_leaver({"A": 8, "B": 1, "C": 1}, "A")
    assert sim["before"]["bus_factor"] == 1
    assert sim["after"]["bus_factor"] == 2
    assert not sim["orphaned"]


def test_sole_contributor_leaving_orphans_the_module_instead_of_zero_risk():
    """Regression: this used to report risk 0 (an improvement) when the only holder left."""
    sim = simulate_leaver({"A": 10}, "A")
    assert sim["orphaned"] is True
    assert sim["after"]["risk_score"] == 100.0
    assert sim["risk_change"] == 13.0


def test_modules_are_directories_not_file_names():
    assert module_for_path("django/db/models/query.py") == "django/db"
    assert module_for_path("docs/conf.py") == "docs"
    assert module_for_path("setup.py") == "(root)"
    assert module_for_path("tests/queries/test_q.py") == "tests/queries"
