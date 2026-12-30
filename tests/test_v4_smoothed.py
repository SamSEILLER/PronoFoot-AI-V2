import json
from datetime import UTC, datetime, timedelta

import pytest

from pronofoot.v4_smoothed import build_predictions, calculate_smoothed_lambdas

START = datetime(2026, 9, 1, 18, tzinfo=UTC)


def _iso(value):
    return value.isoformat().replace("+00:00", "Z")


def _played(day, home, away, hs, aws, season="2026/2027"):
    return {"match_id": f"m{day}-{home}-{away}", "status": "finished", "season": season,
            "kickoff_utc": _iso(START + timedelta(days=day)), "home_team_id": home,
            "away_team_id": away, "home_score": hs, "away_score": aws}


def _history(n=5):
    # H marque 1 seul but en n matchs à domicile ; les autres matchs font 1,5 / 1,5.
    rows = []
    for i in range(n):
        rows.append(_played(i, "H", "x", 1 if i == 0 else 0, 1))
        rows.append(_played(i, "y", "A", 1 + i % 2, 1))
    return rows


FIXTURE = {"match_id": "next", "status": "scheduled", "season": "2026/2027",
           "kickoff_utc": "2026-12-30T18:00:00Z", "home_team_id": "H", "away_team_id": "A",
           "home_team": "H", "away_team": "A"}


def test_team_average_is_blended_with_league_average():
    result = calculate_smoothed_lambdas(_history(), FIXTURE)
    league_home = 8 / 10  # buts à domicile des 10 matchs
    attack = (1 + 30 * league_home) / 35
    defence = (7 + 30 * league_home) / 35
    assert result["lambda_home"] == pytest.approx(attack * defence / league_home, abs=1e-4)
    assert result["team_totals"] == {"home_scored": 1, "home_conceded": 5, "away_scored": 5, "away_conceded": 7}


def test_later_and_previous_season_matches_are_ignored():
    extra = [_played(200, "H", "x", 9, 9), _played(1, "H", "x", 9, 9, season="2025/2026")]
    assert calculate_smoothed_lambdas(_history() + extra, FIXTURE) == calculate_smoothed_lambdas(_history(), FIXTURE)


def test_two_venue_matches_are_required():
    assert calculate_smoothed_lambdas(_history(2), FIXTURE)["status"] == "estimated"
    assert calculate_smoothed_lambdas(_history(1), FIXTURE)["status"] == "unavailable"


def _write(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_snapshot_is_frozen_after_kickoff_and_receives_score(tmp_path):
    base = tmp_path / "data/processed"
    _write(base / "matches/gb-premier-league.json", _history())
    _write(base / "matches_future/gb-premier-league.json", [FIXTURE])
    first = build_predictions(tmp_path, datetime(2026, 12, 29, tzinfo=UTC))
    _write(base / "v4-smoothed-predictions.json", first)
    before = first["matches"]["next"]
    assert before["status"] == "available" and before["tested_competition"] is True

    final = dict(_played(120, "H", "A", 2, 1), match_id="next")
    _write(base / "matches/gb-premier-league.json", _history() + [final])
    after = build_predictions(tmp_path, datetime(2027, 1, 2, tzinfo=UTC))["matches"]["next"]
    assert after["markets"] == before["markets"]
    assert after["snapshot_at_utc"] == before["snapshot_at_utc"]
    assert after["actual_score"] == {"home": 2, "away": 1}


def test_finished_match_without_snapshot_is_not_backfilled(tmp_path):
    _write(tmp_path / "data/processed/matches/test.json", _history())
    assert build_predictions(tmp_path)["matches"] == {}
