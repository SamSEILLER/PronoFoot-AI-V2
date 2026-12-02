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


def test_prediction_status_marks_partial_and_unavailable():
    one_market = {"over_1_5": {"probability_yes": 70, "probability_no": 30}}
    assert _prediction_status(one_market, "v2") == "partial"
    assert _prediction_status({}, "v3") == "unavailable"
