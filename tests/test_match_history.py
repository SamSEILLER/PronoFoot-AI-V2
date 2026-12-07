import json

from pronofoot.match_history import build_match_history, normalize_team_name


def test_normalize_team_name_removes_accents_and_punctuation():
    assert normalize_team_name("Académico Viseu") == "academico viseu"


def test_build_match_history_uses_only_finished_scored_matches(tmp_path):
    source = tmp_path / "matches"
    output = tmp_path / "output"
    source.mkdir()
    records = [
        {
            "provider_match_id": "m1", "match_category": "past", "status": "finished",
            "date": "2026-08-01", "home_team": "Équipe A", "away_team": "Équipe B",
            "home_score": 2, "away_score": 1, "competition": "Ligue 1",
            "competition_slug": "fr-ligue-1",
        },
        {
            "provider_match_id": "m2", "match_category": "past", "status": "finished",
            "date": "2026-08-08", "home_team": "Équipe B", "away_team": "Équipe A",
            "home_score": 0, "away_score": 0, "competition": "Ligue 1",
            "competition_slug": "fr-ligue-1",
        },
        {
            "provider_match_id": "m3", "match_category": "future", "status": "scheduled",
            "date": "2026-08-15", "home_team": "Équipe A", "away_team": "Équipe B",
            "home_score": None, "away_score": None,
        },
        {
            "provider_match_id": "m4", "match_category": "past", "status": "finished",
            "date": "2026-08-16", "home_team": "Équipe A", "away_team": "Équipe B",
            "home_score": None, "away_score": 1,
        },
    ]
    (source / "league.json").write_text(json.dumps(records), encoding="utf-8")

    summary = build_match_history(source, output)

    recent = json.loads((output / "recent-form.json").read_text(encoding="utf-8"))
    h2h = json.loads((output / "head-to-head.json").read_text(encoding="utf-8"))
    assert summary["matches_considered"] == 2
    assert recent["teams"]["equipe a"]["matches"][-1]["result"] == "N"
    assert recent["teams"]["equipe b"]["matches"][-1]["result"] == "N"
    home_item = recent["teams"]["equipe a"]["matches"][0]
    away_item = recent["teams"]["equipe b"]["matches"][0]
    assert (home_item["home_team"], home_item["home_score"], home_item["away_score"], home_item["away_team"]) == ("Équipe A", 2, 1, "Équipe B")
    assert (away_item["home_team"], away_item["home_score"], away_item["away_score"], away_item["away_team"]) == ("Équipe A", 2, 1, "Équipe B")
    pair = next(iter(h2h["pairs"].values()))
    assert len(pair["matches"]) == 2
    assert pair["matches"][0]["date"] == "2026-08-08"


def test_recent_form_is_limited_to_latest_five_and_ascending(tmp_path):
    source = tmp_path / "matches"
    output = tmp_path / "output"
    source.mkdir()
    records = []
    for day in range(1, 8):
        records.append({
            "provider_match_id": f"m{day}", "match_category": "past", "status": "finished",
            "date": f"2026-09-{day:02d}", "home_team": "Team A", "away_team": f"Opponent {day}",
            "home_score": 1, "away_score": 0, "competition": "League",
            "competition_slug": "league",
        })
    (source / "league.json").write_text(json.dumps(records), encoding="utf-8")

    build_match_history(source, output, recent_limit=5)

    recent = json.loads((output / "recent-form.json").read_text(encoding="utf-8"))
    values = recent["teams"]["team a"]["matches"]
    assert len(values) == 5
    assert values[0]["date"] == "2026-09-03"
    assert values[-1]["date"] == "2026-09-07"



def test_public_history_is_restricted_to_teams_and_pairs_in_future_matches(tmp_path):
    source = tmp_path / "matches"
    future = tmp_path / "future"
    output = tmp_path / "output"
    source.mkdir()
    future.mkdir()
    history = [
        {"provider_match_id":"h1","match_category":"past","status":"finished","date":"2026-09-01",
         "home_team":"Team A","away_team":"Team B","home_score":1,"away_score":0,
         "competition":"League","competition_slug":"league"},
        {"provider_match_id":"h2","match_category":"past","status":"finished","date":"2026-09-02",
         "home_team":"Team C","away_team":"Team D","home_score":2,"away_score":1,
         "competition":"League","competition_slug":"league"},
    ]
    upcoming = [{
        "match_category":"future","home_team":"Team A","away_team":"Team B"
    }]
    (source / "league.json").write_text(json.dumps(history), encoding="utf-8")
    (future / "league.json").write_text(json.dumps(upcoming), encoding="utf-8")

    summary = build_match_history(source, output, future_root=future)

    recent = json.loads((output / "recent-form.json").read_text(encoding="utf-8"))
    h2h = json.loads((output / "head-to-head.json").read_text(encoding="utf-8"))
    assert set(recent["teams"]) == {"team a", "team b"}
    assert len(h2h["pairs"]) == 1
    assert summary["upcoming_teams"] == 2
    assert summary["upcoming_pairs"] == 1


def test_recent_form_keeps_five_per_competition_for_interface_selection(tmp_path):
    source = tmp_path / "matches"
    output = tmp_path / "output"
    source.mkdir()
    records = []
    for day in range(1, 8):
        records.append({
            "provider_match_id": f"league-{day}", "match_category": "past", "status": "finished",
            "date": f"2026-09-{day:02d}", "home_team": "Team A", "away_team": f"League Opponent {day}",
            "home_score": 1, "away_score": 0, "competition": "League",
            "competition_slug": "league",
        })
    for day in range(1, 5):
        records.append({
            "provider_match_id": f"cup-{day}", "match_category": "past", "status": "finished",
            "date": f"2026-09-{day + 7:02d}", "home_team": "Team A", "away_team": f"Cup Opponent {day}",
            "home_score": 0, "away_score": 1, "competition": "Cup",
            "competition_slug": "cup",
        })
    (source / "matches.json").write_text(json.dumps(records), encoding="utf-8")

    build_match_history(source, output)

    recent = json.loads((output / "recent-form.json").read_text(encoding="utf-8"))
    values = recent["teams"]["team a"]["matches"]
    assert sum(item["competition_id"] == "league" for item in values) == 5
    assert sum(item["competition_id"] == "cup" for item in values) == 4
    assert values == sorted(values, key=lambda item: item["date"])
