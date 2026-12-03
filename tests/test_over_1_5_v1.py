from datetime import UTC, datetime

import pytest

from pronofoot.over_1_5_v1 import build_o15_predictions, over_1_5_probability


def _source(lambda_home=1.2, lambda_away=0.9, home_n=10, away_n=8):
    return {
        "matches": {
            "m1": {
                "match_id": "m1",
                "competition_slug": "test-league",
                "season": "2026/2027",
                "kickoff_utc": "2026-12-05T15:00:00Z",
                "home_team": "Home",
                "away_team": "Away",
                "history_cutoff_exclusive_utc": "2026-12-05T15:00:00Z",
                "expected_goals": {
                    "status": "estimated",
                    "lambda_home": lambda_home,
                    "lambda_away": lambda_away,
                    "samples": {"home": home_n, "away": away_n},
                },
            }
        }
    }


def test_over_1_5_poisson_probability_matches_closed_form():
    import math

    total = 2.1
    expected = 1 - math.exp(-total) * (1 + total)
    assert over_1_5_probability(1.2, 0.9) == pytest.approx(expected)


def test_over_1_5_probability_rejects_invalid_lambdas():
    with pytest.raises(ValueError):
        over_1_5_probability(-0.1, 1.0)
    with pytest.raises(ValueError):
        over_1_5_probability(True, 1.0)


def test_o15_candidate_uses_market_specific_threshold_and_sample_gate():
    result = build_o15_predictions(
        _source(),
        {"selection": {"minimum_probability_pct": 60, "minimum_matches_per_team": 5}},
        datetime(2026, 12, 3, tzinfo=UTC),
    )
    row = result["matches"]["m1"]
    assert row["selection_status"] == "candidate"
    assert row["market"] == "over_1_5"
    assert row["calibration_status"] == "not_calibrated"
    assert result["quality"]["selection_candidates"] == 1


def test_o15_rejects_candidate_when_history_is_too_small():
    result = build_o15_predictions(
        _source(home_n=4, away_n=10),
        {"selection": {"minimum_probability_pct": 1, "minimum_matches_per_team": 5}},
    )
    assert result["matches"]["m1"]["selection_status"] == "insufficient_history"
    assert result["quality"]["selection_candidates"] == 0


def test_o15_below_probability_threshold_is_not_selected():
    result = build_o15_predictions(
        _source(lambda_home=0.2, lambda_away=0.2),
        {"selection": {"minimum_probability_pct": 80, "minimum_matches_per_team": 5}},
    )
    assert result["matches"]["m1"]["selection_status"] == "below_threshold"


def test_o15_skips_unavailable_expected_goals_and_bad_source_shape():
    source = {"matches": {
        "missing": {"expected_goals": {"status": "unavailable"}},
        "bad": {"expected_goals": {"status": "estimated", "lambda_home": "2", "lambda_away": 1}},
    }}
    result = build_o15_predictions(source)
    assert result["matches"] == {}
    assert result["quality"]["invalid_expected_goals"] == 2


def test_o15_validates_selection_configuration():
    with pytest.raises(ValueError):
        build_o15_predictions(_source(), {"selection": {"minimum_probability_pct": 101}})
    with pytest.raises(ValueError):
        build_o15_predictions(_source(), {"selection": {"minimum_matches_per_team": 0}})
