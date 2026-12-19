import json
from datetime import UTC, datetime

from pronofoot.btts_v2 import build_predictions as build_btts
from pronofoot.over_1_5_v2 import build_predictions as build_o15
from pronofoot.over_2_5_v2 import build_predictions as build_o25


def _history():
    rows = []
    fixtures = [
        ("h", "x1", 2, 1), ("x2", "a", 1, 0), ("h", "x3", 1, 1),
        ("x4", "a", 0, 1), ("x5", "x6", 2, 0), ("x7", "x8", 1, 1),
        ("x9", "x10", 2, 2), ("h", "x11", 1, 0), ("x12", "a", 0, 1),
    ]
    for i, (home, away, hs, aws) in enumerate(fixtures, start=1):
        rows.append({
            "match_id": f"history-{i}",
            "competition_slug": "test",
            "season": "2026/2027",
            "kickoff_utc": f"2026-08-{i:02d}T12:00:00Z",
            "status": "finished",
            "home_team_id": home,
            "away_team_id": away,
            "home_team": home,
            "away_team": away,
            "home_score": hs,
            "away_score": aws,
        })
    for i in range(21):
        day = (i % 9) + 1
        rows.append({
            "match_id": f"league-extra-{i}",
            "competition_slug": "test",
            "season": "2026/2027",
            "kickoff_utc": f"2026-08-{day:02d}T13:{i % 60:02d}:00Z",
            "status": "finished",
            "home_team_id": f"lh{i}",
            "away_team_id": f"la{i}",
            "home_team": f"lh{i}",
            "away_team": f"la{i}",
            "home_score": 1,
            "away_score": 1,
        })
    return rows


def test_all_v2_markets_exclude_fixtures_whose_kickoff_has_passed(tmp_path):
    (tmp_path / "config").mkdir()
    history_dir = tmp_path / "data/processed/matches"
    future_dir = tmp_path / "data/processed/matches_future"
    history_dir.mkdir(parents=True)
    future_dir.mkdir(parents=True)
    (tmp_path / "config/competitions.json").write_text(json.dumps({
        "competitions": [{"slug": "test", "name": "Test"}]
    }), encoding="utf-8")
    (history_dir / "test.json").write_text(json.dumps(_history()), encoding="utf-8")

    future = [
        {
            "match_id": "future",
            "competition_slug": "test",
            "season": "2026/2027",
            "kickoff_utc": "2026-08-10T12:00:00Z",
            "status": "scheduled",
            "home_team_id": "h",
            "away_team_id": "a",
            "home_team": "h",
            "away_team": "a",
            "home_score": None,
            "away_score": None,
        },
        {
            "match_id": "stale",
            "competition_slug": "test",
            "season": "2026/2027",
            "kickoff_utc": "2026-08-09T12:00:00Z",
            "status": "not_started",
            "home_team_id": "h",
            "away_team_id": "a",
            "home_team": "h",
            "away_team": "a",
            "home_score": None,
            "away_score": None,
        },
    ]
    (future_dir / "test.json").write_text(json.dumps(future), encoding="utf-8")
    now = datetime(2026, 8, 10, tzinfo=UTC)

    for build in (build_o15, build_o25, build_btts):
        result = build(tmp_path, now=now)
        assert set(result["matches"]) == {"future"}
        assert result["quality"]["fixtures_past_or_started"] == 1
        assert result["quality"]["fixtures_with_records"] == 1
        assert result["quality"]["feature_builder"]["matches_with_features"] == len(_history()) + 1
