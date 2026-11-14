import json
from datetime import UTC, datetime, timedelta

from pronofoot.odds_collector import (
    competition_for_event,
    load_pitch_fixtures,
    market_line_count,
    match_events,
    normalize_name,
    parse_datetime,
    run_collection,
)


def test_parse_datetime_requires_timezone():
    assert parse_datetime("2026-11-02T12:00:00Z") == datetime(2026, 11, 2, 12, tzinfo=UTC)
    assert parse_datetime("2026-11-02T12:00:00") is None


def test_competition_mapping_uses_odds_league_slug():
    assert competition_for_event({"league": {"slug": "england-premier-league"}}) == "gb-premier-league"
    assert competition_for_event({"league": {"name": "France - Ligue 1"}}) == "fr-ligue-1"
    assert competition_for_event({"league": {"name": "Unknown League", "slug": "unknown"}}) is None


def test_verified_odds_provider_team_aliases_normalize_to_pitchapi_names():
    aliases = {
        "CA Osasuna": "osasuna",
        "Stade Reims": "reims",
        "Sochaux-Montbeliard": "sochaux",
        "Nancy-Lorraine": "nancy",
        "ACF Fiorentina": "fiorentina",
        "Atalanta BC": "atalanta",
        "Gil Vicente Barcelos": "gil vicente",
        "Galatasaray Istanbul": "galatasaray",
        "LASK Linz": "lask",
        "Feyenoord Rotterdam": "feyenoord",
        "Bodoe/Glimt": "bodo glimt",
        "Bodø/Glimt": "bodo glimt",
        "Lille OSC": "lille",
        "RC Deportivo de A Coruna": "deportivo a coruna",
        "Sassuolo Calcio": "sassuolo",
        "Vitoria SC Guimaraes": "vitoria guimaraes",
        "SK Slovan Bratislava": "slovan bratislava",
    }
    assert {name: normalize_name(name) for name in aliases} == aliases


def test_matching_bodoe_glimt_to_bodo_pitchapi_fixture():
    kickoff = datetime(2026, 11, 3, 20, tzinfo=UTC)
    fixtures = [{
        "competition_slug": "uefa-champions-league",
        "pitchapi_match_id": "m_0VlPJS",
        "home_team": "Bodø/Glimt",
        "away_team": "Lille",
        "kickoff": kickoff,
    }]
    events = [{
        "id": 74165988,
        "home": "Bodoe/Glimt",
        "away": "Lille OSC",
        "date": "2026-11-03T20:00:00Z",
        "league": {
            "name": "International Clubs - UEFA Champions League",
            "slug": "international-clubs-uefa-champions-league",
        },
    }]

    matched, excluded = match_events(fixtures, events)

    assert len(matched) == 1
    assert matched[0]["odds_api_event_id"] == "74165988"
    assert matched[0]["kickoff_delta_seconds"] == 0
    assert excluded == []



def test_verified_november_3_odds_names_match_all_six_previously_unmatched_fixtures():
    kickoff = datetime(2026, 11, 4, 20, tzinfo=UTC)
    cases = [
        ("be-first-division-a", "Kortrijk", "KV Mechelen", "KV Kortrijk", "Yellow-Red KV Mechelen", "2026-11-04T19:30:00Z"),
        ("uefa-champions-league", "Fenerbahçe", "Liverpool", "Fenerbahce Istanbul", "Liverpool FC", "2026-11-04T17:45:00Z"),
        ("uefa-champions-league", "Borussia Dortmund", "Real Betis", "Borussia Dortmund", "Real Betis Seville", "2026-11-04T20:00:00Z"),
        ("uefa-champions-league", "Lens", "Como", "Racing Club De Lens", "Como 1907", "2026-11-04T20:00:00Z"),
        ("uefa-champions-league", "Viking", "Sabah FK", "Viking FK", "Sabah Masazir", "2026-11-04T20:00:00Z"),
        ("uefa-europa-league", "Rennes", "Olympiacos", "Stade Rennais FC", "Olympiacos Piraeus", "2026-11-04T15:30:00Z"),
    ]
    fixtures = []
    events = []
    for index, (competition, home, away, odds_home, odds_away, date) in enumerate(cases):
        fixtures.append({
            "competition_slug": competition,
            "pitchapi_match_id": f"pitch-{index}",
            "home_team": home,
            "away_team": away,
            "kickoff": parse_datetime(date),
        })
        league_slug = {
            "be-first-division-a": "belgium-first-division-a",
            "uefa-champions-league": "international-clubs-uefa-champions-league",
            "uefa-europa-league": "international-clubs-uefa-europa-league",
        }[competition]
        events.append({
            "id": 1000 + index,
            "home": odds_home,
            "away": odds_away,
            "date": date,
            "league": {"slug": league_slug},
        })

    matched, excluded = match_events(fixtures, events)

    assert len(matched) == 6
    assert {item["pitchapi_match_id"] for item in matched} == {
        f"pitch-{index}" for index in range(6)
    }
    assert excluded == []

def test_market_line_count_keeps_every_market_line():
    markets = [
        {"name": "ML", "odds": [{"home": "2.0", "draw": "3.0", "away": "4.0"}]},
        {"name": "Totals", "odds": [{"hdp": 1.5}, {"hdp": 2.5}, {"hdp": 3.5}]},
    ]
    assert market_line_count(markets) == 4


def test_matching_requires_unique_competition_teams_and_kickoff():
    kickoff = datetime(2026, 11, 2, 18, tzinfo=UTC)
    fixtures = [{
        "competition_slug": "fr-ligue-1", "pitchapi_match_id": "p1",
        "home_team": "Paris Saint-Germain", "away_team": "Lorient", "kickoff": kickoff,
    }]
    events = [{
        "id": 42, "home": "Paris Saint-Germain FC", "away": "Lorient",
        "date": kickoff.isoformat(), "league": {"slug": "france-ligue-1"},
    }]
    matched, excluded = match_events(fixtures, events)
    assert len(matched) == 1
    assert matched[0]["odds_api_event_id"] == "42"
    assert excluded == []


def test_load_pitch_fixtures_filters_strict_48h_window(tmp_path, monkeypatch):
    import pronofoot.odds_collector as collector

    now = datetime(2026, 11, 2, 12, tzinfo=UTC)
    monkeypatch.setattr(collector, "FUTURE_DIR", tmp_path)
    (tmp_path / "fr-ligue-1.json").write_text(json.dumps([
        {"match_category": "future", "provider_match_id": "inside", "competition_slug": "fr-ligue-1",
         "home_team": "A", "away_team": "B", "kickoff_utc": (now + timedelta(hours=12)).isoformat()},
        {"match_category": "future", "provider_match_id": "outside", "competition_slug": "fr-ligue-1",
         "home_team": "C", "away_team": "D", "kickoff_utc": (now + timedelta(hours=49)).isoformat()},
    ]), encoding="utf-8")
    fixtures, errors = load_pitch_fixtures(now, now + timedelta(hours=48))
    assert [item["pitchapi_match_id"] for item in fixtures] == ["inside"]
    assert errors == []


class FakeOddsClient:
    def __init__(self, payloads):
        self.payloads = iter(payloads)
        self.calls = []

    def get_json(self, path, params):
        self.calls.append((path, params))
        return next(self.payloads), {"X-RateLimit-Remaining": "99"}


def test_run_collection_batches_events_and_preserves_all_unibet_markets(tmp_path, monkeypatch):
    import pronofoot.odds_collector as collector

    now = datetime(2026, 11, 2, 12, tzinfo=UTC)
    future_dir = tmp_path / "future"
    future_dir.mkdir()
    (future_dir / "fr-ligue-1.json").write_text(json.dumps([
        {"match_category": "future", "provider_match_id": f"p{i}", "competition_slug": "fr-ligue-1",
         "home_team": f"Home {i}", "away_team": f"Away {i}",
         "kickoff_utc": (now + timedelta(hours=5, minutes=i * 20)).isoformat()}
        for i in range(12)
    ]), encoding="utf-8")
    monkeypatch.setattr(collector, "ROOT", tmp_path)
    monkeypatch.setattr(collector, "FUTURE_DIR", future_dir)
    monkeypatch.setattr(collector, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(collector, "PROCESSED_DIR", tmp_path / "processed")
    events = [
        {"id": i + 1, "home": f"Home {i}", "away": f"Away {i}",
         "date": (now + timedelta(hours=5, minutes=i * 20)).isoformat(),
         "league": {"slug": "france-ligue-1"}}
        for i in range(12)
    ]
    # Fixture and event kickoffs are aligned and spaced beyond the 10-minute matching tolerance.
    markets = [
        {"name": "ML", "updatedAt": "2026-11-02T11:59:00Z",
         "odds": [{"home": "2.1", "draw": "3.2", "away": "3.8"}]},
        {"name": "Totals", "updatedAt": "2026-11-02T11:59:00Z",
         "odds": [{"hdp": 1.5, "over": "1.2", "under": "4.5"},
                  {"hdp": 2.5, "over": "1.9", "under": "1.9"}]},
    ]
    client = FakeOddsClient([events, [{"id": i, "bookmakers": {"Unibet": markets}} for i in range(1, 11)],
                            [{"id": i, "bookmakers": {"Unibet": markets}} for i in range(11, 13)]])
    report = run_collection(now=now, client=client, max_requests=5)
    assert [call[0] for call in client.calls] == ["/events", "/odds/multi", "/odds/multi"]
    assert all(call[1].get("bookmaker") == "Unibet" for call in client.calls[:1])
    assert all(call[1].get("bookmakers") == "Unibet" and "markets" not in call[1] for call in client.calls[1:])
    assert report["summary"]["requests_attempted"] == 3
    assert report["summary"]["price_line_count"] == 36
    assert report["status"] == "COMPLETE"
    assert report["events"][0]["markets"] == markets
    assert report["events"][0]["raw_response_file"].startswith("data/raw/odds-api/")


def test_run_collection_reports_no_fixtures_without_spending_odds_quota(tmp_path, monkeypatch):
    import pronofoot.odds_collector as collector

    now = datetime(2026, 11, 2, 12, tzinfo=UTC)
    future_dir = tmp_path / "data" / "processed" / "matches_future"
    future_dir.mkdir(parents=True)
    monkeypatch.setattr(collector, "ROOT", tmp_path)
    monkeypatch.setattr(collector, "FUTURE_DIR", future_dir)
    monkeypatch.setattr(collector, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(collector, "PROCESSED_DIR", tmp_path / "processed")

    class NoCallClient:
        def get_json(self, path, params):
            raise AssertionError("Odds-API.io ne doit pas être appelé sans fixture PitchAPI.")

    report = run_collection(now=now, client=NoCallClient(), max_requests=20)
    assert report["status"] == "NO_FIXTURES"
    assert report["summary"]["future_files_found"] == 0
    assert report["summary"]["pitchapi_fixtures_in_window"] == 0
    assert report["summary"]["requests_attempted"] == 0
    assert report["errors"] == []


def test_matching_four_unmatched_fixtures_from_november_3_collection():
    """Protège les associations exactes observées dans le flux réel du 03/11."""
    cases = [
        ("uefa-champions-league", "Lens", "Como",
         "Racing Club De Lens", "Como 1907", "2026-11-04T20:00:00Z", 73700001),
        ("uefa-europa-league", "Lillestrøm", "Viktoria Plzeň",
         "Lillestroem SK", "FC Viktoria Plzen", "2026-11-05T17:45:00Z", 73700002),
        ("uefa-europa-league", "Milan", "Ferencváros",
         "AC Milan", "Ferencvarosi Budapest", "2026-11-05T17:45:00Z", 73700003),
        ("uefa-europa-league", "Real Sociedad", "Lyon",
         "Real Sociedad San Sebastian", "Olympique Lyon", "2026-11-05T17:45:00Z", 73700004),
    ]
    fixtures = []
    events = []
    for index, (competition, home, away, odds_home, odds_away, kickoff, event_id) in enumerate(cases):
        fixtures.append({
            "competition_slug": competition,
            "pitchapi_match_id": f"nov3-{index}",
            "home_team": home,
            "away_team": away,
            "kickoff": parse_datetime(kickoff),
        })
        league_slug = (
            "international-clubs-uefa-champions-league"
            if competition == "uefa-champions-league"
            else "international-clubs-uefa-europa-league"
        )
        events.append({
            "id": event_id,
            "home": odds_home,
            "away": odds_away,
            "date": kickoff,
            "league": {"slug": league_slug},
        })

    matched, excluded = match_events(fixtures, events)

    assert len(matched) == 4
    assert {item["pitchapi_match_id"] for item in matched} == {
        f"nov3-{index}" for index in range(4)
    }
    assert excluded == []


def test_matching_verified_november_6_team_name_variants():
    """Protège les variantes observées dans le flux brut Odds-API du 06/11."""
    cases = [
        ("be-first-division-a", "Westerlo", "Sporting Charleroi", "KVC Westerlo", "Royal Charleroi SC", "2026-11-07T15:00:00Z"),
        ("be-first-division-a", "OH Leuven", "KV Mechelen", "Oud-Heverlee Leuven", "Yellow-Red KV Mechelen", "2026-11-07T17:15:00Z"),
        ("de-bundesliga", "Mainz 05", "Bayern München", "FSV Mainz", "Bayern Munich", "2026-11-07T14:30:00Z"),
        ("de-bundesliga", "Borussia Dortmund", "Elversberg", "Borussia Dortmund", "SV 07 Elversberg", "2026-11-07T14:30:00Z"),
        ("de-bundesliga", "Paderborn", "Eintracht Frankfurt", "SC Paderborn 07", "Eintracht Frankfurt", "2026-11-07T14:30:00Z"),
        ("es-la-liga", "Espanyol", "Deportivo A Coruña", "Espanyol Barcelona", "RC Deportivo de A Coruna", "2026-11-07T15:15:00Z"),
        ("fr-ligue-1", "Paris Saint-Germain", "Troyes", "Paris Saint-Germain", "ESTAC Troyes", "2026-11-07T20:05:00Z"),
        ("fr-ligue-2", "Grenoble", "Reims", "Grenoble Foot", "Stade Reims", "2026-11-06T19:00:00Z"),
        ("fr-ligue-2", "Boulogne", "Annecy FC", "US Boulogne", "FC Annecy", "2026-11-06T19:00:00Z"),
        ("fr-ligue-2", "Dunkerque", "Guingamp", "USL Dunkerque", "EA Guingamp", "2026-11-06T19:00:00Z"),
        ("fr-ligue-2", "Clermont Foot", "Rodez", "Clermont Foot 63", "Rodez Aveyron Football", "2026-11-07T13:00:00Z"),
        ("fr-ligue-2", "Saint-Étienne", "Laval", "AS Saint-Etienne", "Stade Lavallois MFC", "2026-11-07T19:00:00Z"),
        ("it-serie-a", "Torino", "Lecce", "Torino FC", "US Lecce", "2026-11-07T14:00:00Z"),
        ("it-serie-a", "Napoli", "Lazio", "SSC Napoli", "Lazio Rome", "2026-11-08T11:30:00Z"),
        ("pt-primeira-liga", "Alverca", "Casa Pia AC", "FC Alverca SAD", "Casa Pia Lisbon", "2026-11-07T18:00:00Z"),
        ("us-mls", "Red Bull New York", "Atlanta United", "New York Red Bulls", "Atlanta United FC", "2026-11-07T21:00:00Z"),
        ("us-mls", "Real Salt Lake", "LA Galaxy", "Real Salt Lake", "Los Angeles Galaxy", "2026-11-08T00:00:00Z"),
    ]
    league_slugs = {
        "be-first-division-a": "belgium-first-division-a",
        "de-bundesliga": "germany-bundesliga",
        "es-la-liga": "spain-laliga",
        "fr-ligue-1": "france-ligue-1",
        "fr-ligue-2": "france-ligue-2",
        "it-serie-a": "italy-serie-a",
        "pt-primeira-liga": "portugal-liga-portugal",
        "us-mls": "usa-mls",
    }
    fixtures = []
    events = []
    for index, (competition, home, away, odds_home, odds_away, kickoff) in enumerate(cases):
        fixtures.append({
            "competition_slug": competition, "pitchapi_match_id": f"nov6-{index}",
            "home_team": home, "away_team": away, "kickoff": parse_datetime(kickoff),
        })
        events.append({
            "id": 8000 + index, "home": odds_home, "away": odds_away, "date": kickoff,
            "league": {"slug": league_slugs[competition]},
        })

    matched, excluded = match_events(fixtures, events)

    assert len(matched) == len(cases)
    assert excluded == []


def test_unmatched_diagnostic_identifies_team_name_mismatch():
    kickoff = datetime(2026, 11, 7, 15, tzinfo=UTC)
    fixtures = [{
        "competition_slug": "be-first-division-a", "pitchapi_match_id": "missing",
        "home_team": "Westerlo", "away_team": "Sporting Charleroi", "kickoff": kickoff,
    }]
    events = [{
        "id": 99, "home": "KVC Westerlo", "away": "Royal Antwerp",
        "date": kickoff.isoformat(), "league": {"slug": "belgium-first-division-a"},
    }]
    matched, excluded = match_events(fixtures, events)
    assert matched == []
    assert excluded[0]["diagnostic_reason"] == "team_names_mismatch"
    assert excluded[0]["classification"] == "unmatched"
    assert excluded[0]["same_competition_candidates"] == 1
    assert excluded[0]["same_team_candidates"] == 0
    assert excluded[0]["same_competition_time_candidates"] == 1


def test_unmatched_diagnostic_identifies_event_absent_from_provider_feed():
    kickoff = datetime(2026, 11, 7, 15, 30, tzinfo=UTC)
    fixtures = [{
        "competition_slug": "pt-primeira-liga", "pitchapi_match_id": "nacional-viseu",
        "home_team": "Nacional", "away_team": "Académico Viseu", "kickoff": kickoff,
    }]
    events = [{
        "id": 101, "home": "FC Alverca SAD", "away": "Casa Pia Lisbon",
        "date": "2026-11-07T18:00:00Z",
        "league": {"slug": "portugal-liga-portugal"},
    }, {
        "id": 102, "home": "Sporting CP", "away": "Moreirense FC",
        "date": "2026-11-07T20:30:00Z",
        "league": {"slug": "portugal-liga-portugal"},
    }]
    matched, excluded = match_events(fixtures, events)
    assert matched == []
    assert excluded[0]["diagnostic_reason"] == "event_not_found_in_provider_feed"
    assert excluded[0]["classification"] == "absent_from_odds_api_feed"
    assert excluded[0]["same_competition_candidates"] == 2
    assert excluded[0]["same_competition_time_candidates"] == 0


def test_unmatched_diagnostic_does_not_relax_kickoff_tolerance():
    kickoff = datetime(2026, 11, 7, 15, tzinfo=UTC)
    fixtures = [{
        "competition_slug": "be-first-division-a", "pitchapi_match_id": "late",
        "home_team": "Westerlo", "away_team": "Sporting Charleroi", "kickoff": kickoff,
    }]
    events = [{
        "id": 100, "home": "Westerlo", "away": "Sporting Charleroi",
        "date": (kickoff + timedelta(minutes=11)).isoformat(),
        "league": {"slug": "belgium-first-division-a"},
    }]
    matched, excluded = match_events(fixtures, events)
    assert matched == []
    assert excluded[0]["diagnostic_reason"] == "kickoff_outside_tolerance"
    assert excluded[0]["same_team_candidates"] == 1
    assert excluded[0]["same_competition_time_candidates"] == 0
    assert excluded[0]["within_time_tolerance_candidates"] == 0



def test_verified_november_7_odds_aliases_recover_seven_fixtures_only():
    """Protège les sept rapprochements récupérables du flux réel du 07/11."""
    cases = [
        ("be-first-division-a", "Gent", "Kortrijk", "KAA Gent", "KV Kortrijk", "2026-11-08T15:00:00Z"),
        ("be-first-division-a", "Union St.Gilloise", "Genk", "Union Saint-Gilloise", "KRC Genk", "2026-11-08T17:30:00Z"),
        ("be-first-division-a", "St.Truiden", "Zulte Waregem", "St. Truidense VV", "SV Zulte Waregem", "2026-11-08T18:15:00Z"),
        ("de-bundesliga", "1. FC Köln", "Bayer Leverkusen", "1. FC Cologne", "Bayer Leverkusen", "2026-11-08T14:30:00Z"),
        ("it-serie-a", "Genoa", "Milan", "Genoa CFC", "AC Milan", "2026-11-08T14:00:00Z"),
        ("pt-primeira-liga", "Estoril", "Marítimo", "Estoril Praia", "Maritimo Madeira", "2026-11-08T15:30:00Z"),
        ("pt-primeira-liga", "Santa Clara", "Gil Vicente", "Santa Clara Azores", "Gil Vicente Barcelos", "2026-11-08T15:30:00Z"),
    ]
    league_slugs = {
        "be-first-division-a": "belgium-first-division-a",
        "de-bundesliga": "germany-bundesliga",
        "it-serie-a": "italy-serie-a",
        "pt-primeira-liga": "portugal-liga-portugal",
    }
    fixtures = []
    events = []
    for index, (competition, home, away, odds_home, odds_away, kickoff) in enumerate(cases):
        fixtures.append({
            "competition_slug": competition,
            "pitchapi_match_id": f"nov7-{index}",
            "home_team": home,
            "away_team": away,
            "kickoff": parse_datetime(kickoff),
        })
        events.append({
            "id": 9000 + index,
            "home": odds_home,
            "away": odds_away,
            "date": kickoff,
            "league": {"slug": league_slugs[competition]},
        })

    # Cette rencontre était absente du flux : aucun alias ne doit la fabriquer.
    missing_kickoff = "2026-11-07T15:30:00Z"
    fixtures.append({
        "competition_slug": "pt-primeira-liga",
        "pitchapi_match_id": "nov7-nacional-viseu",
        "home_team": "Nacional",
        "away_team": "Académico Viseu",
        "kickoff": parse_datetime(missing_kickoff),
    })

    matched, excluded = match_events(fixtures, events)

    assert len(matched) == 7
    assert {item["pitchapi_match_id"] for item in matched} == {
        f"nov7-{index}" for index in range(7)
    }
    assert len(excluded) == 1
    assert excluded[0]["pitchapi_match_id"] == "nov7-nacional-viseu"
    assert excluded[0]["diagnostic_reason"] == "event_not_found_in_provider_feed"


def test_missing_provider_event_is_informational_not_collection_error(tmp_path, monkeypatch):
    import pronofoot.odds_collector as collector

    now = datetime(2026, 11, 8, 12, tzinfo=UTC)
    future_dir = tmp_path / "future"
    future_dir.mkdir()
    (future_dir / "fr-ligue-1.json").write_text(json.dumps([{
        "match_category": "future", "provider_match_id": "p-missing",
        "competition_slug": "fr-ligue-1", "home_team": "Home", "away_team": "Away",
        "kickoff_utc": (now + timedelta(hours=2)).isoformat(),
    }]), encoding="utf-8")
    monkeypatch.setattr(collector, "ROOT", tmp_path)
    monkeypatch.setattr(collector, "FUTURE_DIR", future_dir)
    monkeypatch.setattr(collector, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(collector, "PROCESSED_DIR", tmp_path / "processed")

    report = run_collection(now=now, client=FakeOddsClient([[]]), max_requests=5)

    assert report["status"] == "COMPLETE"
    assert report["errors"] == []
    assert report["summary"]["unmatched_or_ambiguous_fixtures"] == 1
    assert report["unmatched_fixtures"][0]["diagnostic_reason"] == "event_not_found_in_provider_feed"


def test_event_without_unibet_markets_is_informational_not_collection_error(tmp_path, monkeypatch):
    import pronofoot.odds_collector as collector

    now = datetime(2026, 11, 8, 12, tzinfo=UTC)
    future_dir = tmp_path / "future"
    future_dir.mkdir()
    (future_dir / "fr-ligue-1.json").write_text(json.dumps([{
        "match_category": "future", "provider_match_id": "p-no-markets",
        "competition_slug": "fr-ligue-1", "home_team": "Home", "away_team": "Away",
        "kickoff_utc": (now + timedelta(hours=2)).isoformat(),
    }]), encoding="utf-8")
    monkeypatch.setattr(collector, "ROOT", tmp_path)
    monkeypatch.setattr(collector, "FUTURE_DIR", future_dir)
    monkeypatch.setattr(collector, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(collector, "PROCESSED_DIR", tmp_path / "processed")
    event = {
        "id": 123, "home": "Home", "away": "Away",
        "date": (now + timedelta(hours=2)).isoformat(),
        "league": {"slug": "france-ligue-1"},
    }
    report = run_collection(
        now=now, client=FakeOddsClient([[event], [{"id": 123, "bookmakers": {}}]]),
        max_requests=5,
    )

    assert report["status"] == "COMPLETE"
    assert report["errors"] == []
    assert report["summary"]["events_without_unibet_markets"] == 1
    assert report["events"][0]["odds_status"] == "no_unibet_markets"


def test_main_returns_success_for_no_fixtures(monkeypatch):
    import pronofoot.odds_collector as collector

    monkeypatch.setattr(collector, "run_collection", lambda: {
        "status": "NO_FIXTURES",
        "summary": {"future_files_found": 12, "pitchapi_fixtures_in_window": 0,
                    "requests_attempted": 0, "request_budget": 20},
        "errors": [],
    })

    assert collector.main() == 0
