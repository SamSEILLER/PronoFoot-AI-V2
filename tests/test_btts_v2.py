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

def _verified_weather_payload_for_btts(**hourly):
    forecast = {
        "time_utc": "2026-12-20T14:00:00+00:00",
        "temperature_2m": 10.0,
        "precipitation_probability": 80,
        "precipitation": 0.0,
        "wind_speed_10m": 10.0,
        "wind_gusts_10m": 20.0,
    }
    forecast.update(hourly)
    return {
        "provider": "Open-Meteo",
        "collection_stage": "J-1",
        "retrieved_at_utc": "2026-12-19T08:00:00Z",
        "stadium": {"status": "verified"},
        "forecast_hour": forecast,
    }


def test_btts_v2_applies_same_experimental_weather_scale():
    from pronofoot.btts_v2 import apply_weather_adjustment

    result = {"status": "available", "probability_yes": 80.0, "probability_no": 20.0,
              "threshold_pct": 65.0, "selection": "OUI"}
    weather = _verified_weather_payload_for_btts(
        precipitation=6.0, precipitation_probability=90,
        wind_speed_10m=42.0, wind_gusts_10m=70.0, temperature_2m=33.0,
    )
    adjusted = apply_weather_adjustment(
        result, weather, {"kickoff_utc": "2026-12-20T14:00:00Z"}
    )
    assert adjusted["probability_yes_before_weather_adjustment"] == 80.0
    assert adjusted["weather_adjustment"]["raw_total_adjustment_pct"] == -2.5
    assert adjusted["weather_adjustment"]["applied_adjustment_pct"] == -2.0
    assert adjusted["probability_yes"] == 78.4
    assert adjusted["probability_no"] == 21.6
    assert len([f for f in adjusted["weather_adjustment"]["factors"] if f["criterion"] == "wind"]) == 1


def test_btts_v2_weather_adjustment_requires_verified_stadium():
    from pronofoot.btts_v2 import apply_weather_adjustment

    result = {"status": "available", "probability_yes": 70.0, "probability_no": 30.0,
              "threshold_pct": 65.0, "selection": "OUI"}
    weather = _verified_weather_payload_for_btts(
        precipitation=8.0, precipitation_probability=95,
        wind_speed_10m=50.0, wind_gusts_10m=75.0, temperature_2m=35.0,
    )
    weather["stadium"]["status"] = "unverified"
    adjusted = apply_weather_adjustment(
        result, weather, {"kickoff_utc": "2026-12-20T14:00:00Z"}
    )
    assert adjusted["probability_yes"] == 70.0
    assert adjusted["weather_adjustment"]["status"] == "unevaluated"
    assert adjusted["weather_adjustment"]["applied_adjustment_pct"] == 0.0

