"""Independent V1.1 decision layer using market-specific frequency thresholds."""
from __future__ import annotations

import json
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SOURCE = Path("data/processed/prediction-engine-results.json")
OUTPUT = Path("data/processed/prediction-engine-v1-1.json")
V1_MARKET_SOURCES = {
    "over_1_5": (Path("data/processed/o15-v1-predictions.json"), "over_1_5_count"),
    "over_2_5": (Path("data/processed/o25-v1-predictions.json"), "over_2_5_count"),
    "btts": (Path("data/processed/btts-v1-predictions.json"), "team_scored_count"),
}
THRESHOLDS = {"over_1_5": 73, "over_2_5": 70, "btts": 70}
EXCEPTION_THRESHOLDS = {"over_1_5": 85, "over_2_5": 80, "btts": 80}
EXCEPTION_FLOORS = {"over_1_5": 65, "over_2_5": 65, "btts": 60}
EXCEPTION_INCLUSIVE = {"over_1_5": True, "over_2_5": True, "btts": False}
MIN_SAMPLE = 2
MARKETS = ("over_1_5", "over_2_5", "btts")


def _market_v1_1(market: Any, threshold: int, exception_threshold: int = 80, exception_floor: int = 60, exception_inclusive: bool = False) -> dict[str, Any]:
    """Apply a market-specific rule to the two preserved V1 frequencies."""
    if not isinstance(market, dict):
        return {"status": "unavailable", "threshold": threshold,
                "home_frequency": None, "away_frequency": None}
    home = market.get("home_frequency")
    away = market.get("away_frequency")

    def valid_frequency(value: Any) -> bool:
        if not isinstance(value, dict):
            return False
        try:
            n = int(value.get("matches") or 0)
            pct = float(value.get("percentage"))
            return n >= MIN_SAMPLE and 0 <= pct <= 100
        except (TypeError, ValueError, OverflowError):
            return False

    if not valid_frequency(home) or not valid_frequency(away):
        status = "unavailable"
    else:
        home_pct = float(home["percentage"])
        away_pct = float(away["percentage"])
        normal_rule = home_pct >= threshold and away_pct >= threshold
        trigger = (lambda value: value >= exception_threshold) if exception_inclusive else (lambda value: value > exception_threshold)
        exception_rule = (
            (trigger(home_pct) and away_pct >= exception_floor)
            or (trigger(away_pct) and home_pct >= exception_floor)
        )
        if normal_rule or exception_rule:
            status = "yes"
        elif home_pct <= 100 - threshold and away_pct <= 100 - threshold:
            status = "no"
        else:
            status = "neutral"
    return {
        "status": status,
        "threshold": threshold,
        "home_frequency": deepcopy(home) if isinstance(home, dict) else None,
        "away_frequency": deepcopy(away) if isinstance(away, dict) else None,
    }


def build_results(root: Path | str | None = None, now: datetime | None = None) -> dict[str, Any]:
    from pronofoot.status import ROOT

    base = Path(root) if root is not None else ROOT
    source_path = base / SOURCE
    output_path = base / OUTPUT
    if not source_path.is_file():
        raise FileNotFoundError(f"Source V1 unifiée absente : {source_path}")
    source = json.loads(source_path.read_text(encoding="utf-8"))
    source_matches = source.get("matches") if isinstance(source, dict) else None
    if not isinstance(source_matches, list):
        raise ValueError("Format invalide : prediction-engine-results.json doit contenir matches[].")

    # Reprendre exactement les fréquences affichées par les panneaux spécialisés V1.
    market_records: dict[str, dict[str, dict[str, Any]]] = {}
    for market_key, (relative_path, _) in V1_MARKET_SOURCES.items():
        path = base / relative_path
        if not path.is_file():
            raise FileNotFoundError(f"Flux spécialisé V1 absent : {path}")
        payload = json.loads(path.read_text(encoding="utf-8"))
        matches = payload.get("matches") if isinstance(payload, dict) else None
        if not isinstance(matches, dict):
            raise ValueError(f"Format invalide : {relative_path} doit contenir matches{{}}.")
        market_records[market_key] = matches

    def normalize_frequency(record: Any, side: str, count_key: str) -> dict[str, Any] | None:
        if not isinstance(record, dict):
            return None
        historical = record.get("historical_frequency")
        side_record = historical.get(side) if isinstance(historical, dict) else None
        if not isinstance(side_record, dict):
            return None
        try:
            matches_count = int(side_record.get("matches_count") or 0)
            count = int(side_record.get(count_key) or 0)
            percentage = side_record.get("frequency_pct")
            percentage = float(percentage) if percentage is not None else None
        except (TypeError, ValueError, OverflowError):
            return None
        if matches_count < MIN_SAMPLE or percentage is None or not 0 <= percentage <= 100:
            return None
        return {
            "matches": matches_count,
            "count": count,
            "percentage": percentage,
            "status": "yes" if percentage >= 70 else "no",
        }

    records: list[dict[str, Any]] = []
    for item in source_matches:
        if not isinstance(item, dict) or not item.get("match_id"):
            continue
        match_id = str(item["match_id"])
        predictions: dict[str, dict[str, Any]] = {}
        for market_key, (_, count_key) in V1_MARKET_SOURCES.items():
            specialized = market_records[market_key].get(match_id)
            market = {
                "home_frequency": normalize_frequency(specialized, "home_team_home", count_key),
                "away_frequency": normalize_frequency(specialized, "away_team_away", count_key),
            }
            predictions[market_key] = _market_v1_1(market, THRESHOLDS[market_key], EXCEPTION_THRESHOLDS[market_key], EXCEPTION_FLOORS[market_key], EXCEPTION_INCLUSIVE[market_key])
        # Les flux spécialisés couvrent les rencontres futures. Pour les archives,
        # reprendre les fréquences V1 déjà figées dans le JSON central : elles sont
        # calculées pré-match et permettent de recalculer le verdict V1.1 sans
        # réécrire ni recalculer les moteurs V1.
        v1 = item.get("engines", {}).get("v1", {})
        v1_prediction = v1.get("prediction", {}) if isinstance(v1, dict) else {}
        for market_key in MARKETS:
            if predictions[market_key]["status"] == "unavailable":
                archived_market = v1_prediction.get(market_key, {}) if isinstance(v1_prediction, dict) else {}
                if isinstance(archived_market, dict):
                    archived_frequencies = {
                        "home_frequency": archived_market.get("home_frequency"),
                        "away_frequency": archived_market.get("away_frequency"),
                    }
                    fallback = _market_v1_1(archived_frequencies, THRESHOLDS[market_key], EXCEPTION_THRESHOLDS[market_key], EXCEPTION_FLOORS[market_key], EXCEPTION_INCLUSIVE[market_key])
                    if fallback["status"] != "unavailable":
                        predictions[market_key] = fallback
        available = [p["status"] != "unavailable" for p in predictions.values()]
        calculation_status = (
            "available" if all(available) else "partial" if any(available) else "unavailable"
        )
        records.append({
            "match_id": match_id,
            "competition": item.get("competition"),
            "season": item.get("season"),
            "kickoff_utc": item.get("kickoff_utc"),
            "home_team": item.get("home_team"),
            "away_team": item.get("away_team"),
            "historical": bool(item.get("historical")),
            "engines": {
                "v1_1": {
                    "prediction": predictions,
                    "calculation_status": calculation_status,
                    "evaluation_status": v1.get("evaluation_status", "pending") if isinstance(v1, dict) else "pending",
                    "snapshot_at_utc": v1.get("snapshot_at_utc") if isinstance(v1, dict) else None,
                    "snapshot_stage": v1.get("snapshot_stage") if isinstance(v1, dict) else None,
                    "thresholds": THRESHOLDS,
                    "exception_thresholds": EXCEPTION_THRESHOLDS,
                    "exception_floors": EXCEPTION_FLOORS,
                    "exception_inclusive": EXCEPTION_INCLUSIVE,
                    "no_rule": "both_side_frequencies_lte_complement_of_normal_threshold; no_exception",
                    "minimum_sample_per_team": MIN_SAMPLE,
                    "maximum_sample_per_team": 10,
                    "exception_rule": "O15: one_team_at_least_85_and_other_at_least_65; O25: one_team_at_least_80_and_other_at_least_65; BTTS: one_team_strictly_above_80_and_other_at_least_60",
                    "source_engine": "v1_specialized_market_feeds_with_archived_v1_fallback",
                    "calibration_status": "descriptive_not_probability",
                }
            },
            "actual": deepcopy(item.get("actual")),
        })

    result = {
        "schema_version": 1,
        "generated_at_utc": (now or datetime.now(UTC)).astimezone(UTC).isoformat().replace("+00:00", "Z"),
        "description": "Moteur V1.1 indépendant : seuils normaux O15=73 %, O25=70 %, BTTS=70 %; exception O15 >=85 % et autre équipe >=65 %, O25 >=80 % et autre équipe >=65 %, BTTS strictement >80 % et autre équipe >=60 %; minimum 2 et maximum 10 matchs récents par équipe; même compétition et même saison, avant le coup d’envoi. Fréquence historique, pas une probabilité prédictive.",
        "engines": {
            "v1_1": {
                "name": "Fréquences historiques V1.1",
                "thresholds": THRESHOLDS,
                "exception_thresholds": EXCEPTION_THRESHOLDS,
                "exception_floors": EXCEPTION_FLOORS,
                "exception_inclusive": EXCEPTION_INCLUSIVE,
                "no_rule": "both_side_frequencies_lte_complement_of_normal_threshold; no_exception",
                "minimum_sample_per_team": MIN_SAMPLE,
                "source_engine": "v1_specialized_market_feeds",
                "calibration_status": "descriptive_not_probability",
            }
        },
        "markets": list(MARKETS),
        "counts": {"total_matches": len(records),
                   "with_snapshot": sum(bool(r["engines"]["v1_1"].get("snapshot_at_utc")) for r in records)},
        "matches": records,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


def main() -> None:
    result = build_results()
    print("Moteur V1.1 : {} matchs, {} snapshots (seuils O15=73 %, exception >=85 % / >=65 %; O25=70 %, exception >=80 % / >=65 %; BTTS=70 %, exception >80 %).".format(
        result["counts"]["total_matches"], result["counts"]["with_snapshot"]
    ))


if __name__ == "__main__":
    main()
