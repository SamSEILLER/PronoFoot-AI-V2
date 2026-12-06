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
