from datetime import UTC, datetime

from pronofoot.v3_player import apply_player_adjustment, build_archive


NOW = datetime(2026, 12, 31, 13, tzinfo=UTC)
BASE = {
    "status": "available", "match_category": "future",
    "kickoff_utc": "2027-01-02T18:00:00Z",
    "lambda_home": 1.4, "lambda_away": 1.1,
    "markets": {"o15": {"probability_yes": 75.0, "probability_no": 25.0}},
}
CALIBRATION = {
    "schema_version": 1, "calibration_status": "backtested",
    "calibration_id": "test-calibration",
    "confidence_weights": {"confirmed": 1.0, "probable": 0.5, "uncertain": 0.1},
    "position_effects": {
        "goalkeeper": {"attack": 0.0, "defence": 2.0},
        "defender": {"attack": 0.0, "defence": 1.5},
        "midfielder": {"attack": 1.0, "defence": 0.5},
        "attacker": {"attack": 2.0, "defence": 0.0},
    },
    "importance_weights": {"key": 1.0, "secondary": 0.5},
    "max_abs_lambda_delta_pct": {"home": 5.0, "away": 5.0},
    "doubtful_multiplier": 0.25,
}
OBSERVATION = {
    "checked_at_utc": "2026-12-31T12:00:00Z",
    "collection_stage": "J-1",
    "facts": [{
        "player_name": "Example", "team_side": "home", "category": "injury",
        "status": "unavailable", "confidence": "confirmed",
        "position": "attacker", "importance": "key", "minutes_share": 0.9,
        "source_url": "https://club.example/player-update",
    }],
}


def test_missing_calibration_keeps_v3_hist_exactly():
    result = apply_player_adjustment(BASE, OBSERVATION, None, NOW)
    assert result["applied"] is False
    assert result["lambda_home"] == BASE["lambda_home"]
    assert result["lambda_away"] == BASE["lambda_away"]
    assert result["markets"] == BASE["markets"]


def test_post_kickoff_or_non_j1_observation_is_rejected():
    late = dict(OBSERVATION, checked_at_utc="2027-01-03T10:00:00Z")
    assert apply_player_adjustment(BASE, late, CALIBRATION, NOW)["applied"] is False
    old_stage = dict(OBSERVATION, collection_stage="J-2")
    assert apply_player_adjustment(BASE, old_stage, CALIBRATION, NOW)["applied"] is False


def test_valid_j1_fact_adjusts_lambdas_and_recalculates_all_markets():
    result = apply_player_adjustment(BASE, OBSERVATION, CALIBRATION, NOW)
    assert result["applied"] is True
    assert result["lambda_home"] < BASE["lambda_home"]
    assert result["lambda_away"] == BASE["lambda_away"]
    assert set(result["markets"]) == {"o15", "o25", "btts"}
    assert all(item["selection"] in {"OUI", "NON", "NEUTRE"} for item in result["markets"].values())
    assert result["facts_used"][0]["source_url"].startswith("https://")


def test_archive_starts_on_2026_12_29_and_is_separate():
    historical = {"matches": {"m1": BASE}}
    payload = build_archive(historical, None, None, NOW)
    assert payload["engine"] == "v3_joueur"
    assert list(payload["matches"]) == ["m1"]
    assert payload["quality"] == {"matches_archived": 1, "adjusted": 0, "unchanged": 1}
