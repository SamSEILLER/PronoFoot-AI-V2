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

def test_o15_hybrid_selection_rules():
    history = _history()
    # Build exactly 5/5 = 100% on one side and 3/5 = 60% on the other.
    adjusted = []
    for row in history:
        row = dict(row)
        if row["home_team_id"] == "H":
            row["home_score"], row["away_score"] = 4, 0
        elif row["away_team_id"] == "A":
            is_over = row["match_id"] in {"a0", "a1", "a2"}
            row["home_score"], row["away_score"] = (4, 0) if is_over else (0, 0)
        adjusted.append(row)
    result = build_o15_predictions(_fixture(), adjusted,
        {"selection": {"minimum_frequency_pct": 80, "minimum_matches_per_team": 5}})
    row = result["matches"]["future"]
    assert row["selection_status"] == "candidate"
    assert row["selection_rule"] == "one_side_over_90_other_at_least_60"

    # Exactly 90% does not activate the exception: 9 of 10 home matches.
    for i in range(5):
        adjusted.append({"match_id": f"extra-home-{i}", "competition_slug": "league",
                         "season": "2026/2027", "kickoff_utc": f"2026-11-{10+i:02d}T12:00:00Z",
                         "status": "finished", "home_team_id": "H", "away_team_id": f"EX{i}",
                         "home_score": 4, "away_score": 0})
    # Exactly 90% does not activate the exception.
    for item in adjusted:
        if item["home_team_id"] == "H" and item["match_id"].startswith("h"):
            item["home_score"], item["away_score"] = (4, 0) if item["match_id"] != "h4" else (0, 0)
    result = build_o15_predictions(_fixture(), adjusted,
        {"selection": {"minimum_frequency_pct": 80, "minimum_matches_per_team": 5}})
    assert result["matches"]["future"]["selection_status"] == "below_threshold"

    # 100% cannot compensate for a side below the 60% floor.
    for item in adjusted:
        if item["away_team_id"] == "A":
            item["home_score"], item["away_score"] = 0, 0
    result = build_o15_predictions(_fixture(), adjusted,
        {"selection": {"minimum_frequency_pct": 80, "minimum_matches_per_team": 5}})
    assert result["matches"]["future"]["selection_status"] == "below_threshold"


def test_o15_requires_both_sides_at_standard_threshold():
    history = _history()
    result = build_o15_predictions(_fixture(), history,
        {"selection": {"minimum_frequency_pct": 80, "minimum_matches_per_team": 5}})
    row = result["matches"]["future"]
    assert row["selection_status"] == "candidate"
    assert row["selection_rule"] == "both_sides_at_threshold"
