from __future__ import annotations

import json

from pronofoot.backtest_lab import ARCHIVES, build_outputs, audit_archive


def _write(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_audit_excludes_snapshot_at_or_after_kickoff(tmp_path):
    payload = {"records": [
        {"match_id": "before", "kickoff_utc": "2026-01-02T12:00:00Z",
         "snapshot_at_utc": "2026-01-01T12:00:00Z",
         "actual": {"home_score": 2, "away_score": 1}, "evaluation_status": "evaluated",
         "prediction": {"over_1_5": {"status": "yes"}}},
        {"match_id": "late", "kickoff_utc": "2026-01-02T12:00:00Z",
         "snapshot_at_utc": "2026-01-02T12:00:00Z",
         "actual": {"home_score": 2, "away_score": 1}, "evaluation_status": "evaluated",
         "prediction": {"over_1_5": {"status": "yes"}}},
    ]}
    path = _write(tmp_path / "v1.json", payload)
    result = audit_archive(path, "v1")
    assert result["records"] == 2
    assert result["counters"]["snapshot_not_before_kickoff"] == 1
    assert result["eligible_match_records"] == 1


def test_v1_1_future_records_without_snapshot_are_not_counted_as_bad_historical_data(tmp_path):
    payload = {"matches": [
        {"match_id": "old", "historical": True, "kickoff_utc": "2026-01-02T12:00:00Z",
         "actual": {"home_score": 1, "away_score": 1},
         "engines": {"v1_1": {"snapshot_at_utc": "2026-01-01T12:00:00Z",
           "evaluation_status": "evaluated",
           "prediction": {"over_1_5": {"status": "yes", "threshold": 85}}}}},
        {"match_id": "future", "historical": False, "kickoff_utc": "2026-01-04T12:00:00Z",
         "actual": None,
         "engines": {"v1_1": {"snapshot_at_utc": None, "evaluation_status": "pending",
           "prediction": {"over_1_5": {"status": "no", "threshold": 85}}}}},
    ]}
    path = _write(tmp_path / "v1_1.json", payload)
    result = audit_archive(path, "v1_1")
    assert result["records"] == 2
    assert result["eligible_match_records"] == 1
    assert result["counters"]["non_historical_or_future_record"] == 1


def test_normalized_market_rows_and_probability_metrics(tmp_path):
    payload = {"records": [
        {"match_id": "m1", "competition_slug": "league", "season": "2025",
         "kickoff_utc": "2026-01-02T12:00:00Z", "snapshot_at_utc": "2026-01-01T12:00:00Z",
         "actual": {"home_score": 2, "away_score": 1}, "evaluation_status": "evaluated",
         "prediction": {
           "over_1_5": {"probability_yes": 80, "prediction": "OUI"},
           "over_2_5": {"probability_yes": 60, "prediction": "NON"},
           "btts": {"probability_yes": 55, "prediction": "OUI"}}}
    ]}
    _write(tmp_path / ARCHIVES["v2"], payload)
    report, matches, markets = build_outputs(tmp_path, "2026-01-03T00:00:00Z")
    v2_over15 = report["metrics_by_engine_market"]["v2:over_1_5:all"]
    assert v2_over15["eligible_predictions"] == 1
    assert v2_over15["accuracy"] == 1.0
    assert v2_over15["brier_score"] == 0.04
    assert len(matches["matches"]) == 1
    assert len(markets["predictions"]) == 3


def test_v1_and_v1_1_do_not_receive_fake_probabilities(tmp_path):
    payload = {"records": [
        {"match_id": "m1", "kickoff_utc": "2026-01-02T12:00:00Z",
         "snapshot_at_utc": "2026-01-01T12:00:00Z",
         "actual": {"home_score": 1, "away_score": 1}, "evaluation_status": "evaluated",
         "prediction": {"over_1_5": {"status": "yes", "threshold": 70}}}
    ]}
    _write(tmp_path / ARCHIVES["v1"], payload)
    report, _, markets = build_outputs(tmp_path, "2026-01-03T00:00:00Z")
    row = next(r for r in markets["predictions"] if r["engine"] == "v1")
    assert row["forecast_yes_probability_pct"] is None
    assert report["metrics_by_engine_market"]["v1:over_1_5:all"]["probability_sample"] == 0


def test_missing_archives_are_reported_without_crashing(tmp_path):
    report, matches, markets = build_outputs(tmp_path, "2026-01-01T00:00:00Z")
    assert report["read_only"] is True
    assert set(report["archives"]) == {"v1", "v1_1", "v2", "v3"}
    assert all(not item["readable"] for item in report["archives"].values())
    assert matches["matches"] == []
    assert markets["predictions"] == []
