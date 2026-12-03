from __future__ import annotations

import json

from pronofoot.backtest_lab import audit_archive, build_audit


def test_audit_counts_snapshots_and_flags_post_kickoff(tmp_path):
    payload = {"schema_version": 2, "records": [
        {"match_id": "1", "kickoff_utc": "2026-01-02T12:00:00Z",
         "snapshot_at_utc": "2026-01-01T12:00:00Z",
         "actual": {"home_score": 2, "away_score": 1},
         "evaluation_status": "evaluated",
         "prediction": {"over_1_5": {}, "over_2_5": {}, "btts": {}}},
        {"match_id": "2", "kickoff_utc": "2026-01-02T12:00:00Z",
         "snapshot_at_utc": "2026-01-02T12:00:00Z",
         "actual": {"home_score": None, "away_score": None},
         "evaluation_status": "pending", "prediction": {}},
    ]}
    path = tmp_path / "v1.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    result = audit_archive(path, "v1")
    assert result["records"] == 2
    assert result["counters"]["snapshot_not_before_kickoff"] == 1
    assert result["counters"]["valid_final_score"] == 1
    assert result["counters"]["evaluation_status_pending"] == 1


def test_v1_1_reads_wrapped_engine_feed(tmp_path):
    payload = {"matches": [{"match_id": "m1", "kickoff_utc": "2026-01-02T12:00:00Z",
        "actual": {"home_score": 1, "away_score": 1},
        "engines": {"v1_1": {"snapshot_at_utc": "2026-01-01T12:00:00Z",
            "prediction": {"over_1_5": {"threshold": 85}}}}}]}
    path = tmp_path / "v1_1.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    result = audit_archive(path, "v1_1")
    assert result["records"] == 1
    assert result["markets"]["over_1_5"]["present"] == 1
    assert result["markets"]["over_2_5"]["missing"] == 1


def test_build_audit_is_read_only_and_reports_missing_archives(tmp_path):
    report = build_audit(tmp_path, "2026-01-01T00:00:00Z")
    assert report["read_only"] is True
    assert set(report["archives"]) == {"v1", "v1_1", "v2", "v3"}
    assert all(not item["readable"] for item in report["archives"].values())
