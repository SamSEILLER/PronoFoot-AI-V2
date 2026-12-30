import json
from datetime import UTC, datetime

import pytest

from pronofoot.v3_adjusted import build_predictions


def _write(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def _snapshot(**overrides):
    record = {
        "match_id": "future-1",
        "match_category": "future",
        "current_season": True,
        "competition_slug": "test",
        "season": "2026/2027",
        "kickoff_utc": "2026-12-30T18:00:00Z",
        "home_team": "Home",
        "away_team": "Away",
        "status": "available",
        "lambda_home": 1.0,
        "lambda_away": 1.0,
        "lambda_total": 2.0,
        "corrected_lambda_source": "corrected-lambdas-predictions.json",
    }
    record.update(overrides)
    return record


def _root(tmp_path, snapshot=None):
    _write(tmp_path / "data/processed/historical-v3-predictions.json", {
        "engine": "historical_v3",
        "matches": {"future-1": snapshot or _snapshot()},
    })
    _write(tmp_path / "config/o15-v2.json", {"selection": {"minimum_probability_pct": 70}})
    _write(tmp_path / "config/o25-v2.json", {"selection": {"minimum_probability_pct": 70}})
    _write(tmp_path / "config/btts-v2.json", {"selection": {"minimum_probability_pct": 65}})
    _write(tmp_path / "data/processed/matches/test.json", [])
    return tmp_path


def test_v3_uses_v3_hist_corrected_lambdas_and_three_poisson_markets(tmp_path):
    result = build_predictions(_root(tmp_path), datetime(2026, 12, 28, tzinfo=UTC))
    item = result["matches"]["future-1"]
    assert item["source_lambdas"] == {"lambda_home": 1.0, "lambda_away": 1.0, "lambda_total": 2.0}
    assert item["markets"]["o15"]["probability_yes"] == pytest.approx(59.4, abs=0.1)
    assert item["markets"]["o25"]["probability_yes"] == pytest.approx(32.32, abs=0.1)
    assert item["markets"]["btts"]["probability_yes"] == pytest.approx(39.96, abs=0.1)
    assert item["markets"]["o15"]["threshold_pct"] == 70
    assert item["markets"]["btts"]["threshold_pct"] == 65
    assert all(m["probability_yes"] + m["probability_no"] == 100 for m in item["markets"].values())


def test_v3_keeps_missing_corrected_lambdas_unavailable(tmp_path):
    result = build_predictions(_root(tmp_path, _snapshot(status="unavailable", lambda_home=None, lambda_away=None)))
    item = result["matches"]["future-1"]
    assert item["status"] == "unavailable"
    assert item["markets"] == {}


def test_v3_applies_rest_adjustment_and_records_missing_weather(tmp_path):
    history = [{
        "match_id": "prior-home", "status": "finished",
        "kickoff_utc": "2026-12-29T18:00:00Z",
        "home_team": "Home", "away_team": "Other",
        "home_team_id": "h", "away_team_id": "x",
        "home_score": 1, "away_score": 0,
    }, {
        "match_id": "prior-away", "status": "finished",
        "kickoff_utc": "2026-12-29T18:00:00Z",
        "home_team": "Other2", "away_team": "Away",
        "home_team_id": "y", "away_team_id": "a",
        "home_score": 0, "away_score": 1,
    }]
    _root(tmp_path)
    _write(tmp_path / "data/processed/matches/test.json", history)
    result = build_predictions(tmp_path)
    o15 = result["matches"]["future-1"]["markets"]["o15"]
    assert o15["rest_adjustment"]["status"] == "available"
    assert o15["rest_adjustment"]["applied_adjustment_pct"] == -10.0
    assert o15["weather_adjustment"]["status"] == "unevaluated"
    assert o15["weather_adjustment"]["applied_adjustment_pct"] == 0.0


def test_v3_preserves_original_adjusted_forecast_and_attaches_final_score(tmp_path):
    root = _root(tmp_path)
    first = build_predictions(root, datetime(2026, 12, 28, tzinfo=UTC))
    original = first["matches"]["future-1"]
    original["markets"]["o15"]["probability_yes"] = 73.21
    original["markets"]["o15"]["selection"] = "OUI"
    _write(root / "data/processed/v3-predictions.json", {
        "engine": "v3_adjusted",
        "matches": {"future-1": original},
    })
    finished = _snapshot(
        match_category="historical",
        kickoff_utc="2026-12-28T18:00:00Z",
        actual_score={"home": 2, "away": 1},
        lambda_home=2.5,
        lambda_away=0.5,
    )
    _write(root / "data/processed/historical-v3-predictions.json", {
        "engine": "historical_v3",
        "matches": {"future-1": finished},
    })

    result = build_predictions(root, datetime(2026, 12, 29, tzinfo=UTC))
    item = result["matches"]["future-1"]
    assert item["markets"]["o15"]["probability_yes"] == 73.21
    assert item["markets"]["o15"]["selection"] == "OUI"
    assert item["actual_score"] == {"home": 2, "away": 1}
    assert item["match_category"] == "historical"


def test_v3_rebuilds_legacy_upcoming_adjusted_snapshot_from_canonical_lambdas(tmp_path):
    root = _root(tmp_path, _snapshot(lambda_home=2.0, lambda_away=0.5))
    stale = {
        "match_id": "future-1", "match_category": "future",
        "kickoff_utc": "2026-12-30T18:00:00Z",
        "status": "available", "lambda_home": 9.0, "lambda_away": 9.0,
        "markets": {"o15": {"probability_yes": 99.0}},
        "snapshot_at_utc": "2026-12-27T10:00:00Z",
    }
    _write(root / "data/processed/v3-predictions.json", {
        "engine": "v3_adjusted", "matches": {"future-1": stale},
    })

    result = build_predictions(root, datetime(2026, 12, 29, tzinfo=UTC))
    item = result["matches"]["future-1"]
    assert item["source_lambdas"] == {
        "lambda_home": 2.0, "lambda_away": 0.5, "lambda_total": 2.0
    }
    assert item["corrected_lambda_source"] == "corrected-lambdas-predictions.json"
    assert item["markets"]["o15"]["probability_yes"] != 99.0


def test_v3_fails_closed_when_corrected_lambda_source_is_not_marked(tmp_path):
    snapshot = _snapshot()
    snapshot.pop("corrected_lambda_source")
    result = build_predictions(_root(tmp_path, snapshot))
    item = result["matches"]["future-1"]
    assert item["status"] == "unavailable"
    assert item["markets"] == {}


def test_v3_adjusted_recalculates_until_kickoff_then_freezes(tmp_path):
    root = _root(tmp_path)
    source = root / "data/processed/historical-v3-predictions.json"

    def run(day, **overrides):
        _write(source, {"engine": "historical_v3", "matches": {"future-1": _snapshot(**overrides)}})
        result = build_predictions(root, datetime(2026, 12, day, tzinfo=UTC))
        _write(root / "data/processed/v3-predictions.json", result)
        return result["matches"]["future-1"]

    assert run(28)["lambda_home"] == 1.0
    assert run(29, lambda_home=2.0)["lambda_home"] == 2.0
    missing = run(29, status="unavailable", lambda_home=None, lambda_away=None)
    assert missing["lambda_home"] == 2.0
    assert run(31, lambda_home=3.0)["lambda_home"] == 2.0


def _played(match_id, kickoff, home_id, away_id, season="2026/2027"):
    return {
        "match_id": match_id, "status": "finished", "season": season,
        "kickoff_utc": kickoff, "home_team": home_id, "away_team": away_id,
        "home_team_id": home_id, "away_team_id": away_id,
        "home_score": 1, "away_score": 0,
    }


def test_v3_rest_counts_other_competitions_like_v2(tmp_path):
    _root(tmp_path, _snapshot(home_team_id="h", away_team_id="a", home_team="h", away_team="a"))
    _write(tmp_path / "data/processed/matches/test.json", [
        _played("league-h", "2026-12-23T18:00:00Z", "h", "x"),
        _played("league-a", "2026-12-23T18:00:00Z", "y", "a"),
    ])
    _write(tmp_path / "data/processed/matches/europe.json", [
        _played("europe-h", "2026-12-27T18:00:00Z", "h", "z"),
    ])
    result = build_predictions(tmp_path, datetime(2026, 12, 28, tzinfo=UTC))
    teams = result["matches"]["future-1"]["markets"]["o15"]["rest_adjustment"]["teams"]
    assert teams["home"]["rest_hours"] == 72.0
    assert teams["away"]["rest_hours"] == 168.0


def test_v3_rest_ignores_previous_season_like_v2(tmp_path):
    _root(tmp_path, _snapshot(home_team_id="h", away_team_id="a"))
    _write(tmp_path / "data/processed/matches/test.json", [
        _played("old", "2026-05-20T18:00:00Z", "h", "a", season="2025/2026"),
    ])
    _write(tmp_path / "data/processed/matches_future/test.json", [
        {"match_id": "future-1", "season": "2026/2027", "status": "scheduled"},
    ])
    result = build_predictions(tmp_path, datetime(2026, 12, 28, tzinfo=UTC))
    teams = result["matches"]["future-1"]["markets"]["o15"]["rest_adjustment"]["teams"]
    assert teams["home"]["rest_hours"] is None
