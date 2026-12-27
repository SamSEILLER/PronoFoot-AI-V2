import json

from pronofoot.prediction_engine_results import _historical_records, _prediction_status


def test_historical_engine_statuses_are_normalized(tmp_path):
    processed = tmp_path / 'data/processed'
    processed.mkdir(parents=True)
    v1 = {'over_1_5': {'home_frequency': {'matches': 5, 'percentage': 80}, 'away_frequency': {'matches': 5, 'percentage': 70}}, 'over_2_5': {'home_frequency': {'matches': 5, 'percentage': 60}, 'away_frequency': {'matches': 5, 'percentage': 70}}, 'btts': {'home_frequency': {'matches': 5, 'percentage': 50}, 'away_frequency': {'matches': 5, 'percentage': 60}}}
    record = {'match_id': 'match-1', 'kickoff_utc': '2026-01-01T12:00:00Z', 'home_team': 'Home', 'away_team': 'Away', 'prediction': v1, 'evaluation_status': 'pending', 'snapshot_at_utc': '2025-12-31T12:00:00Z'}
    (processed / 'prediction-history.json').write_text(json.dumps({'records': [record]}), encoding='utf-8')
    rows = []
    for market, name, probability in [('o15', 'over_1_5', 75.0), ('o25', 'over_2_5', 55.0), ('btts', 'btts', 60.0)]:
        rows.append({'market': market, 'engine': 'v2', 'match_id': 'match-1', 'kickoff_utc': '2026-01-01T12:00:00Z', 'snapshot_at_utc': '2025-12-31T12:00:00Z', 'home_team': 'Home', 'away_team': 'Away', 'forecast': 'yes', 'probability_yes': probability, 'selection_threshold_pct': 65, 'snapshot_status': 'available'})
    (processed / 'specialized-engine-history.json').write_text(json.dumps({'records': rows}), encoding='utf-8')
    engines = _historical_records(tmp_path)['match-1']['engines']
    assert engines['v1']['calculation_status'] == 'available'
    assert engines['v1']['prediction']['over_1_5']['threshold'] == 70
    assert engines['v1']['prediction']['over_2_5']['threshold'] == 70
    assert engines['v1']['prediction']['btts']['threshold'] == 75
    assert engines['v2']['calculation_status'] == 'available'
    assert engines['v2']['prediction']['over_1_5']['threshold'] == 65
    assert engines['v2']['prediction']['over_1_5']['probability_yes'] == 75.0

def test_prediction_status_marks_partial_and_unavailable():
    one_market = {"over_1_5": {"probability_yes": 70, "probability_no": 30}}
    assert _prediction_status(one_market, "v2") == "partial"
    assert _prediction_status({}, "v2") == "unavailable"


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
        {"match_id": "previous-season", "competition_slug": "league", "season": "2024/2025",
         "kickoff_utc": "2025-01-10T12:00:00Z", "home_team": "Home", "home_team_id": "h",
         "away_team": "Away", "away_team_id": "a", "home_score": 1, "away_score": 1,
         "status": "finished"},
    ]
    (matches_dir / "league.json").write_text(json.dumps(rows), encoding="utf-8")
    for filename in ("goal-predictions.json", "over-under-v2-predictions.json",
                     "prediction-history.json", "specialized-engine-history.json"):
        (processed / filename).write_text(json.dumps({"matches": {}, "records": []}), encoding="utf-8")
    # Only old-1 exists in the prediction archive; all three are in the active season.
    archived_v2 = {"market": "o15", "engine": "v2", "match_id": "old-1", "competition": "league",
                    "season": "2025/2026", "kickoff_utc": "2026-01-01T12:00:00Z",
                    "home_team": "Home", "away_team": "Away", "forecast": "yes",
                    "probability_yes": 80.0, "selection_threshold_pct": 65,
                    "actual": {"home_score": 2, "away_score": 1, "yes": True}}
    (processed / "specialized-engine-history.json").write_text(
        json.dumps({"records": [archived_v2]}), encoding="utf-8"
    )
    result = build_results(tmp_path, now=datetime(2026, 1, 2, tzinfo=UTC))
    archived = next(item for item in result["matches"] if item["match_id"] == "old-1")
    assert archived["historical"] is True
    assert archived["actual"] == {"home_score": 2, "away_score": 1}
    assert archived["engines"]["v1"]["source"].endswith("reconstructed_at_kickoff")
    assert archived["engines"]["v1"]["prediction"]["over_1_5"]["threshold"] == 70
    assert archived["engines"]["v1"]["prediction"]["over_2_5"]["threshold"] == 70
    assert archived["engines"]["v1"]["prediction"]["btts"]["threshold"] == 75
    assert result["engines"]["v1"]["thresholds"] == {"over_1_5": 70, "over_2_5": 70, "btts": 75}
    assert result["archive_v1_backfilled"] == 3
    assert {item["match_id"] for item in result["matches"]} == {"old-1", "prior-1", "prior-2"}
    assert all(item["current_season"] is True for item in result["matches"])
    assert "previous-season" not in {item["match_id"] for item in result["matches"]}



def test_build_results_refreshes_future_v2_from_three_source_files(tmp_path):
    from datetime import UTC, datetime
    from pronofoot.prediction_engine_results import build_results

    processed = tmp_path / "data/processed"
    processed.mkdir(parents=True)
    (processed / "goal-predictions.json").write_text(json.dumps({"matches": {}}), encoding="utf-8")
    (processed / "prediction-history.json").write_text(json.dumps({"records": []}), encoding="utf-8")
    stale = []
    for market, probability in (("o15", 74.91), ("o25", 50.34), ("btts", 49.36)):
        stale.append({
            "market": market, "engine": "v2", "match_id": "future-1",
            "competition": "league", "season": "2026/2027",
            "kickoff_utc": "2026-12-20T12:00:00Z",
            "snapshot_at_utc": "2026-12-10T12:00:00Z",
            "home_team": "Home", "away_team": "Away",
            "forecast": "yes", "probability_yes": probability,
            "snapshot_status": "available",
        })
    (processed / "specialized-engine-history.json").write_text(
        json.dumps({"records": stale}), encoding="utf-8"
    )

    current = {"o15": 69.45, "o25": 41.49, "btts": 48.12}
    choices = {"o15": "OUI", "o25": "NEUTRE", "btts": "NEUTRE"}
    filenames = {"o15": "o15-v2-predictions.json", "o25": "o25-v2-predictions.json",
                 "btts": "btts-v2-predictions.json"}
    for market, filename in filenames.items():
        item = {
            "match_id": "future-1", "competition_slug": "league",
            "season": "2026/2027", "kickoff_utc": "2026-12-20T12:00:00Z",
            "home_team": "Home", "away_team": "Away", "status": "available",
            "selection": choices[market], "probability_yes": current[market],
            "probability_no": round(100 - current[market], 2), "threshold_pct": 70,
        }
        (processed / filename).write_text(json.dumps({
            "generated_at_utc": "2026-12-16T05:00:00Z", "matches": {"future-1": item}
        }), encoding="utf-8")

    result = build_results(tmp_path, now=datetime(2026, 12, 16, 6, tzinfo=UTC))
    record = next(item for item in result["matches"] if item["match_id"] == "future-1")
    prediction = record["engines"]["v2"]["prediction"]
    assert prediction["over_1_5"]["probability_yes"] == 69.45
    assert prediction["over_2_5"]["probability_yes"] == 41.49
    assert prediction["btts"]["probability_yes"] == 48.12
    assert prediction["over_2_5"]["prediction"] == "NEUTRE"
    assert record["engines"]["v2"]["calculation_status"] == "available"
