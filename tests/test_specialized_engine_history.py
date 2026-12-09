import json

from pronofoot.specialized_engine_history import load_final_scores, update, verdict


def _write(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_update_adds_final_score_and_refreshes_corrected_score(tmp_path):
    processed = tmp_path / "data" / "processed"
    match_id = "match-123"
    prediction = {
        "generated_at_utc": "2026-12-05T12:00:00Z",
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
        ("o25", "v1", "o25-v1-predictions.json", "over_2_5", 75.0, "below_threshold", 6, 3),
        ("btts", "v1", "btts-v1-predictions.json", "team_to_score", 70.0, "candidate", 7, 5),
    ]
    for offset, (market, engine, filename, market_name, threshold, selection, home_n, away_n) in enumerate(fixtures):
        match_id = f"{market}-v1"
        kickoff = f"2026-12-0{6 + offset}T12:00:00Z"
        _write(processed / filename, {
            "generated_at_utc": f"2026-12-0{5 + offset}T10:00:00Z",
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
    assert [r["match_id"] for r in rows] == ["btts-v1", "o25-v1", "o15-v1"]
    o15 = next(r for r in rows if r["match_id"] == "o15-v1")
    assert o15["forecast"] == "yes"
    assert o15["probability_yes"] is None
    assert o15["historical_frequency"]["home_team_home"]["matches_count"] == 5
    assert o15["historical_frequency"]["away_team_away"]["matches_count"] == 5
    assert o15["historical_frequency"]["combined_mean_pct"] == 80.0
    assert o15["selection_threshold_pct"] == 80.0
    o25 = next(r for r in rows if r["match_id"] == "o25-v1")
    assert o25["forecast"] == "no"
    assert o25["selection_threshold_pct"] == 75.0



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
    assert row["selection_threshold_pct"] == 80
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


def test_update_reclassifies_archived_o15_decisions_at_current_thresholds(tmp_path):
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
                "market": "o15", "engine": "v2", "match_id": "v2-65",
                "kickoff_utc": "2026-12-06T13:00:00Z",
                "snapshot_at_utc": "2026-12-05T13:00:00Z",
                "forecast": "no", "probability_yes": 65.0,
                "snapshot_status": "available", "selection_threshold_pct": 70,
            },
            {
                "market": "o15", "engine": "v2_1", "match_id": "v2-1-649",
                "kickoff_utc": "2026-12-06T14:00:00Z",
                "snapshot_at_utc": "2026-12-05T14:00:00Z",
                "forecast": "yes", "probability_yes": 64.9,
                "snapshot_status": "available", "selection_threshold_pct": 70,
            },
        ]
    })
    _write(processed / "matches" / "league.json", [
        {"match_id": "v1-90-65", "status": "finished", "home_score": 2, "away_score": 0},
        {"match_id": "v2-65", "status": "finished", "home_score": 2, "away_score": 0},
        {"match_id": "v2-1-649", "status": "finished", "home_score": 1, "away_score": 0},
    ])

    result = update(tmp_path)
    rows = {r["match_id"]: r for r in result["records"]}
    assert rows["v1-90-65"]["forecast"] == "yes"
    assert rows["v1-90-65"]["selection_threshold_pct"] == 80
    assert rows["v1-90-65"]["selection_rule"] == "one_side_at_least_90_other_at_least_65"
    assert rows["v2-65"]["forecast"] == "yes"
    assert rows["v2-65"]["selection_threshold_pct"] == 65
    assert rows["v2-1-649"]["forecast"] == "no"
    assert rows["v2-1-649"]["selection_threshold_pct"] == 65
    assert result["quality"]["o15_reclassified"] == 3


def test_update_archives_o15_v21_adjustment_breakdown_and_marks_legacy(tmp_path):
    processed = tmp_path / "data" / "processed"
    _write(processed / "o15-v2-1-predictions.json", {
        "generated_at_utc": "2026-12-05T12:00:00Z",
        "matches": {
            "o15-v21-dynamic": {
                "match_id": "o15-v21-dynamic",
                "kickoff_utc": "2026-12-06T12:00:00Z",
                "home_team": "Home",
                "away_team": "Away",
                "status": "available",
                "selection": "oui",
                "probability_yes": 71.5,
                "base_probability_yes": 68.5,
                "fatigue_adjustment_points": -1.0,
                "team_dynamics_adjustment_points": 4.0,
                "team_dynamics": {
                    "status": "available",
                    "points": 4.0,
                    "teams": {
                        "home": {
                            "status": "ok",
                            "offense": {"diagnostic": "favorable", "points": 2.0, "applied": True},
                            "defense": {"diagnostic": "neutre", "points": 0.0, "applied": True},
                        },
                        "away": {
                            "status": "ok",
                            "offense": {"diagnostic": "défavorable", "points": -2.0, "applied": True},
                            "defense": {"diagnostic": "favorable", "points": 2.0, "applied": True},
                        },
                    },
                },
            }
        },
    })
    _write(processed / "specialized-engine-history.json", {
        "records": [{
            "market": "o15", "engine": "v2_1", "match_id": "o15-v21-legacy",
            "kickoff_utc": "2026-12-06T11:00:00Z",
            "snapshot_at_utc": "2026-12-05T11:00:00Z",
            "forecast": "yes", "probability_yes": 70.0,
            "snapshot_status": "available",
        }]
    })

    result = update(tmp_path)
    rows = {r["match_id"]: r for r in result["records"]}
    current = rows["o15-v21-dynamic"]
    assert current["base_probability_yes"] == 68.5
    assert current["fatigue_adjustment_points"] == -1.0
    assert current["team_dynamics_adjustment_points"] == 4.0
    assert current["team_dynamics"]["teams"]["home"]["offense"]["diagnostic"] == "favorable"
    assert current["adjustment_snapshot_version"] == "rest_fatigue_plus_team_dynamics_v1"
    assert rows["o15-v21-legacy"]["probability_yes"] == 70.0
    assert rows["o15-v21-legacy"]["adjustment_snapshot_version"] == "legacy_without_team_dynamics"


def test_update_archives_all_new_market_variants_and_criterion_payloads(tmp_path):
    processed = tmp_path / "data" / "processed"
    fixtures = [
        ("o15", "v2_2", "o15-v2-2-predictions.json", {"team_dynamics_adjustment_points": 2.0, "team_dynamics": {"points": 2.0}}),
        ("o15", "v2_3", "o15-v3-3-predictions.json", {"weather_adjustment_points": 0.0, "weather": {"status": "available", "signals": {"wind_speed_10m": 45}}}),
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
    rows = {(row["market"], row["engine"]): row for row in result["records"]}
    assert len(rows) == 6
    for market, engine, _, criterion in fixtures:
        row = rows[(market, engine)]
        for field, value in criterion.items():
            assert row[field] == value
        assert row["forecast"] == "yes"
        assert row["actual"] is None


def test_verdict_preserves_neutral_as_distinct_from_unavailable():
    forecast, probability, state = verdict("v2", {"status": "available", "selection": "NEUTRE", "probability_yes": 52.0})
    assert forecast == "neutral"
    assert probability == 52.0
    assert state == "available"
