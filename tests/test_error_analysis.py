from datetime import datetime, timezone

from pronofoot.error_analysis import build_analysis, _calibration, _specialized_rows


def _record(market="o25", engine="v2", forecast="no", yes=55.0, actual=True, match="m1",
            snapshot="2026-12-01T10:00:00Z", kickoff="2026-12-01T12:00:00Z"):
    return {
        "market": market, "engine": engine, "match_id": match,
        "kickoff_utc": kickoff, "snapshot_at_utc": snapshot,
        "home_team": "Home", "away_team": "Away",
        "forecast": forecast, "probability_yes": yes,
        "actual": {"yes": actual}, "snapshot_status": "available",
        "team_dynamics": {"status": "insufficient"},
    }


def test_false_negative_and_neutral_are_separate(tmp_path):
    archive = {"records": [
        _record(forecast="no", actual=True),
        _record(forecast="neutral", actual=False, match="m2"),
    ]}
    (tmp_path / "data/processed").mkdir(parents=True)
    (tmp_path / "data/processed/specialized-engine-history.json").write_text(__import__("json").dumps(archive))
    history, results = build_analysis(tmp_path, datetime(2026, 12, 2, tzinfo=timezone.utc))
    assert len(history["errors"]) == 1
    assert history["errors"][0]["error_type"] == "FALSE_NEGATIVE"
    stats = results["summary_by_market_engine"]["o25"]["v2"]
    assert stats["false_negatives"] == 1
    assert stats["neutral"] == 1
    assert stats["decided"] == 1


def test_false_positive_is_identified(tmp_path):
    (tmp_path / "data/processed").mkdir(parents=True)
    archive = {"records": [_record(forecast="yes", actual=False)]}
    (tmp_path / "data/processed/specialized-engine-history.json").write_text(__import__("json").dumps(archive))
    history, _ = build_analysis(tmp_path)
    assert history["errors"][0]["error_type"] == "FALSE_POSITIVE"


def test_snapshots_after_kickoff_are_excluded(tmp_path):
    (tmp_path / "data/processed").mkdir(parents=True)
    archive = {"records": [_record(snapshot="2026-12-01T13:00:00Z")]}
    (tmp_path / "data/processed/specialized-engine-history.json").write_text(__import__("json").dumps(archive))
    _, results = build_analysis(tmp_path)
    assert results["global"]["evaluated"] == 0
    assert results["quality"]["invalid_or_missing_snapshot_timestamp"] == 1


def test_v1_frequencies_are_not_calibrated(tmp_path):
    (tmp_path / "data/processed").mkdir(parents=True)
    archive = {"records": [_record(engine="v1", yes=None)]}
    (tmp_path / "data/processed/specialized-engine-history.json").write_text(__import__("json").dumps(archive))
    _, results = build_analysis(tmp_path)
    assert "v1" in results["summary_by_market_engine"]["o25"]
    assert results["summary_by_market_engine"]["o25"]["v1"]["calibration"]["sample_size"] == 0


def test_paired_comparison_uses_same_match_only(tmp_path):
    (tmp_path / "data/processed").mkdir(parents=True)
    archive = {"records": [
        _record(engine="v2", forecast="no", actual=True, match="same"),
        _record(engine="v2_1", forecast="yes", actual=True, match="same"),
        _record(engine="v2", forecast="yes", actual=True, match="other"),
    ]}
    (tmp_path / "data/processed/specialized-engine-history.json").write_text(__import__("json").dumps(archive))
    _, results = build_analysis(tmp_path)
    pair = results["paired_version_comparisons"]["o25"]["v2_vs_v2_1"]
    assert pair["paired_matches"] == 1
    assert pair["verdicts_changed"] == 1


def test_missing_archives_produce_empty_valid_result(tmp_path):
    history, results = build_analysis(tmp_path)
    assert history["records"] == []
    assert results["global"]["snapshots"] == 0


def test_calibration_uses_probability_yes_and_actual_outcome():
    rows = [
        {"snapshot_valid": True, "actual_yes": True, "probability_yes": 80},
        {"snapshot_valid": True, "actual_yes": False, "probability_yes": 80},
    ]
    report = _calibration(rows)
    assert report["sample_size"] == 2
    assert report["brier_score"] == 0.34


def test_neutral_records_do_not_enter_calibration_when_probability_is_present():
    rows = [
        {"snapshot_valid": True, "actual_yes": True, "probability_yes": 60, "forecast": "neutral"},
    ]
    report = _calibration(rows)
    assert report["sample_size"] == 1


def test_criteria_status_does_not_claim_causality():
    rows = _specialized_rows({"records": [_record()]})
    assert rows[0]["criteria_status"]["team_dynamics"] == "insufficient"

def test_v1_1_frequency_archive_is_analyzed_without_probability(tmp_path):
    (tmp_path / "data/processed").mkdir(parents=True)
    archive = {
        "matches": [{
            "match_id": "v11-match", "competition": "fr-ligue-1", "season": "2026/2027",
            "kickoff_utc": "2026-12-01T12:00:00Z", "home_team": "Home", "away_team": "Away",
            "engines": {"v1_1": {
                "snapshot_at_utc": "2026-12-01T10:00:00Z",
                "prediction": {"over_2_5": {"status": "no", "home_frequency": {"percentage": 10},
                    "away_frequency": {"percentage": 20}}}
            }},
            "actual": {"home_score": 2, "away_score": 2}
        }]
    }
    (tmp_path / "data/processed/prediction-engine-v1-1.json").write_text(__import__("json").dumps(archive))
    _, results = build_analysis(tmp_path)
    stats = results["summary_by_market_engine"]["o25"]["v1_1"]
    assert stats["false_negatives"] == 1
    assert stats["calibration"]["sample_size"] == 0

def test_obsolete_v3_snapshots_are_excluded(tmp_path):
    (tmp_path / "data/processed").mkdir(parents=True)
    archive = {"records": [_record(engine="v3_3", forecast="yes", actual=False)]}
    (tmp_path / "data/processed/specialized-engine-history.json").write_text(__import__("json").dumps(archive))
    history, results = build_analysis(tmp_path)
    assert history["records"] == []
    assert results["global"]["snapshots"] == 0


def test_v1_1_rows_without_a_pre_match_snapshot_are_ignored(tmp_path):
    (tmp_path / "data/processed").mkdir(parents=True)
    archive = {"matches": [{
        "match_id": "no-snapshot", "kickoff_utc": "2026-12-01T12:00:00Z",
        "engines": {"v1_1": {"prediction": {"over_2_5": {"status": "no"}}}},
        "actual": {"home_score": 0, "away_score": 0}
    }]}
    (tmp_path / "data/processed/prediction-engine-v1-1.json").write_text(__import__("json").dumps(archive))
    history, results = build_analysis(tmp_path)
    assert history["records"] == []
    assert results["global"]["snapshots"] == 0

def test_config_controls_sample_assessment_and_poisson_inclusion(tmp_path):
    (tmp_path / "data/processed").mkdir(parents=True)
    (tmp_path / "config").mkdir(parents=True)
    archive = {"records": [_record(forecast="yes", actual=True, match=f"m{i}") for i in range(2)]}
    (tmp_path / "data/processed/specialized-engine-history.json").write_text(__import__("json").dumps(archive))
    config = {"minimum_sample_for_interpretation": 3, "minimum_calibration_bin_sample": 2,
              "include_poisson_archive": False}
    (tmp_path / "config/error-analysis.json").write_text(__import__("json").dumps(config))
    _, results = build_analysis(tmp_path)
    stats = results["summary_by_market_engine"]["o25"]["v2"]
    assert stats["sample_assessment"] == "exploratory_small_sample"
    assert results["quality"]["poisson_archive_included"] is False
    assert results["quality"]["minimum_sample_for_interpretation"] == 3

def test_recurring_false_positive_rate_generates_review_alert(tmp_path):
    (tmp_path / "data/processed").mkdir(parents=True)
    records = []
    for index in range(30):
        records.append(_record(forecast="yes", actual=index >= 10, match=f"fp-{index}"))
    (tmp_path / "data/processed/specialized-engine-history.json").write_text(__import__("json").dumps({"records": records}))
    _, results = build_analysis(tmp_path)
    alerts = [a for a in results["alerts"] if a["code"] == "FALSE_POSITIVE_CONCENTRATION"]
    assert alerts
    assert alerts[0]["market"] == "o25"
    assert alerts[0]["engine"] == "v2"
