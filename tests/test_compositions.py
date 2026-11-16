from datetime import datetime, timezone

from pronofoot.compositions import _has_lineup_players, _parse_kickoff, _snapshot_for
from pronofoot.api_football_compositions import _fixture_for_match, _team_key


def test_pitchapi_snapshot_windows():
    assert _snapshot_for(168) == "J-7"
    assert _snapshot_for(48) == "J-2"
    assert _snapshot_for(24) == "J-1"
    assert _snapshot_for(8) is None


def test_parse_kickoff_normalizes_to_utc():
    value = _parse_kickoff("2026-11-16T10:00:00+01:00")
    assert value == datetime(2026, 11, 16, 9, 0, tzinfo=timezone.utc)


def test_team_key_removes_accents_and_punctuation():
    assert _team_key("Paris Saint-Germain") == "parissaintgermain"
    assert _team_key("Atlético Madrid") == "atleticomadrid"


def test_fixture_matching_requires_both_teams_and_close_kickoff():
    match = {
        "home_team": "Paris Saint-Germain",
        "away_team": "Olympique de Marseille",
        "kickoff_utc": "2026-11-16T20:00:00Z",
    }
    fixtures = [{
        "fixture": {"id": 123, "date": "2026-11-16T20:00:00+00:00"},
        "teams": {
            "home": {"name": "Paris Saint-Germain"},
            "away": {"name": "Olympique de Marseille"},
        },
    }]
    assert _fixture_for_match(fixtures, match)["fixture"]["id"] == 123
    fixtures[0]["teams"]["away"]["name"] = "AS Monaco"
    assert _fixture_for_match(fixtures, match) is None



def test_lineup_metadata_is_not_mistaken_for_player_lists():
    metadata = {
        "home": {"formation": "", "confirmed": False, "starters": None, "subs": None},
        "away": {"formation": "", "confirmed": False, "starters": None, "subs": None},
    }
    assert _has_lineup_players(metadata) is False
    metadata["home"]["starters"] = [{"name": "Player A"}]
    assert _has_lineup_players(metadata) is True
