import json
import pytest
from datetime import UTC, datetime

from pronofoot.prediction_history import _rate, _status, build_prediction_history


def test_v1_mean_thresholds_and_minimum_sample():
    assert _status(75, 75, 2, 2) == "yes"
    assert _status(50, 100, 10, 10) == "yes"
    assert _status(50, 50, 2, 2) == "neutral"
    assert _status(49, 50, 2, 2) == "no"
    assert _status(0, 0, 2, 2) == "no"
    assert _status(100, 100, 1, 10) == "unavailable"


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
        prediction = record["prediction"][market]
        assert prediction["status"] in ("yes", "no", "neutral", "unavailable")
        assert prediction["threshold"] == (65 if market == "btts" else 70)
        assert prediction["no_threshold"] == 50
        assert isinstance(prediction["combined_mean_pct"], (int, float))
        assert "tier" not in prediction
        assert "tier_label" not in prediction
        assert "pick" not in prediction
        assert "probability" not in prediction
        assert "pick_threshold" not in prediction
    original = json.dumps(record["prediction"], sort_keys=True)

    rows.append({"match_id":"f1","kickoff_utc":"2026-08-12T12:00:00Z","home_team_id":"a","away_team_id":"b","home_score":1,"away_score":1,"status":"finished","season":"2026/2027"})
    (matches_dir / "test.json").write_text(json.dumps(rows), encoding="utf-8")
    later = build_prediction_history(tmp_path, datetime(2026, 8, 13, tzinfo=UTC))
    assert json.dumps(later["records"][0]["prediction"], sort_keys=True) == original
    assert later["records"][0]["evaluation_status"] == "evaluated"
    assert later["records"][0]["actual"] == {"home_score": 1, "away_score": 1}



def test_rate_only_uses_finished_matches():
    kickoff = datetime(2026, 9, 1, tzinfo=UTC)
    rows = [
        {"match_id": "finished", "kickoff_utc": "2026-08-20T12:00:00Z",
         "season": "2026/2027", "home_team_id": "team", "away_team_id": "x",
         "home_score": 2, "away_score": 1, "status": "finished"},
        {"match_id": "scheduled", "kickoff_utc": "2026-08-21T12:00:00Z",
         "season": "2026/2027", "home_team_id": "team", "away_team_id": "y",
         "home_score": 3, "away_score": 0, "status": "scheduled"},
        {"match_id": "live", "kickoff_utc": "2026-08-22T12:00:00Z",
         "season": "2026/2027", "home_team_id": "team", "away_team_id": "z",
         "home_score": 1, "away_score": 0, "status": "live"},
        {"match_id": "unknown", "kickoff_utc": "2026-08-23T12:00:00Z",
         "season": "2026/2027", "home_team_id": "team", "away_team_id": "q",
         "home_score": 4, "away_score": 2, "status": "unknown"},
    ]
    result = _rate(rows, "team", kickoff, "2026/2027", lambda hs, aws: hs + aws >= 2)
    assert result == {"matches": 1, "count": 1, "percentage": 100}



@pytest.mark.parametrize(
    "scores,expected_hit",
    [
        ((1, 1), False),  # 2 goals: under 2.5
        ((2, 1), True),   # exactly 3 goals: over 2.5
        ((3, 0), True),
        ((0, 3), True),
    ],
)
def test_over_2_5_boundary(scores, expected_hit):
    hs, aws = scores
    rows = [{
        "match_id": "m1", "kickoff_utc": "2026-08-20T12:00:00Z",
        "season": "2026/2027", "home_team_id": "team", "away_team_id": "opponent",
        "home_score": hs, "away_score": aws, "status": "finished",
    }]
    result = _rate(rows, "team", datetime(2026, 9, 1, tzinfo=UTC),
                   "2026/2027", lambda h, a: h + a >= 3)
    assert result["matches"] == 1
    assert result["count"] == int(expected_hit)
    assert result["percentage"] == (100 if expected_hit else 0)


def test_over_2_5_mean_threshold_boundaries():
    assert _status(75, 75, 10, 10) == "yes"
    assert _status(60, 90, 10, 10) == "yes"
    assert _status(50, 50, 10, 10) == "neutral"
    assert _status(49, 50, 10, 10) == "no"


def test_over_2_5_requires_both_teams_and_minimum_sample():
    assert _status(80, 80, 2, 2) == "yes"
    assert _status(50, 50, 2, 2) == "neutral"
    assert _status(100, 100, 1, 10) == "unavailable"
    assert _status(100, 100, 10, 1) == "unavailable"
    assert _status(None, 100, 0, 10) == "unavailable"

@pytest.mark.parametrize(
    "scores,expected_btts",
    [
        ((1, 1), True),
        ((2, 1), True),
        ((1, 2), True),
        ((3, 2), True),
        ((1, 0), False),
        ((0, 1), False),
        ((0, 0), False),
    ],
)
def test_btts_historical_event_definition(scores, expected_btts):
    hs, aws = scores
    rows = [{
        "match_id": "btts-boundary",
        "kickoff_utc": "2026-08-20T12:00:00Z",
        "season": "2026/2027",
        "home_team_id": "team",
        "away_team_id": "opponent",
        "home_score": hs,
        "away_score": aws,
        "status": "finished",
    }]
    result = _rate(
        rows,
        "team",
        datetime(2026, 9, 1, tzinfo=UTC),
        "2026/2027",
        lambda h, a: h >= 1 and a >= 1,
    )
    assert result["matches"] == 1
    assert result["count"] == int(expected_btts)
    assert result["percentage"] == (100 if expected_btts else 0)


def test_btts_v1_uses_65_percent_mean_threshold_and_minimum_two_matches():
    assert _status(65, 65, 2, 2) == "yes"
    assert _status(64.99, 64.99, 2, 2) == "neutral"
    assert _status(50, 50, 2, 2) == "neutral"
    assert _status(49, 50, 2, 2) == "no"
    assert _status(100, 100, 1, 2) == "unavailable"
    assert _status(100, 100, 2, 1) == "unavailable"


def test_o15_o25_v1_thresholds_are_70_and_btts_is_65():
    from pronofoot.prediction_history import MARKET_THRESHOLDS_V1, _market_snapshot
    assert MARKET_THRESHOLDS_V1["over_1_5"] == 70
    assert MARKET_THRESHOLDS_V1["over_2_5"] == 70
    assert MARKET_THRESHOLDS_V1["btts"] == 65
    rows = []
    for i in range(2):
        rows.append({"match_id": f"h{i}", "kickoff_utc": f"2026-08-0{i+1}T12:00:00Z", "season": "2026/2027", "home_team_id": "h", "away_team_id": f"x{i}", "home_score": 2, "away_score": 0, "status": "finished"})
        rows.append({"match_id": f"a{i}", "kickoff_utc": f"2026-08-0{i+1}T13:00:00Z", "season": "2026/2027", "home_team_id": f"y{i}", "away_team_id": "a", "home_score": 0, "away_score": 2, "status": "finished"})
    kickoff = datetime(2026, 8, 3, tzinfo=UTC)
    predicate = lambda hs, aws: hs + aws >= 2
    result = _market_snapshot(rows, "h", "a", kickoff, "2026/2027", predicate, 70)
    assert result["threshold"] == 70
    assert result["status"] == "yes"


def test_existing_btts_archive_is_reclassified_without_changing_saved_frequencies(tmp_path):
    processed = tmp_path / "data/processed"
    processed.mkdir(parents=True)
    (processed / "goal-predictions.json").write_text(json.dumps({"matches": {}}), encoding="utf-8")
    original = {
        "match_id": "old-btts",
        "kickoff_utc": "2026-08-12T12:00:00Z",
        "snapshot_at_utc": "2026-08-11T12:00:00Z",
        "evaluation_status": "pending",
        "prediction": {
            "btts": {
                "status": "neutral", "threshold": 75, "no_threshold": 50,
                "home_frequency": {"matches": 10, "percentage": 70},
                "away_frequency": {"matches": 10, "percentage": 60},
                "combined_mean_pct": 65
            }
        }
    }
    archive = processed / "prediction-history.json"
    archive.write_text(json.dumps({"records": [original]}), encoding="utf-8")
    result = build_prediction_history(tmp_path, datetime(2026, 8, 11, 13, tzinfo=UTC))
    market = result["records"][0]["prediction"]["btts"]
    assert market["status"] == "yes"
    assert market["threshold"] == 65
    assert market["original_threshold_pct"] == 75
    assert market["home_frequency"]["percentage"] == 70
    assert market["away_frequency"]["percentage"] == 60
