import json
from datetime import UTC, datetime

from pronofoot.prediction_history import _poisson_market_probabilities, _tier, build_prediction_history


def test_tier_thresholds_and_minimum_sample():
    assert _tier(80, 80, 5, 5) == 1
    assert _tier(70, 79, 5, 10) == 2
    assert _tier(60, 59, 5, 5) == 3
    assert _tier(59, 59, 5, 5) == 4
    assert _tier(100, 100, 4, 10) is None


def test_only_j_minus_one_snapshot_is_archived_and_immutable(tmp_path):
    matches_dir = tmp_path / "data/processed/matches"
    matches_dir.mkdir(parents=True)
    rows = []
    for i in range(10):
        rows.append({
            "match_id": f"h{i}", "kickoff_utc": f"2026-08-{i+1:02d}T12:00:00Z",
            "home_team_id": "a", "away_team_id": f"x{i}", "home_score": 2 if i % 2 == 0 else 0,
            "away_score": 1 if i % 3 == 0 else 0, "status": "finished", "season": "2026/2027"
        })
        rows.append({
            "match_id": f"b{i}", "kickoff_utc": f"2026-08-{i+1:02d}T13:00:00Z",
            "home_team_id": "b", "away_team_id": f"y{i}", "home_score": 1 if i % 2 == 0 else 0,
            "away_score": 1 if i % 3 == 0 else 0, "status": "finished", "season": "2026/2027"
        })
    (matches_dir / "test.json").write_text(json.dumps(rows), encoding="utf-8")
    pred = {"matches": {"f1": {
        "match_id": "f1", "competition_slug": "test", "season": "2026/2027",
        "kickoff_utc": "2026-08-12T12:00:00Z", "home_team": "Alpha", "home_team_id": "a",
        "away_team": "Beta", "away_team_id": "b",
        "expected_goals": {"status": "estimated", "lambda_home": 1.2, "lambda_away": 0.8}
    }}}
    processed = tmp_path / "data/processed"
    (processed / "goal-predictions.json").write_text(json.dumps(pred), encoding="utf-8")

    early = build_prediction_history(tmp_path, datetime(2026, 8, 9, tzinfo=UTC))
    assert early["records"] == []
    first = build_prediction_history(tmp_path, datetime(2026, 8, 11, tzinfo=UTC))
    record = first["records"][0]
    assert record["snapshot_stage"] == "J-1"
    assert set(record["prediction"]) >= {"over_1_5", "over_2_5", "btts"}
    for market in ("over_1_5", "over_2_5", "btts"):
        assert isinstance(record["prediction"][market]["probability"], float)
        assert isinstance(record["prediction"][market]["pick"], bool)
        assert record["prediction"][market]["pick_threshold"] == 0.70
    original = json.dumps(record["prediction"], sort_keys=True)

    rows.append({"match_id":"f1","kickoff_utc":"2026-08-12T12:00:00Z","home_team_id":"a","away_team_id":"b","home_score":1,"away_score":1,"status":"finished","season":"2026/2027"})
    (matches_dir / "test.json").write_text(json.dumps(rows), encoding="utf-8")
    later = build_prediction_history(tmp_path, datetime(2026, 8, 13, tzinfo=UTC))
    assert json.dumps(later["records"][0]["prediction"], sort_keys=True) == original
    assert later["records"][0]["evaluation_status"] == "evaluated"
    assert later["records"][0]["actual"] == {"home_score": 1, "away_score": 1}


def test_poisson_probabilities_cover_all_goal_markets():
    probabilities = _poisson_market_probabilities({
        "status": "estimated", "lambda_home": 1.2, "lambda_away": 0.8
    })
    assert probabilities is not None
    assert probabilities["over_1_5"] == round(1 - __import__("math").exp(-2.0) * 3.0, 12)
    assert probabilities["over_2_5"] == round(1 - __import__("math").exp(-2.0) * 5.0, 12)
    assert probabilities["btts"] == round(
        (1 - __import__("math").exp(-1.2)) * (1 - __import__("math").exp(-0.8)), 12
    )
    assert _poisson_market_probabilities({"status": "unavailable"}) is None
