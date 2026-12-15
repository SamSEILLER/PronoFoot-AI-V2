from math import exp
import pytest

from pronofoot.btts_v2 import btts_probability, predict_btts, estimate_expected_goals


def test_btts_probability_uses_both_team_scoring_probabilities():
    lh, la = 1.4, 1.1
    expected = (1 - exp(-lh)) * (1 - exp(-la))
    assert btts_probability(lh, la) == pytest.approx(expected)


def test_btts_probability_zero_lambda_is_zero():
    assert btts_probability(0, 1.5) == 0


def test_btts_probability_rejects_invalid_lambda():
    with pytest.raises(ValueError):
        btts_probability(-0.1, 1.0)


def test_btts_selection_threshold_is_65_percent():
    result = predict_btts({"status": "estimated", "lambda_home": 2.0, "lambda_away": 2.0}, 65)
    assert result["market"] == "btts"
    assert result["threshold_pct"] == 65
    assert result["selection"] == "OUI"
    assert result["probability_yes"] == pytest.approx((1 - exp(-2)) ** 2 * 100, abs=0.01)


def test_btts_probability_below_40_returns_non():
    result = predict_btts({"status": "estimated", "lambda_home": 0.7, "lambda_away": 0.7}, 70)
    assert result["selection"] == "NON"


def test_expected_goals_requires_two_matches_each_side():
    features = {
        "home": {"venue": {"played": 1, "goals_for_per_match": 1, "goals_against_per_match": 1}},
        "away": {"venue": {"played": 2, "goals_for_per_match": 1, "goals_against_per_match": 1}},
        "competition": {
            "home": {"played": 4, "goals_for_per_match": 1.4},
            "away": {"played": 4, "goals_for_per_match": 1.1},
        },
    }
    assert estimate_expected_goals(features)["reason"] == "insufficient_team_venue_history"
