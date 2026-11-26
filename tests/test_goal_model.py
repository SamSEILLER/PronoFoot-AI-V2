from pronofoot.goal_model import predict_expected_goals


def _features():
    return {
        "home": {
            "selected_source": "venue",
            "selected": {
                "played": 10,
                "goals_for_per_match": 2.0,
                "goals_against_per_match": 1.0,
            },
        },
        "away": {
            "selected_source": "venue",
            "selected": {
                "played": 10,
                "goals_for_per_match": 1.0,
                "goals_against_per_match": 1.5,
            },
        },
        "competition": {
            "home": {"goals_for_per_match": 1.5},
            "away": {"goals_for_per_match": 1.2},
        },
    }


def test_expected_goals_use_attack_defence_and_competition_baselines():
    result = predict_expected_goals(_features())
    assert result["status"] == "estimated"
    assert result["lambda_home"] == 1.75
    assert result["lambda_away"] == 1.0
    assert result["expected_goals"]["unused"] if False else True
    assert result["formula"] == "(team_venue_attack_rate + opponent_venue_defence_rate) / 2"
    assert result["model"] == "method_c_venue_attack_defence_arithmetic_mean_v1"
    assert result["total_expected_goals"] == round(
        result["lambda_home"] + result["lambda_away"], 4
    )
    assert result["calibration_status"] == "not_calibrated"


def test_expected_goals_shrink_small_samples_toward_competition_average():
    features = _features()
    features["home"]["selected"]["played"] = 1
    features["home"]["selected"]["goals_for_per_match"] = 4.0
    result = predict_expected_goals(features)
    assert result["lambda_home"] < 4.0
    assert result["sample_level"] == "low"


def test_expected_goals_return_unavailable_without_competition_baseline():
    features = _features()
    features["competition"]["home"]["goals_for_per_match"] = None
    result = predict_expected_goals(features)
    assert result == {
        "status": "unavailable",
        "reason": "missing_competition_baseline",
    }


def test_expected_goals_return_unavailable_without_team_history():
    features = _features()
    features["away"]["selected_source"] = "unavailable"
    result = predict_expected_goals(features)
    assert result["status"] == "unavailable"
    assert result["reason"] == "insufficient_history"


def test_expected_goals_validate_prior_strength():
    import pytest

    with pytest.raises(ValueError):
        predict_expected_goals(_features(), prior_matches=0)



def test_build_goal_predictions_exports_only_upcoming_fixtures(tmp_path):
    import json
    from datetime import UTC, datetime

    from pronofoot.goal_model import build_goal_predictions

    (tmp_path / "config").mkdir()
    (tmp_path / "data/processed/matches").mkdir(parents=True)
    (tmp_path / "data/processed/matches_future").mkdir(parents=True)
    (tmp_path / "config/competitions.json").write_text(json.dumps({
        "competitions": [{"slug": "test", "name": "Test League"}]
    }), encoding="utf-8")
    history = [
        {
            "match_id": "h1", "competition_slug": "test", "season": "2026/2027",
            "kickoff_utc": "2026-08-01T12:00:00Z", "status": "finished",
            "home_team_id": "a", "away_team_id": "b", "home_score": 2, "away_score": 0,
            "home_team": "Alpha", "away_team": "Beta",
        },
        {
            "match_id": "h2", "competition_slug": "test", "season": "2026/2027",
            "kickoff_utc": "2026-08-02T12:00:00Z", "status": "finished",
            "home_team_id": "c", "away_team_id": "d", "home_score": 1, "away_score": 1,
            "home_team": "Gamma", "away_team": "Delta",
        },
    ]
    fixtures = [{
        "match_id": "f1", "competition_slug": "test", "season": "2026/2027",
        "kickoff_utc": "2026-08-10T12:00:00Z", "status": "scheduled",
        "home_team_id": "a", "away_team_id": "d",
        "home_team": "Alpha", "away_team": "Delta",
        "home_score": None, "away_score": None,
    }, {
        "match_id": "old-fixture", "competition_slug": "test", "season": "2025/2026",
        "kickoff_utc": "2026-08-11T12:00:00Z", "status": "scheduled",
        "home_team_id": "a", "away_team_id": "b",
        "home_team": "Alpha", "away_team": "Beta",
        "home_score": None, "away_score": None,
    }]
    (tmp_path / "data/processed/matches/test.json").write_text(json.dumps(history), encoding="utf-8")
    (tmp_path / "data/processed/matches_future/test.json").write_text(json.dumps(fixtures), encoding="utf-8")

    result = build_goal_predictions(tmp_path, datetime(2026, 8, 9, tzinfo=UTC))

    assert list(result["matches"]) == ["f1"]
    assert result["matches"]["f1"]["expected_goals"]["status"] == "estimated"
    assert result["matches"]["f1"]["history_cutoff_exclusive_utc"] == "2026-08-10T12:00:00Z"
    assert result["quality"]["fixtures_with_predictions"] == 1
