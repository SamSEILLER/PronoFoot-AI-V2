import json
import math
from datetime import UTC, datetime

from pronofoot.prediction_history_v3_poisson import build_archive, _probabilities


def _v2_record(mid, status="pending", kickoff="2026-12-02T20:00:00Z"):
    return {
        "match_id": mid, "competition_slug": "test", "season": "2026/27",
        "kickoff_utc": kickoff, "home_team": f"Home {mid}", "away_team": f"Away {mid}",
        "snapshot_stage": "J-1", "evaluation_status": status,
    }


def _goal_prediction(mid, lh=1.5, la=1.0):
    return {
        "home_team": f"Home {mid}", "away_team": f"Away {mid}",
        "expected_goals": {
            "status": "estimated", "model": "method_c_test",
            "lambda_home": lh, "lambda_away": la,
            "total_expected_goals": lh + la, "calibration_status": "not_calibrated",
        },
    }


def _write_inputs(tmp_path, v2_records, goal_matches):
    p = tmp_path / "data/processed"
    (p / "matches").mkdir(parents=True)
    (p / "prediction-history-v2-poisson.json").write_text(json.dumps({"records": v2_records}))
    (p / "goal-predictions.json").write_text(json.dumps({"matches": goal_matches}))
    live_matches = {}
    for mid, record in goal_matches.items():
        expected = record.get("expected_goals", {})
        if expected.get("status") != "estimated":
            continue
        lh, la = expected.get("lambda_home", 1.5), expected.get("lambda_away", 1.0)
        markets = _probabilities(lh, la)
        live_matches[mid] = {"status": "available", "model": "method_c_test", "lambda_home": lh, "lambda_away": la, "lambda_total": expected.get("total_expected_goals", lh + la), "calibration_status": "not_calibrated", "markets": markets}
    (p / "over-under-v2-predictions.json").write_text(json.dumps({"matches": live_matches}))
    return p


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


def test_v3_pending_fixture_set_matches_v2_exactly(tmp_path):
    ids = ["m1", "m2", "m3"]
    v2 = [_v2_record(mid) for mid in ids]
    goals = {mid: _goal_prediction(mid, 1.4, 1.1) for mid in ids}
    _write_inputs(tmp_path, v2, goals)
    result = build_archive(tmp_path, datetime(2026, 12, 1, tzinfo=UTC))
    pending = [r for r in result["records"] if r["evaluation_status"] == "pending"]
    assert {r["match_id"] for r in pending} == set(ids)
    assert result["snapshots_created_this_run"] == 3
    assert all(set(r["prediction"]) == {"over_1_5", "over_2_5", "btts"} for r in pending)
    assert all(r["context_adjustments_archived"] is True for r in pending)
    assert all(r["probability_stage"] == "final_after_context_adjustments" for r in pending)
    assert all(r["context_adjustments"][market]["total_adjustment"] == 0 for r in pending for market in ("over_1_5", "over_2_5", "btts"))


def test_v3_preserves_old_evaluated_and_pending_snapshots(tmp_path):
    p = _write_inputs(tmp_path, [_v2_record("new")], {"new": _goal_prediction("new")})
    archive = p / "prediction-history-v3-poisson.json"
    evaluated = {
        "match_id": "old-evaluated", "competition_slug": "test", "kickoff_utc": "2026-11-20T20:00:00Z",
        "home_team": "Old H", "away_team": "Old A", "evaluation_status": "evaluated",
        "actual": {"home_score": 2, "away_score": 1},
        "prediction": _probabilities(1.5, 1.0), "lambda_home": 1.5, "lambda_away": 1.0,
    }
    stale = dict(evaluated, match_id="old-pending", evaluation_status="pending", actual={"home_score": None, "away_score": None})
    archive.write_text(json.dumps({"records": [evaluated, stale]}))
    result = build_archive(tmp_path, datetime(2026, 12, 1, tzinfo=UTC))
    ids = {r["match_id"] for r in result["records"]}
    assert ids == {"new", "old-evaluated", "old-pending"}
    assert result["snapshots_preserved"] == 2
    assert next(r for r in result["records"] if r["match_id"] == "old-evaluated")["evaluation_status"] == "evaluated"


def test_missing_v3_prediction_is_not_fabricated(tmp_path):
    _write_inputs(tmp_path, [_v2_record("missing")], {})
    result = build_archive(tmp_path, datetime(2026, 12, 1, tzinfo=UTC))
    assert result["records"] == []
    assert result["pending_v2_matches_without_v3_prediction"] == 1


def test_archive_evaluates_final_score_for_same_v2_fixture(tmp_path):
    p = _write_inputs(tmp_path, [_v2_record("m1")], {"m1": _goal_prediction("m1", 1.5, 1.0)})
    (p / "matches/test.json").write_text(json.dumps([
        {"match_id": "m1", "status": "finished", "home_score": 2, "away_score": 1}
    ]))
    result = build_archive(tmp_path, datetime(2026, 12, 1, tzinfo=UTC))
    record = result["records"][0]
    assert record["evaluation_status"] == "evaluated"
    assert record["evaluation"]["over_1_5"]["success"] is True
    assert record["evaluation"]["over_2_5"]["success"] is False
    assert record["evaluation"]["btts"]["success"] is False


def test_v3_archive_applies_fatigue_and_valid_weather_context(tmp_path):
    kickoff = "2026-12-02T20:00:00Z"
    v2 = [_v2_record("m-context", kickoff=kickoff)]
    goals = {"m-context": _goal_prediction("m-context", 1.5, 1.0)}
    p = _write_inputs(tmp_path, v2, goals)
    recent_form = {
        "teams": {
            "home m-context": {"matches": [{"date": "2026-12-01T20:00:00Z"}]},
            "away m-context": {"matches": [{"date": "2026-12-01T20:00:00Z"}]},
        }
    }
    (p / "recent-form.json").write_text(json.dumps(recent_form))
    weather_dir = p / "weather"
    weather_dir.mkdir()
    (weather_dir / "m-context.json").write_text(json.dumps({
        "match_id": "m-context", "stadium": {"status": "verified"},
        "retrieved_at_utc": "2026-12-01T12:00:00Z",
        "forecast_hour": {
            "time_utc": kickoff, "precipitation": 6, "rain": 6,
            "wind_speed_10m": 0, "wind_gusts_10m": 0, "snowfall": 0,
            "weather_code": 0, "temperature_2m": 15, "apparent_temperature": 15,
        }
    }))
    result = build_archive(tmp_path, datetime(2026, 12, 1, 13, tzinfo=UTC))
    record = result["records"][0]
    assert record["context_adjustments"]["over_1_5"]["fatigue_adjustment"] == -5
    assert record["context_adjustments"]["over_1_5"]["weather_adjustment"] == -2
    assert record["context_adjustments"]["over_1_5"]["total_adjustment"] == -7
    assert record["context_adjustments"]["over_2_5"]["total_adjustment"] == -7
    assert record["prediction"]["over_1_5"]["probability_yes"] == max(
        1, min(99, round(record["base_prediction"]["over_1_5"]["probability_yes"] - 7, 2))
    )


def test_v3_imports_v2_snapshot_created_this_run_even_if_already_evaluated(tmp_path):
    mid = "finished-in-same-run"
    v2 = [_v2_record(mid, status="evaluated")]
    goals = {mid: _goal_prediction(mid, 1.5, 1.0)}
    p = _write_inputs(tmp_path, v2, goals)
    archive_path = p / "prediction-history-v2-poisson.json"
    archive = json.loads(archive_path.read_text())
    archive["snapshot_ids_created_this_run"] = [mid]
    archive_path.write_text(json.dumps(archive))

    result = build_archive(tmp_path, datetime(2026, 12, 1, tzinfo=UTC))

    assert [record["match_id"] for record in result["records"]] == [mid]
    assert result["snapshots_created_this_run"] == 1
    assert result["records"][0]["context_adjustments_archived"] is True
