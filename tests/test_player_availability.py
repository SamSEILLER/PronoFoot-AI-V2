import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from pronofoot.player_availability import export_pending, import_completed


def _match(match_id="m1", kickoff="2026-11-18T18:00:00Z"):
    return {
        "match_id": match_id, "provider_match_id": match_id,
        "competition": "Ligue 1", "competition_slug": "fr-ligue-1",
        "season": "2026/2027", "kickoff_utc": kickoff,
        "home_team": "Lyon", "home_team_id": "h1",
        "away_team": "Marseille", "away_team_id": "a1",
    }


def test_export_only_next_seven_days_and_keeps_previous(tmp_path):
    root = tmp_path / "future"
    root.mkdir()
    (root / "matches.json").write_text(json.dumps([
        _match("inside"), _match("outside", "2026-11-25T18:00:00Z")
    ]))
    history = tmp_path / "history.json"
    history.write_text(json.dumps({"records": [{"match_id": "inside", "checked_at_utc": "2026-11-16T12:00:00Z", "facts": []}]}))
    output = tmp_path / "pending.json"
    payload = export_pending(root, output, history, datetime(2026, 11, 16, tzinfo=UTC))
    assert [m["match_id"] for m in payload["matches"]] == ["inside"]
    assert payload["matches"][0]["previous_observations"]
    assert payload["matches"][0]["coverage"]["home"] == "not_checked"


def test_import_is_idempotent_and_preserves_history(tmp_path):
    completed = tmp_path / "completed.json"
    history = tmp_path / "history.json"
    latest = tmp_path / "latest.json"
    match = {
        "match_id": "m1", "research_status": "completed",
        "checked_at_utc": "2026-11-16T10:00:00Z",
        "coverage": {"home": "issues_found", "away": "checked_no_issue"},
        "facts": [{
            "player_name": "Test Player", "team_side": "home",
            "category": "injury", "status": "unavailable",
            "confidence": "confirmed", "source_url": "https://club.example/news",
        }],
        "sources": [],
    }
    completed.write_text(json.dumps({"schema_version": 1, "matches": [match]}))
    first = import_completed(completed, history, latest)
    second = import_completed(completed, history, latest)
    assert first["added"] == 1
    assert second["added"] == 0
    assert len(json.loads(history.read_text())["records"]) == 1
    assert json.loads(latest.read_text())["records"][0]["facts"][0]["player_name"] == "Test Player"


def test_import_rejects_fact_without_source(tmp_path):
    completed = tmp_path / "completed.json"
    completed.write_text(json.dumps({"schema_version": 1, "matches": [{
        "match_id": "m1", "research_status": "completed",
        "checked_at_utc": "2026-11-16T10:00:00Z",
        "coverage": {"home": "issues_found", "away": "partial"},
        "facts": [{"player_name": "X", "team_side": "home", "category": "injury", "status": "unavailable", "confidence": "confirmed"}],
        "sources": [],
    }]}))
    with pytest.raises(ValueError, match="source_url"):
        import_completed(completed, tmp_path / "history.json", tmp_path / "latest.json")
