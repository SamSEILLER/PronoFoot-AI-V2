from datetime import UTC, datetime, timedelta

from pronofoot.btts_v2_1 import assess_team_rest, adjust_probability


def team_index(kickoff, hours):
    date = (kickoff - timedelta(hours=hours)).isoformat().replace("+00:00", "Z")
    return {"team": {"matches": [{"date": date}]}}


def test_new_rest_scale_boundaries():
    kickoff = datetime(2026, 12, 10, tzinfo=UTC)
    cases = [
        (24, "très élevé", -4), (48, "élevé", -3),
        (72, "modéré", -2), (96, "faible", -1),
        (120, "très faible", 0), (168, "très faible", 0),
    ]
    for hours, category, points in cases:
        result = assess_team_rest("Team", kickoff, team_index(kickoff, hours))
        assert result["category"] == category
        assert result["points"] == points


def test_probability_adjustment_sums_both_teams():
    result = adjust_probability(80, {"points": -4}, {"points": -3}, 70)
    assert result["base_probability_yes"] == 80
    assert result["probability_yes"] == 73
    assert result["probability_no"] == 27
    assert result["fatigue_adjustment_points"] == -7
    assert result["selection"] == "OUI"


def test_both_teams_maximum_penalty():
    result = adjust_probability(80, {"points": -4}, {"points": -4}, 70)
    assert result["probability_yes"] == 72
    assert result["fatigue_adjustment_points"] == -8


def test_unavailable_team_does_not_invent_fatigue():
    result = assess_team_rest("missing", datetime(2026, 12, 10, tzinfo=UTC), {})
    assert result["status"] == "unavailable"
    assert result["points"] == 0


def test_adjustment_clamps_probability_to_valid_range():
    result = adjust_probability(2, {"points": -4}, {"points": -4}, 70)
    assert result["probability_yes"] == 0
    assert result["probability_no"] == 100


def test_probability_no_threshold_is_strictly_greater_than_70():
    exact = adjust_probability(30, {"points": 0}, {"points": 0}, 70)
    above = adjust_probability(29.99, {"points": 0}, {"points": 0}, 70)
    assert exact["probability_no"] == 70
    assert exact["selection"] == "NEUTRE"
    assert above["probability_no"] > 70
    assert above["selection"] == "NON"
