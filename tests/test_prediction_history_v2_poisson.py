import json
from datetime import UTC, datetime
from pronofoot.prediction_history_v2_poisson import build_archive

def _match(kickoff, prediction="OUI"):
    return {"match_id":"m1","competition_slug":"test","season":"2026/27","kickoff_utc":kickoff,"home_team":"A","away_team":"B","status":"available","lambda_home":1.2,"lambda_away":.8,"lambda_total":2,"threshold":70,"calibration_status":"not_calibrated","markets":{"over_1_5":{"prediction":prediction,"probability_yes":59.4,"probability_no":40.6,"prediction_probability":59.4},"over_2_5":{"prediction":"NON","probability_yes":32.3,"probability_no":67.7,"prediction_probability":67.7},"btts":{"prediction":"OUI","probability_yes":60.0,"probability_no":40.0,"prediction_probability":60.0}}}

def test_archive_keeps_past_snapshots_and_evaluates_scores(tmp_path):
    p=tmp_path/"data/processed"; (p/"matches").mkdir(parents=True)
    (p/"over-under-v2-predictions.json").write_text(json.dumps({"matches":{}}))
    old={"records":[{"match_id":"past","competition_slug":"test","kickoff_utc":"2026-08-10T12:00:00Z","home_team":"A","away_team":"B","prediction":{"over_1_5":{"prediction":"OUI","probability_yes":80},"over_2_5":{"prediction":"NON","probability_yes":40},"btts":{"prediction":"OUI","probability_yes":60,"probability_no":40}},"actual":{"home_score":None,"away_score":None},"evaluation_status":"pending"}]}
    (p/"prediction-history-v2-poisson.json").write_text(json.dumps(old))
    (p/"matches/test.json").write_text(json.dumps([{"match_id":"past","status":"finished","home_score":2,"away_score":1}]))
    result=build_archive(tmp_path,datetime(2026,8,11,tzinfo=UTC))
    assert len(result["records"])==1
    rec=result["records"][0]
    assert rec["evaluation_status"]=="evaluated" and rec["actual"]=={"home_score":2,"away_score":1}
    assert rec["evaluation"]["over_1_5"]["success"] is True
    assert rec["evaluation"]["over_2_5"]["success"] is False
    assert rec["evaluation"]["btts"]["actual"]=="OUI"
    assert rec["evaluation"]["btts"]["success"] is False

def test_archive_does_not_retroactively_create_past_snapshots(tmp_path):
    p=tmp_path/"data/processed"; (p/"matches").mkdir(parents=True)
    (p/"over-under-v2-predictions.json").write_text(json.dumps({"matches":{"past":_match("2026-08-10T12:00:00Z")}}))
    result=build_archive(tmp_path,datetime(2026,8,11,tzinfo=UTC))
    assert result["records"]==[]

def test_archive_preserves_first_snapshot_for_future_match(tmp_path):
    p=tmp_path/"data/processed"; (p/"matches").mkdir(parents=True)
    pred={"matches":{"m1":_match("2026-08-12T12:00:00Z")}}
    (p/"over-under-v2-predictions.json").write_text(json.dumps(pred))
    build_archive(tmp_path,datetime(2026,8,11,tzinfo=UTC))
    pred["matches"]["m1"]["markets"]["over_1_5"]["prediction"]="NON"
    (p/"over-under-v2-predictions.json").write_text(json.dumps(pred))
    second=build_archive(tmp_path,datetime(2026,8,11,1,tzinfo=UTC))
    assert second["records"][0]["prediction"]["over_1_5"]["prediction"]=="NEUTRE"
    assert second["records"][0]["prediction"]["over_1_5"]["threshold"]==65
    assert second["records"][0]["prediction"]["over_1_5"]["probability_yes"]==59.4


def test_v2_snapshots_only_on_calendar_j_minus_one(tmp_path):
    p=tmp_path/"data/processed"; (p/"matches").mkdir(parents=True)
    matches={
        "j1": _match("2026-08-12T12:00:00Z"),
        "j2": _match("2026-08-13T12:00:00Z"),
    }
    matches["j2"]["match_id"]="j2"
    (p/"over-under-v2-predictions.json").write_text(json.dumps({"matches":matches}))
    result=build_archive(tmp_path,datetime(2026,8,11,tzinfo=UTC))
    assert [r["match_id"] for r in result["records"]]==["j1"]
    assert result["records"][0]["snapshot_stage"]=="J-1"


def test_archive_prunes_legacy_snapshots_captured_before_j1(tmp_path):
    p=tmp_path/"data/processed"; (p/"matches").mkdir(parents=True)
    (p/"over-under-v2-predictions.json").write_text(json.dumps({"matches":{}}))
    legacy=[
      {"match_id":"valid","kickoff_utc":"2026-11-30T20:00:00Z","snapshot_at_utc":"2026-11-29T14:00:00Z","snapshot_stage":"first_available_before_kickoff","evaluation_status":"pending"},
      {"match_id":"invalid","kickoff_utc":"2026-12-05T20:00:00Z","snapshot_at_utc":"2026-11-29T14:00:00Z","snapshot_stage":"first_available_before_kickoff","evaluation_status":"pending"},
    ]
    (p/"prediction-history-v2-poisson.json").write_text(json.dumps({"records":legacy}))
    result=build_archive(tmp_path,datetime(2026,11,30,12,tzinfo=UTC))
    assert [r["match_id"] for r in result["records"]]==["valid"]
    assert result["legacy_invalid_removed_this_run"]==1


def test_backfills_missing_btts_from_archived_lambdas(tmp_path):
    p=tmp_path/"data/processed"; (p/"matches").mkdir(parents=True)
    (p/"over-under-v2-predictions.json").write_text(json.dumps({"matches":{}}))
    old_record={"match_id":"legacy","lambda_home":1.6,"lambda_away":1.25,"threshold":70,"prediction":{"over_1_5":{"prediction":"OUI"},"over_2_5":{"prediction":"NON"}},"actual":{"home_score":2,"away_score":1},"evaluation_status":"evaluated","evaluation":{"over_1_5":{"actual":"OUI","prediction":"OUI","success":True}}}
    (p/"prediction-history-v2-poisson.json").write_text(json.dumps({"records":[old_record]}))
    result=build_archive(tmp_path,datetime(2026,8,11,tzinfo=UTC))
    record=result["records"][0]
    assert record["prediction"]["btts"]["retrocalculated"] is True
    assert record["btts_backfill_status"]=="retrocalculated_from_archived_lambdas"
    assert record["prediction"]["btts"]["probability_yes"]==56.94
    assert record["evaluation"]["btts"]=={"actual":"OUI","prediction":"NEUTRE","success":False}

def test_archive_reclassifies_all_markets_with_strict_non_probability_rule(tmp_path):
    p=tmp_path/"data/processed"; (p/"matches").mkdir(parents=True)
    (p/"over-under-v2-predictions.json").write_text(json.dumps({"matches":{}}))
    old={"records":[{
        "match_id":"boundary","competition_slug":"test","kickoff_utc":"2026-08-10T12:00:00Z",
        "prediction":{
            "over_1_5":{"prediction":"NON","probability_yes":65.0,"probability_no":35.0,"prediction_probability":35.0,"threshold":70},
            "over_2_5":{"prediction":"NON","probability_yes":69.0,"probability_no":31.0,"prediction_probability":31.0,"threshold":70},
            "btts":{"prediction":"OUI","probability_yes":75.0,"probability_no":25.0,"prediction_probability":75.0,"threshold":70},
        },
        "actual":{"home_score":None,"away_score":None},"evaluation_status":"pending"
    }]}
    (p/"prediction-history-v2-poisson.json").write_text(json.dumps(old))
    result=build_archive(tmp_path,datetime(2026,8,11,tzinfo=UTC))
    record=result["records"][0]
    assert record["prediction"]["over_1_5"]["prediction"]=="OUI"
    assert record["prediction"]["over_1_5"]["threshold"]==65
    assert record["prediction"]["over_1_5"]["prediction_probability"]==65.0
    assert record["prediction"]["over_2_5"]["prediction"]=="NEUTRE"
    assert record["prediction"]["over_2_5"]["threshold"]==70
    assert record["prediction"]["over_2_5"]["no_threshold_pct"]==70.0
    assert record["prediction"]["btts"]["prediction"]=="OUI"
