from pronofoot.espn_audit import find_match, norm


def make_event(event_id, home, away, kickoff):
    return {
        "id": event_id,
        "date": kickoff,
        "competitions": [{
            "competitors": [
                {"homeAway": "home", "team": {"displayName": home}},
                {"homeAway": "away", "team": {"displayName": away}},
            ]
        }],
    }


def make_fixture(home, away, kickoff):
    return {"home_team": home, "away_team": away, "kickoff_utc": kickoff}


def test_known_european_team_aliases_are_canonicalized():
    assert norm("Bayern München") == norm("Bayern Munich")
    assert norm("1. FC Köln") == norm("FC Cologne")
    assert norm("Deportivo A Coruña") == norm("Deportivo La Coruna")
    assert norm("St.Truiden") == norm("Sint-Truiden")


def test_match_reconciles_when_espn_uses_adjacent_local_calendar_date():
    fixture = make_fixture(
        "Orlando City",
        "FC Cincinnati",
        "2026-11-20T00:30:00Z",
    )
    # ESPN can list this US fixture under Nov 19 local date while its UTC
    # kickoff timestamp is Nov 20.
    event = make_event(
        "espn-123",
        "Orlando City SC",
        "FC Cincinnati",
        "2026-11-20T00:30:00Z",
    )
    match, confidence = find_match([event], fixture)
    assert match is event
    assert confidence >= 0.78


def test_match_rejects_same_team_names_with_incompatible_kickoff():
    fixture = make_fixture(
        "Orlando City",
        "FC Cincinnati",
        "2026-11-20T00:30:00Z",
    )
    event = make_event(
        "wrong-date",
        "Orlando City SC",
        "FC Cincinnati",
        "2026-11-20T12:00:00Z",
    )
    match, confidence = find_match([event], fixture)
    assert match is None
    assert confidence == 0.0
