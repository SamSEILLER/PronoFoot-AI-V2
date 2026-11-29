import json
from datetime import UTC, datetime
from pronofoot.prediction_history_v2_poisson import build_archive

def test_v2_archive_snapshots_only_available_future_predictions_and_evaluates(tmp_path):
    p=tmp_path/"data/processed"; p.mkdir(parents=True)
    pred={"model":"independent_poisson_total_goals_v1","matches":{"m1":{
      "match_id":"m1","competition_slug":"test","season":"2026/27","kickoff_utc":"2026-08-12T12:00:00Z",
      "home_team":"A","away_team":"B","status":"available","lambda_home":1.2,"lambda_away":.8,"lambda_total":2,
      "threshold":70,"calibration_status":"not_calibrated","markets":{
       "over_1_5":{"prediction":"OUI","probability_yes":59.4,"probability_no":40.6,"prediction_probability":59.4},
       "over_2_5":{"prediction":"NON","probability_yes":32.3,"probability_no":67.7,"prediction_probability":67.7}}}}}
    (p/"over-under-v2-predictions.json").write_text(json.dumps(pred))
    matches=p/"matches";matches.mkdir()
    (matches/"test.json").write_text(json.dumps([{"match_id":"m1","status":"finished","home_score":1,"away_score":1}]))
    first=build_archive(tmp_path,datetime(2026,8,11,tzinfo=UTC))
    assert len(first["records"])==1 and first["records"][0]["evaluation_status"]=="evaluated"
    assert first["records"][0]["evaluation"]["over_1_5"]["correct"] is True
    assert first["records"][0]["evaluation"]["over_2_5"]["correct"] is True

def test_archive_keeps_prediction_snapshot_immutable(tmp_path):
    p=tmp_path/"data/processed";p.mkdir(parents=True)
    pred={"matches":{"m1":{"match_id":"m1","competition_slug":"x","season":"s","kickoff_utc":"2026-08-12T12:00:00Z","home_team":"A","away_team":"B","status":"available","markets":{"over_1_5":{"prediction":"OUI"},"over_2_5":{"prediction":"NON"}}}}}
    (p/"over-under-v2-predictions.json").write_text(json.dumps(pred))
    build_archive(tmp_path,datetime(2026,8,11,tzinfo=UTC))
    pred["matches"]["m1"]["markets"]["over_1_5"]["prediction"]="NON"
    (p/"over-under-v2-predictions.json").write_text(json.dumps(pred))
    second=build_archive(tmp_path,datetime(2026,8,11,1,tzinfo=UTC))
    assert second["records"][0]["prediction"]["over_1_5"]["prediction"]=="OUI"
