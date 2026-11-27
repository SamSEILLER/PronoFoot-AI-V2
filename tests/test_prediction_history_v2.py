import math

from pronofoot.prediction_history_v2 import _evaluate, _method_c_expected_goals, _poisson_over15, _team_metrics


def test_v2_poisson_over15_probability_formula():
    lam = 2.2
    expected = 1 - math.exp(-lam) * (1 + lam)
    assert _poisson_over15(lam) == expected


def test_v2_estimate_status_and_probability():
    goals = {"status": "estimated", "lambda_home": 1.0, "lambda_away": 1.2}
    result = _evaluate(goals)
    assert result["status"] == "estimated"
    assert result["lambda_total"] == 2.2
    assert result["probability_over_1_5_pct"] == round((1 - math.exp(-2.2) * 3.2) * 100, 2)


def test_v2_unavailable_when_poisson_inputs_missing():
    result = _evaluate({"status": "unavailable", "reason": "insufficient_recent_samples"})
    assert result == {"status": "unavailable", "reason": "insufficient_recent_samples"}


def test_team_metrics_capped_to_recent_10():
    history = [{"kickoff": None, "gf": 2, "ga": 1, "over_1_5": True}] * 5 + [
        {"kickoff": None, "gf": 0, "ga": 0, "over_1_5": False}
    ] * 5
    metrics = _team_metrics(history)
    assert metrics["matches_recent"] == 10
    assert metrics["over_1_5_percentage"] == 50
    assert metrics["goals_for_per_match"] == 1
    assert metrics["goals_against_per_match"] == 0.5

def test_v2_method_c_venue_attack_defence_lambda_calculation():
    features = {
        "home": {"selected_source": "venue", "selected": {
            "played": 3, "goals_for_per_match": 1.5, "goals_against_per_match": 1.0}},
        "away": {"selected_source": "venue", "selected": {
            "played": 4, "goals_for_per_match": 1.2, "goals_against_per_match": 1.4}},
        "competition": {"home": {}, "away": {}},
    }
    result = _method_c_expected_goals(features)
    assert result["status"] == "estimated"
    assert result["lambda_home"] == 1.45
    assert result["lambda_away"] == 1.1
    assert result["total_expected_goals"] == 2.55


def test_v2_method_c_unavailable_below_minimum_venue_sample():
    features = {
        "home": {"selected": {"played": 1, "goals_for_per_match": 2.0, "goals_against_per_match": 1.0}},
        "away": {"selected": {"played": 2, "goals_for_per_match": 1.0, "goals_against_per_match": 1.0}},
    }
    result = _method_c_expected_goals(features)
    assert result == {"status": "unavailable", "reason": "insufficient_venue_samples"}


def test_v2_does_not_create_retroactive_snapshots_for_past_matches(tmp_path):
    import json
    from datetime import UTC, datetime
    from pronofoot.prediction_history_v2 import build_prediction_history_v2

    processed = tmp_path / "data/processed"
    processed.mkdir(parents=True)
    source = processed / "prediction-history.json"
    source.write_text(json.dumps({"records": [{
        "match_id": "past", "competition": "test", "season": "2026/2027",
        "kickoff_utc": "2026-08-01T12:00:00Z", "home_team": "Alpha", "away_team": "Beta"
    }]}), encoding="utf-8")
    result = build_prediction_history_v2(tmp_path, datetime(2026, 11, 27, tzinfo=UTC))
    assert result["records"] == []
    assert (processed / "prediction-history-v2.json").exists()


def test_v2_existing_prediction_is_immutable_but_actual_result_updates(tmp_path):
    import json
    from datetime import UTC, datetime
    from pronofoot.prediction_history_v2 import build_prediction_history_v2

    processed = tmp_path / "data/processed"
    processed.mkdir(parents=True)
    target = {"match_id": "future", "competition": "test", "season": "2026/2027",
              "kickoff_utc": "2026-12-01T12:00:00Z", "home_team": "Alpha", "away_team": "Beta",
              "actual": {"home_score": 2, "away_score": 1}, "evaluation_status": "evaluated"}
    (processed / "prediction-history.json").write_text(json.dumps({"records": [target]}), encoding="utf-8")
    old = {"match_id": "future", "kickoff_utc": target["kickoff_utc"],
           "prediction": {"over_1_5": "estimated", "probability_over_1_5_pct": 64.2},
           "model": {"lambda_home": 0.8, "lambda_away": 0.9},
           "actual": {"home_score": None, "away_score": None}, "evaluation_status": "pending"}
    (processed / "prediction-history-v2.json").write_text(json.dumps({"records": [old]}), encoding="utf-8")
    result = build_prediction_history_v2(tmp_path, datetime(2026, 11, 27, tzinfo=UTC))
    record = result["records"][0]
    assert record["prediction"]["probability_over_1_5_pct"] == 64.2
    assert record["model"]["lambda_home"] == 0.8
    assert record["actual"] == target["actual"]
    assert record["evaluation_status"] == "evaluated"
