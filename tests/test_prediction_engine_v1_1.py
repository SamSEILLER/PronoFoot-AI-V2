import json
from datetime import UTC, datetime

from pronofoot.prediction_engine_v1_1 import _market_v1_1, build_results


def frequency(pct, matches=10):
    return {"matches": matches, "count": round(pct * matches / 100), "percentage": pct}


def test_v1_1_uses_market_specific_normal_and_exception_thresholds():
    from pronofoot.prediction_engine_v1_1 import MARKETS, THRESHOLDS, EXCEPTION_THRESHOLDS, EXCEPTION_FLOORS, EXCEPTION_INCLUSIVE

    assert THRESHOLDS == {"over_1_5": 73, "over_2_5": 70, "btts": 70}
    assert EXCEPTION_THRESHOLDS == {"over_1_5": 85, "over_2_5": 80, "btts": 80}
    assert EXCEPTION_FLOORS == {"over_1_5": 65, "over_2_5": 65, "btts": 60}
    assert EXCEPTION_INCLUSIVE == {"over_1_5": True, "over_2_5": True, "btts": False}
    for market_key in MARKETS:
        threshold = THRESHOLDS[market_key]
        exception_threshold = EXCEPTION_THRESHOLDS[market_key]
        # Règle normale : les deux équipes atteignent le seuil propre au marché.
        assert _market_v1_1({
            "home_frequency": frequency(threshold),
            "away_frequency": frequency(threshold)
        }, threshold, exception_threshold)["status"] == "yes"
        floor = EXCEPTION_FLOORS[market_key]
        inclusive = EXCEPTION_INCLUSIVE[market_key]
        trigger_pct = exception_threshold if inclusive else exception_threshold + 0.01
        # Exception : seuil exceptionnel et plancher propres à chaque marché.
        assert _market_v1_1({
            "home_frequency": frequency(trigger_pct),
            "away_frequency": frequency(floor)
        }, threshold, exception_threshold, floor, inclusive)["status"] == "yes"
        assert _market_v1_1({
            "home_frequency": frequency(floor),
            "away_frequency": frequency(trigger_pct)
        }, threshold, exception_threshold, floor, inclusive)["status"] == "yes"
        # Le plancher de l’autre équipe est obligatoire.
        assert _market_v1_1({
            "home_frequency": frequency(95),
            "away_frequency": frequency(floor - 0.01)
        }, threshold, exception_threshold, floor, inclusive)["status"] == "neutral"
        # Pour les marchés à déclenchement strict, le seuil exact ne suffit pas.
        if not inclusive:
            assert _market_v1_1({
                "home_frequency": frequency(exception_threshold),
                "away_frequency": frequency(floor)
            }, threshold, exception_threshold, floor, inclusive)["status"] == "neutral"
        # La règle normale reste applicable si les deux équipes dépassent 70 %.
        assert _market_v1_1({
            "home_frequency": frequency(threshold),
            "away_frequency": frequency(threshold - 0.01)
        }, threshold)["status"] == "neutral"


def test_v1_1_requires_minimum_sample_and_preserves_source_frequencies():
    market = {"home_frequency": frequency(100, 1), "away_frequency": frequency(100, 10)}
    assert _market_v1_1(market, 73, 85, 65, True)["status"] == "unavailable"
    market = {"home_frequency": frequency(90), "away_frequency": frequency(85)}
    result = _market_v1_1(market, 75, 85)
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



def test_v1_1_recalculates_archived_matches_from_frozen_v1_frequencies(tmp_path):
    source = {
        "matches": [{
            "match_id": "archive-23", "competition": "test", "season": "2026/2027",
            "kickoff_utc": "2026-11-20T12:00:00Z", "historical": True,
            "home_team": "Alpha", "away_team": "Beta",
            "actual": {"home_score": 2, "away_score": 1},
            "engines": {"v1": {
                "calculation_status": "available",
                "snapshot_at_utc": "2026-11-19T12:00:00Z",
                "snapshot_stage": "J-1_RECOVERY",
                "evaluation_status": "evaluated",
                "prediction": {
                    "over_1_5": {
                        "home_frequency": frequency(85),
                        "away_frequency": frequency(65),
                    },
                    "over_2_5": {
                        "home_frequency": frequency(70),
                        "away_frequency": frequency(70),
                    },
                    "btts": {
                        "home_frequency": frequency(50),
                        "away_frequency": frequency(90),
                    },
                },
            }},
        }]
    }
    processed = tmp_path / "data/processed"
    processed.mkdir(parents=True)
    (processed / "prediction-engine-results.json").write_text(json.dumps(source), encoding="utf-8")
    for filename in ("o15-v1-predictions.json", "o25-v1-predictions.json", "btts-v1-predictions.json"):
        (processed / filename).write_text(json.dumps({"matches": {}}), encoding="utf-8")

    result = build_results(tmp_path, datetime(2026, 12, 9, tzinfo=UTC))
    record = result["matches"][0]
    prediction = record["engines"]["v1_1"]["prediction"]
    assert prediction["over_1_5"]["status"] == "yes"  # exception >=85 % / >=65 %
    assert prediction["over_2_5"]["status"] == "yes"  # seuil normal 70 % / 70 %
    assert prediction["btts"]["status"] == "neutral"  # 50 % / 90 % : ni OUI ni NON
    assert record["engines"]["v1_1"]["calculation_status"] == "available"
    assert record["actual"] == {"home_score": 2, "away_score": 1}


def test_v1_1_o25_exception_exact_boundary_80_65_is_inclusive():
    from pronofoot.prediction_engine_v1_1 import THRESHOLDS, EXCEPTION_THRESHOLDS, EXCEPTION_FLOORS, EXCEPTION_INCLUSIVE
    assert THRESHOLDS["over_2_5"] == 70
    assert EXCEPTION_THRESHOLDS["over_2_5"] == 80
    assert EXCEPTION_FLOORS["over_2_5"] == 65
    assert EXCEPTION_INCLUSIVE["over_2_5"] is True
    assert _market_v1_1({"home_frequency": frequency(80), "away_frequency": frequency(65)}, 70, 80, 65, True)["status"] == "yes"
    assert _market_v1_1({"home_frequency": frequency(79.99), "away_frequency": frequency(65)}, 70, 80, 65, True)["status"] == "neutral"
    assert _market_v1_1({"home_frequency": frequency(70), "away_frequency": frequency(70)}, 70, 80, 65, True)["status"] == "yes"



def test_v1_1_uses_no_exception_complement_and_neutral_band():
    from pronofoot.prediction_engine_v1_1 import (
        THRESHOLDS, EXCEPTION_THRESHOLDS, EXCEPTION_FLOORS, EXCEPTION_INCLUSIVE,
    )
    cases = {
        "over_1_5": (73, 27, 85, 65, True),
        "over_2_5": (70, 30, 80, 65, True),
        "btts": (70, 30, 80, 60, False),
    }
    for market, (threshold, complement, trigger, floor, inclusive) in cases.items():
        assert THRESHOLDS[market] == threshold
        assert _market_v1_1({
            "home_frequency": frequency(complement),
            "away_frequency": frequency(complement),
        }, threshold, trigger, floor, inclusive)["status"] == "no"
        assert _market_v1_1({
            "home_frequency": frequency(complement + 0.01),
            "away_frequency": frequency(complement),
        }, threshold, trigger, floor, inclusive)["status"] == "neutral"
        assert _market_v1_1({
            "home_frequency": frequency(threshold),
            "away_frequency": frequency(threshold),
        }, threshold, trigger, floor, inclusive)["status"] == "yes"


def test_v1_1_non_requires_both_frequencies_at_or_below_30_independent_of_yes_threshold():
    from pronofoot.prediction_engine_v1_1 import NO_FREQUENCY_MAX_PCT, _market_v1_1
    assert NO_FREQUENCY_MAX_PCT == 30
    assert _market_v1_1({"home_frequency": frequency(30), "away_frequency": frequency(30)}, 73, 85, 65, True)["status"] == "no"
    assert _market_v1_1({"home_frequency": frequency(30.01), "away_frequency": frequency(20)}, 73, 85, 65, True)["status"] == "neutral"
