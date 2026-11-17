import json
from datetime import UTC, datetime

from pronofoot.prediction_history import update_prediction_archive


def _write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def test_archive_adds_only_future_predictions_and_is_idempotent(tmp_path):
    archive = tmp_path / "public/data/prediction-history.json"
    predictions = tmp_path / "goal-predictions.json"
    matches = tmp_path / "matches"
    _write(predictions, {"matches": {
        "future": {
            "match_id": "future", "kickoff_utc": "2026-11-20T18:00:00Z",
            "competition_slug": "test", "home_team": "A", "away_team": "B",
            "expected_goals": {"status": "estimated", "lambda_home": 1.2, "lambda_away": 0.8,
                               "model": "baseline", "calibration_status": "not_calibrated"},
        },
        "past": {
            "match_id": "past", "kickoff_utc": "2026-11-16T18:00:00Z",
            "expected_goals": {"status": "estimated", "lambda_home": 1, "lambda_away": 1},
        },
    }})
    now = datetime(2026, 11, 17, 12, tzinfo=UTC)
    first = update_prediction_archive(archive, predictions, matches, now)
    second = update_prediction_archive(archive, predictions, matches, now)

    payload = json.loads(archive.read_text(encoding="utf-8"))
    assert first["snapshots_added"] == 1
    assert second["snapshots_added"] == 0
    assert len(payload["records"]) == 1
    record = payload["records"][0]
    assert record["match_id"] == "future"
    assert record["prediction"]["over_1_5_pick"] is False
    assert record["prediction"]["decision_threshold"] == 0.70
    assert record["prediction"]["calibration_status"] == "not_calibrated"
    assert record["actual"] is None


def test_archive_attaches_finished_result_once_without_changing_snapshot(tmp_path):
    archive = tmp_path / "prediction-history.json"
    predictions = tmp_path / "goal-predictions.json"
    matches = tmp_path / "matches"
    _write(predictions, {"matches": {
        "m1": {
            "match_id": "m1", "kickoff_utc": "2026-11-18T18:00:00Z",
            "competition_slug": "test", "home_team": "A", "away_team": "B",
            "expected_goals": {"status": "estimated", "lambda_home": 0.4, "lambda_away": 0.3},
        },
    }})
    now = datetime(2026, 11, 17, 12, tzinfo=UTC)
    update_prediction_archive(archive, predictions, matches, now)
    before = json.loads(archive.read_text(encoding="utf-8"))["records"][0]["prediction"]
    _write(matches / "test.json", [{
        "match_id": "m1", "status": "finished", "home_score": 1, "away_score": 0,
    }])

    result = update_prediction_archive(archive, predictions, matches, now)
    record = json.loads(archive.read_text(encoding="utf-8"))["records"][0]
    assert result["results_attached"] == 1
    assert record["prediction"] == before
    assert record["actual"]["over_1_5"] is False
    assert record["actual"]["home_score"] == 1
    assert update_prediction_archive(archive, predictions, matches, now)["results_attached"] == 0


def test_invalid_scores_are_not_attached(tmp_path):
    archive = tmp_path / "prediction-history.json"
    predictions = tmp_path / "goal-predictions.json"
    matches = tmp_path / "matches"
    _write(predictions, {"matches": {
        "m1": {"kickoff_utc": "2026-11-18T18:00:00Z", "expected_goals": {
            "status": "estimated", "lambda_home": 1, "lambda_away": 1,
        }},
    }})
    update_prediction_archive(archive, predictions, matches, datetime(2026, 11, 17, tzinfo=UTC))
    _write(matches / "test.json", [{"match_id": "m1", "status": "finished",
                                    "home_score": True, "away_score": 0}])
    result = update_prediction_archive(archive, predictions, matches, datetime(2026, 11, 17, tzinfo=UTC))
    assert result["results_attached"] == 0
