from datetime import UTC, datetime, timedelta

from pronofoot.rest_adjustment import apply_rest_adjustment, _adjustment_for_rest


def test_rest_bands_cover_penalties_neutral_and_bonus():
    assert _adjustment_for_rest(12) == -8.0
    assert _adjustment_for_rest(36) == -5.0
    assert _adjustment_for_rest(60) == -2.0
    assert _adjustment_for_rest(80) == 0.0
    assert _adjustment_for_rest(110) == 1.0
    assert _adjustment_for_rest(130) == 2.0
    assert _adjustment_for_rest(144) == 2.0
    assert _adjustment_for_rest(145) == 3.0


def _match(team_id, kickoff):
    return {
        "status": "finished",
        "kickoff_utc": kickoff.isoformat().replace("+00:00", "Z"),
        "home_team_id": team_id,
        "away_team_id": "opponent-" + team_id,
    }


def test_adjustment_combines_both_teams_and_updates_probability():
    kickoff = datetime(2026, 12, 15, 20, tzinfo=UTC)
    history = [
        _match("home-id", kickoff - timedelta(hours=20)),
        _match("away-id", kickoff - timedelta(hours=130)),
    ]
    fixture = {
        "kickoff_utc": kickoff.isoformat().replace("+00:00", "Z"),
        "home_team_id": "home-id",
        "away_team_id": "away-id",
    }
    result = apply_rest_adjustment(
        {"status": "available", "probability_yes": 80.0, "probability_no": 20.0,
         "threshold_pct": 65.0, "selection": "OUI"},
        history, fixture,
    )
    assert result["rest_adjustment"]["raw_total_adjustment_pct"] == -6.0
    assert result["rest_adjustment"]["applied_adjustment_pct"] == -6.0
    assert result["probability_yes_before_rest_adjustment"] == 80.0
    assert result["probability_yes"] == 75.2
    assert result["probability_no"] == 24.8
    assert result["selection"] == "OUI"


def test_combined_penalty_is_capped_at_minus_twelve_percent():
    kickoff = datetime(2026, 12, 15, 20, tzinfo=UTC)
    history = [
        _match("home-id", kickoff - timedelta(hours=20)),
        _match("away-id", kickoff - timedelta(hours=18)),
    ]
    fixture = {
        "kickoff_utc": kickoff.isoformat().replace("+00:00", "Z"),
        "home_team_id": "home-id",
        "away_team_id": "away-id",
    }
    result = apply_rest_adjustment(
        {"status": "available", "probability_yes": 80.0, "probability_no": 20.0,
         "threshold_pct": 65.0, "selection": "OUI"},
        history, fixture,
    )
    assert result["rest_adjustment"]["raw_total_adjustment_pct"] == -16.0
    assert result["rest_adjustment"]["applied_adjustment_pct"] == -12.0
    assert result["probability_yes"] == 70.4


def test_adjusted_probability_pair_sums_to_exactly_one_hundred_after_rounding():
    kickoff = datetime(2026, 12, 15, 20, tzinfo=UTC)
    history = [
        _match("home-id", kickoff - timedelta(hours=200)),
        _match("away-id", kickoff - timedelta(hours=200)),
    ]
    fixture = {
        "kickoff_utc": kickoff.isoformat().replace("+00:00", "Z"),
        "home_team_id": "home-id",
        "away_team_id": "away-id",
    }
    result = apply_rest_adjustment(
        {"status": "available", "probability_yes": 6.3, "probability_no": 93.7,
         "threshold_pct": 65.0, "selection": "NON"},
        history, fixture,
    )
    assert result["probability_yes"] == 6.62
    assert result["probability_no"] == 93.38
    assert round(result["probability_yes"] + result["probability_no"], 2) == 100.0


def test_missing_rest_data_is_reported_not_invented():
    fixture = {"kickoff_utc": "2026-12-15T20:00:00Z", "home_team": "Home", "away_team": "Away"}
    result = apply_rest_adjustment(
        {"status": "available", "probability_yes": 70.0, "probability_no": 30.0,
         "threshold_pct": 65.0, "selection": "OUI"},
        [], fixture,
    )
    assert result["rest_adjustment"]["status"] == "partial"
    assert result["rest_adjustment"]["applied_adjustment_pct"] == 0.0
    assert result["probability_yes"] == 70.0
