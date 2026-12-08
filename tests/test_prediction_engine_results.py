import json

from pronofoot.prediction_engine_results import _historical_records, _prediction_status


def test_historical_engine_statuses_are_normalized(tmp_path):
    processed = tmp_path / "data/processed"
    processed.mkdir(parents=True)
    v1 = {"over_1_5": {"home_frequency": {"matches": 5, "percentage": 80}, "away_frequency": {"matches": 5, "percentage": 70}},
          "over_2_5": {"home_frequency": {"matches": 5, "percentage": 60}, "away_frequency": {"matches": 5, "percentage": 70}},
          "btts": {"home_frequency": {"matches": 5, "percentage": 50}, "away_frequency": {"matches": 5, "percentage": 60}}}
    probabilities = {key: {"probability_yes": 65.0, "probability_no": 35.0, "prediction": "NON",
                                "threshold": 65 if key == "over_1_5" else 70}
                     for key in ("over_1_5", "over_2_5", "btts")}
    for filename, prediction in (("prediction-history.json", v1),
                                 ("prediction-history-v2-poisson.json", probabilities),
                                 ("prediction-history-v3-poisson.json", probabilities)):
        record = {"match_id": "match-1", "kickoff_utc": "2026-01-01T12:00:00Z",
                  "home_team": "Home", "away_team": "Away", "prediction": prediction,
                  "evaluation_status": "pending", "snapshot_at_utc": "2025-12-31T12:00:00Z",
                  "thresholds": {"over_1_5": 65, "over_2_5": 70, "btts": 70}}
        (processed / filename).write_text(json.dumps({"records": [record]}), encoding="utf-8")
    engines = _historical_records(tmp_path)["match-1"]["engines"]
    assert engines["v1"]["calculation_status"] == "available"
    assert engines["v2"]["calculation_status"] == "available"
    assert engines["v2"]["thresholds"] == {"over_1_5": 65, "over_2_5": 70, "btts": 70}
    assert engines["v2"]["prediction"]["over_1_5"]["threshold"] == 65
    assert engines["v3"]["calculation_status"] == "available"
    assert engines["v3"]["prediction"] == probabilities
    assert engines["v3"]["team_diagnostics"] is None


def test_prediction_status_marks_partial_and_unavailable():
    one_market = {"over_1_5": {"probability_yes": 70, "probability_no": 30}}
    assert _prediction_status(one_market, "v2") == "partial"
    assert _prediction_status({}, "v3") == "unavailable"


def test_historical_v3_team_diagnostics_are_exposed_from_archived_context(tmp_path):
    processed = tmp_path / "data/processed"
    processed.mkdir(parents=True)
    diagnostics = [
        {"status": "ok", "offense": "neutre", "defense": "favorable"},
        {"status": "ok", "offense": "défavorable", "defense": "neutre"},
    ]
    record = {
        "match_id": "match-v3",
        "kickoff_utc": "2026-01-01T12:00:00Z",
        "home_team": "Home",
        "away_team": "Away",
        "prediction": {},
        "context_adjustments": {
            market: {"team_diagnostics": diagnostics}
            for market in ("over_1_5", "over_2_5", "btts")
        },
    }
    (processed / "prediction-history-v3-poisson.json").write_text(
        json.dumps({"records": [record]}), encoding="utf-8"
    )
    result = _historical_records(tmp_path, {"match-v3": {"teams": diagnostics}})["match-v3"]["engines"]["v3"]
    assert result["team_diagnostics"] == diagnostics


def test_historical_v3_diagnostics_come_from_independent_feed(tmp_path):
    processed = tmp_path / "data/processed"
    processed.mkdir(parents=True)
    probabilities = {key: {"probability_yes": 65.0, "probability_no": 35.0, "prediction": "NON"}
                     for key in ("over_1_5", "over_2_5", "btts")}
    record = {
        "match_id": "match-feed", "kickoff_utc": "2026-01-01T12:00:00Z",
        "home_team": "Home", "away_team": "Away", "prediction": probabilities,
        "context_adjustments": {},
    }
    (processed / "prediction-history-v3-poisson.json").write_text(
        json.dumps({"records": [record]}), encoding="utf-8"
    )
    feed = {
        "match-feed": {
            "teams": [
                {"status": "ok", "offense": "favorable", "defense": "neutre"},
                {"status": "ok", "offense": "neutre", "defense": "favorable"},
            ]
        }
    }
    engines = _historical_records(tmp_path, feed)["match-feed"]["engines"]
    assert engines["v3"]["team_diagnostics"] == feed["match-feed"]["teams"]



def test_build_results_backfills_v1_for_finished_archived_matches(tmp_path):
    from datetime import UTC, datetime
    from pronofoot.prediction_engine_results import build_results

    processed = tmp_path / "data/processed"
    matches_dir = processed / "matches"
    matches_dir.mkdir(parents=True)
    rows = [
        {"match_id": "old-1", "competition_slug": "league", "season": "2025/2026",
         "kickoff_utc": "2026-01-01T12:00:00Z", "home_team": "Home", "home_team_id": "h",
         "away_team": "Away", "away_team_id": "a", "home_score": 2, "away_score": 1,
         "status": "finished"},
        {"match_id": "prior-1", "competition_slug": "league", "season": "2025/2026",
         "kickoff_utc": "2025-12-20T12:00:00Z", "home_team": "Home", "home_team_id": "h",
         "away_team": "Other", "away_team_id": "o", "home_score": 1, "away_score": 0,
         "status": "finished"},
        {"match_id": "prior-2", "competition_slug": "league", "season": "2025/2026",
         "kickoff_utc": "2025-12-21T12:00:00Z", "home_team": "Other", "home_team_id": "o",
         "away_team": "Away", "away_team_id": "a", "home_score": 0, "away_score": 2,
         "status": "finished"},
    ]
    (matches_dir / "league.json").write_text(json.dumps(rows), encoding="utf-8")
    for filename in ("goal-predictions.json", "over-under-v2-predictions.json",
                     "prediction-history.json", "prediction-history-v2-poisson.json",
                     "prediction-history-v3-poisson.json"):
        (processed / filename).write_text(json.dumps({"matches": {}, "records": []}), encoding="utf-8")
    # Only old-1 exists in the prediction archive; prior-* are V1 context only.
    archived_v2 = {"match_id": "old-1", "competition": "league", "season": "2025/2026",
                    "kickoff_utc": "2026-01-01T12:00:00Z", "home_team": "Home", "away_team": "Away",
                    "historical": True, "actual": {"home_score": 2, "away_score": 1}, "prediction": {}}
    (processed / "prediction-history-v2-poisson.json").write_text(
        json.dumps({"records": [archived_v2]}), encoding="utf-8"
    )
    result = build_results(tmp_path, now=datetime(2026, 1, 2, tzinfo=UTC))
    archived = next(item for item in result["matches"] if item["match_id"] == "old-1")
    assert archived["historical"] is True
    assert archived["actual"] == {"home_score": 2, "away_score": 1}
    assert archived["engines"]["v1"]["source"].endswith("reconstructed_at_kickoff")
    assert result["archive_v1_backfilled"] == 1
    assert [item["match_id"] for item in result["matches"]] == ["old-1"]
