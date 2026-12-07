import json

from pronofoot.specialized_engine_history import load_final_scores, update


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
        ("o15", "v1", "o15-v1-predictions.json", "over_1_5", 80.0, "candidate", 5, 4),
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
                        "away_team_away": {"venue": "away", "over_count": 3, "matches_count": away_n, "frequency_pct": 60.0},
                        "combined_mean_pct": 70.0,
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
    assert o15["historical_frequency"]["away_team_away"]["matches_count"] == 4
    assert o15["historical_frequency"]["combined_mean_pct"] == 70.0
    assert o15["selection_threshold_pct"] == 80.0
    o25 = next(r for r in rows if r["match_id"] == "o25-v1")
    assert o25["forecast"] == "no"
    assert o25["selection_threshold_pct"] == 75.0
