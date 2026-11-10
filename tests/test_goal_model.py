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
    assert result["lambda_home"] > 1.5
    assert result["lambda_away"] < 1.2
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
