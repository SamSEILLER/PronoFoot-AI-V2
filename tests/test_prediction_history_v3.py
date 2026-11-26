from pronofoot.prediction_history_v3 import _evaluate, _team_metrics


def test_v3_all_conditions_required():
    good = {"matches_frequency": 10, "over_1_5_count": 9, "over_1_5_percentage": 90,
            "matches_team_stats": 5, "goals_for_per_match": 1.6, "goals_against_per_match": 1.1,
            "frequency_window": 10, "team_stats_window": 5}
    assert _evaluate(good, good) == ("yes", [])


def test_v3_strict_thresholds():
    boundary = {"matches_frequency": 10, "over_1_5_count": 8, "over_1_5_percentage": 80,
                "matches_team_stats": 5, "goals_for_per_match": 1.5, "goals_against_per_match": 1.0,
                "frequency_window": 10, "team_stats_window": 5}
    status, reasons = _evaluate(boundary, boundary)
    assert status == "no"
    assert "home_over_1_5_below_85" in reasons
    assert "home_goals_for_not_above_1_5" in reasons
    assert "home_goals_against_not_above_1" in reasons


def test_team_stats_and_frequency_use_distinct_windows():
    history = [(None, 2, 1, True)] * 5 + [(None, 0, 0, False)] * 5
    metrics = _team_metrics(history)
    assert metrics["matches_frequency"] == 10
    assert metrics["over_1_5_percentage"] == 50
    assert metrics["matches_team_stats"] == 5
    assert metrics["goals_for_per_match"] == 2
    assert metrics["goals_against_per_match"] == 1
