"""Independent V1.1 decision layer using market-specific frequency thresholds."""
from __future__ import annotations

import json
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SOURCE = Path("data/processed/prediction-engine-results.json")
OUTPUT = Path("data/processed/prediction-engine-v1-1.json")
THRESHOLDS = {"over_1_5": 70, "over_2_5": 70, "btts": 70}
MIN_SAMPLE = 2
MARKETS = ("over_1_5", "over_2_5", "btts")


def _market_v1_1(market: Any, threshold: int) -> dict[str, Any]:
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
        exception_rule = (
            (home_pct > 80 and away_pct >= 60)
            or (away_pct > 80 and home_pct >= 60)
        )
        status = "yes" if normal_rule or exception_rule else "no"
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

    records: list[dict[str, Any]] = []
    for item in source_matches:
        if not isinstance(item, dict) or not item.get("match_id"):
            continue
        v1 = item.get("engines", {}).get("v1", {})
        raw = v1.get("prediction") if isinstance(v1, dict) else None
        predictions = {
            key: _market_v1_1(raw.get(key) if isinstance(raw, dict) else None, THRESHOLDS[key])
            for key in MARKETS
        }
        available = [p["status"] != "unavailable" for p in predictions.values()]
        calculation_status = (
            "available" if all(available) else "partial" if any(available) else "unavailable"
        )
        records.append({
            "match_id": str(item["match_id"]),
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
                    "minimum_sample_per_team": MIN_SAMPLE,
                "maximum_sample_per_team": 10,
                "exception_rule": "one_team_strictly_above_80_and_other_at_least_60",
                    "source_engine": "v1",
                    "calibration_status": "descriptive_not_probability",
                }
            },
            "actual": deepcopy(item.get("actual")),
        })

    result = {
        "schema_version": 1,
        "generated_at_utc": (now or datetime.now(UTC)).astimezone(UTC).isoformat().replace("+00:00", "Z"),
        "description": "Moteur V1.1 indépendant : seuil normal de 70 % sur les deux équipes; exception si une équipe dépasse strictement 80 % et l’autre atteint au moins 60 %; minimum 2 et maximum 10 matchs récents par équipe; même compétition et même saison, avant le coup d’envoi. Fréquence historique, pas une probabilité prédictive.",
        "engines": {
            "v1_1": {
                "name": "Fréquences historiques V1.1",
                "thresholds": THRESHOLDS,
                "minimum_sample_per_team": MIN_SAMPLE,
                "source_engine": "v1",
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
    print("Moteur V1.1 : {} matchs, {} snapshots (seuils O15=70 %, O25=70 %, BTTS=70 %).".format(
        result["counts"]["total_matches"], result["counts"]["with_snapshot"]
    ))


if __name__ == "__main__":
    main()
