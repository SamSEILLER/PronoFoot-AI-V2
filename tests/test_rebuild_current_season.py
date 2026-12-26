import json

import pytest

from pronofoot.rebuild_current_season import rebuild_current_season


class FakePitchAPI:
    def __init__(self, *, empty=False):
        self.empty = empty

    def list_leagues(self):
        return {"data": {"leagues": [{
            "id": "league_1", "name": "Premier League", "country_code": "ENG",
            "seasons": ["2024/2025", "2025/2026", "2026/2027"],
        }]}}

    def get_league_matches(self, league_id, season, status="played"):
        matches = [] if self.empty else [{
            "id": "match_new", "date": "2026-08-10",
            "time_utc": "2026-08-10T16:00:00Z",
            "home_team": {"id": "team_1", "name": "Home"},
            "away_team": {"id": "team_2", "name": "Away"},
            "score_home": 2, "score_away": 1, "status": "finished",
        }]
        return {"data": {"matches": matches}}


def _config(path):
    path.write_text(json.dumps({"competitions": [{
        "name": "Premier League", "country": "Angleterre",
        "slug": "gb-premier-league", "provider_id": "league_1",
        "provider_country_code": "ENG",
    }]}), encoding="utf-8")
    return path


def test_rebuild_replaces_only_active_season_and_preserves_older_seasons(tmp_path):
    config = _config(tmp_path / "competitions.json")
    processed = tmp_path / "processed"
    processed.mkdir()
    original = [
        {"provider_match_id": "old_match", "season": "2025/2026", "note": "keep"},
        {"provider_match_id": "stale_match", "season": "2026/2027", "note": "replace"},
    ]
    (processed / "gb-premier-league.json").write_text(json.dumps(original), encoding="utf-8")

    report = rebuild_current_season(
        config_path=config, raw_root=tmp_path / "raw", processed_root=processed,
        report_path=tmp_path / "report.json", client=FakePitchAPI(),
    )

    saved = json.loads((processed / "gb-premier-league.json").read_text(encoding="utf-8"))
    assert [row["provider_match_id"] for row in saved] == ["old_match", "match_new"]
    assert saved[0]["note"] == "keep"
    assert saved[1]["season"] == "2026/2027"
    assert report["competitions"][0]["season"] == "2026/2027"
    assert report["matches_downloaded"] == 1
    assert report["rebuild_id"] == saved[1]["rebuild_id"]
    assert saved[1]["rebuilt_at_utc"] == report["rebuilt_at_utc"]
    assert (tmp_path / "raw/gb-premier-league/2026-2027.json").exists()


def test_empty_api_response_does_not_replace_existing_data(tmp_path):
    config = _config(tmp_path / "competitions.json")
    processed = tmp_path / "processed"
    processed.mkdir()
    path = processed / "gb-premier-league.json"
    original = [{"provider_match_id": "keep_me", "season": "2026/2027"}]
    path.write_text(json.dumps(original), encoding="utf-8")

    with pytest.raises(ValueError, match="zéro match joué"):
        rebuild_current_season(
            config_path=config, raw_root=tmp_path / "raw", processed_root=processed,
            report_path=tmp_path / "report.json", client=FakePitchAPI(empty=True),
        )
    assert json.loads(path.read_text(encoding="utf-8")) == original


def test_duplicate_api_ids_abort_before_writing_processed_data(tmp_path):
    config = _config(tmp_path / "competitions.json")

    class DuplicateAPI(FakePitchAPI):
        def get_league_matches(self, league_id, season, status="played"):
            row = {
                "id": "duplicate", "home_team": {"id": "h", "name": "H"},
                "away_team": {"id": "a", "name": "A"},
                "score_home": 1, "score_away": 0, "status": "finished",
            }
            return {"data": {"matches": [row, row.copy()]}}

    with pytest.raises(ValueError, match="dupliqués"):
        rebuild_current_season(
            config_path=config, raw_root=tmp_path / "raw",
            processed_root=tmp_path / "processed",
            report_path=tmp_path / "report.json", client=DuplicateAPI(),
        )
    assert not (tmp_path / "processed/gb-premier-league.json").exists()
