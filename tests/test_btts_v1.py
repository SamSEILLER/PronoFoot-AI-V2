from datetime import UTC, datetime

import pytest

from pronofoot.btts_v1 import build_btts_predictions, _side_frequency


CUTOFF = "2026-12-03T20:00:00Z"


def _fixture():
    return {"matches": {"future": {
        "match_id": "future", "competition_slug": "league", "season": "2026/2027",
        "kickoff_utc": CUTOFF, "home_team": "Home", "home_team_id": "H",
        "away_team": "Away", "away_team_id": "A",
    }}}


def _history():
    rows = []
    # Home team scores in 4/5 home matches = 80%, including 3-0.
    for i, scores in enumerate([(2, 1), (1, 1), (3, 0), (1, 2), (0, 0)]):
        rows.append({"match_id": f"h{i}", "competition_slug": "league", "season": "2026/2027",
                     "kickoff_utc": f"2026-09-{10+i:02d}T12:00:00Z", "status": "finished",
                     "home_team_id": "H", "away_team_id": f"X{i}",
                     "home_score": scores[0], "away_score": scores[1]})
    # Away team scores in 4/5 away matches = 80%, including 0-2.
    for i, scores in enumerate([(1, 1), (2, 1), (0, 2), (1, 0), (1, 3)]):
        rows.append({"match_id": f"a{i}", "competition_slug": "league", "season": "2026/2027",
                     "kickoff_utc": f"2026-10-{10+i:02d}T12:00:00Z", "status": "finished",
                     "home_team_id": f"Y{i}", "away_team_id": "A",
                     "home_score": scores[0], "away_score": scores[1]})
    return rows


def test_team_scoring_counts_only_the_team_being_evaluated():
    result = build_btts_predictions(_fixture(), _history(),
        {"selection": {"minimum_frequency_pct": 80, "minimum_matches_per_team": 5}},
        datetime(2026, 12, 3, tzinfo=UTC))
    row = result["matches"]["future"]
    assert row["historical_frequency"]["home_team_home"]["frequency_pct"] == 80
    assert row["historical_frequency"]["away_team_away"]["frequency_pct"] == 80
    assert row["historical_frequency"]["combined_mean_pct"] == 64
    assert row["selection_status"] == "below_threshold"
    assert row["historical_frequency"]["home_team_home"]["team_scored_count"] == 4
    assert row["historical_frequency"]["away_team_away"]["team_scored_count"] == 4
    assert row["metric_type"] == "historical_frequency_not_prediction_probability"
    assert "probability_yes_pct" not in row
    assert "fair_odds_estimate" not in row


def test_btts_strictly_excludes_same_kickoff_and_later_matches():
    rows = _history()
    rows.extend([
        {"match_id": "same", "competition_slug": "league", "season": "2026/2027",
         "kickoff_utc": CUTOFF, "status": "finished", "home_team_id": "H", "away_team_id": "Z",
         "home_score": 1, "away_score": 1},
        {"match_id": "later", "competition_slug": "league", "season": "2026/2027",
         "kickoff_utc": "2026-12-04T20:00:00Z", "status": "finished",
         "home_team_id": "H", "away_team_id": "Z2", "home_score": 1, "away_score": 1},
    ])
    freq = _side_frequency(rows, "league", "2026/2027", "H", "home",
                           datetime.fromisoformat(CUTOFF.replace("Z", "+00:00")))
    assert freq["matches_count"] == 5
    assert freq["team_scored_count"] == 4
    assert freq["frequency_pct"] == 80


def test_btts_isolated_to_same_competition_and_season():
    rows = _history()
    rows.extend([
        {"match_id": "other-comp", "competition_slug": "other", "season": "2026/2027",
         "kickoff_utc": "2026-11-01T12:00:00Z", "status": "finished",
         "home_team_id": "H", "away_team_id": "Z", "home_score": 1, "away_score": 1},
        {"match_id": "other-season", "competition_slug": "league", "season": "2025/2026",
         "kickoff_utc": "2026-11-01T12:00:00Z", "status": "finished",
         "home_team_id": "H", "away_team_id": "Z", "home_score": 1, "away_score": 1},
    ])
    freq = _side_frequency(rows, "league", "2026/2027", "H", "home",
                           datetime.fromisoformat(CUTOFF.replace("Z", "+00:00")))
    assert freq["matches_count"] == 5
    assert freq["frequency_pct"] == 80


def test_btts_accepts_two_matches_per_side_as_minimum():
    rows = _history()
    selected = [r for r in rows if r["home_team_id"] == "H"][:2] + [
        r for r in rows if r["away_team_id"] == "A"
    ][:2]
    result = build_btts_predictions(_fixture(), selected,
        {"selection": {"minimum_frequency_pct": 80, "minimum_matches_per_team": 2}})
    row = result["matches"]["future"]
    assert row["historical_frequency"]["home_team_home"]["matches_count"] == 2
    assert row["historical_frequency"]["away_team_away"]["matches_count"] == 2
    assert row["selection_status"] == "candidate"


def test_btts_rejects_one_match_on_either_side():
    rows = _history()
    selected = [r for r in rows if r["home_team_id"] == "H"][:2] + [
        r for r in rows if r["away_team_id"] == "A"
    ][:1]
    result = build_btts_predictions(_fixture(), selected,
        {"selection": {"minimum_frequency_pct": 80, "minimum_matches_per_team": 2}})
    assert result["matches"]["future"]["selection_status"] == "insufficient_history"



def test_btts_does_not_select_by_combined_mean_alone():
    rows = _history()
    for row in rows:
        if row["home_team_id"] == "H":
            row["home_score"] = 1
        if row["away_team_id"] == "A":
            row["away_score"] = 1 if row["match_id"] in {"a0", "a1"} else 0
    result = build_btts_predictions(_fixture(), rows,
        {"selection": {"minimum_frequency_pct": 80, "minimum_matches_per_team": 5}})
    row = result["matches"]["future"]
    assert row["historical_frequency"]["home_team_home"]["frequency_pct"] == 100
    assert row["historical_frequency"]["away_team_away"]["frequency_pct"] == 40
    assert row["historical_frequency"]["combined_mean_pct"] == 40
    assert row["selection_status"] == "below_threshold"


def test_btts_rejects_invalid_threshold():
    with pytest.raises(ValueError):
        build_btts_predictions(_fixture(), _history(),
            {"selection": {"minimum_frequency_pct": 101}})


def test_btts_two_frequencies_at_80_percent_give_64():
    rows = _history()
    adjusted = []
    for row in rows:
        row = dict(row)
        if row["home_team_id"] == "H":
            row["home_score"], row["away_score"] = (1, 1) if row["match_id"] != "h4" else (0, 1)
        elif row["away_team_id"] == "A":
            row["home_score"], row["away_score"] = (1, 1) if row["match_id"] in {"a0", "a1", "a2", "a3"} else (1, 0)
        adjusted.append(row)
    result = build_btts_predictions(_fixture(), adjusted,
        {"selection": {"minimum_frequency_pct": 80, "minimum_matches_per_team": 5}})
    row = result["matches"]["future"]
    assert row["historical_frequency"]["home_team_home"]["frequency_pct"] == 80
    assert row["historical_frequency"]["away_team_away"]["frequency_pct"] == 80
    assert row["historical_frequency"]["combined_mean_pct"] == 64
    assert row["selection_status"] == "below_threshold"
    assert row["selection_rule"] == "combined_product_between_thresholds_neutral"



def test_btts_uses_only_the_10_most_recent_admissible_matches_per_side():
    rows = []
    for i in range(12):
        rows.append({
            "match_id": f"recent-{i}", "competition_slug": "league", "season": "2026/2027",
            "kickoff_utc": f"2026-10-{i+1:02d}T12:00:00Z", "status": "finished",
            "home_team_id": "H", "away_team_id": f"X{i}",
            # Les deux plus anciens matchs sont sans but du club H.
            "home_score": 0 if i < 2 else 1, "away_score": 0,
        })
    freq = _side_frequency(
        rows, "league", "2026/2027", "H", "home",
        datetime.fromisoformat(CUTOFF.replace("Z", "+00:00")),
    )
    assert freq["matches_count"] == 10
    assert freq["sample_limit"] == 10
    assert freq["team_scored_count"] == 10
    assert freq["frequency_pct"] == 100





def test_btts_never_returns_no_when_oui_is_not_validated():
    rows=_history()
    for row in rows: row["home_score"],row["away_score"]=0,0
    result=build_btts_predictions(_fixture(),rows,{"selection":{"minimum_frequency_pct":80,"minimum_matches_per_team":5}},datetime(2026,12,3,tzinfo=UTC))
    assert result["matches"]["future"]["selection_verdict"]=="no"



def test_btts_is_the_product_of_both_frequencies():
    rows = _history()
    for row in rows:
        row["home_score"], row["away_score"] = 0, 1
    result = build_btts_predictions(_fixture(), rows,
        {"selection": {"minimum_frequency_pct": 65, "no_threshold_pct": 50, "minimum_matches_per_team": 5}})
    row = result["matches"]["future"]
    assert row["historical_frequency"]["combined_mean_pct"] == 0
    assert row["selection_verdict"] == "no"


def test_btts_mean_below_50_is_non():
    rows = _history()
    for row in rows:
        row["home_score"], row["away_score"] = 0, 0
    result = build_btts_predictions(_fixture(), rows,
        {"selection": {"minimum_frequency_pct": 65, "no_threshold_pct": 50, "minimum_matches_per_team": 5}})
    assert result["matches"]["future"]["selection_verdict"] == "no"
