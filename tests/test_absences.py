import json
from datetime import UTC, datetime

import pytest

from pronofoot.absences import merge, todo

NOW = datetime(2027, 1, 1, tzinfo=UTC)
FACT = {"player_name": "A. Joueur", "team_side": "home", "category": "injury",
        "status": "unavailable", "confidence": "probable", "source_url": "https://example.org/a"}


@pytest.fixture
def root(tmp_path):
    folder = tmp_path / "data/processed/matches_future"
    folder.mkdir(parents=True)
    rows = [{"match_id": "m1", "kickoff_utc": "2027-01-02T15:00:00Z", "home_team": "A", "away_team": "B"},
            {"match_id": "m2", "kickoff_utc": "2027-02-02T15:00:00Z", "home_team": "C", "away_team": "D"}]
    (folder / "gb-premier-league.json").write_text(json.dumps(rows))
    return tmp_path


def _entry(facts, coverage="issues_found", match_id="m1"):
    return {"match_id": match_id, "facts": facts, "coverage": {"home": coverage, "away": coverage}}


def test_todo_ranks_by_probability_and_skips_checked_matches(root, monkeypatch):
    def record(match_id, probability, kickoff="2027-01-01T15:00:00Z"):
        return match_id, {"status": "available", "kickoff_utc": kickoff, "competition_slug": "x",
                          "home_team": "A", "away_team": "B", "markets": {"o15": {"probability_yes": probability}}}
    records = dict([record("m1", 90), record("b", 80), record("c", 70),
                    record("tard", 99, "2027-01-05T15:00:00Z")])
    monkeypatch.setattr("pronofoot.absences.build_predictions", lambda *a: {"matches": records})
    assert [m["match_id"] for m in todo(root, top=2, now=NOW)] == ["m1", "b"]
    merge([_entry([FACT])], root, NOW)
    assert [m["match_id"] for m in todo(root, top=2, now=NOW)] == ["b"]


def test_merge_keeps_facts_when_a_new_search_is_empty_and_incomplete(root):
    merge([_entry([FACT])], root, NOW)
    record = merge([_entry([], "partial")], root, NOW)["records"][0]
    assert record["facts"] == [FACT]
    assert record["home_team"] == "A"
    assert merge([_entry([], "checked_no_issue")], root, NOW)["records"][0]["facts"] == []


def test_fact_without_source_and_unknown_match_are_refused(root):
    with pytest.raises(ValueError):
        merge([_entry([{**FACT, "source_url": ""}])], root, NOW)
    with pytest.raises(ValueError):
        merge([_entry([FACT], match_id="inconnu")], root, NOW)


def test_history_is_kept(root):
    merge([_entry([FACT])], root, NOW)
    later = merge([_entry([FACT], match_id="m2")], root, datetime(2027, 1, 20, tzinfo=UTC))
    assert [r["match_id"] for r in later["records"]] == ["m1", "m2"]
