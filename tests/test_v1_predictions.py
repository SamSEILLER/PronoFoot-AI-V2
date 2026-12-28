import json
from datetime import UTC, datetime

import pytest

from pronofoot.v1_predictions import build_v1_predictions


def _write(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def _market(market):
    return {
        "schema_version": 2,
        "market": market,
        "generated_at_utc": "2026-12-28T10:00:00Z",
        "matches": {"future-1": {"match_id": "future-1", "selection_verdict": "yes"}},
    }


def test_unified_v1_keeps_market_payloads_and_v1_only_index(tmp_path):
    processed = tmp_path / "data/processed"
    _write(processed / "o15-v1-predictions.json", _market("over_1_5"))
    _write(processed / "o25-v1-predictions.json", _market("over_2_5"))
    _write(processed / "btts-v1-predictions.json", _market("btts"))
    _write(processed / "prediction-engine-results.json", {
        "matches": [
            {
                "match_id": "future-1", "historical": False,
                "engines": {
                    "v1": {"prediction": {"over_1_5": {"status": "yes"}}},
                    "v2": {"prediction": {"over_1_5": {"probability_yes": 72}}},
                },
            },
            {
                "match_id": "old-1", "historical": True,
                "actual": {"home_score": 2, "away_score": 1},
                "engines": {"v1": {"prediction": {"btts": {"status": "neutral"}}}},
            },
        ]
    })

    result = build_v1_predictions(tmp_path, datetime(2026, 12, 28, tzinfo=UTC))

    assert result["markets"]["over_1_5"] == _market("over_1_5")
    assert result["markets"]["over_2_5"] == _market("over_2_5")
    assert result["markets"]["btts"] == _market("btts")
    assert [row["match_id"] for row in result["matches"]] == ["future-1", "old-1"]
    assert "v2" not in json.dumps(result["matches"])
    assert result["matches"][1]["actual"] == {"home_score": 2, "away_score": 1}
    assert result["counts"]["historical_matches"] == 1
    assert (processed / "v1-predictions.json").is_file()


def test_unified_v1_rejects_different_market_coverage(tmp_path):
    processed = tmp_path / "data/processed"
    _write(processed / "o15-v1-predictions.json", _market("over_1_5"))
    other = _market("over_2_5")
    other["matches"]["other"] = {"match_id": "other"}
    _write(processed / "o25-v1-predictions.json", other)
    _write(processed / "btts-v1-predictions.json", _market("btts"))
    _write(processed / "prediction-engine-results.json", {"matches": []})

    with pytest.raises(ValueError, match="Couverture V1 différente"):
        build_v1_predictions(tmp_path)
