import json
from datetime import UTC, datetime
from pathlib import Path

from pronofoot.season_archive_reconstructor import reconstruct, write_archive


def _match(mid, date, home, away, hs, aws, season="2026/2027"):
    return {
        "match_id": mid, "provider_match_id": mid, "competition_slug": "test-league",
        "season": season, "kickoff_utc": date, "status": "finished",
        "home_team_id": home, "away_team_id": away,
        "home_team": home, "away_team": away,
        "home_score": hs, "away_score": aws,
    }


def _root(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "data/processed/matches").mkdir(parents=True)
    (tmp_path / "config/competitions.json").write_text(json.dumps({
        "competitions": [{"slug": "test-league", "name": "Test"}]
    }), encoding="utf-8")
    rows = [
        _match("m1", "2026-08-01T12:00:00Z", "A", "B", 2, 1),
        _match("m2", "2026-08-08T12:00:00Z", "A", "C", 1, 1),
        _match("m3", "2026-08-15T12:00:00Z", "D", "B", 0, 2),
        _match("m4", "2026-08-22T12:00:00Z", "A", "B", 1, 0),
        _match("target", "2026-08-29T12:00:00Z", "A", "B", 2, 2),
        _match("future", "2026-09-05T12:00:00Z", "A", "B", 5, 0),
        _match("old-season", "2025-08-01T12:00:00Z", "A", "B", 4, 4, "2025/2026"),
    ]
    (tmp_path / "data/processed/matches/test-league.json").write_text(
        json.dumps(rows), encoding="utf-8"
    )
    return rows


def test_reconstruction_is_strictly_pre_kickoff_and_same_season(tmp_path):
    _root(tmp_path)
    payload, manifest, report = reconstruct(
        tmp_path, datetime(2026, 12, 1, tzinfo=UTC)
    )
    target = payload["records"]["target"]
    assert "future" in payload["records"]  # played later in season; excluded from earlier cutoff
    assert "old-season" not in payload["records"]
    assert target["actual_score"] == {"home": 2, "away": 2}
    assert target["reconstruction"]["strict_pre_kickoff"] is True
    assert target["engines"]["v2_hist"]["lambdas"]["status"] == "estimated"
    assert target["engines"]["v2_conf_rest_only"]["markets"]["o15"]["status"] == "available"
    assert target["engines"]["v3_hist"]["lambdas"]["status"] == "estimated"
    assert target["engines"]["v3_1_o25"]["market"]["threshold_pct"] == 70.0
    assert target["engines"]["v1_frequency"]["btts"]["status"] == "available"
    # V1 BTTS config is team-to-score frequency: home scoring is counted even when away scores too.
    assert target["engines"]["v1_frequency"]["btts"]["samples"]["home"]["btts_count"] == 3
    assert manifest["weather_used"] is False
    assert report["matches"] == 6


def test_h2h_uses_only_prior_same_season_encounters(tmp_path):
    _root(tmp_path)
    payload, _, _ = reconstruct(tmp_path, datetime(2026, 12, 1, tzinfo=UTC))
    target = payload["records"]["target"]
    h2h = target["engines"]["one_x_two_v1_h2h"]
    assert h2h["status"] == "available"
    assert h2h["sample_count"] == 2
    assert all(item["date"] < target["kickoff_utc"] for item in h2h["selected_matches"])
    assert "2026-09-05T12:00:00Z" not in [item["date"] for item in h2h["selected_matches"]]


def test_backup_is_created_once_and_originals_are_not_overwritten(tmp_path):
    _root(tmp_path)
    processed = tmp_path / "data/processed"
    processed.mkdir(exist_ok=True)
    original = processed / "historical-v2-predictions.json"
    original.write_text('{"original": true}', encoding="utf-8")
    write_archive(tmp_path, datetime(2026, 12, 1, tzinfo=UTC))
    backup = processed / "archive-backups/historical-v2-predictions.json"
    assert json.loads(backup.read_text(encoding="utf-8")) == {"original": True}
    original.write_text('{"original": false}', encoding="utf-8")
    write_archive(tmp_path, datetime(2026, 12, 2, tzinfo=UTC))
    assert json.loads(backup.read_text(encoding="utf-8")) == {"original": True}
    assert json.loads(original.read_text(encoding="utf-8")) == {"original": False}


def test_v1_btts_uses_team_to_score_frequency_not_both_teams_score(tmp_path):
    from pronofoot.season_archive_reconstructor import _v1_market
    rows = [
        _match("h1", "2026-08-01T12:00:00Z", "A", "B", 1, 0),
        _match("h2", "2026-08-08T12:00:00Z", "A", "C", 2, 0),
        _match("a1", "2026-08-02T12:00:00Z", "D", "B", 0, 1),
        _match("a2", "2026-08-09T12:00:00Z", "E", "B", 0, 2),
    ]
    fixture = {
        "competition_slug": "test-league", "season": "2026/2027",
        "kickoff_utc": "2026-08-15T12:00:00Z",
        "home_team_id": "A", "away_team_id": "B",
    }
    config = {"selection": {"minimum_frequency_pct": 75, "no_threshold_pct": 50,
                            "minimum_matches_per_team": 2}}
    result = _v1_market(rows, fixture, "btts", config)
    assert result["status"] == "available"
    assert result["probability_yes"] == 100.0
    assert result["samples"]["home"]["team_scored_count"] == 2
    assert result["samples"]["away"]["team_scored_count"] == 2
    assert result["metric_type"] == "historical_frequency_not_calibrated_probability"


def test_report_coverage_is_per_engine_and_market(tmp_path):
    _root(tmp_path)
    payload, manifest, report = reconstruct(tmp_path, datetime(2026, 12, 1, tzinfo=UTC))
    assert "coverage_by_engine_and_market" in report
    coverage = report["coverage_by_engine_and_market"]
    assert coverage["v1_frequency"]["btts"]["available"] > 0
    assert coverage["v2_hist"]["o15"]["available"] > 0
    assert coverage["v3_1_o25"]["o25"]["available"] > 0
    assert "unavailable_by_engine" not in report
