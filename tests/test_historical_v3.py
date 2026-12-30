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


def test_historical_v3_does_not_backfill_finished_current_season_fixture(tmp_path):
    match_dir = tmp_path / "data/processed/matches"
    match_dir.mkdir(parents=True)
    (match_dir / "test.json").write_text(
        json.dumps([_row("old", 1)]), encoding="utf-8"
    )
    result = build_historical_predictions(tmp_path, datetime(2026, 12, 17, tzinfo=UTC))
    assert result["matches"] == {}
    assert result["quality"]["historical_fixtures_loaded"] == 0
    assert result["quality"]["retroactive_historical_calculations"] == 0



def test_historical_v3_does_not_reconstruct_finished_fixture(tmp_path, monkeypatch):
    match_dir = tmp_path / "data/processed/matches"
    match_dir.mkdir(parents=True)
    prior = _row("prior", 1, score=(2, 0))
    target = _row("target", 6, score=(1, 1))
    (match_dir / "test.json").write_text(json.dumps([prior, target]), encoding="utf-8")

    monkeypatch.setattr(historical_v3, "calculate_base_lambdas", lambda *_: (_ for _ in ()).throw(
        AssertionError("finished fixtures must not be recalculated")
    ))
    result = build_historical_predictions(tmp_path, datetime(2026, 8, 7, tzinfo=UTC))
    assert result["matches"] == {}
    assert result["quality"]["historical_fixtures_loaded"] == 0
    assert result["quality"]["retroactive_historical_calculations"] == 0



def test_historical_v3_uses_canonical_corrected_lambdas_and_freezes_snapshot(tmp_path, monkeypatch):
    match_dir = tmp_path / "data/processed/matches"
    future_dir = tmp_path / "data/processed/matches_future"
    processed_dir = tmp_path / "data/processed"
    match_dir.mkdir(parents=True)
    future_dir.mkdir(parents=True)
    fixture = _row("future", 6, "not_started")
    fixture["kickoff_utc"] = "2026-08-06T12:00:00Z"
    (match_dir / "test.json").write_text(json.dumps([_row("prior", 1)]), encoding="utf-8")
    (future_dir / "test.json").write_text(json.dumps([fixture]), encoding="utf-8")
    (processed_dir / "corrected-lambdas-predictions.json").write_text(json.dumps({
        "matches": {"future": {
            "status": "estimated", "model": "canonical-corrected-v2",
            "lambda_home": 2.0, "lambda_away": 1.0, "lambda_total": 3.0,
            "competition_baselines": {"home_goals_per_match": 1.4, "away_goals_per_match": 1.2},
            "samples": {"home_venue": 5, "away_venue": 5, "competition": 80},
            "corrected_team_rates": {"home_scored_per_match": 2.0},
        }}
    }), encoding="utf-8")
    monkeypatch.setattr(historical_v3, "calculate_base_lambdas", lambda *_: {
        "status": "estimated", "lambda_home": 1.0, "lambda_away": 1.0,
        "lambda_total": 2.0, "competition_baselines": {"home_goals_per_match": 1.4, "away_goals_per_match": 1.2},
        "samples": {"home_venue": 5, "away_venue": 5, "competition": 80},
    })

    first = build_historical_predictions(tmp_path, datetime(2026, 8, 5, tzinfo=UTC))
    item = first["matches"]["future"]
    assert item["status"] == "available"
    assert (item["lambda_home"], item["lambda_away"], item["lambda_total"]) == (2.0, 1.0, 3.0)
    assert item["corrected_lambda_source"] == "corrected-lambdas-predictions.json"
    assert item["markets"] == _probabilities(2.0, 1.0)

    output = processed_dir / "historical-v3-predictions.json"
    output.write_text(json.dumps(first), encoding="utf-8")
    (match_dir / "test.json").write_text(json.dumps([_row("future", 6)]), encoding="utf-8")
    second = build_historical_predictions(tmp_path, datetime(2026, 8, 7, tzinfo=UTC))
    retained = second["matches"]["future"]
    assert retained["lambda_home"] == 2.0
    assert retained["lambda_away"] == 1.0
    assert retained["markets"] == _probabilities(2.0, 1.0)
    assert retained["actual_score"] == {"home": 2, "away": 1}


def test_historical_v3_is_unavailable_when_canonical_corrected_lambdas_are_missing(tmp_path, monkeypatch):
    match_dir = tmp_path / "data/processed/matches"
    future_dir = tmp_path / "data/processed/matches_future"
    match_dir.mkdir(parents=True)
    future_dir.mkdir(parents=True)
    fixture = _row("future", 6, "not_started")
    fixture["kickoff_utc"] = "2026-08-06T12:00:00Z"
    (match_dir / "test.json").write_text(json.dumps([_row("prior", 1)]), encoding="utf-8")
    (future_dir / "test.json").write_text(json.dumps([fixture]), encoding="utf-8")
    monkeypatch.setattr(historical_v3, "calculate_base_lambdas", lambda *_: {"status": "estimated"})
    result = build_historical_predictions(tmp_path, datetime(2026, 8, 5, tzinfo=UTC))
    assert result["matches"]["future"]["status"] == "unavailable"
    assert result["matches"]["future"]["reason"] == "canonical_corrected_lambdas_missing"


def test_historical_v3_probabilities_are_complementary():
    for result in _probabilities(1.45, 1.10).values():
        assert round(result["probability_yes"] + result["probability_no"], 2) == 100.0


def test_historical_v3_recalculates_until_kickoff_then_freezes(tmp_path):
    processed = tmp_path / "data/processed"
    (processed / "matches").mkdir(parents=True)
    (processed / "matches_future").mkdir(parents=True)
    fixture = _row("future", 10, "not_started")
    (processed / "matches/test.json").write_text(json.dumps([_row("prior", 1)]), encoding="utf-8")
    (processed / "matches_future/test.json").write_text(json.dumps([fixture]), encoding="utf-8")

    def run(day, lambda_home):
        matches = {} if lambda_home is None else {"future": {
            "status": "estimated", "lambda_home": lambda_home,
            "lambda_away": 1.0, "lambda_total": lambda_home + 1.0,
        }}
        (processed / "corrected-lambdas-predictions.json").write_text(
            json.dumps({"matches": matches}), encoding="utf-8"
        )
        result = build_historical_predictions(tmp_path, datetime(2026, 8, day, tzinfo=UTC))
        (processed / "historical-v3-predictions.json").write_text(
            json.dumps(result), encoding="utf-8"
        )
        return result

    assert run(3, 1.2)["matches"]["future"]["lambda_home"] == 1.2

    updated = run(5, 1.8)
    assert updated["matches"]["future"]["lambda_home"] == 1.8
    assert updated["matches"]["future"]["markets"] == _probabilities(1.8, 1.0)
    assert updated["quality"]["existing_snapshots_recalculated"] == 1
    assert updated["quality"]["previous_future_snapshots_retained"] == 0

    # Missing corrected lambdas must not erase an available forecast.
    assert run(6, None)["matches"]["future"]["lambda_home"] == 1.8

    # Kickoff has passed: the forecast is frozen.
    assert run(11, 2.5)["matches"]["future"]["lambda_home"] == 1.8
