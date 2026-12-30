from datetime import UTC, datetime
import json

from pronofoot.historical_v2 import build_historical_predictions, _probabilities
from pronofoot.lambda_reference import calculate_base_lambdas


def _row(mid, day, home, away, hs, aws):
    return {
        "match_id": mid,
        "competition_slug": "test",
        "season": "2026/2027",
        "status": "finished",
        "kickoff_utc": f"2026-08-{day:02d}T12:00:00Z",
        "home_team_id": home,
        "away_team_id": away,
        "home_team": home,
        "away_team": away,
        "home_score": hs,
        "away_score": aws,
    }


def test_historical_v2_does_not_backfill_finished_current_season(tmp_path):
    match_dir = tmp_path / "data/processed/matches"
    match_dir.mkdir(parents=True)
    rows = [
        _row("h1", 1, "home", "x1", 2, 1),
        _row("h2", 2, "home", "x2", 4, 2),
        _row("a1", 3, "x3", "away", 1, 2),
        _row("a2", 4, "x4", "away", 2, 4),
        _row("already-finished", 6, "home", "away", 1, 1),
    ]
    (match_dir / "test.json").write_text(json.dumps(rows), encoding="utf-8")

    result = build_historical_predictions(
        tmp_path, datetime(2026, 12, 17, tzinfo=UTC)
    )

    assert result["matches"] == {}
    assert result["quality"]["historical_fixtures_loaded"] == 0
    assert result["quality"]["historical_fixtures_with_probabilities"] == 0
    assert result["quality"]["retroactive_historical_calculations"] == 0
    assert result["quality"]["fixtures_loaded"] == 0


def test_historical_v2_includes_future_fixtures_with_shared_base_lambdas(tmp_path):
    match_dir = tmp_path / "data/processed/matches"
    future_dir = tmp_path / "data/processed/matches_future"
    match_dir.mkdir(parents=True)
    future_dir.mkdir(parents=True)
    history = [
        _row("h1", 1, "home", "x1", 2, 1),
        _row("h2", 2, "home", "x2", 4, 2),
        _row("a1", 3, "x3", "away", 1, 2),
        _row("a2", 4, "x4", "away", 2, 4),
    ]
    fixture = _row("future-1", 6, "home", "away", 0, 0)
    fixture.update({
        "status": "not_started",
        "kickoff_utc": "2026-08-06T12:00:00Z",
        "home_score": None,
        "away_score": None,
    })
    (match_dir / "test.json").write_text(json.dumps(history), encoding="utf-8")
    (future_dir / "test.json").write_text(json.dumps([fixture]), encoding="utf-8")

    result = build_historical_predictions(
        tmp_path, datetime(2026, 8, 5, tzinfo=UTC)
    )

    item = result["matches"]["future-1"]
    expected_lambdas = calculate_base_lambdas(history, fixture)
    assert item["match_category"] == "future"
    assert item["current_season"] is True
    assert item["status"] == "available"
    assert item["lambda_home"] == expected_lambdas["lambda_home"]
    assert item["lambda_away"] == expected_lambdas["lambda_away"]
    assert item["lambda_total"] == expected_lambdas["lambda_total"]
    assert item["markets"] == _probabilities(
        expected_lambdas["lambda_home"], expected_lambdas["lambda_away"]
    )
    assert "actual_score" not in item
    assert result["quality"]["future_fixtures_loaded"] == 1
    assert result["quality"]["future_fixtures_with_probabilities"] == 1


def test_historical_v2_retains_first_forecast_when_fixture_finishes(tmp_path):
    match_dir = tmp_path / "data/processed/matches"
    output = tmp_path / "data/processed/historical-v2-predictions.json"
    match_dir.mkdir(parents=True)
    old_snapshot = {
        "schema_version": 2,
        "matches": {
            "future-1": {
                "match_id": "future-1",
                "match_category": "future",
                "kickoff_utc": "2026-08-06T12:00:00Z",
                "home_team": "home",
                "away_team": "away",
                "status": "available",
                "lambda_home": 1.4,
                "lambda_away": 1.1,
                "markets": _probabilities(1.4, 1.1),
            },
            "old-retroactive": {
                "match_id": "old-retroactive",
                "match_category": "historical",
                "kickoff_utc": "2025-08-01T12:00:00Z",
                "status": "available",
                "markets": _probabilities(1.4, 1.1),
            },
        },
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(old_snapshot), encoding="utf-8")
    finished = _row("future-1", 6, "home", "away", 2, 1)
    (match_dir / "test.json").write_text(json.dumps([finished]), encoding="utf-8")

    result = build_historical_predictions(
        tmp_path, datetime(2026, 8, 7, tzinfo=UTC)
    )

    item = result["matches"]["future-1"]
    assert item["markets"] == _probabilities(1.4, 1.1)
    assert item["lambda_home"] == 1.4
    assert item["lambda_away"] == 1.1
    assert item["actual_score"] == {"home": 2, "away": 1}
    assert item["match_category"] == "historical"
    assert "old-retroactive" not in result["matches"]
    assert result["quality"]["previous_future_snapshots_retained"] == 1
    assert result["quality"]["retained_snapshots_with_actual_score"] == 1


def test_historical_v2_poisson_probabilities_are_complementary():
    markets = _probabilities(1.4, 1.1)
    for result in markets.values():
        assert round(result["probability_yes"] + result["probability_no"], 2) == 100.0


def _write(tmp_path, folder, rows):
    path = tmp_path / "data/processed" / folder
    path.mkdir(parents=True, exist_ok=True)
    (path / "test.json").write_text(json.dumps(rows), encoding="utf-8")


def _run_and_save(tmp_path, now):
    result = build_historical_predictions(tmp_path, now)
    output = tmp_path / "data/processed/historical-v2-predictions.json"
    output.write_text(json.dumps(result), encoding="utf-8")
    return result


def test_historical_v2_recalculates_until_kickoff_then_freezes(tmp_path):
    history = [
        _row("h1", 1, "home", "x1", 2, 1),
        _row("a1", 2, "x2", "away", 1, 2),
    ]
    fixture = _row("future-1", 10, "home", "away", None, None)
    fixture["status"] = "not_started"
    _write(tmp_path, "matches", history)
    _write(tmp_path, "matches_future", [fixture])

    first = _run_and_save(tmp_path, datetime(2026, 8, 3, tzinfo=UTC))

    history.append(_row("h2", 4, "home", "x3", 5, 0))
    _write(tmp_path, "matches", history)
    second = _run_and_save(tmp_path, datetime(2026, 8, 5, tzinfo=UTC))

    expected = calculate_base_lambdas(history, fixture)
    item = second["matches"]["future-1"]
    assert item["lambda_home"] != first["matches"]["future-1"]["lambda_home"]
    assert item["lambda_home"] == expected["lambda_home"]
    assert item["lambda_away"] == expected["lambda_away"]
    assert item["markets"] == _probabilities(
        expected["lambda_home"], expected["lambda_away"]
    )
    assert second["quality"]["previous_future_snapshots_retained"] == 0

    # Kickoff has passed: later data must not change the forecast.
    history.append(_row("h3", 8, "home", "x4", 0, 6))
    _write(tmp_path, "matches", history)
    after = _run_and_save(tmp_path, datetime(2026, 8, 11, tzinfo=UTC))

    assert after["matches"]["future-1"]["lambda_home"] == item["lambda_home"]
    assert after["matches"]["future-1"]["markets"] == item["markets"]

    # Once the final score is known, the frozen forecast is paired with it.
    history.append(_row("future-1", 10, "home", "away", 3, 1))
    _write(tmp_path, "matches", history)
    final = _run_and_save(tmp_path, datetime(2026, 8, 12, tzinfo=UTC))

    assert final["matches"]["future-1"]["markets"] == item["markets"]
    assert final["matches"]["future-1"]["actual_score"] == {"home": 3, "away": 1}
