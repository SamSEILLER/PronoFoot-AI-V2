from datetime import UTC, datetime

import pytest

from pronofoot.over_1_5_v1 import build_o15_predictions, _side_frequency


CUTOFF = "2026-12-03T20:00:00Z"


def _fixture():
    return {"matches": {"future": {
        "match_id": "future", "competition_slug": "league", "season": "2026/2027",
        "kickoff_utc": CUTOFF, "home_team": "Home", "home_team_id": "H",
        "away_team": "Away", "away_team_id": "A",
    }}}


def _history():
    rows = []
    # Home team: 4/5 previous home matches over 1.5 = 80%.
    for i, total in enumerate([2, 3, 1, 4, 2]):
        rows.append({"match_id": f"h{i}", "competition_slug": "league", "season": "2026/2027",
                     "kickoff_utc": f"2026-09-{10+i:02d}T12:00:00Z", "status": "finished",
                     "home_team_id": "H", "away_team_id": f"X{i}",
                     "home_score": total, "away_score": 0})
    # Away team: 5/5 previous away matches over 1.5 = 100%.
    for i in range(5):
        rows.append({"match_id": f"a{i}", "competition_slug": "league", "season": "2026/2027",
                     "kickoff_utc": f"2026-10-{10+i:02d}T12:00:00Z", "status": "finished",
                     "home_team_id": f"Y{i}", "away_team_id": "A",
                     "home_score": 1, "away_score": 1})
    return rows


def test_o15_uses_mean_of_home_and_away_venue_frequencies():
    result = build_o15_predictions(_fixture(), _history(),
        {"selection": {"minimum_frequency_pct": 80, "minimum_matches_per_team": 5}},
        datetime(2026, 12, 3, tzinfo=UTC))
    row = result["matches"]["future"]
    assert row["historical_frequency"]["home_team_home"]["frequency_pct"] == 80
    assert row["historical_frequency"]["away_team_away"]["frequency_pct"] == 100
    assert row["historical_frequency"]["combined_mean_pct"] == 90
    assert row["selection_status"] == "candidate"
    assert row["metric_type"] == "historical_frequency_not_prediction_probability"
    assert "probability_yes_pct" not in row
    assert "fair_odds_estimate" not in row


def test_o15_strictly_excludes_same_kickoff_and_later_matches():
    rows = _history()
    rows.append({"match_id": "same-time", "competition_slug": "league", "season": "2026/2027",
                 "kickoff_utc": CUTOFF, "status": "finished", "home_team_id": "H",
                 "away_team_id": "Z", "home_score": 0, "away_score": 0})
    rows.append({"match_id": "later", "competition_slug": "league", "season": "2026/2027",
                 "kickoff_utc": "2026-12-04T20:00:00Z", "status": "finished",
                 "home_team_id": "H", "away_team_id": "Z2", "home_score": 0, "away_score": 0})
    freq = _side_frequency(rows, "league", "2026/2027", "H", "home",
                           datetime.fromisoformat(CUTOFF.replace("Z", "+00:00")))
    assert freq["matches_count"] == 5
    assert freq["frequency_pct"] == 80


def test_o15_isolated_to_same_competition_and_season():
    rows = _history()
    rows += [
        {"match_id": "other-comp", "competition_slug": "other", "season": "2026/2027",
         "kickoff_utc": "2026-11-01T12:00:00Z", "status": "finished",
         "home_team_id": "H", "away_team_id": "Z", "home_score": 0, "away_score": 0},
        {"match_id": "other-season", "competition_slug": "league", "season": "2025/2026",
         "kickoff_utc": "2026-11-01T12:00:00Z", "status": "finished",
         "home_team_id": "H", "away_team_id": "Z", "home_score": 0, "away_score": 0},
    ]
    freq = _side_frequency(rows, "league", "2026/2027", "H", "home",
                           datetime.fromisoformat(CUTOFF.replace("Z", "+00:00")))
    assert freq["matches_count"] == 5
    assert freq["frequency_pct"] == 80


def test_o15_rejects_insufficient_samples_and_below_threshold():
    insufficient = build_o15_predictions(_fixture(), _history()[:3],
        {"selection": {"minimum_frequency_pct": 80, "minimum_matches_per_team": 5}})
    assert insufficient["matches"]["future"]["selection_status"] == "insufficient_history"
    below = build_o15_predictions(_fixture(), [
        {**r, "home_score": 0, "away_score": 0} if r["home_team_id"] == "H" else r
        for r in _history()
    ], {"selection": {"minimum_frequency_pct": 80, "minimum_matches_per_team": 5}})
    assert below["matches"]["future"]["selection_status"] == "below_threshold"


def test_o15_invalid_threshold_is_rejected():
    with pytest.raises(ValueError):
        build_o15_predictions(_fixture(), _history(),
            {"selection": {"minimum_frequency_pct": 101}})


def test_o15_accepts_two_home_and_two_away_matches_as_minimum():
    rows = _history()
    selected = [r for r in rows if r["home_team_id"] == "H"][:2] + [
        r for r in rows if r["away_team_id"] == "A"
    ][:2]
    result = build_o15_predictions(_fixture(), selected,
        {"selection": {"minimum_frequency_pct": 80, "minimum_matches_per_team": 2}})
    row = result["matches"]["future"]
    assert row["historical_frequency"]["home_team_home"]["matches_count"] == 2
    assert row["historical_frequency"]["away_team_away"]["matches_count"] == 2
    assert row["selection_status"] == "candidate"


def test_o15_still_rejects_one_match_on_either_side():
    rows = _history()
    selected = [r for r in rows if r["home_team_id"] == "H"][:2] + [
        r for r in rows if r["away_team_id"] == "A"
    ][:1]
    result = build_o15_predictions(_fixture(), selected,
        {"selection": {"minimum_frequency_pct": 80, "minimum_matches_per_team": 2}})
    assert result["matches"]["future"]["selection_status"] == "insufficient_history"


def test_o15_requires_both_sides_at_standard_threshold():
    history = _history()
    result = build_o15_predictions(_fixture(), history,
        {"selection": {"minimum_frequency_pct": 80, "minimum_matches_per_team": 5}})
    row = result["matches"]["future"]
    assert row["selection_status"] == "candidate"
    assert row["selection_rule"] == "combined_mean_gte_threshold"





def test_o15_uses_mean_thresholds_and_non_verdict():
    rows=_history()
    result=build_o15_predictions(_fixture(),rows,{"selection":{"minimum_frequency_pct":80,"minimum_matches_per_team":5}},datetime(2026,12,3,tzinfo=UTC))
    assert result["matches"]["future"]["selection_verdict"]=="yes"
    for row in rows: row["home_score"],row["away_score"]=0,0
    result=build_o15_predictions(_fixture(),rows,{"selection":{"minimum_frequency_pct":80,"minimum_matches_per_team":5}},datetime(2026,12,3,tzinfo=UTC))
    assert result["matches"]["future"]["selection_verdict"]=="no"



def test_o15_mean_exactly_50_is_neutral():
    rows = _history()
    for row in rows:
        if row["home_team_id"] == "H":
            row["home_score"], row["away_score"] = 0, 0
        else:
            row["home_score"], row["away_score"] = 0, 2
    result = build_o15_predictions(_fixture(), rows,
        {"selection": {"minimum_frequency_pct": 75, "no_threshold_pct": 50, "minimum_matches_per_team": 5}})
    row = result["matches"]["future"]
    assert row["historical_frequency"]["combined_mean_pct"] == 50
    assert row["selection_verdict"] == "neutral"


def test_o15_mean_below_50_is_non():
    rows = _history()
    for row in rows:
        row["home_score"], row["away_score"] = 0, 0
    result = build_o15_predictions(_fixture(), rows,
        {"selection": {"minimum_frequency_pct": 75, "no_threshold_pct": 50, "minimum_matches_per_team": 5}})
    assert result["matches"]["future"]["selection_verdict"] == "no"



def test_load_future_fixtures_uses_partitioned_matches_future_and_deduplicates(tmp_path):
    import json
    from pronofoot.over_1_5_v1 import _load_future_fixtures

    future_root = tmp_path / "matches_future"
    future_root.mkdir()
    fixture = {
        "match_id": "future-1", "competition_slug": "league", "season": "2026/2027",
        "kickoff_utc": "2026-12-20T12:00:00Z", "status": "not_started",
        "home_team": "Home", "home_team_id": "H",
        "away_team": "Away", "away_team_id": "A",
    }
    (future_root / "league-a.json").write_text(json.dumps([fixture]), encoding="utf-8")
    (future_root / "league-b.json").write_text(json.dumps([
        fixture,
        {**fixture, "match_id": "past-1", "kickoff_utc": "2026-12-10T12:00:00Z"},
        {"match_id": "invalid"},
    ]), encoding="utf-8")

    payload, quality = _load_future_fixtures(future_root, datetime(2026, 12, 17, tzinfo=UTC))
    assert list(payload["matches"]) == ["future-1"]
    assert quality["fixtures_loaded"] == 1
    assert quality["duplicates"] == 1
    assert quality["finished_or_past"] == 1
    assert quality["invalid_fixtures"] == 1