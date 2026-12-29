import json
from datetime import datetime, timedelta, timezone

import pytest

from pronofoot.specialized_engine_history import load_final_scores, update, verdict


def _write(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_update_adds_final_score_and_refreshes_corrected_score(tmp_path):
    processed = tmp_path / "data" / "processed"
    match_id = "match-123"
    prediction = {
        "generated_at_utc": "2026-12-06T10:00:00Z",
        "matches": {
            match_id: {
                "match_id": match_id,
                "kickoff_utc": "2026-12-06T12:00:00Z",
                "home_team": "Home",
                "away_team": "Away",
                "status": "available",
                "selection": "oui",
                "probability_yes": 82.5,
            }
        },
    }
    _write(processed / "o15-v2-predictions.json", prediction)
    match_path = processed / "matches" / "league.json"
    _write(match_path, [{
        "match_id": match_id,
        "provider_match_id": match_id,
        "status": "finished",
        "home_score": 1,
        "away_score": 0,
    }])

    first = update(tmp_path)
    row = next(r for r in first["records"] if r["match_id"] == match_id)
    assert row["actual"] == {"home_score": 1, "away_score": 0, "yes": False}
    assert row["correct"] is False
    assert first["quality"]["newly_evaluated"] == 1

    _write(match_path, [{
        "match_id": match_id,
        "provider_match_id": match_id,
        "status": "finished",
        "home_score": 2,
        "away_score": 0,
    }])
    second = update(tmp_path)
    corrected = next(r for r in second["records"] if r["match_id"] == match_id)
    assert corrected["actual"] == {"home_score": 2, "away_score": 0, "yes": True}
    assert corrected["correct"] is True
    assert second["quality"]["newly_evaluated"] == 1



def test_update_does_not_backfill_current_season_v2_for_finished_matches(tmp_path):
    processed = tmp_path / "data" / "processed"
    matches = processed / "matches" / "league.json"
    _write(matches, [
        {
            "match_id": "prior-home", "competition_slug": "league",
            "season": "2026/2027", "kickoff_utc": "2026-08-01T12:00:00Z",
            "status": "finished", "home_team_id": "A", "away_team_id": "X",
            "home_team": "Home A", "away_team": "Away X",
            "home_score": 2, "away_score": 1,
        },
        {
            "match_id": "prior-away", "competition_slug": "league",
            "season": "2026/2027", "kickoff_utc": "2026-08-02T12:00:00Z",
            "status": "finished", "home_team_id": "B", "away_team_id": "D",
            "home_team": "Home B", "away_team": "Away D",
            "home_score": 1, "away_score": 0,
        },
        {
            "match_id": "target", "competition_slug": "league",
            "season": "2026/2027", "kickoff_utc": "2026-08-03T12:00:00Z",
            "status": "finished", "home_team_id": "A", "away_team_id": "D",
            "home_team": "Home A", "away_team": "Away D",
            "home_score": 1, "away_score": 1,
        },
    ])

    result = update(tmp_path)
    assert not any(row.get("engine") == "v2" and row.get("match_id") == "target"
                   for row in result["records"])
    assert result["quality"]["v2_historical_backfill"]["matches_considered"] == 0
    assert result["quality"]["v2_historical_backfill"]["records_added"] == 0


def test_load_final_scores_accepts_extra_time_finished_status(tmp_path):
    matches = tmp_path / "data" / "processed" / "matches"
    _write(matches / "cup.json", [{
        "match_id": "cup-1",
        "status": "after_extra_time",
        "home_score": 3,
        "away_score": 2,
    }])

    assert load_final_scores(tmp_path)["cup-1"]["home_score"] == 3



def test_update_archives_v1_frequencies_threshold_and_newest_first(tmp_path):
    processed = tmp_path / "data" / "processed"
    fixtures = [
        ("o15", "v1", "o15-v1-predictions.json", "over_1_5", 80.0, "candidate", 5, 5),
        ("o25", "v1", "o25-v1-predictions.json", "over_2_5", 70.0, "candidate", 6, 3),
        ("btts", "v1", "btts-v1-predictions.json", "team_to_score", 65.0, "candidate", 7, 5),
    ]
    for offset, (market, engine, filename, market_name, threshold, selection, home_n, away_n) in enumerate(fixtures):
        match_id = f"{market}-v1"
        kickoff = f"2026-12-0{6 + offset}T12:00:00Z"
        _write(processed / filename, {
            "generated_at_utc": f"2026-12-0{6 + offset}T10:00:00Z",
            "matches": {
                match_id: {
                    "match_id": match_id,
                    "competition_slug": "league",
                    "season": "2026/2027",
                    "kickoff_utc": kickoff,
                    "home_team": "Home",
                    "away_team": "Away",
                    "market": market_name,
                    "selection_status": selection,
                    "selection_threshold_pct": threshold,
                    "minimum_matches_per_side": 2,
                    "selection_rule": "both_sides_at_threshold",
                    "selection_reason": "test",
                    "metric_type": "historical_frequency_not_prediction_probability",
                    "historical_frequency": {
                        "home_team_home": {"venue": "home", "over_count": 4, "matches_count": home_n, "frequency_pct": 80.0},
                        "away_team_away": {"venue": "away", "over_count": 4, "matches_count": away_n, "frequency_pct": 80.0},
                        "combined_mean_pct": 80.0,
                    },
                }
            },
        })

    result = update(tmp_path)
    rows = [r for r in result["records"] if r["engine"] == "v1"]
    assert [r["match_id"] for r in rows] == ["o25-v1", "o15-v1"]
    assert not any(r["match_id"] == "btts-v1" for r in result["records"])
    o15 = next(r for r in rows if r["match_id"] == "o15-v1")
    assert o15["forecast"] == "yes"
    assert o15["probability_yes"] is None
    assert o15["historical_frequency"]["home_team_home"]["matches_count"] == 5
    assert o15["historical_frequency"]["away_team_away"]["matches_count"] == 5
    assert o15["historical_frequency"]["combined_mean_pct"] == 80.0
    assert o15["selection_threshold_pct"] == 70
    o25 = next(r for r in rows if r["match_id"] == "o25-v1")
    assert o25["forecast"] == "yes"
    assert o25["selection_threshold_pct"] == 70



def test_update_backfills_legacy_v1_details_only_from_pre_kickoff_source(tmp_path):
    processed = tmp_path / "data" / "processed"
    archive_path = processed / "specialized-engine-history.json"
    old_snapshot = "2026-12-06T07:00:00Z"
    _write(archive_path, {
        "records": [{
            "market": "o15", "engine": "v1", "match_id": "v1-legacy",
            "kickoff_utc": "2026-12-07T20:00:00Z",
            "snapshot_at_utc": old_snapshot,
            "forecast": "yes", "probability_yes": None,
            "snapshot_status": "historical_frequency_filter",
            "historical_frequency": None,
        }]
    })
    _write(processed / "o15-v1-predictions.json", {
        "generated_at_utc": "2026-12-07T07:54:00Z",
        "matches": {
            "v1-legacy": {
                "match_id": "v1-legacy",
                "kickoff_utc": "2026-12-07T20:00:00Z",
                "selection_status": "candidate",
                "selection_threshold_pct": 80,
                "minimum_matches_per_side": 2,
                "selection_rule": "both_sides_at_threshold",
                "historical_frequency": {
                    "home_team_home": {"frequency_pct": 85.0, "matches_count": 4},
                    "away_team_away": {"frequency_pct": 90.0, "matches_count": 5},
                    "combined_mean_pct": 87.5,
                },
            }
        },
    })

    result = update(tmp_path)
    row = next(r for r in result["records"] if r["match_id"] == "v1-legacy")
    assert row["snapshot_at_utc"] == old_snapshot
    assert row["historical_frequency"]["home_team_home"]["matches_count"] == 4
    assert row["historical_frequency"]["away_team_away"]["matches_count"] == 5
    assert row["historical_frequency"]["combined_mean_pct"] == 87.5
    assert row["selection_threshold_pct"] == 70
    assert row["frequency_backfilled_pre_kickoff"] is True


def test_update_does_not_backfill_v1_from_post_kickoff_source(tmp_path):
    processed = tmp_path / "data" / "processed"
    archive_path = processed / "specialized-engine-history.json"
    _write(archive_path, {
        "records": [{
            "market": "o15", "engine": "v1", "match_id": "v1-past",
            "kickoff_utc": "2026-12-06T20:00:00Z",
            "snapshot_at_utc": "2026-12-05T07:00:00Z",
            "forecast": "yes", "probability_yes": None,
            "snapshot_status": "historical_frequency_filter",
        }]
    })
    _write(processed / "o15-v1-predictions.json", {
        "generated_at_utc": "2026-12-07T07:54:00Z",
        "matches": {
            "v1-past": {
                "match_id": "v1-past",
                "kickoff_utc": "2026-12-06T20:00:00Z",
                "selection_status": "candidate",
                "selection_threshold_pct": 80,
                "historical_frequency": {
                    "home_team_home": {"frequency_pct": 85.0, "matches_count": 4},
                    "away_team_away": {"frequency_pct": 90.0, "matches_count": 5},
                    "combined_mean_pct": 87.5,
                },
            }
        },
    })

    result = update(tmp_path)
    row = next(r for r in result["records"] if r["match_id"] == "v1-past")
    assert "historical_frequency" not in row


def test_update_reclassifies_archived_v1_and_v2_decisions_at_current_thresholds(tmp_path):
    processed = tmp_path / "data" / "processed"
    archive_path = processed / "specialized-engine-history.json"
    _write(archive_path, {
        "records": [
            {
                "market": "o15", "engine": "v1", "match_id": "v1-90-65",
                "kickoff_utc": "2026-12-06T12:00:00Z",
                "snapshot_at_utc": "2026-12-05T12:00:00Z",
                "forecast": "no", "probability_yes": None,
                "snapshot_status": "historical_frequency_filter",
                "selection_threshold_pct": 70, "selection_status": "below_threshold",
                "minimum_matches_per_side": 2,
                "historical_frequency": {
                    "home_team_home": {"frequency_pct": 90, "matches_count": 10},
                    "away_team_away": {"frequency_pct": 65, "matches_count": 10},
                    "combined_mean_pct": 77.5,
                },
            },
            {
                "market": "btts", "engine": "v1", "match_id": "btts-v1-65",
                "kickoff_utc": "2026-12-06T12:30:00Z",
                "snapshot_at_utc": "2026-12-05T12:30:00Z",
                "forecast": "neutral", "probability_yes": None,
                "snapshot_status": "historical_frequency_filter",
                "selection_threshold_pct": 70, "selection_status": "neutral",
                "minimum_matches_per_side": 2,
                "historical_frequency": {
                    "home_team_home": {"frequency_pct": 70, "matches_count": 10},
                    "away_team_away": {"frequency_pct": 60, "matches_count": 10},
                    "combined_mean_pct": 65,
                },
            },
            {
                "market": "o15", "engine": "v2", "match_id": "v2-65",
                "kickoff_utc": "2026-12-06T13:00:00Z",
                "snapshot_at_utc": "2026-12-05T13:00:00Z",
                "forecast": "no", "probability_yes": 65.0,
                "snapshot_status": "available", "selection_threshold_pct": 70,
            },
        ]
    })
    _write(processed / "matches" / "league.json", [
        {"match_id": "v1-90-65", "status": "finished", "home_score": 2, "away_score": 0},
        {"match_id": "btts-v1-65", "status": "finished", "home_score": 2, "away_score": 1},
        {"match_id": "v2-65", "status": "finished", "home_score": 2, "away_score": 0},
    ])

    result = update(tmp_path)
    rows = {r["match_id"]: r for r in result["records"]}
    assert rows["v1-90-65"]["forecast"] == "yes"
    assert rows["v1-90-65"]["selection_threshold_pct"] == 70
    assert rows["v1-90-65"]["selection_rule"] == "combined_mean_gte_threshold"
    # BTTS V1 is explicitly frozen: keep its archived verdict and metadata unchanged.
    assert rows["btts-v1-65"]["forecast"] == "neutral"
    assert rows["btts-v1-65"]["selection_threshold_pct"] == 70
    assert rows["btts-v1-65"]["selection_status"] == "neutral"
    assert "selection_rule" not in rows["btts-v1-65"]
    assert rows["v2-65"]["forecast"] == "neutral"
    assert rows["v2-65"]["selection_threshold_pct"] == 70
    assert result["quality"]["o15_reclassified"] == 2


def test_update_removes_retired_v21_records_from_common_archive(tmp_path):
    processed = tmp_path / "data" / "processed"
    archive_path = processed / "specialized-engine-history.json"
    _write(archive_path, {
        "records": [{
            "market": "o15", "engine": "v2_1", "match_id": "retired-v21",
            "kickoff_utc": "2026-12-06T14:00:00Z",
            "snapshot_at_utc": "2026-12-05T14:00:00Z",
            "forecast": "yes", "probability_yes": 64.9,
            "snapshot_status": "available", "selection_threshold_pct": 70,
        }]
    })

    result = update(tmp_path)
    assert not any(r["match_id"] == "retired-v21" for r in result["records"])


def test_update_excludes_retired_v22_and_v23_variants_from_common_archive(tmp_path):
    processed = tmp_path / "data" / "processed"
    fixtures = [
        ("o15", "v2_2", "o15-v2-2-predictions.json", {"team_dynamics_adjustment_points": 2.0, "team_dynamics": {"points": 2.0}}),
        ("o15", "v2_3", "o15-v2-3-predictions.json", {"weather_adjustment_points": 0.0, "weather": {"status": "available", "signals": {"wind_speed_10m": 45}}}),
        ("o25", "v2_2", "o25-v2-2-predictions.json", {"team_dynamics_adjustment_points": -2.0, "team_dynamics": {"points": -2.0}}),
        ("o25", "v2_3", "o25-v2-3-predictions.json", {"weather_adjustment_points": 0.0, "weather": {"status": "available", "signals": {"precipitation": 2.5}}}),
        ("btts", "v2_2", "btts-v2-2-predictions.json", {"team_dynamics_adjustment_points": 4.0, "team_dynamics": {"points": 4.0}}),
        ("btts", "v2_3", "btts-v2-3-predictions.json", {"weather_adjustment_points": 0.0, "weather": {"status": "partial", "signals": {"wind_speed_10m": None}}}),
    ]
    for market, engine, filename, criterion in fixtures:
        mid = f"{market}-{engine}"
        _write(processed / filename, {
            "generated_at_utc": "2026-12-05T12:00:00Z",
            "matches": {mid: {
                "match_id": mid, "competition_slug": "league", "season": "2026/2027",
                "kickoff_utc": "2026-12-06T12:00:00Z", "home_team": "Home", "away_team": "Away",
                "status": "available", "selection": "oui", "probability_yes": 72.0,
                "threshold_pct": 65 if market == "o15" else 70, **criterion,
            }},
        })
    result = update(tmp_path)
    assert not any(row["engine"] in {"v2_2", "v2_3"} for row in result["records"])
    assert result["summary"]["o15"].keys() == {"v1", "v2", "v3hist", "v3adj"}


def test_verdict_preserves_neutral_as_distinct_from_unavailable():
    forecast, probability, state = verdict("v2", {"status": "available", "selection": "NEUTRE", "probability_yes": 52.0})
    assert forecast == "neutral"
    assert probability == 52.0
    assert state == "available"



@pytest.mark.parametrize(
    ("market", "filename"),
    [
        ("o15", "o15-v2-predictions.json"),
        ("o25", "o25-v2-predictions.json"),
        ("btts", "btts-v2-predictions.json"),
    ],
)
def test_update_refreshes_existing_upcoming_v2_snapshot_from_current_source(tmp_path, market, filename):
    threshold = 65 if market == "btts" else 70
    processed = tmp_path / "data" / "processed"
    archive_path = processed / "specialized-engine-history.json"
    now = datetime.now(timezone.utc).replace(microsecond=0)
    kickoff = now + timedelta(days=2)
    generated = now - timedelta(hours=1)
    kickoff_text = kickoff.isoformat().replace("+00:00", "Z")
    generated_text = generated.isoformat().replace("+00:00", "Z")
    _write(archive_path, {
        "records": [{
            "market": market, "engine": "v2", "match_id": "upcoming",
            "competition": "league", "season": "2026/2027",
            "kickoff_utc": kickoff_text,
            "snapshot_at_utc": (generated - timedelta(days=1)).isoformat().replace("+00:00", "Z"),
            "home_team": "Home", "away_team": "Away",
            "forecast": "yes", "probability_yes": 74.91,
            "snapshot_status": "available", "selection_threshold_pct": threshold,
        }]
    })
    _write(processed / filename, {
        "generated_at_utc": generated_text,
        "matches": {
            "upcoming": {
                "match_id": "upcoming",
                "competition_slug": "league",
                "season": "2026/2027",
                "kickoff_utc": kickoff_text,
                "home_team": "Home",
                "away_team": "Away",
                "status": "available",
                "selection": "OUI",
                "probability_yes": 70.45,
                "threshold_pct": threshold,
                "no_threshold_pct": 60,
                "probability_yes_before_rest_adjustment": 66.14,
                "rest_adjustment": {"applied_adjustment_pct": 5},
            }
        },
    })

    result = update(tmp_path)
    row = next(r for r in result["records"] if r["match_id"] == "upcoming")
    assert row["market"] == market
    assert row["probability_yes"] == 70.45
    assert row["forecast"] == "yes"
    assert row["snapshot_at_utc"] == generated_text
    assert row["probability_yes_before_rest_adjustment"] == 66.14
    assert row["rest_adjustment"] == {"applied_adjustment_pct": 5}
    assert row["snapshot_refreshed_pre_kickoff"] is True


@pytest.mark.parametrize(
    ("market", "filename"),
    [
        ("o15", "o15-v2-predictions.json"),
        ("o25", "o25-v2-predictions.json"),
        ("btts", "btts-v2-predictions.json"),
    ],
)
def test_update_does_not_refresh_v2_snapshot_after_kickoff(tmp_path, market, filename):
    processed = tmp_path / "data" / "processed"
    now = datetime.now(timezone.utc).replace(microsecond=0)
    kickoff = now - timedelta(days=1)
    original_snapshot = now - timedelta(days=2)
    generated = now - timedelta(hours=1)
    kickoff_text = kickoff.isoformat().replace("+00:00", "Z")
    original_snapshot_text = original_snapshot.isoformat().replace("+00:00", "Z")
    _write(processed / "specialized-engine-history.json", {
        "records": [{
            "market": market, "engine": "v2", "match_id": "already-played",
            "kickoff_utc": kickoff_text,
            "snapshot_at_utc": original_snapshot_text,
            "forecast": "no", "probability_yes": 38.5,
            "snapshot_status": "available",
        }]
    })
    _write(processed / filename, {
        "generated_at_utc": generated.isoformat().replace("+00:00", "Z"),
        "matches": {
            "already-played": {
                "match_id": "already-played",
                "kickoff_utc": kickoff_text,
                "status": "available",
                "selection": "OUI",
                "probability_yes": 80.0,
            }
        },
    })

    result = update(tmp_path)
    row = next(r for r in result["records"] if r["match_id"] == "already-played")
    assert row["market"] == market
    assert row["probability_yes"] == 38.5
    assert row["forecast"] == "no"
    assert row["snapshot_at_utc"] == original_snapshot_text


def test_o15_v2_archive_uses_source_neutral_zone(tmp_path):
    processed = tmp_path / "data" / "processed"
    rows = {}
    for match_id, probability, selection in (
        ("o15-yes", 70.0, "OUI"),
        ("o15-neutral", 50.0, "NEUTRE"),
        ("o15-no", 39.0, "NON"),
    ):
        rows[match_id] = {
            "match_id": match_id,
            "kickoff_utc": "2026-12-20T12:00:00Z",
            "home_team": "Home",
            "away_team": "Away",
            "status": "available",
            "selection": selection,
            "probability_yes": probability,
            "threshold_pct": 70,
            "no_threshold_pct": 40,
        }
    _write(processed / "o15-v2-predictions.json", {
        "generated_at_utc": "2026-12-16T05:00:00Z",
        "matches": rows,
    })

    result = update(tmp_path)
    verdicts = {row["match_id"]: row["forecast"] for row in result["records"] if row["engine"] == "v2"}
    assert verdicts["o15-yes"] == "yes"
    assert verdicts["o15-neutral"] == "neutral"
    assert verdicts["o15-no"] == "no"

def test_v3_hist_archive_uses_market_specific_thresholds_and_removes_v31(tmp_path):
    processed = tmp_path / "data" / "processed"
    _write(processed / "specialized-engine-history.json", {
        "records": [{
            "market": "o25", "engine": "v3_1", "match_id": "retired-v31",
            "kickoff_utc": "2026-12-20T12:00:00Z",
            "forecast": "yes", "probability_yes": 80.0,
            "snapshot_status": "available",
        }]
    })
    _write(processed / "historical-v3-predictions.json", {
        "generated_at_utc": "2026-12-27T06:00:00Z",
        "matches": {
            "v3-match": {
                "match_id": "v3-match",
                "competition_slug": "league",
                "season": "2026/2027",
                "current_season": True,
                "kickoff_utc": "2026-12-28T12:00:00Z",
                "home_team": "Home",
                "away_team": "Away",
                "status": "available",
                "lambda_home": 1.4,
                "lambda_away": 1.1,
                "markets": {
                    "o15": {"probability_yes": 69.9, "probability_no": 30.1},
                    "o25": {"probability_yes": 70.0, "probability_no": 30.0},
                    "btts": {"probability_yes": 65.0, "probability_no": 35.0},
                },
            },
            "unverified-past": {
                "match_id": "unverified-past",
                "competition_slug": "league",
                "season": "2026/2027",
                "current_season": True,
                "kickoff_utc": "2026-12-20T12:00:00Z",
                "home_team": "Past Home",
                "away_team": "Past Away",
                "status": "available",
                "lambda_home": 1.4,
                "lambda_away": 1.1,
                "markets": {
                    "o15": {"probability_yes": 69.9, "probability_no": 30.1},
                    "o25": {"probability_yes": 70.0, "probability_no": 30.0},
                    "btts": {"probability_yes": 65.0, "probability_no": 35.0},
                },
            }
        },
    })

    result = update(tmp_path)
    rows = {row["market"]: row for row in result["records"] if row["engine"] == "v3hist"}
    assert rows["o15"]["selection_threshold_pct"] == 70.0
    assert rows["o15"]["forecast"] == "neutral"
    assert rows["o25"]["selection_threshold_pct"] == 70.0
    assert rows["o25"]["forecast"] == "yes"
    assert rows["btts"]["selection_threshold_pct"] == 65.0
    assert rows["btts"]["forecast"] == "yes"
    assert "unverified-past" not in {
        row["match_id"] for row in result["records"] if row["engine"] == "v3hist"
    }
    assert not any(row["engine"] == "v3_1" for row in result["records"])
    assert set(result["summary"]["o25"]) == {"v1", "v2", "v3hist", "v3adj"}




def test_update_reclassifies_v2_historical_backfill_at_market_thresholds(tmp_path):
    processed = tmp_path / "data" / "processed"
    archive = {
        "records": [
            {"market": "o15", "engine": "v2", "match_id": "v2-o15",
             "snapshot_stage": "historical_backfill", "snapshot_status": "available",
             "probability_yes": 69.5, "forecast": "no", "selection_threshold_pct": 70},
            {"market": "o25", "engine": "v2", "match_id": "v2-o25",
             "snapshot_stage": "historical_backfill", "snapshot_status": "available",
             "probability_yes": 72.0, "forecast": "yes", "selection_threshold_pct": 70},
            {"market": "btts", "engine": "v2", "match_id": "v2-btts",
             "snapshot_stage": "historical_backfill", "snapshot_status": "available",
             "probability_yes": 66.0, "forecast": "yes", "selection_threshold_pct": 65},
            {"market": "o25", "engine": "v2", "match_id": "prospective",
             "snapshot_stage": "prospective_snapshot", "snapshot_status": "available",
             "probability_yes": 72.0, "forecast": "yes", "selection_threshold_pct": 70},
        ]
    }
    _write(processed / "specialized-engine-history.json", archive)

    result = update(tmp_path)
    rows = {row["match_id"]: row for row in result["records"]}
    assert "v2-o15" not in rows
    assert "v2-o25" not in rows
    assert "v2-btts" not in rows
    assert rows["prospective"]["forecast"] == "yes"
    assert rows["prospective"]["selection_threshold_pct"] == 70
    assert result["quality"]["v2_historical_backfill"]["records_reclassified"] == 0


def test_update_archives_v3_adjusted_and_evaluates_original_forecast(tmp_path):
    processed = tmp_path / "data" / "processed"
    kickoff = "2026-12-29T18:00:00Z"
    generated = "2026-12-29T10:00:00Z"
    markets = {
        "o15": {"status": "available", "probability_yes": 75.0, "selection": "OUI", "threshold_pct": 70.0},
        "o25": {"status": "available", "probability_yes": 35.0, "selection": "NON", "threshold_pct": 70.0},
        "btts": {"status": "available", "probability_yes": 68.0, "selection": "OUI", "threshold_pct": 65.0},
    }
    _write(processed / "v3-predictions.json", {
        "generated_at_utc": generated,
        "engine": "v3_adjusted",
        "matches": {"v3-match": {
            "match_id": "v3-match", "competition_slug": "league",
            "season": "2026/2027", "kickoff_utc": kickoff,
            "home_team": "Home", "away_team": "Away",
            "status": "available", "snapshot_at_utc": generated,
            "markets": markets, "lambda_home": 1.8, "lambda_away": 1.2,
            "adjustment_order": ["rest", "weather"],
        }},
    })
    _write(processed / "matches" / "league.json", [{
        "match_id": "v3-match", "status": "finished",
        "home_score": 2, "away_score": 1,
    }])

    result = update(tmp_path)
    rows = {r["market"]: r for r in result["records"] if r["engine"] == "v3adj"}
    assert set(rows) == {"o15", "o25", "btts"}
    assert rows["o15"]["forecast"] == "yes"
    assert rows["o15"]["probability_yes"] == 75.0
    assert rows["o15"]["actual"]["yes"] is True
    assert rows["o15"]["correct"] is True
    assert rows["o25"]["forecast"] == "no"
    assert rows["o25"]["actual"]["yes"] is True
    assert rows["o25"]["correct"] is False
    assert rows["btts"]["forecast"] == "yes"
    assert rows["btts"]["correct"] is True
    assert rows["o15"]["snapshot_at_utc"] == generated
    assert rows["o15"]["lambda_home"] == 1.8
    assert result["summary"]["o15"]["v3adj"]["evaluated"] == 1


def test_update_does_not_import_v3_adjusted_post_kickoff_snapshot(tmp_path):
    processed = tmp_path / "data" / "processed"
    kickoff = "2026-12-29T12:00:00Z"
    generated = "2026-12-29T13:00:00Z"
    _write(processed / "v3-predictions.json", {
        "generated_at_utc": generated,
        "engine": "v3_adjusted",
        "matches": {"late-v3": {
            "match_id": "late-v3", "kickoff_utc": kickoff,
            "snapshot_at_utc": generated, "status": "available",
            "markets": {
                "o15": {"status": "available", "probability_yes": 80, "selection": "OUI"},
                "o25": {"status": "available", "probability_yes": 50, "selection": "NEUTRE"},
                "btts": {"status": "available", "probability_yes": 65, "selection": "OUI"},
            },
        }},
    })
    result = update(tmp_path)
    assert not any(row["engine"] == "v3adj" for row in result["records"])
