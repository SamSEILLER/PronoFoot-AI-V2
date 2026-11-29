import json
from datetime import UTC, datetime
from pronofoot.prediction_history_v2_poisson import build_archive

def _match(kickoff, prediction="OUI"):
    return {
      "match_id":"m1","competition_slug":"test","season":"2026/27","kickoff_utc":kickoff,
      "home_team":"A","away_team":"B","status":"available","lambda_home":1.2,"lambda_away":.8,"lambda_total":2,
      "threshold":70,"calibration_status":"not_calibrated","markets":{
       "over_1_5":{"prediction":prediction,"probability_yes":59.4,"probability_no":40.6,"prediction_probability":59.4},
       "over_2_5":{"prediction":"NON","probability_yes":32.3,"probability_no":67.7,"prediction_probability":67.7}}}

def test_archive_contains_only_future_available_matches_pending(tmp_path):
    p=tmp_path/"data/processed";p.mkdir(parents=True)
    pred={"model":"independent_poisson_total_goals_v1","matches":{
      "m1":_match("2026-08-12T12:00:00Z"),
      "past":{**_match("2026-08-10T12:00:00Z"),"match_id":"past"}}}
    (p/"over-under-v2-predictions.json").write_text(json.dumps(pred))
    (p/"prediction-history-v2-poisson.json").write_text(json.dumps({"records":[
      {"match_id":"past","kickoff_utc":"2026-08-10T12:00:00Z","evaluation_status":"evaluated"},
      {"match_id":"old","kickoff_utc":"2026-08-09T12:00:00Z","evaluation_status":"pending"}]}))
    result=build_archive(tmp_path,datetime(2026,8,11,tzinfo=UTC))
    assert [r["match_id"] for r in result["records"]]==["m1"]
    assert result["records"][0]["evaluation_status"]=="pending"
    assert result["records"][0]["actual"]=={"home_score":None,"away_score":None}
    assert result["schema_version"]==3

def test_archive_preserves_first_snapshot_for_future_match(tmp_path):
    p=tmp_path/"data/processed";p.mkdir(parents=True)
    pred={"matches":{"m1":_match("2026-08-12T12:00:00Z")}}
    (p/"over-under-v2-predictions.json").write_text(json.dumps(pred))
    build_archive(tmp_path,datetime(2026,8,11,tzinfo=UTC))
    pred["matches"]["m1"]["markets"]["over_1_5"]["prediction"]="NON"
    (p/"over-under-v2-predictions.json").write_text(json.dumps(pred))
    second=build_archive(tmp_path,datetime(2026,8,11,1,tzinfo=UTC))
    assert second["records"][0]["prediction"]["over_1_5"]["prediction"]=="OUI"
