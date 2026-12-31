import json
from datetime import UTC, datetime

from pronofoot import match_stakes
from pronofoot.match_stakes import LEAGUES, build_stakes, calculate_league_stakes

SLUG = "fr-ligue-1"
TEAMS = [f"T{i:02d}" for i in range(LEAGUES[SLUG][0])]


def _row(home, away, hs=None, as_=None, kickoff="2027-05-01T15:00:00Z"):
    finished = hs is not None
    return {
        "match_id": f"{home}-{away}", "season": "2026/2027", "kickoff_utc": kickoff,
        "status": "finished" if finished else "not_started",
        "home_team_id": home, "away_team_id": away, "home_team": home, "away_team": away,
        "home_score": hs, "away_score": as_,
    }


def _season_but_last(last):
    """Tout est joué sauf ``last`` : le mieux classé (petit numéro) gagne toujours 1-0."""
    rows = []
    for h in TEAMS:
        for a in TEAMS:
            if h != a and (h, a) != last:
                rows.append(_row(h, a, *((1, 0) if h < a else (0, 1))))
    return rows


def test_deciding_match_is_labelled_for_both_teams():
    # T00 et T01 se disputent le titre lors du dernier match.
    finished = [r for r in _season_but_last(("T01", "T00"))]
    for row in finished:
        if row["match_id"] == "T00-T01":  # T01 a gagné à l'aller : égalité avant le retour
            row["home_score"], row["away_score"] = 0, 1
        if row["match_id"] == "T00-T05":  # meilleure différence de buts pour T00
            row["home_score"] = 5
    result = calculate_league_stakes(SLUG, finished, [_row("T01", "T00")], simulations=200)
    titles = [s for s in result["T01-T00"] if s["objective"] == "titre"]
    assert {s["team"] for s in titles} == {"T00", "T01"}
    assert all(s["chance_if_win"] == 1.0 and s["chance_if_loss"] == 0.0 for s in titles)


def test_no_label_when_everything_is_already_decided():
    finished = _season_but_last(("T08", "T09"))
    result = calculate_league_stakes(SLUG, finished, [_row("T08", "T09")], simulations=200)
    assert result["T08-T09"] == []


def test_incomplete_team_list_is_not_simulated():
    assert calculate_league_stakes(SLUG, [_row("T00", "T01", 1, 0)], [_row("T02", "T03")]) is None


def test_derby_is_listed_even_without_simulation(tmp_path):
    for folder in ("data/processed/matches", "data/processed/matches_future", "config"):
        (tmp_path / folder).mkdir(parents=True)
    (tmp_path / "config/derbies.json").write_text(json.dumps({SLUG: [["T02", "T03"]]}))
    path = tmp_path / "data/processed/matches_future" / f"{SLUG}.json"
    path.write_text(json.dumps([_row("T03", "T02"), _row("T04", "T05"),
                                _row("T02", "T03", kickoff="2026-01-01T15:00:00Z")]))
    payload = build_stakes(tmp_path, datetime(2027, 1, 1, tzinfo=UTC))
    assert list(payload["matches"]) == ["T03-T02"]
    assert payload["matches"]["T03-T02"]["derby"] is True
    assert payload["unavailable_competitions"] == [SLUG]


def test_derby_file_is_well_formed():
    derbies = json.loads((match_stakes.ROOT / "config/derbies.json").read_text(encoding="utf-8"))
    for slug in LEAGUES:
        assert all(len(set(clubs)) == 2 for clubs in derbies[slug]), slug
