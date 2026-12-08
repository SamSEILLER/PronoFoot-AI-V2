from datetime import UTC, datetime, timedelta

from pronofoot.over_2_5_v2_1 import DEFAULT_CONFIG, assess_team_rest, adjust_probability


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
    assert DEFAULT_CONFIG["selection"]["minimum_probability_pct"] == 70.0
    result = adjust_probability(75, {"points": -4}, {"points": -3}, 65)
    assert result["probability_yes"] == 68
    assert result["fatigue_adjustment_points"] == -7
    assert result["selection"] == "OUI"


def test_both_teams_maximum_penalty():
    result = adjust_probability(75, {"points": -4}, {"points": -4}, 65)
    assert result["probability_yes"] == 67
    assert result["fatigue_adjustment_points"] == -8


def test_unavailable_team_does_not_invent_fatigue():
    result = assess_team_rest("missing", datetime(2026, 12, 10, tzinfo=UTC), {})
    assert result["status"] == "unavailable"
    assert result["points"] == 0


def test_uses_all_competitions_present_in_team_history():
    kickoff = datetime(2026, 12, 10, tzinfo=UTC)
    index = {"team": {"matches": [
        {"date": "2026-12-01T12:00:00Z", "competition_slug": "league"},
        {"date": "2026-12-09T12:00:00Z", "competition_slug": "cup"},
    ]}}
    result = assess_team_rest("Team", kickoff, index)
    assert result["rest_days"] == 0.5
    assert result["points"] == -4
