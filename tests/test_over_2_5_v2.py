import json
from datetime import UTC, datetime

import pytest

from pronofoot.over_2_5_v2 import (
    DEFAULT_CONFIG,
    estimate_expected_goals,
    over_2_5_probability,
    predict_o25,
    build_predictions,
)


def _features():
    return {
        "home": {"venue": {"played": 10, "goals_for_per_match": 2.0, "goals_against_per_match": 1.0}},
        "away": {"venue": {"played": 10, "goals_for_per_match": 1.0, "goals_against_per_match": 1.5}},
        "competition": {
            "home": {"played": 20, "goals_for_per_match": 1.5},
            "away": {"played": 20, "goals_for_per_match": 1.2},
        },
    }


def test_over_15_poisson_known_value():
    assert over_2_5_probability(1.75, 1.0) == pytest.approx(
        1 - __import__("math").exp(-2.75) * (1 + 2.75 + (2.75 ** 2 / 2))
    )


def test_over_15_probability_validates_lambdas():
    assert over_2_5_probability(0, 0) == 0
    with pytest.raises(ValueError):
        over_2_5_probability(-0.1, 1.0)
    with pytest.raises(ValueError):
        over_2_5_probability(float("nan"), 1.0)


def test_expected_goals_use_observed_venue_attack_and_defence_without_smoothing():
    result = estimate_expected_goals(_features())
    assert result["status"] == "estimated"
    # Raw observed venue averages are used directly; no prior-match smoothing.
    assert result["lambda_home"] == pytest.approx(2.0, abs=0.0001)
    assert result["lambda_away"] == pytest.approx(0.8333, abs=0.0001)
    assert result["calibration_status"] == "not_calibrated"


def test_expected_goals_unavailable_when_team_venue_history_is_too_small():
    features = _features()
    features["home"]["venue"]["played"] = 1
    result = estimate_expected_goals(features)
    assert result["status"] == "unavailable"
    assert result["reason"] == "insufficient_team_venue_history"


def test_expected_goals_do_not_require_five_competition_matches():
    features = _features()
    features["competition"]["home"]["played"] = 1
    features["competition"]["away"]["played"] = 1
    result = estimate_expected_goals(features)
    assert result["status"] == "estimated"


def test_expected_goals_does_not_fallback_to_overall_team_rates():
    features = _features()
    del features["home"]["venue"]
    result = estimate_expected_goals(features)
    assert result["status"] == "unavailable"


def test_prediction_threshold_is_fixed_and_inclusive():
    assert DEFAULT_CONFIG["selection"]["minimum_probability_pct"] == 65.0
    market = predict_o25({"status": "estimated", "lambda_home": 1.5, "lambda_away": 1.0}, 65)
    assert market["status"] == "available"
    assert market["threshold_pct"] == 65
    assert market["selection"] == ("OUI" if market["probability_yes"] >= 65 else "NON" if market["probability_yes"] < 40 else "NEUTRE")


def test_prediction_preserves_unavailable_expected_goals():
    assert predict_o25({"status": "unavailable"}) == {
        "status": "unavailable", "reason": "expected_goals_unavailable"
    }


def test_build_predictions_uses_only_strictly_prior_history(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "data/processed/matches").mkdir(parents=True)
    (tmp_path / "data/processed/matches_future").mkdir(parents=True)
    (tmp_path / "config/competitions.json").write_text(json.dumps({
        "competitions": [{"slug": "test", "name": "Test"}]
    }))
    history = []
    # Five prior fixtures create a usable competition baseline; each target team
    # also has two prior matches at the relevant venue.
    for i, (home, away, hs, aws) in enumerate([
        ("h", "x1", 2, 1), ("x2", "a", 1, 0), ("h", "x3", 1, 1),
        ("x4", "a", 0, 1), ("x5", "x6", 2, 0),
        ("x7", "x8", 1, 1), ("x9", "x10", 2, 2),
    ]):
        history.append({
            "match_id": f"m{i}", "competition_slug": "test", "season": "2026/2027",
            "kickoff_utc": f"2026-08-{i+1:02d}T12:00:00Z", "status": "finished",
            "home_team_id": home, "away_team_id": away, "home_team": home, "away_team": away,
            "home_score": hs, "away_score": aws,
        })
    # Add a second home appearance for h and second away appearance for a.
    history.extend([
        {"match_id":"mh2","competition_slug":"test","season":"2026/2027","kickoff_utc":"2026-08-08T12:00:00Z","status":"finished","home_team_id":"h","away_team_id":"x11","home_team":"h","away_team":"x11","home_score":1,"away_score":0},
        {"match_id":"ma2","competition_slug":"test","season":"2026/2027","kickoff_utc":"2026-08-09T12:00:00Z","status":"finished","home_team_id":"x12","away_team_id":"a","home_team":"x12","away_team":"a","home_score":0,"away_score":1},
    ])
    future = [{
        "match_id":"future","competition_slug":"test","season":"2026/2027",
        "kickoff_utc":"2026-08-10T12:00:00Z","status":"scheduled",
        "home_team_id":"h","away_team_id":"a","home_team":"h","away_team":"a",
        "home_score":None,"away_score":None,
    }]
    (tmp_path / "data/processed/matches/test.json").write_text(json.dumps(history))
    (tmp_path / "data/processed/matches_future/test.json").write_text(json.dumps(future))
    (tmp_path / "config/o25-v2.json").write_text(json.dumps({
        "selection":{"minimum_probability_pct":65},
        "estimation":{"minimum_team_venue_matches":2,"minimum_competition_matches":5,"prior_matches":5}
    }))
    result = build_predictions(tmp_path, datetime(2026, 8, 10, tzinfo=UTC))
    assert "future" in result["matches"]
    assert result["matches"]["future"]["history_cutoff_exclusive_utc"] == "2026-08-10T12:00:00Z"
    assert result["matches"]["future"]["expected_goals"]["status"] == "estimated"
    assert result["quality"]["fixtures_with_probability"] == 1


def test_expected_goals_use_maximum_ten_recent_team_venue_matches():
    from pronofoot.season_stats import build_pre_match_features

    matches = []
    for i in range(12):
        matches.append({
            "match_id": f"hm{i}", "competition_slug": "league", "season": "2026/2027",
            "kickoff_utc": f"2026-08-{i+1:02d}T12:00:00Z", "status": "finished",
            "home_team_id": "H", "away_team_id": f"A{i}", "home_score": 3 if i < 2 else 1, "away_score": 0,
        })
        matches.append({
            "match_id": f"am{i}", "competition_slug": "league", "season": "2026/2027",
            "kickoff_utc": f"2026-09-{i+1:02d}T12:00:00Z", "status": "finished",
            "home_team_id": f"B{i}", "away_team_id": "A", "home_score": 0, "away_score": 2 if i < 2 else 1,
        })
    matches.append({
        "match_id": "target", "competition_slug": "league", "season": "2026/2027",
        "kickoff_utc": "2026-10-01T12:00:00Z", "status": "scheduled",
        "home_team_id": "H", "away_team_id": "A", "home_score": None, "away_score": None,
    })
    feature = build_pre_match_features(matches)["matches"]["target"]
    assert feature["home"]["venue"]["played"] == 10
    assert feature["away"]["venue"]["played"] == 10

def _verified_weather_payload_for_o25(**hourly):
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


def test_o25_v2_applies_same_experimental_weather_scale():
    from pronofoot.over_2_5_v2 import apply_weather_adjustment

    result = {"status": "available", "probability_yes": 80.0, "probability_no": 20.0,
              "threshold_pct": 65.0, "selection": "OUI"}
    weather = _verified_weather_payload_for_o25(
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


def test_o25_v2_weather_adjustment_requires_verified_stadium():
    from pronofoot.over_2_5_v2 import apply_weather_adjustment

    result = {"status": "available", "probability_yes": 70.0, "probability_no": 30.0,
              "threshold_pct": 65.0, "selection": "OUI"}
    weather = _verified_weather_payload_for_o25(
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

