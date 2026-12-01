import json
import math
from datetime import UTC, datetime

from pronofoot.prediction_history_v3_poisson import build_archive, _probabilities


def _source_record(mid="m1", lh=1.5, la=1.0, status="pending", actual=None):
    return {
        "match_id": mid, "competition": "test", "season": "2026/27",
        "kickoff_utc": "2026-08-10T12:00:00Z", "home_team": "A", "away_team": "B",
        "snapshot_at_utc": "2026-08-09T12:00:00Z", "snapshot_stage": "pre_match",
        "model": {"id": "v3-test", "lambda_home": lh, "lambda_away": la,
                  "lambda_total": lh + la, "calibration_status": "not_calibrated"},
        "actual": actual or {"home_score": None, "away_score": None},
        "evaluation_status": status,
    }


def test_probabilities_produce_only_binary_markets():
    markets = _probabilities(1.5, 1.0)
    assert set(markets) == {"over_1_5", "over_2_5", "btts"}
    for market in markets.values():
        assert market["prediction"] in {"OUI", "NON"}
        assert market["probability_yes"] + market["probability_no"] == 100
        assert market["threshold"] == 70
    total = 2.5
    expected_over15 = (1 - math.exp(-total) * (1 + total)) * 100
    assert markets["over_1_5"]["probability_yes"] == round(expected_over15, 2)


def test_archive_imports_existing_v3_and_evaluates_final_scores(tmp_path):
    p = tmp_path / "data/processed"
    (p / "matches").mkdir(parents=True)
    (p / "prediction-history-v3.json").write_text(json.dumps({"records": [_source_record()]}))
    (p / "matches/test.json").write_text(json.dumps([
        {"match_id": "m1", "status": "finished", "home_score": 2, "away_score": 1}
    ]))
    result = build_archive(tmp_path, datetime(2026, 8, 11, tzinfo=UTC))
    assert len(result["records"]) == 1
    record = result["records"][0]
    assert set(record["prediction"]) == {"over_1_5", "over_2_5", "btts"}
    assert record["evaluation_status"] == "evaluated"
    assert record["actual"] == {"home_score": 2, "away_score": 1}
    assert record["evaluation"]["over_1_5"]["success"] is True
    assert record["evaluation"]["over_2_5"]["success"] is False
    assert record["evaluation"]["btts"]["success"] is False


def test_imported_already_evaluated_v3_record_gets_market_evaluations(tmp_path):
    p = tmp_path / "data/processed"
    (p / "matches").mkdir(parents=True)
    source = _source_record(status="evaluated", actual={"home_score": 1, "away_score": 1})
    (p / "prediction-history-v3.json").write_text(json.dumps({"records": [source]}))
    result = build_archive(tmp_path, datetime(2026, 8, 11, tzinfo=UTC))
    record = result["records"][0]
    assert record["evaluation_status"] == "evaluated"
    assert record["evaluation"]["over_1_5"]["actual"] == "OUI"
    assert record["evaluation"]["over_2_5"]["actual"] == "NON"
    assert record["evaluation"]["btts"]["actual"] == "OUI"


def test_archive_preserves_existing_snapshot_predictions(tmp_path):
    p = tmp_path / "data/processed"
    (p / "matches").mkdir(parents=True)
    source = {"records": [_source_record()]}
    (p / "prediction-history-v3.json").write_text(json.dumps(source))
    build_archive(tmp_path, datetime(2026, 8, 11, tzinfo=UTC))
    archive_path = p / "prediction-history-v3-poisson.json"
    old = json.loads(archive_path.read_text())
    old["records"][0]["prediction"]["over_1_5"]["prediction"] = "NON"
    archive_path.write_text(json.dumps(old))
    result = build_archive(tmp_path, datetime(2026, 8, 11, 1, tzinfo=UTC))
    assert result["records"][0]["prediction"]["over_1_5"]["prediction"] == "NON"
    assert result["snapshots_imported_this_run"] == 0


def test_archive_skips_records_without_lambdas(tmp_path):
    p = tmp_path / "data/processed"
    (p / "matches").mkdir(parents=True)
    bad = _source_record()
    bad["model"] = {}
    (p / "prediction-history-v3.json").write_text(json.dumps({"records": [bad]}))
    result = build_archive(tmp_path, datetime(2026, 8, 11, tzinfo=UTC))
    assert result["records"] == []
