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


def test_v1_1_builds_from_specialized_v1_market_feeds(tmp_path):
    source = {
        "matches": [{
            "match_id": "m1", "competition": "test", "season": "2026/2027",
            "kickoff_utc": "2026-12-10T12:00:00Z", "historical": False,
            "home_team": "Alpha", "away_team": "Beta", "actual": None,
            "engines": {"v1": {
                "calculation_status": "available", "snapshot_at_utc": "2026-12-09T12:00:00Z",
                "snapshot_stage": "J-1", "evaluation_status": "pending"
            }}
        }]
    }
    processed = tmp_path / "data/processed"
    processed.mkdir(parents=True)
    (processed / "prediction-engine-results.json").write_text(json.dumps(source), encoding="utf-8")
    fixtures = {
        "over_1_5": ("o15-v1-predictions.json", "over_1_5_count", 5, 7, 6, 6),
        "over_2_5": ("o25-v1-predictions.json", "over_2_5_count", 2, 7, 5, 6),
        "btts": ("btts-v1-predictions.json", "team_scored_count", 3, 7, 4, 6),
    }
    for market, (filename, count_key, home_count, home_matches, away_count, away_matches) in fixtures.items():
        payload = {"matches": {"m1": {
            "match_id": "m1",
            "historical_frequency": {
                "home_team_home": {
                    count_key: home_count, "matches_count": home_matches,
                    "frequency_pct": round(home_count * 100 / home_matches, 2)
                },
                "away_team_away": {
                    count_key: away_count, "matches_count": away_matches,
                    "frequency_pct": round(away_count * 100 / away_matches, 2)
                }
            }
        }}}
        (processed / filename).write_text(json.dumps(payload), encoding="utf-8")

    result = build_results(tmp_path, datetime(2026, 12, 9, tzinfo=UTC))
    record = result["matches"][0]
    prediction = record["engines"]["v1_1"]["prediction"]
    # O15 reprend strictement les fréquences spécialisées V1 : 5/7 et 6/6.
    assert prediction["over_1_5"]["home_frequency"]["matches"] == 7
    assert prediction["over_1_5"]["home_frequency"]["count"] == 5
    assert prediction["over_1_5"]["home_frequency"]["percentage"] == 71.43
    assert prediction["over_1_5"]["away_frequency"]["matches"] == 6
    assert prediction["over_1_5"]["away_frequency"]["count"] == 6
    assert prediction["over_1_5"]["away_frequency"]["percentage"] == 100
    # Les deux autres marchés reprennent eux aussi leur flux V1 dédié.
    assert prediction["over_2_5"]["home_frequency"]["matches"] == 7
    assert prediction["btts"]["away_frequency"]["matches"] == 6
    assert (processed / "prediction-engine-v1-1.json").is_file()
