from __future__ import annotations

import json
from pathlib import Path

from pronofoot.v3_adjusted_history import update


def write(path: Path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_v3_adjusted_migrates_shared_records_into_separate_archive_and_evaluates(tmp_path):
    processed = tmp_path / "data" / "processed"
    old_rows = []
    for market, forecast, probability in (
        ("o15", "yes", 75.0), ("o25", "no", 35.0), ("btts", "yes", 68.0)
    ):
        old_rows.append({
            "market": market, "engine": "v3adj", "match_id": "played",
            "kickoff_utc": "2026-12-28T18:00:00Z",
            "snapshot_at_utc": "2026-12-28T10:00:00Z",
            "home_team": "Home", "away_team": "Away",
            "forecast": forecast, "probability_yes": probability,
            "snapshot_status": "available", "actual": None, "correct": None,
        })
    write(processed / "specialized-engine-history.json", {"records": old_rows})
    write(processed / "specialized-engine-history-v3-adjusted.json", {"records": []})
    # Explicitly empty source models a normal unit-test fixture with no
    # historical backfill requested; production workflow separately requires
    # the 11-match immutable backfill source.
    write(processed / "v3-adjusted-historical-source.json", {"matches": {}})
    write(processed / "v3-predictions.json", {
        "generated_at_utc": "2026-12-29T10:00:00Z",
        "matches": {
            "future": {
                "match_id": "future", "kickoff_utc": "2026-12-30T18:00:00Z",
                "snapshot_at_utc": "2026-12-29T10:00:00Z",
                "home_team": "Future Home", "away_team": "Future Away",
                "competition_slug": "league", "season": "2026/2027", "status": "available",
                "lambda_home": 1.8, "lambda_away": 1.2, "lambda_total": 3.0,
                "markets": {
                    "o15": {"status": "available", "probability_yes": 75.0, "selection": "OUI"},
                    "o25": {"status": "available", "probability_yes": 35.0, "selection": "NON"},
                    "btts": {"status": "available", "probability_yes": 68.0, "selection": "OUI"},
                },
            }
        },
    })
    write(processed / "matches" / "league.json", [{
        "match_id": "played", "status": "finished", "home_score": 2, "away_score": 1,
    }])

    result = update(tmp_path)
    assert len(result["records"]) == 6
    assert result["counts"] == {"o15": 2, "o25": 2, "btts": 2}
    by_key = {(r["match_id"], r["market"]): r for r in result["records"]}
    assert by_key[("played", "o15")]["probability_yes"] == 75.0
    assert by_key[("played", "o15")]["actual"]["yes"] is True
    assert by_key[("played", "o15")]["correct"] is True
    assert by_key[("played", "o25")]["correct"] is False
    assert by_key[("played", "btts")]["correct"] is True
    assert by_key[("future", "o15")]["forecast"] == "yes"
    assert by_key[("future", "o25")]["forecast"] == "no"

    shared = json.loads((processed / "specialized-engine-history.json").read_text())
    dedicated = json.loads((processed / "specialized-engine-history-v3-adjusted.json").read_text())
    assert not any(r.get("engine") == "v3adj" for r in shared["records"])
    assert len(dedicated["records"]) == 6


def test_v3_adjusted_does_not_import_snapshot_after_kickoff(tmp_path):
    processed = tmp_path / "data" / "processed"
    write(processed / "specialized-engine-history.json", {"records": []})
    write(processed / "specialized-engine-history-v3-adjusted.json", {"records": []})
    write(processed / "v3-predictions.json", {
        "generated_at_utc": "2026-12-29T13:00:00Z",
        "matches": {
            "late": {
                "match_id": "late", "kickoff_utc": "2026-12-29T12:00:00Z",
                "snapshot_at_utc": "2026-12-29T13:00:00Z",
                "status": "available",
                "markets": {
                    "o15": {"status": "available", "probability_yes": 80, "selection": "OUI"},
                    "o25": {"status": "available", "probability_yes": 50, "selection": "NEUTRE"},
                    "btts": {"status": "available", "probability_yes": 65, "selection": "OUI"},
                },
            }
        },
    })
    result = update(tmp_path)
    assert result["records"] == []



def test_reconstruct_finished_match_from_pre_kickoff_history_and_flag_weather_missing(tmp_path):
    from pronofoot.v3_adjusted_history import reconstruct_finished_matches

    processed = tmp_path / "data" / "processed"
    history = []
    for index in range(5):
        history.append({
            "match_id": f"home-{index}", "competition_slug": "league",
            "season": "2026/2027", "kickoff_utc": f"2026-12-{10 + index:02d}T18:00:00Z",
            "status": "finished", "home_team_id": "H", "away_team_id": f"X{index}",
            "home_team": "Home", "away_team": f"Opponent {index}",
            "home_score": 2, "away_score": 1,
        })
        history.append({
            "match_id": f"away-{index}", "competition_slug": "league",
            "season": "2026/2027", "kickoff_utc": f"2026-12-{10 + index:02d}T20:00:00Z",
            "status": "finished", "home_team_id": f"Y{index}", "away_team_id": "A",
            "home_team": f"Opponent away {index}", "away_team": "Away",
            "home_score": 1, "away_score": 2,
        })
    history.append({
        "match_id": "target", "competition_slug": "league",
        "season": "2026/2027", "kickoff_utc": "2026-12-27T18:00:00Z",
        "status": "finished", "home_team_id": "H", "away_team_id": "A",
        "home_team": "Home", "away_team": "Away", "home_score": 2, "away_score": 1,
    })
    write(processed / "matches" / "league.json", history)
    write(processed / "v3-adjusted-historical-source.json", {
        "generated_at_utc": "2026-12-27T10:00:00Z",
        "matches": {
            "target": {
                "kickoff_utc": "2026-12-27T18:00:00Z",
                "lambda_home": 1.8, "lambda_away": 1.2, "lambda_total": 3.0,
            }
        }
    })

    indexed = {}
    result = reconstruct_finished_matches(tmp_path, indexed)

    assert result["matches_considered"] == 1
    assert result["matches_reconstructed"] == 1
    assert result["records_reconstructed"] == 3
    assert result["matches_with_v3hist_snapshot"] == 1
    assert result["matches_without_historical_weather"] == 1
    assert {(market, mid) for market, mid in indexed} == {
        ("o15", "target"), ("o25", "target"), ("btts", "target")
    }
    for row in indexed.values():
        assert row["historical_reconstructed"] is True
        assert row["historical_backfill"] is True
        assert row["snapshot_stage"] == "historical_backfill"
        assert row["actual"]["home_score"] == 2
        assert row["weather_adjustment"]["status"] == "unevaluated"
        assert row["weather_historical_status"] == "unavailable"
        assert row["rest_adjustment"] is not None


def test_v3_adjusted_archive_follows_latest_forecast_until_kickoff(tmp_path):
    processed = tmp_path / "data" / "processed"

    def run(kickoff, probability):
        write(processed / "v3-predictions.json", {
            "generated_at_utc": "2026-12-20T10:00:00Z",
            "matches": {"m": {
                "match_id": "m", "kickoff_utc": kickoff,
                "markets": {"o15": {"status": "available", "probability_yes": probability, "selection": "OUI"}},
            }},
        })
        return update(tmp_path)["records"][0]["probability_yes"]

    assert run("2099-01-01T18:00:00Z", 71.0) == 71.0
    assert run("2099-01-01T18:00:00Z", 82.0) == 82.0
    # Kickoff has passed: the archived forecast no longer changes.
    assert run("2026-12-21T18:00:00Z", 95.0) == 82.0
