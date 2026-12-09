from datetime import UTC, datetime

import pytest

from pronofoot.over_2_5_v1 import build_o25_predictions, _side_frequency, DEFAULT_CONFIG


CUTOFF = "2026-12-03T20:00:00Z"


def _fixture():
    return {"matches": {"future": {
        "match_id": "future", "competition_slug": "league", "season": "2026/2027",
        "kickoff_utc": CUTOFF, "home_team": "Home", "home_team_id": "H",
        "away_team": "Away", "away_team_id": "A",
    }}}


def _history():
    rows = []
    # Home: 4/5 previous home matches over 2.5 = 80%.
    for i, total in enumerate([3, 4, 2, 5, 3]):
        rows.append({"match_id": f"h{i}", "competition_slug": "league", "season": "2026/2027",
                     "kickoff_utc": f"2026-09-{10+i:02d}T12:00:00Z", "status": "finished",
                     "home_team_id": "H", "away_team_id": f"X{i}",
                     "home_score": total, "away_score": 0})
    # Away: 3/5 previous away matches over 2.5 = 60%.
    for i, total in enumerate([3, 4, 2, 1, 3]):
        rows.append({"match_id": f"a{i}", "competition_slug": "league", "season": "2026/2027",
                     "kickoff_utc": f"2026-10-{10+i:02d}T12:00:00Z", "status": "finished",
                     "home_team_id": f"Y{i}", "away_team_id": "A",
                     "home_score": total, "away_score": 0})
    return rows


def test_o25_uses_mean_of_home_and_away_over_2_5_frequencies():
    result = build_o25_predictions(_fixture(), _history(),
        {"selection": {"minimum_frequency_pct": 75, "exception_frequency_pct": 90, "exception_floor_pct": 60, "exception_inclusive": False, "minimum_matches_per_team": 5}},
        datetime(2026, 12, 3, tzinfo=UTC))
    row = result["matches"]["future"]
    assert row["historical_frequency"]["home_team_home"]["frequency_pct"] == 80
    assert row["historical_frequency"]["away_team_away"]["frequency_pct"] == 60
    assert row["historical_frequency"]["combined_mean_pct"] == 70
    assert row["selection_status"] == "below_threshold"
    assert row["metric_type"] == "historical_frequency_not_prediction_probability"
    assert "probability_yes_pct" not in row
    assert "fair_odds_estimate" not in row


def test_o25_strictly_excludes_same_kickoff_and_later_matches():
    rows = _history()
    rows.extend([
        {"match_id":"same", "competition_slug":"league", "season":"2026/2027",
         "kickoff_utc":CUTOFF, "status":"finished", "home_team_id":"H", "away_team_id":"Z",
         "home_score":4, "away_score":0},
        {"match_id":"later", "competition_slug":"league", "season":"2026/2027",
         "kickoff_utc":"2026-12-04T20:00:00Z", "status":"finished", "home_team_id":"H", "away_team_id":"Z2",
         "home_score":4, "away_score":0},
    ])
    freq = _side_frequency(rows, "league", "2026/2027", "H", "home",
                           datetime.fromisoformat(CUTOFF.replace("Z", "+00:00")))
    assert freq["matches_count"] == 5
    assert freq["over_2_5_count"] == 4
    assert freq["frequency_pct"] == 80


def test_o25_isolated_to_same_competition_and_season():
    rows = _history()
    rows += [
        {"match_id":"other-comp", "competition_slug":"other", "season":"2026/2027",
         "kickoff_utc":"2026-11-01T12:00:00Z", "status":"finished", "home_team_id":"H",
         "away_team_id":"Z", "home_score":0, "away_score":0},
        {"match_id":"other-season", "competition_slug":"league", "season":"2025/2026",
         "kickoff_utc":"2026-11-01T12:00:00Z", "status":"finished", "home_team_id":"H",
         "away_team_id":"Z", "home_score":0, "away_score":0},
    ]
    freq = _side_frequency(rows, "league", "2026/2027", "H", "home",
                           datetime.fromisoformat(CUTOFF.replace("Z", "+00:00")))
    assert freq["matches_count"] == 5
    assert freq["frequency_pct"] == 80


def test_o25_insufficient_history_and_below_threshold():
    insufficient = build_o25_predictions(_fixture(), _history()[:3],
        {"selection": {"minimum_frequency_pct": 75, "minimum_matches_per_team": 5}})
    assert insufficient["matches"]["future"]["selection_status"] == "insufficient_history"
    below = build_o25_predictions(_fixture(), [
        {**row, "home_score": 0, "away_score": 0} if row["home_team_id"] == "H" else row
        for row in _history()
    ], {"selection": {"minimum_frequency_pct": 75, "minimum_matches_per_team": 5}})
    assert below["matches"]["future"]["selection_status"] == "below_threshold"


def test_o25_rejects_invalid_threshold():
    with pytest.raises(ValueError):
        build_o25_predictions(_fixture(), _history(),
            {"selection": {"minimum_frequency_pct": 101}})


def test_o25_accepts_two_home_and_two_away_matches_as_minimum():
    rows = _history()
    selected = [r for r in rows if r["home_team_id"] == "H"][:2] + [
        r for r in rows if r["away_team_id"] == "A"
    ][:2]
    result = build_o25_predictions(_fixture(), selected,
        {"selection": {"minimum_frequency_pct": 70, "minimum_matches_per_team": 2}})
    row = result["matches"]["future"]
    assert row["historical_frequency"]["home_team_home"]["matches_count"] == 2
    assert row["historical_frequency"]["away_team_away"]["matches_count"] == 2
    assert row["selection_status"] == "candidate"


def test_o25_still_rejects_one_match_on_either_side():
    rows = _history()
    selected = [r for r in rows if r["home_team_id"] == "H"][:2] + [
        r for r in rows if r["away_team_id"] == "A"
    ][:1]
    result = build_o25_predictions(_fixture(), selected,
        {"selection": {"minimum_frequency_pct": 75, "minimum_matches_per_team": 2}})
    assert result["matches"]["future"]["selection_status"] == "insufficient_history"

def test_o25_hybrid_selection_rules():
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
    result = build_o25_predictions(_fixture(), adjusted,
        {"selection": {"minimum_frequency_pct": 75, "exception_frequency_pct": 90, "exception_floor_pct": 60, "exception_inclusive": False, "minimum_matches_per_team": 5}})
    row = result["matches"]["future"]
    assert row["selection_status"] == "candidate"
    assert row["selection_rule"] == "one_side_at_least_75_other_at_least_60"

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
    result = build_o25_predictions(_fixture(), adjusted,
        {"selection": {"minimum_frequency_pct": 75, "exception_frequency_pct": 90,
                       "exception_floor_pct": 60, "exception_inclusive": False,
                       "minimum_matches_per_team": 5}})
    assert result["matches"]["future"]["selection_status"] == "below_threshold"

    # 100% cannot compensate for a side below the 60% floor.
    for item in adjusted:
        if item["away_team_id"] == "A":
            item["home_score"], item["away_score"] = 0, 0
    result = build_o25_predictions(_fixture(), adjusted,
        {"selection": {"minimum_frequency_pct": 75, "exception_frequency_pct": 90,
                       "exception_floor_pct": 60, "exception_inclusive": False,
                       "minimum_matches_per_team": 5}})
    assert result["matches"]["future"]["selection_status"] == "below_threshold"


def test_o25_does_not_select_by_mean_when_one_side_is_below_threshold():
    history = _history()
    result = build_o25_predictions(_fixture(), history,
        {"selection": {"minimum_frequency_pct": 75, "exception_frequency_pct": 90,
                       "exception_floor_pct": 60, "exception_inclusive": False,
                       "minimum_matches_per_team": 5}})
    row = result["matches"]["future"]
    assert row["historical_frequency"]["home_team_home"]["frequency_pct"] == 80
    assert row["historical_frequency"]["away_team_away"]["frequency_pct"] == 60
    assert row["selection_status"] == "below_threshold"


def test_o25_new_default_rule_uses_65_and_inclusive_75_60_exception():
    assert DEFAULT_CONFIG["selection"]["minimum_frequency_pct"] == 65
    assert DEFAULT_CONFIG["selection"]["exception_frequency_pct"] == 75
    assert DEFAULT_CONFIG["selection"]["exception_floor_pct"] == 60
    assert DEFAULT_CONFIG["selection"]["exception_inclusive"] is True
    history = _history()
    adjusted = []
    for row in history:
        row = dict(row)
        if row["home_team_id"] == "H":
            row["home_score"], row["away_score"] = 4, 0  # 80 %
        elif row["away_team_id"] == "A":
            is_over = row["match_id"] in {"a0", "a1", "a2"}
            row["home_score"], row["away_score"] = (4, 0) if is_over else (0, 0)  # 60 %
        adjusted.append(row)
    result = build_o25_predictions(_fixture(), adjusted)
    row = result["matches"]["future"]
    assert row["selection_threshold_pct"] == 65
    assert row["selection_status"] == "candidate"
    assert row["selection_rule"] == "one_side_at_least_75_other_at_least_60"



def test_o25_v1_no_requires_both_sides_at_or_below_30_and_middle_is_neutral():
    history = _history()
    low = []
    for row in history:
        row = dict(row)
        if row["home_team_id"] == "H":
            row["home_score"], row["away_score"] = (0, 0) if row["match_id"] in {"h0", "h1", "h2", "h3"} else (1, 0)
        elif row["away_team_id"] == "A":
            row["home_score"], row["away_score"] = (0, 0) if row["match_id"] in {"a0", "a1", "a2", "a3"} else (1, 0)
        low.append(row)
    result = build_o25_predictions(_fixture(), low)
    assert result["matches"]["future"]["selection_verdict"] == "no"
