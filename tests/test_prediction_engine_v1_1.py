import json
from datetime import UTC, datetime

from pronofoot.prediction_engine_v1_1 import _market_v1_1, build_results


def frequency(pct, matches=10):
    return {"matches": matches, "count": round(pct * matches / 100), "percentage": pct}


def test_v1_1_uses_70_percent_normal_rule_and_80_60_exception():
    from pronofoot.prediction_engine_v1_1 import MARKETS, THRESHOLDS

    assert THRESHOLDS == {market: 70 for market in MARKETS}
    for market_key in MARKETS:
        threshold = THRESHOLDS[market_key]
        # Règle normale : les deux équipes à 70 %.
        assert _market_v1_1({
            "home_frequency": frequency(70),
            "away_frequency": frequency(70)
        }, threshold)["status"] == "yes"
        # Exception : une équipe strictement au-dessus de 80 %, l’autre à 60 %.
        assert _market_v1_1({
            "home_frequency": frequency(80.01),
            "away_frequency": frequency(60)
        }, threshold)["status"] == "yes"
        assert _market_v1_1({
            "home_frequency": frequency(60),
            "away_frequency": frequency(80.01)
        }, threshold)["status"] == "yes"
        # 80 % exactement ne déclenche pas l’exception.
        assert _market_v1_1({
            "home_frequency": frequency(80),
            "away_frequency": frequency(60)
        }, threshold)["status"] == "no"
        # Une fréquence inférieure à 60 % invalide l’exception.
        assert _market_v1_1({
            "home_frequency": frequency(90),
            "away_frequency": frequency(59.99)
        }, threshold)["status"] == "no"
        # La règle normale reste applicable si les deux équipes dépassent 70 %.
        assert _market_v1_1({
            "home_frequency": frequency(70),
            "away_frequency": frequency(69.99)
        }, threshold)["status"] == "no"


def test_v1_1_requires_minimum_sample_and_preserves_source_frequencies():
    market = {"home_frequency": frequency(100, 1), "away_frequency": frequency(100, 10)}
    assert _market_v1_1(market, 70)["status"] == "unavailable"
    market = {"home_frequency": frequency(90), "away_frequency": frequency(85)}
    result = _market_v1_1(market, 70)
    assert result["status"] == "yes"
    assert result["home_frequency"] == market["home_frequency"]
    assert result["away_frequency"] == market["away_frequency"]


def test_v1_1_builds_separate_feed_without_mutating_v1(tmp_path):
    source = {
        "matches": [{
            "match_id": "m1", "competition": "test", "season": "2026/2027",
            "kickoff_utc": "2026-12-10T12:00:00Z", "historical": False,
            "home_team": "Alpha", "away_team": "Beta", "actual": None,
            "engines": {"v1": {
                "prediction": {
                    "over_1_5": {"home_frequency": frequency(90), "away_frequency": frequency(85)},
                    "over_2_5": {"home_frequency": frequency(80), "away_frequency": frequency(90)},
                    "btts": {"home_frequency": frequency(100), "away_frequency": frequency(100)}
                },
                "calculation_status": "available", "snapshot_at_utc": "2026-12-09T12:00:00Z",
                "snapshot_stage": "J-1", "evaluation_status": "pending"
            }}
        }]
    }
    path = tmp_path / "data/processed/prediction-engine-results.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(source), encoding="utf-8")
    result = build_results(tmp_path, datetime(2026, 12, 9, tzinfo=UTC))
    record = result["matches"][0]
    assert record["engines"]["v1_1"]["prediction"]["over_1_5"]["status"] == "yes"
    assert record["engines"]["v1_1"]["prediction"]["over_2_5"]["status"] == "yes"
    assert record["engines"]["v1_1"]["prediction"]["btts"]["status"] == "yes"
    assert source["matches"][0]["engines"]["v1"]["prediction"]["over_1_5"]["home_frequency"]["percentage"] == 90
    assert (tmp_path / "data/processed/prediction-engine-v1-1.json").is_file()
