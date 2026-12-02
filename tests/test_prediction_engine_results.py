import json

from pronofoot.prediction_engine_results import _historical_records, _prediction_status


def test_historical_engine_statuses_are_normalized(tmp_path):
    processed = tmp_path / "data/processed"
    processed.mkdir(parents=True)
    v1 = {"over_1_5": {"home_frequency": {"matches": 5, "percentage": 80}, "away_frequency": {"matches": 5, "percentage": 70}},
          "over_2_5": {"home_frequency": {"matches": 5, "percentage": 60}, "away_frequency": {"matches": 5, "percentage": 70}},
          "btts": {"home_frequency": {"matches": 5, "percentage": 50}, "away_frequency": {"matches": 5, "percentage": 60}}}
    probabilities = {key: {"probability_yes": 65.0, "probability_no": 35.0, "prediction": "NON"}
                     for key in ("over_1_5", "over_2_5", "btts")}
    for filename, prediction in (("prediction-history.json", v1),
                                 ("prediction-history-v2-poisson.json", probabilities),
                                 ("prediction-history-v3-poisson.json", probabilities)):
        record = {"match_id": "match-1", "kickoff_utc": "2026-01-01T12:00:00Z",
                  "home_team": "Home", "away_team": "Away", "prediction": prediction,
                  "evaluation_status": "pending", "snapshot_at_utc": "2025-12-31T12:00:00Z"}
        (processed / filename).write_text(json.dumps({"records": [record]}), encoding="utf-8")
    engines = _historical_records(tmp_path)["match-1"]["engines"]
    assert engines["v1"]["calculation_status"] == "available"
    assert engines["v2"]["calculation_status"] == "available"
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
