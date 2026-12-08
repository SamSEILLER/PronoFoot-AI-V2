import json

import pytest
from datetime import UTC, datetime

from pronofoot.o15_v2_validation import build_validation


def _match(mid, day, home, away, hs, aws):
    return {
        "match_id": mid, "competition_slug": "test", "season": "2025/2026",
        "kickoff_utc": f"2025-08-{day:02d}T12:00:00Z", "status": "finished",
        "home_team_id": home, "away_team_id": away, "home_team": home,
        "away_team": away, "home_score": hs, "away_score": aws,
    }


def _write_fixture_data(tmp_path, rows):
    (tmp_path / "config").mkdir()
    (tmp_path / "data/processed/matches").mkdir(parents=True)
    (tmp_path / "config/competitions.json").write_text(json.dumps({
        "competitions": [{"slug": "test"}]
    }))
    (tmp_path / "data/processed/matches/test.json").write_text(json.dumps(rows))


def _history():
    return [
        _match("m1", 1, "h", "x1", 2, 0),
        _match("m2", 2, "x2", "a", 0, 1),
        _match("m3", 3, "h", "x3", 1, 0),
        _match("m4", 4, "x4", "a", 0, 1),
        _match("m5", 5, "x5", "x6", 2, 1),
        _match("m6", 6, "x7", "x8", 1, 1),
        _match("m7", 7, "x9", "x10", 2, 0),
        _match("m8", 8, "h", "x11", 1, 0),
        _match("m9", 9, "x12", "a", 0, 1),
    ]


def test_validation_is_limited_to_latest_season_per_competition(tmp_path):
    old_rows = []
    for row in _history():
        previous = dict(row)
        previous["match_id"] = "old-" + row["match_id"]
        previous["season"] = "2024/2025"
        previous["kickoff_utc"] = previous["kickoff_utc"].replace("2025-08-", "2024-08-")
        old_rows.append(previous)
    rows = old_rows + _history() + [_match("target", 10, "h", "a", 1, 1)]
    _write_fixture_data(tmp_path, rows)
    report = build_validation(tmp_path, datetime(2026, 1, 1, tzinfo=UTC))
    assert report["season_scope"] == "latest_season_per_competition"
    assert report["selected_seasons"] == {"test": "2025/2026"}
    assert report["source_quality"]["all_seasons_rows_loaded"] == 19
    assert report["source_quality"]["rows_loaded"] == 10
    assert report["source_quality"]["excluded_previous_season_rows"] == 9
    assert all(record["season"] == "2025/2026" for record in report["records"])
    assert not any(record["match_id"].startswith("old-") for record in report["records"])


def test_walk_forward_validation_excludes_current_and_future_results(tmp_path):
    rows = _history() + [_match("target", 10, "h", "a", 1, 1)]
    _write_fixture_data(tmp_path, rows)
    report = build_validation(tmp_path, datetime(2026, 1, 1, tzinfo=UTC))
    target = next(r for r in report["records"] if r["match_id"] == "target")
    assert target["home_venue_samples"] == 3
    assert target["away_venue_samples"] == 3
    assert target["actual_yes"] is True
    assert report["coverage"]["strict_prior_cutoff"] is True
    assert report["all_period"]["probability_metrics"]["sample_count"] >= 1


def test_walk_forward_validation_batches_same_kickoff_without_leakage(tmp_path):
    rows = _history() + [
        _match("same-a", 10, "h", "a", 1, 0),
        _match("same-b", 10, "h", "a", 0, 1),
    ]
    _write_fixture_data(tmp_path, rows)
    report = build_validation(tmp_path, datetime(2026, 1, 1, tzinfo=UTC))
    same_a = next(r for r in report["records"] if r["match_id"] == "same-a")
    same_b = next(r for r in report["records"] if r["match_id"] == "same-b")
    assert same_a["home_venue_samples"] == 3
    assert same_a["away_venue_samples"] == 3
    assert same_b["home_venue_samples"] == 3
    assert same_b["away_venue_samples"] == 3
    assert same_a["lambda_home"] == same_b["lambda_home"]


def test_probability_metrics_and_threshold_sweep_are_reported(tmp_path):
    rows = _history() + [_match("target", 10, "h", "a", 1, 1)]
    _write_fixture_data(tmp_path, rows)
    report = build_validation(tmp_path, datetime(2026, 1, 1, tzinfo=UTC))
    metrics = report["all_period"]
    assert metrics["probability_metrics"]["brier_score"] is not None
    assert metrics["probability_metrics"]["log_loss"] is not None
    assert metrics["competition_baseline_metrics"]["sample_count"] == metrics["probability_metrics"]["sample_count"]
    assert len(metrics["threshold_sweep"]) == 9


def test_walk_forward_calibration_uses_only_previous_kickoff_batches():
    from pronofoot.o15_v2_validation import _add_walk_forward_calibration

    records = []
    for i in range(40):
        records.append({
            "match_id": f"m{i}", "kickoff_utc": f"2025-01-{i+1:02d}T12:00:00Z",
            "probability_yes": 0.65, "actual_yes": i % 2 == 0,
        })
    records.extend([
        {"match_id": "same-a", "kickoff_utc": "2025-02-10T12:00:00Z",
         "probability_yes": 0.65, "actual_yes": True},
        {"match_id": "same-b", "kickoff_utc": "2025-02-10T12:00:00Z",
         "probability_yes": 0.65, "actual_yes": False},
        {"match_id": "later", "kickoff_utc": "2025-02-11T12:00:00Z",
         "probability_yes": 0.65, "actual_yes": True},
    ])
    report = _add_walk_forward_calibration(records)
    by_id = {r["match_id"]: r for r in records}
    assert report["strict_prior_cutoff"] is True
    assert by_id["m39"]["calibrated_probability_yes"] is None
    assert by_id["same-a"]["calibration_training_matches"] == 40
    assert by_id["same-b"]["calibration_training_matches"] == 40
    assert by_id["same-a"]["calibrated_probability_yes"] == by_id["same-b"]["calibrated_probability_yes"]
    assert by_id["later"]["calibration_training_matches"] == 42
    assert by_id["later"]["calibrated_probability_yes"] is not None


def test_dixon_coles_does_not_change_o15_probability_for_fixed_lambdas():
    from pronofoot.o15_v2_validation import _dixon_coles_o15_probability
    from pronofoot.over_1_5_v2 import over_1_5_probability

    baseline = over_1_5_probability(1.37, 0.94)
    for rho in (-0.2, -0.1, 0.0, 0.1, 0.2):
        assert _dixon_coles_o15_probability(1.37, 0.94, rho) == pytest.approx(baseline)
