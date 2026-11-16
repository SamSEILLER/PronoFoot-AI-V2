import json
from pathlib import Path

from pronofoot.espn_historical import (
    _event_score,
    _lineup_arrays,
    _team_statistics,
    read_historical_matches,
    read_pitchapi_analytics,
    summarize_pitchapi_lineups,
)


def test_read_historical_matches_filters_unfinished_and_unscored(tmp_path: Path):
    rows = [
        {"provider_match_id": "past-1", "kickoff_utc": "2026-11-01T15:00:00Z",
         "status": "finished", "home_team": "A", "away_team": "B",
         "home_score": 2, "away_score": 1},
        {"provider_match_id": "future", "kickoff_utc": "2026-11-02T15:00:00Z",
         "status": "upcoming", "home_team": "A", "away_team": "B"},
        {"provider_match_id": "no-score", "kickoff_utc": "2026-11-03T15:00:00Z",
         "status": "finished", "home_team": "A", "away_team": "B"},
    ]
    (tmp_path / "fr-ligue-1.json").write_text(json.dumps(rows), encoding="utf-8")
    result = read_historical_matches(tmp_path)
    assert [x["provider_match_id"] for x in result["fr-ligue-1"]] == ["past-1"]


def test_event_score_reads_home_and_away_score():
    event = {"competitions": [{"competitors": [
        {"homeAway": "home", "score": "3"},
        {"homeAway": "away", "score": "1"},
    ]}]}
    assert _event_score(event) == (3, 1)


def test_team_statistics_extracts_values_without_losing_labels():
    summary = {"boxscore": {"teams": [{
        "team": {"id": "1", "displayName": "Home"},
        "statistics": [
            {"name": "possessionPct", "displayName": "Possession", "displayValue": "61%"},
            {"name": "totalShots", "displayName": "Shots", "displayValue": "14"},
        ],
    }]}}
    rows = _team_statistics(summary)
    assert rows == [{
        "team_id": "1", "team": "Home", "statistics_count": 2,
        "statistics": {"possessionPct": "61%", "totalShots": "14"},
    }]


def test_lineup_extractor_only_counts_recognized_player_arrays():
    rosters = {
        "home": {"starters": [
            {"athlete": {"displayName": "Player One"}},
            {"athlete": {"displayName": "Player Two"}},
        ]},
        "away": {"substitutes": [{"displayName": "Player Three"}]},
        "statistics": [{"name": "shots", "value": 12}],
    }
    rows = _lineup_arrays(rosters)
    assert sum(row["count"] for row in rows) == 3
    assert {name for row in rows for name in row["player_names"]} == {
        "Player One", "Player Two", "Player Three"
    }


def test_match_roster_is_not_misclassified_as_starting_lineup():
    rows = _lineup_arrays({"rosters": [{"roster": [
        {"athlete": {"displayName": f"Player {i}"}} for i in range(20)
    ]}]})
    assert len(rows) == 1
    assert rows[0]["count"] == 20
    assert rows[0]["is_starting_lineup"] is False


def test_read_pitchapi_analytics_indexes_by_match_id(tmp_path: Path):
    path = tmp_path / "analytics.json"
    path.write_text(json.dumps({
        "competitions": [{"matches": [
            {"match_id": "m-1", "stats_status": "available", "team_stats": {"home": {"shots": 9}}},
            {"match_id": "m-2", "stats_status": "unavailable"},
        ]}]
    }), encoding="utf-8")
    indexed = read_pitchapi_analytics(path)
    assert indexed["m-1"]["team_stats"]["home"]["shots"] == 9
    assert indexed["m-2"]["stats_status"] == "unavailable"


def test_pitchapi_historical_lineups_distinguish_players_from_metadata():
    result = summarize_pitchapi_lineups({"data": {
        "home": {"formation": "4-3-3", "confirmed": True,
                 "starters": [{"name": "Home Player"}], "subs": [{"name": "Home Sub"}]},
        "away": {"formation": "4-4-2", "confirmed": False,
                 "starters": [], "subs": []},
    }})
    assert result["status"] == "players_provided"
    assert result["home"]["starters_count"] == 1
    assert result["home"]["starter_names"] == ["Home Player"]
    assert result["away"]["confirmed"] is False


def test_pitchapi_historical_lineups_metadata_only():
    result = summarize_pitchapi_lineups({"data": {
        "home": {"formation": "", "confirmed": False, "starters": None, "subs": None},
        "away": {"formation": "", "confirmed": False, "starters": None, "subs": None},
    }})
    assert result["status"] == "metadata_only"
    assert result["has_players"] is False
