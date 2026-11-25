import json
from datetime import UTC, datetime

from pronofoot.prediction_history_v2 import _status, build_prediction_history_v2


def test_v2_threshold_80_and_minimum_sample():
    assert _status({"matches": 2, "percentage": 80}, {"matches": 2, "percentage": 80}) == "yes"
    assert _status({"matches": 10, "percentage": 90}, {"matches": 10, "percentage": 80}) == "yes"
    assert _status({"matches": 2, "percentage": 80}, {"matches": 2, "percentage": 79}) == "no"
    assert _status({"matches": 1, "percentage": 100}, {"matches": 10, "percentage": 100}) == "unavailable"


def test_retro_v2_archive_is_separate_and_uses_only_pre_kickoff_matches(tmp_path):
    processed = tmp_path / "data/processed"
    past = processed / "matches"
    past.mkdir(parents=True)
    target = {
        "match_id": "target", "competition": "test", "season": "2026/2027",
        "kickoff_utc": "2026-08-12T12:00:00Z", "home_team": "Alpha FC", "away_team": "Beta FC",
        "actual": {"home_score": 1, "away_score": 0}, "evaluation_status": "evaluated"
    }
    source = processed / "prediction-history.json"
    source.write_text(json.dumps({"records": [target]}), encoding="utf-8")
    rows = []
    for i in range(3):
        rows.append({
            "match_id": f"h{i}", "kickoff_utc": f"2026-08-{i+1:02d}T12:00:00Z",
            "home_team": "Alpha FC", "home_team_id": "alpha", "away_team": f"X{i}",
            "away_team_id": f"x{i}", "home_score": 2, "away_score": 0, "season": "2026/2027"
        })
        rows.append({
            "match_id": f"a{i}", "kickoff_utc": f"2026-08-{i+1:02d}T13:00:00Z",
            "home_team": "Beta FC", "home_team_id": "beta", "away_team": f"Y{i}",
            "away_team_id": f"y{i}", "home_score": 2, "away_score": 0, "season": "2026/2027"
        })
    # A match after the target kickoff must never enter the sample.
    rows.append({
        "match_id": "leak", "kickoff_utc": "2026-08-12T13:00:00Z",
        "home_team": "Alpha FC", "home_team_id": "alpha", "away_team": "Beta FC",
        "away_team_id": "beta", "home_score": 0, "away_score": 0, "season": "2026/2027"
    })
    (past / "test.json").write_text(json.dumps(rows), encoding="utf-8")
    result = build_prediction_history_v2(tmp_path, datetime(2026, 8, 13, tzinfo=UTC))
    assert len(result["records"]) == 1
    prediction = result["records"][0]["prediction"]
    assert prediction["over_1_5"]["status"] == "yes"
    assert prediction["over_1_5"]["threshold"] == 80
    assert prediction["over_1_5"]["home_frequency"]["matches"] == 3
    assert prediction["over_1_5"]["away_frequency"]["matches"] == 3
    assert result["records"][0]["actual"] == target["actual"]
    assert (processed / "prediction-history-v2.json").exists()
    assert source.read_text(encoding="utf-8") == json.dumps({"records": [target]})


def test_ambiguous_or_missing_fixture_is_unavailable(tmp_path):
    processed = tmp_path / "data/processed"
    future = processed / "matches_future"
    future.mkdir(parents=True)
    target = {"match_id": "amb", "competition": "test", "season": "2026/2027",
              "kickoff_utc": "2026-08-12T12:00:00Z", "home_team": "Alpha", "away_team": "Beta"}
    (processed / "prediction-history.json").write_text(json.dumps({"records": [target]}), encoding="utf-8")
    fixture = {"match_id": "f1", "kickoff_utc": target["kickoff_utc"], "home_team": "Alpha", "away_team": "Beta",
               "home_team_id": "a", "away_team_id": "b", "season": "2026/2027"}
    (future / "test.json").write_text(json.dumps([fixture, fixture]), encoding="utf-8")
    result = build_prediction_history_v2(tmp_path)
    assert result["records"][0]["mapping_status"] == "unavailable"
    assert all(m["status"] == "unavailable" for m in result["records"][0]["prediction"].values())



def test_v2_archive_is_valid_json_with_real_trailing_newline(tmp_path):
    processed = tmp_path / "data/processed"
    processed.mkdir(parents=True)
    (processed / "prediction-history.json").write_text(json.dumps({"records": []}), encoding="utf-8")

    build_prediction_history_v2(tmp_path, datetime(2026, 8, 13, tzinfo=UTC))

    archive_path = processed / "prediction-history-v2.json"
    content = archive_path.read_text(encoding="utf-8")
    assert content.endswith("\n")
    assert not content.endswith("\\n")
    assert json.loads(content)["records"] == []



def test_v2_archive_recovers_legacy_literal_backslash_n(tmp_path):
    processed = tmp_path / "data/processed"
    processed.mkdir(parents=True)
    (processed / "prediction-history.json").write_text(json.dumps({"records": []}), encoding="utf-8")
    legacy = {"schema_version": 1, "records": [{"match_id": "legacy"}]}
    (processed / "prediction-history-v2.json").write_text(
        json.dumps(legacy, indent=2) + (chr(92) + "n"), encoding="utf-8"
    )

    result = build_prediction_history_v2(tmp_path, datetime(2026, 8, 13, tzinfo=UTC))

    assert result["records"][0]["match_id"] == "legacy"
    content = (processed / "prediction-history-v2.json").read_text(encoding="utf-8")
    assert json.loads(content)["records"][0]["match_id"] == "legacy"
    assert content.endswith("\n")
    assert not content.endswith(chr(92) + "n")