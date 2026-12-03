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


def test_backtest_requires_explicit_finished_evaluation_status(tmp_path):
    payload = {"records": [
        {"match_id": "unknown-status", "kickoff_utc": "2026-01-02T12:00:00Z",
         "snapshot_at_utc": "2026-01-01T12:00:00Z",
         "actual": {"home_score": 2, "away_score": 1},
         "prediction": {"over_1_5": {"status": "yes"}}}
    ]}
    _write(tmp_path / ARCHIVES["v1"], payload)
    _, matches, _ = build_outputs(tmp_path, "2026-01-03T00:00:00Z")
    row = next(r for r in matches["matches"] if r["engine"] == "v1")
    assert row["eligible_for_backtest"] is False
    assert row["exclusion_reason"] == "evaluation_status_not_finished"


def test_duplicate_match_ids_are_excluded_from_backtest(tmp_path):
    record = {
        "match_id": "duplicated", "kickoff_utc": "2026-01-02T12:00:00Z",
        "snapshot_at_utc": "2026-01-01T12:00:00Z",
        "actual": {"home_score": 2, "away_score": 1},
        "evaluation_status": "evaluated",
        "prediction": {"over_1_5": {"status": "yes"}},
    }
    _write(tmp_path / ARCHIVES["v1"], {"records": [record, record.copy()]})
    report, matches, _ = build_outputs(tmp_path, "2026-01-03T00:00:00Z")
    rows = [r for r in matches["matches"] if r["engine"] == "v1"]
    assert len(rows) == 2
    assert all(r["exclusion_reason"] == "duplicate_match_id" for r in rows)
    assert report["metrics_by_engine_market"]["v1:over_1_5:all"]["eligible_predictions"] == 0


def test_probability_metrics_do_not_require_a_categorical_verdict(tmp_path):
    payload = {"records": [
        {"match_id": "prob-only", "kickoff_utc": "2026-01-02T12:00:00Z",
         "snapshot_at_utc": "2026-01-01T12:00:00Z",
         "actual": {"home_score": 2, "away_score": 1}, "evaluation_status": "evaluated",
         "prediction": {"over_1_5": {"probability_yes": 80}}}
    ]}
    _write(tmp_path / ARCHIVES["v2"], payload)
    report, _, markets = build_outputs(tmp_path, "2026-01-03T00:00:00Z")
    metrics = report["metrics_by_engine_market"]["v2:over_1_5:all"]
    assert metrics["eligible_predictions"] == 0
    assert metrics["eligible_match_outcomes"] == 1
    assert metrics["probability_sample"] == 1
    assert metrics["brier_score"] == 0.04
    row = next(r for r in markets["predictions"] if r["engine"] == "v2")
    assert row["forecast_verdict"] is None
    assert row["correct"] is None


def test_probability_rejects_booleans_and_numeric_strings(tmp_path):
    payload = {"records": [
        {"match_id": "bool-prob", "kickoff_utc": "2026-01-02T12:00:00Z",
         "snapshot_at_utc": "2026-01-01T12:00:00Z",
         "actual": {"home_score": 2, "away_score": 1}, "evaluation_status": "evaluated",
         "prediction": {"over_1_5": {"probability_yes": True, "prediction": "OUI"}}},
        {"match_id": "string-prob", "kickoff_utc": "2026-01-02T12:00:00Z",
         "snapshot_at_utc": "2026-01-01T12:00:00Z",
         "actual": {"home_score": 2, "away_score": 1}, "evaluation_status": "evaluated",
         "prediction": {"over_1_5": {"probability_yes": "80", "prediction": "OUI"}}},
    ]}
    _write(tmp_path / ARCHIVES["v2"], payload)
    _, _, markets = build_outputs(tmp_path, "2026-01-03T00:00:00Z")
    rows = [r for r in markets["predictions"] if r["engine"] == "v2" and r["market"] == "over_1_5"]
    assert all(r["forecast_yes_probability_pct"] is None for r in rows)



def test_matched_metrics_compare_engines_on_identical_market_samples(tmp_path):
    base = {
        "match_id": "shared", "kickoff_utc": "2026-01-02T12:00:00Z",
        "snapshot_at_utc": "2026-01-01T12:00:00Z",
        "actual": {"home_score": 2, "away_score": 1},
        "evaluation_status": "evaluated",
    }
    v1 = {**base, "prediction": {m: {"status": "yes"} for m in ("over_1_5", "over_2_5", "btts")}}
    v1_1 = {**base, "engines": {"v1_1": {"snapshot_at_utc": base["snapshot_at_utc"],
        "evaluation_status": "evaluated", "prediction": {
            m: {"status": "yes"} for m in ("over_1_5", "over_2_5", "btts")}}}}
    v2 = {**base, "prediction": {m: {"probability_yes": 80, "prediction": "OUI"}
        for m in ("over_1_5", "over_2_5", "btts")}}
    v3 = {**base, "source_type": "live", "prediction": {
        m: {"probability_yes": 70, "prediction": "OUI"}
        for m in ("over_1_5", "over_2_5", "btts")}}
    _write(tmp_path / ARCHIVES["v1"], {"records": [v1]})
    _write(tmp_path / ARCHIVES["v1_1"], {"matches": [v1_1]})
    _write(tmp_path / ARCHIVES["v2"], {"records": [v2]})
    _write(tmp_path / ARCHIVES["v3"], {"records": [v3]})

    report, _, _ = build_outputs(tmp_path, "2026-01-03T00:00:00Z")
    paired = report["matched_metrics_by_market"]["over_1_5"]
    assert paired["common_outcome_match_count"] == 1
    assert paired["common_verdict_match_count"] == 1
    assert paired["metrics_by_engine_on_common_verdict_sample"]["v1"]["eligible_predictions"] == 1
    assert paired["metrics_by_engine_on_common_verdict_sample"]["v1_1"]["accuracy"] == 1.0
    assert paired["common_probability_match_count_v2_v3"] == 1
    assert paired["probability_metrics_v2_v3_on_common_probability_sample"]["v2"]["probability_sample"] == 1


def test_matched_metrics_exclude_engine_with_missing_market_verdict(tmp_path):
    base = {
        "match_id": "shared", "kickoff_utc": "2026-01-02T12:00:00Z",
        "snapshot_at_utc": "2026-01-01T12:00:00Z",
        "actual": {"home_score": 2, "away_score": 1},
        "evaluation_status": "evaluated",
    }
    _write(tmp_path / ARCHIVES["v1"], {"records": [{**base, "prediction": {
        "over_1_5": {"status": "yes"}}}]})
    _write(tmp_path / ARCHIVES["v1_1"], {"matches": [{**base, "engines": {"v1_1": {
        "snapshot_at_utc": base["snapshot_at_utc"], "evaluation_status": "evaluated",
        "prediction": {"over_1_5": {"status": "yes"}}}}}]})
    _write(tmp_path / ARCHIVES["v2"], {"records": [{**base, "prediction": {
        "over_1_5": {"probability_yes": 80, "prediction": "OUI"}}}]})
    _write(tmp_path / ARCHIVES["v3"], {"records": [{**base, "prediction": {
        "over_1_5": {"probability_yes": 70}}}]})
    report, _, _ = build_outputs(tmp_path, "2026-01-03T00:00:00Z")
    paired = report["matched_metrics_by_market"]["over_1_5"]
    assert paired["common_outcome_match_count"] == 1
    assert paired["common_verdict_match_count"] == 0



def test_segmented_metrics_cover_competition_season_and_month(tmp_path):
    base = {
        "match_id": "shared", "competition": "fr-ligue-1", "competition_slug": "fr-ligue-1",
        "season": "2026/2027", "kickoff_utc": "2026-11-02T12:00:00Z",
        "snapshot_at_utc": "2026-11-01T12:00:00Z",
        "actual": {"home_score": 2, "away_score": 1}, "evaluation_status": "evaluated",
    }
    markets = ("over_1_5", "over_2_5", "btts")
    _write(tmp_path / ARCHIVES["v1"], {"schema_version": 2, "records": [
        {**base, "prediction": {m: {"status": "yes"} for m in markets}}]})
    _write(tmp_path / ARCHIVES["v1_1"], {"schema_version": 1, "matches": [
        {**base, "engines": {"v1_1": {"snapshot_at_utc": base["snapshot_at_utc"],
          "evaluation_status": "evaluated", "prediction": {m: {"status": "yes"} for m in markets}}}}]})
    _write(tmp_path / ARCHIVES["v2"], {"schema_version": 4, "engine": "V2",
        "model": "poisson-test", "calibration_status": "not_calibrated", "records": [
        {**base, "prediction": {m: {"probability_yes": 80, "prediction": "OUI"} for m in markets}}]})
    _write(tmp_path / ARCHIVES["v3"], {"schema_version": 3, "engine": "V3",
        "model": "v3-test", "records": [
        {**base, "source_type": "live", "prediction": {
            m: {"probability_yes": 60, "prediction": "OUI"} for m in markets}}]})

    report, _, _ = build_outputs(tmp_path, "2026-11-03T00:00:00Z")
    segments = report["segmented_metrics"]
    assert segments["by_competition"]["fr-ligue-1"]["v1"]["over_1_5"]["eligible_predictions"] == 1
    assert segments["by_season"]["2026/2027"]["v1_1"]["over_2_5"]["accuracy"] == 1.0
    assert segments["by_month"]["2026-11"]["v2"]["btts"]["eligible_predictions"] == 1
    assert segments["paired_by_competition"]["fr-ligue-1"]["over_1_5"]["common_match_count"] == 1
    assert report["confidence_reliability_by_band"]["v2"]["over_1_5"]["80-89"]["sample_count"] == 1
    assert report["confidence_reliability_by_band"]["v3"]["over_1_5"]["60-69"]["sample_count"] == 1
    assert report["engine_versions"]["v2"]["engine_metadata"]["model"] == "poisson-test"
    assert report["engine_versions"]["v2"]["version_tracking"] == "archive_metadata_only"


def test_confidence_bands_never_synthesize_v1_probabilities(tmp_path):
    base = {
        "match_id": "shared", "competition": "league", "season": "2026",
        "kickoff_utc": "2026-01-02T12:00:00Z",
        "snapshot_at_utc": "2026-01-01T12:00:00Z",
        "actual": {"home_score": 1, "away_score": 1}, "evaluation_status": "evaluated",
    }
    _write(tmp_path / ARCHIVES["v1"], {"records": [{**base, "prediction": {
        "over_1_5": {"status": "yes", "threshold": 85}}}]})
    _write(tmp_path / ARCHIVES["v1_1"], {"matches": [{**base, "engines": {"v1_1": {
        "snapshot_at_utc": base["snapshot_at_utc"], "evaluation_status": "evaluated",
        "prediction": {"over_1_5": {"status": "yes", "threshold": 85}}}}}]})
    _write(tmp_path / ARCHIVES["v2"], {"records": [{**base, "prediction": {
        "over_1_5": {"probability_yes": 75, "prediction": "OUI"}}}]})
    _write(tmp_path / ARCHIVES["v3"], {"records": [{**base, "prediction": {
        "over_1_5": {"probability_yes": 65, "prediction": "OUI"}}}]})
    report, _, _ = build_outputs(tmp_path, "2026-01-03T00:00:00Z")
    assert set(report["confidence_reliability_by_band"]) == {"v2", "v3"}
    assert report["confidence_reliability_by_band"]["v2"]["over_1_5"]["70-79"]["sample_count"] == 1
    assert report["confidence_reliability_by_band"]["v3"]["over_1_5"]["60-69"]["sample_count"] == 1
