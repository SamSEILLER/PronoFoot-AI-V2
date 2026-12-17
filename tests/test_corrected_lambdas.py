from pronofoot.corrected_lambdas import calculate_corrected_lambdas


def test_corrected_lambdas_replace_only_team_rates_and_keep_competition_baselines():
    base = {
        "status": "estimated",
        "lambda_home": 2.25,
        "lambda_away": 2.25,
        "competition_baselines": {
            "home_goals_per_match": 2.0,
            "away_goals_per_match": 1.5,
        },
        "samples": {"home_venue": 5, "away_venue": 5, "competition": 80},
    }
    strength = {
        "status": "estimated",
        "home": {
            "status": "estimated",
            "goals_scored_corrected_per_match": 1.8,
            "goals_conceded_corrected_per_match": 0.6,
        },
        "away": {
            "status": "estimated",
            "goals_scored_corrected_per_match": 1.2,
            "goals_conceded_corrected_per_match": 1.6,
        },
    }

    result = calculate_corrected_lambdas(base, strength)

    assert result["status"] == "estimated"
    assert result["lambda_home"] == 1.44  # 1.8 * 1.6 / 2.0
    assert result["lambda_away"] == 0.48  # 1.2 * 0.6 / 1.5
    assert result["lambda_total"] == 1.92
    assert result["competition_baselines"] == base["competition_baselines"]
    assert result["samples"] == base["samples"]


def test_corrected_lambdas_are_unavailable_when_either_source_is_unavailable():
    assert calculate_corrected_lambdas(
        {"status": "unavailable"}, {"status": "estimated"}
    ) == {"status": "unavailable", "reason": "base_lambdas_unavailable"}
    assert calculate_corrected_lambdas(
        {"status": "estimated"}, {"status": "unavailable"}
    ) == {"status": "unavailable", "reason": "opponent_strength_unavailable"}


def test_corrected_lambdas_reject_missing_or_invalid_rates():
    base = {
        "status": "estimated",
        "competition_baselines": {
            "home_goals_per_match": 2.0,
            "away_goals_per_match": 1.5,
        },
    }
    strength = {
        "status": "estimated",
        "home": {"status": "estimated", "goals_scored_corrected_per_match": 1.0},
        "away": {"status": "estimated", "goals_scored_corrected_per_match": 1.0},
    }

    result = calculate_corrected_lambdas(base, strength)

    assert result == {"status": "unavailable", "reason": "invalid_required_inputs"}
