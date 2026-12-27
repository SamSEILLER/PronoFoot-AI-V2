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


def test_historical_v2_backfills_finished_current_season_with_strict_cutoff(tmp_path):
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

    assert set(result["matches"]) == {"h1", "h2", "a1", "a2", "already-finished"}
    item = result["matches"]["already-finished"]
    assert item["match_category"] == "historical"
    assert item["current_season"] is True
    assert item["historical_recalculated"] is True
    assert item["snapshot_stage"] == "historical_backfill"
    assert item["actual_score"] == {"home": 1, "away": 1}
    assert item["status"] == "available"
    assert item["history_cutoff_exclusive_utc"] == item["kickoff_utc"]
    assert result["quality"]["historical_fixtures_loaded"] == 5
    assert result["quality"]["historical_fixtures_with_probabilities"] == 1
    assert result["quality"]["retroactive_historical_calculations"] == 5
    assert result["quality"]["fixtures_loaded"] == 5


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
