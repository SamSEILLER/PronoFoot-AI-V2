import json
from datetime import UTC, datetime

from pronofoot.standings import build_standings


def test_builds_table_from_finished_matches_only(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "data/processed/matches").mkdir(parents=True)
    (tmp_path / "config/competitions.json").write_text(json.dumps({
        "competitions": [{"name": "Ligue test", "country": "France", "slug": "test"}]
    }), encoding="utf-8")
    matches = [
        {"status": "finished", "season": "2026/2027", "date": "2026-08-01",
         "home_team": "Alpha", "home_team_id": "a", "away_team": "Beta", "away_team_id": "b",
         "home_score": 2, "away_score": 0},
        {"status": "finished", "season": "2026/2027", "date": "2026-08-08",
         "home_team": "Beta", "home_team_id": "b", "away_team": "Alpha", "away_team_id": "a",
         "home_score": 1, "away_score": 1},
        {"status": "scheduled", "season": "2026/2027", "date": "2026-08-15",
         "home_team": "Alpha", "home_team_id": "a", "away_team": "Beta", "away_team_id": "b",
         "home_score": None, "away_score": None},
    ]
    (tmp_path / "data/processed/matches/test.json").write_text(json.dumps(matches), encoding="utf-8")

    result = build_standings(tmp_path, datetime(2026, 11, 3, tzinfo=UTC))
    table = result["competitions"][0]["standings"]
    assert result["competitions"][0]["season"] == "2026/2027"
    assert table[0]["team_name"] == "Alpha"
    assert (table[0]["played"], table[0]["wins"], table[0]["draws"], table[0]["losses"]) == (2, 1, 1, 0)
    assert (table[0]["goals_for"], table[0]["goals_against"], table[0]["points"]) == (3, 1, 4)
    assert table[1]["team_name"] == "Beta"
    assert table[1]["points"] == 1
    assert result["competitions"][0]["matches_counted"] == 2


def test_skips_invalid_scores_and_unknown_competitions(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "data/processed/matches").mkdir(parents=True)
    (tmp_path / "config/competitions.json").write_text(json.dumps({
        "competitions": [{"name": "Ligue test", "slug": "test"}]
    }), encoding="utf-8")
    (tmp_path / "data/processed/matches/test.json").write_text(json.dumps([
        {"status": "finished", "season": "2026/2027", "home_team": "Alpha",
         "away_team": "Beta", "home_score": None, "away_score": 0}
    ]), encoding="utf-8")
    result = build_standings(tmp_path)
    assert result["competitions"] == []


def test_generated_at_is_also_exposed_as_updated_at(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "data/processed/matches").mkdir(parents=True)
    (tmp_path / "config/competitions.json").write_text(
        json.dumps({"competitions": []}), encoding="utf-8"
    )
    now = datetime(2026, 11, 3, 19, 22, tzinfo=UTC)
    result = build_standings(tmp_path, now)
    assert result["generated_at"] == "2026-11-03T19:22:00Z"
    assert result["updated_at"] == result["generated_at"]
