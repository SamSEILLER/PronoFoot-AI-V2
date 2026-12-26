from datetime import UTC, datetime
import json

from pronofoot import historical_v3
from pronofoot.historical_v3 import _probabilities, build_historical_predictions


def _row(mid, day, status="finished", score=(2, 1)):
    return {
        "match_id": mid,
        "competition_slug": "test",
        "season": "2026/2027",
        "status": status,
        "kickoff_utc": f"2026-08-{day:02d}T12:00:00Z",
        "home_team_id": "home",
        "away_team_id": "away",
        "home_team": "Home",
        "away_team": "Away",
        "home_score": score[0] if status == "finished" else None,
        "away_score": score[1] if status == "finished" else None,
    }


def test_historical_v3_backfills_finished_current_season_fixture(tmp_path):
    match_dir = tmp_path / "data/processed/matches"
    match_dir.mkdir(parents=True)
    (match_dir / "test.json").write_text(
        json.dumps([_row("old", 1)]), encoding="utf-8"
    )
    result = build_historical_predictions(tmp_path, datetime(2026, 12, 17, tzinfo=UTC))
    item = result["matches"]["old"]
    assert item["match_category"] == "historical"
    assert item["current_season"] is True
    assert item["historical_recalculated"] is True
    assert item["snapshot_stage"] == "historical_backfill"
    assert item["actual_score"] == {"home": 2, "away": 1}
    assert item["status"] == "unavailable"
    assert result["quality"]["historical_fixtures_loaded"] == 1
    assert result["quality"]["retroactive_historical_calculations"] == 1


def test_historical_v3_backfill_calculates_only_from_pre_kickoff_history(tmp_path, monkeypatch):
    match_dir = tmp_path / "data/processed/matches"
    match_dir.mkdir(parents=True)
    prior = _row("prior", 1, score=(2, 0))
    target = _row("target", 6, score=(1, 1))
    (match_dir / "test.json").write_text(json.dumps([prior, target]), encoding="utf-8")

    monkeypatch.setattr(historical_v3, "calculate_base_lambdas", lambda history, fixture: {
        "status": "estimated", "lambda_home": 1.0, "lambda_away": 1.0,
        "lambda_total": 2.0, "competition_baselines": {"home_goals_per_match": 1.4, "away_goals_per_match": 1.2},
        "samples": {"home_venue": 1, "away_venue": 1, "competition": 1},
        "history_cutoff_exclusive_utc": fixture["kickoff_utc"],
    })
    monkeypatch.setattr(historical_v3, "calculate_opponent_strength", lambda *_: {
        "status": "estimated", "model": "opponent_ppm_goal_correction_v2_moderate",
        "home": {"status": "estimated", "goals_scored_corrected_per_match": 2.0, "goals_conceded_corrected_per_match": 1.0},
        "away": {"status": "estimated", "goals_scored_corrected_per_match": 1.0, "goals_conceded_corrected_per_match": 2.0},
        "coefficients": {}, "warnings": [],
    })
    monkeypatch.setattr(historical_v3, "calculate_corrected_lambdas", lambda base, strength: {
        "status": "estimated", "lambda_home": 2.0, "lambda_away": 1.0, "lambda_total": 3.0,
        "competition_baselines": base["competition_baselines"], "samples": base["samples"],
        "corrected_team_rates": {},
    })

    result = build_historical_predictions(tmp_path, datetime(2026, 8, 7, tzinfo=UTC))
    item = result["matches"]["target"]
    assert item["historical_recalculated"] is True
    assert item["actual_score"] == {"home": 1, "away": 1}
    assert item["status"] == "available"
    assert item["history_cutoff_exclusive_utc"] == item["kickoff_utc"]
    assert item["markets"] == _probabilities(2.0, 1.0)


def test_historical_v3_uses_opponent_corrected_lambdas_and_freezes_snapshot(tmp_path, monkeypatch):
    match_dir = tmp_path / "data/processed/matches"
    future_dir = tmp_path / "data/processed/matches_future"
    match_dir.mkdir(parents=True)
    future_dir.mkdir(parents=True)
    (match_dir / "test.json").write_text(json.dumps([_row("prior", 1)]), encoding="utf-8")
    fixture = _row("future", 6, "not_started")
    fixture["kickoff_utc"] = "2026-08-06T12:00:00Z"
    (future_dir / "test.json").write_text(json.dumps([fixture]), encoding="utf-8")

    monkeypatch.setattr(historical_v3, "calculate_base_lambdas", lambda *_: {
        "status": "estimated", "lambda_home": 1.0, "lambda_away": 1.0,
        "lambda_total": 2.0, "competition_baselines": {"home_goals_per_match": 1.4, "away_goals_per_match": 1.2},
        "samples": {"home_venue": 5, "away_venue": 5, "competition": 80},
    })
    monkeypatch.setattr(historical_v3, "calculate_opponent_strength", lambda *_: {
        "status": "estimated", "model": "opponent_ppm_goal_correction_v1",
        "home": {"status": "estimated", "goals_scored_corrected_per_match": 2.0, "goals_conceded_corrected_per_match": 1.0},
        "away": {"status": "estimated", "goals_scored_corrected_per_match": 1.0, "goals_conceded_corrected_per_match": 2.0},
        "coefficients": {"strong": {"goals_scored": 1.1, "goals_conceded": 0.9}},
        "warnings": [],
    })
    monkeypatch.setattr(historical_v3, "calculate_corrected_lambdas", lambda base, strength: {
        "status": "estimated", "lambda_home": 2.0, "lambda_away": 1.0, "lambda_total": 3.0,
        "competition_baselines": base["competition_baselines"], "samples": base["samples"],
        "corrected_team_rates": {"home_scored_per_match": 2.0, "home_conceded_per_match": 1.0,
                                 "away_scored_per_match": 1.0, "away_conceded_per_match": 2.0},
    })

    first = build_historical_predictions(tmp_path, datetime(2026, 8, 5, tzinfo=UTC))
    item = first["matches"]["future"]
    assert item["status"] == "available"
    assert item["current_season"] is True
    assert (item["lambda_home"], item["lambda_away"], item["lambda_total"]) == (2.0, 1.0, 3.0)
    assert item["markets"] == _probabilities(2.0, 1.0)

    output = tmp_path / "data/processed/historical-v3-predictions.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(first), encoding="utf-8")
    (match_dir / "test.json").write_text(
        json.dumps([_row("future", 6)]), encoding="utf-8"
    )
    second = build_historical_predictions(tmp_path, datetime(2026, 8, 7, tzinfo=UTC))
    retained = second["matches"]["future"]
    assert retained["lambda_home"] == 2.0
    assert retained["lambda_away"] == 1.0
    assert retained["markets"] == _probabilities(2.0, 1.0)
    assert retained["actual_score"] == {"home": 2, "away": 1}


def test_historical_v3_probabilities_are_complementary():
    for result in _probabilities(1.45, 1.10).values():
        assert round(result["probability_yes"] + result["probability_no"], 2) == 100.0
