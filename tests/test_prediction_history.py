import json
from datetime import UTC, datetime

from pronofoot.prediction_history import _tier, build_prediction_history


def test_tier_thresholds_and_minimum_sample():
    assert _tier(80, 80, 5, 5) == 1
    assert _tier(70, 79, 5, 10) == 2
    assert _tier(60, 59, 5, 5) == 3
    assert _tier(59, 59, 5, 5) == 4
    assert _tier(100, 100, 4, 10) is None


def test_snapshot_is_immutable_and_settled_from_final_match(tmp_path):
    (tmp_path / "data/processed/matches").mkdir(parents=True)
    (tmp_path / "data/processed").mkdir(exist_ok=True)
    (tmp_path / "data/processed/matches/test.json").write_text(json.dumps([
        {"match_id":"h1","kickoff_utc":"2026-08-01T12:00:00Z","home_team_id":"a","away_team_id":"x","home_score":2,"away_score":0,"status":"finished"},
        {"match_id":"h2","kickoff_utc":"2026-08-02T12:00:00Z","home_team_id":"a","away_team_id":"y","home_score":1,"away_score":1,"status":"finished"},
        {"match_id":"h3","kickoff_utc":"2026-08-03T12:00:00Z","home_team_id":"a","away_team_id":"z","home_score":0,"away_score":1,"status":"finished"},
        {"match_id":"h4","kickoff_utc":"2026-08-04T12:00:00Z","home_team_id":"a","away_team_id":"w","home_score":2,"away_score":1,"status":"finished"},
        {"match_id":"h5","kickoff_utc":"2026-08-05T12:00:00Z","home_team_id":"a","away_team_id":"v","home_score":1,"away_score":0,"status":"finished"},
        {"match_id":"h6","kickoff_utc":"2026-08-06T12:00:00Z","home_team_id":"b","away_team_id":"q","home_score":1,"away_score":0,"status":"finished"},
        {"match_id":"h7","kickoff_utc":"2026-08-07T12:00:00Z","home_team_id":"b","away_team_id":"r","home_score":0,"away_score":0,"status":"finished"},
        {"match_id":"h8","kickoff_utc":"2026-08-08T12:00:00Z","home_team_id":"b","away_team_id":"s","home_score":2,"away_score":0,"status":"finished"},
        {"match_id":"h9","kickoff_utc":"2026-08-09T12:00:00Z","home_team_id":"b","away_team_id":"t","home_score":0,"away_score":1,"status":"finished"},
        {"match_id":"h10","kickoff_utc":"2026-08-10T12:00:00Z","home_team_id":"b","away_team_id":"u","home_score":1,"away_score":0,"status":"finished"},
    ]), encoding="utf-8")
    pred={"matches":{"f1":{"match_id":"f1","competition_slug":"test","season":"2026/2027","kickoff_utc":"2026-08-12T12:00:00Z","home_team":"Alpha","home_team_id":"a","away_team":"Beta","away_team_id":"b","expected_goals":{"status":"estimated","lambda_home":1.2,"lambda_away":0.8}}}}
    (tmp_path / "data/processed/goal-predictions.json").write_text(json.dumps(pred), encoding="utf-8")
    now=datetime(2026,8,11,tzinfo=UTC)
    first=build_prediction_history(tmp_path,now)
    record=first["records"][0]
    assert record["prediction"]["over_1_5_tier"] is not None
    original=record["prediction"]["over_1_5_tier"]
    matches=json.loads((tmp_path/"data/processed/matches/test.json").read_text())
    matches.append({"match_id":"f1","kickoff_utc":"2026-08-12T12:00:00Z","home_team_id":"a","away_team_id":"b","home_score":1,"away_score":1,"status":"finished"})
    (tmp_path/"data/processed/matches/test.json").write_text(json.dumps(matches),encoding="utf-8")
    second=build_prediction_history(tmp_path,datetime(2026,8,13,tzinfo=UTC))
    assert second["records"][0]["prediction"]["over_1_5_tier"]==original
    assert second["records"][0]["actual"]["over_1_5"] is True
    assert second["records"][0]["evaluation_status"]=="evaluated"
