"""Moteur spécialisé O15 V1 — probabilité Over 1.5 à partir des buts attendus.

Le moteur ne collecte aucune donnée et ne modifie pas les modèles communs.
Il consomme goal-predictions.json, calcule P(total goals >= 2) sous Poisson
indépendant et applique des règles de sélection configurables et explicites.
Les probabilités sont des estimations non calibrées.
"""
from __future__ import annotations

import json
import math
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pronofoot.status import ROOT

DEFAULT_CONFIG = {
    "schema_version": 1,
    "engine": "O15 V1",
    "market": "over_1_5",
    "model": "independent_poisson_total_goals_v1",
    "selection": {
        "minimum_probability_pct": 80,
        "minimum_matches_per_team": 5,
    },
}


def _valid_non_negative_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
        and value >= 0
    )


def over_1_5_probability(lambda_home: float, lambda_away: float) -> float:
    """Return P(total goals >= 2) under independent Poisson goal counts."""
    if not _valid_non_negative_number(lambda_home) or not _valid_non_negative_number(lambda_away):
        raise ValueError("Les lambdas doivent être des nombres finis positifs ou nuls.")
    total = float(lambda_home) + float(lambda_away)
    probability = 1.0 - math.exp(-total) * (1.0 + total)
    return min(1.0, max(0.0, probability))


def _read_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _selection_config(config: dict[str, Any]) -> tuple[float, int]:
    selection = config.get("selection")
    if not isinstance(selection, dict):
        selection = {}
    threshold = selection.get("minimum_probability_pct", 80)
    minimum_matches = selection.get("minimum_matches_per_team", 5)
    if (
        isinstance(threshold, bool)
        or not isinstance(threshold, (int, float))
        or not math.isfinite(float(threshold))
        or not 0 <= threshold <= 100
    ):
        raise ValueError("selection.minimum_probability_pct doit être compris entre 0 et 100.")
    if isinstance(minimum_matches, bool) or not isinstance(minimum_matches, int) or minimum_matches < 1:
        raise ValueError("selection.minimum_matches_per_team doit être un entier positif.")
    return float(threshold), minimum_matches


def build_o15_predictions(
    goal_predictions: dict[str, Any],
    config: dict[str, Any] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Build O15-only predictions from the common expected-goals data."""
    settings = config if isinstance(config, dict) else DEFAULT_CONFIG
    threshold, minimum_matches = _selection_config(settings)
    source_matches = goal_predictions.get("matches", {})
    if not isinstance(source_matches, dict):
        source_matches = {}

    matches: dict[str, dict[str, Any]] = {}
    counts = {
        "fixtures_received": len(source_matches),
        "probabilities_available": 0,
        "selection_candidates": 0,
        "insufficient_history": 0,
        "invalid_expected_goals": 0,
    }

    for match_id, source in source_matches.items():
        if not isinstance(source, dict):
            counts["invalid_expected_goals"] += 1
            continue
        expected = source.get("expected_goals")
        if not isinstance(expected, dict) or expected.get("status") != "estimated":
            counts["invalid_expected_goals"] += 1
            continue
        lambda_home = expected.get("lambda_home")
        lambda_away = expected.get("lambda_away")
        if not _valid_non_negative_number(lambda_home) or not _valid_non_negative_number(lambda_away):
            counts["invalid_expected_goals"] += 1
            continue

        samples = expected.get("samples")
        if not isinstance(samples, dict):
            samples = {}
        home_n, away_n = samples.get("home"), samples.get("away")
        valid_samples = all(
            isinstance(value, int) and not isinstance(value, bool) and value >= 0
            for value in (home_n, away_n)
        )
        probability_pct = round(
            over_1_5_probability(float(lambda_home), float(lambda_away)) * 100, 2
        )
        counts["probabilities_available"] += 1

        if not valid_samples or min(home_n, away_n) < minimum_matches:
            selection_status = "insufficient_history"
            reason = "Historique insuffisant pour les deux équipes."
            confidence = "low"
            counts["insufficient_history"] += 1
        elif probability_pct < threshold:
            selection_status = "below_threshold"
            reason = "Probabilité estimée inférieure au seuil de sélection configuré."
            confidence = "medium" if min(home_n, away_n) < 10 else "high"
        else:
            selection_status = "candidate"
            reason = "Seuil de sélection atteint ; estimation à confirmer car non calibrée."
            confidence = "medium" if min(home_n, away_n) < 10 else "high"
            counts["selection_candidates"] += 1

        matches[str(match_id)] = {
            "match_id": str(source.get("match_id") or match_id),
            "competition_slug": source.get("competition_slug"),
            "season": source.get("season"),
            "kickoff_utc": source.get("kickoff_utc"),
            "home_team": source.get("home_team"),
            "away_team": source.get("away_team"),
            "market": "over_1_5",
            "probability_yes_pct": probability_pct,
            "fair_odds_estimate": round(100 / probability_pct, 3) if probability_pct > 0 else None,
            "expected_goals": {
                "home": round(float(lambda_home), 4),
                "away": round(float(lambda_away), 4),
                "total": round(float(lambda_home) + float(lambda_away), 4),
            },
            "samples": {"home": home_n, "away": away_n} if valid_samples else None,
            "sample_confidence": confidence,
            "selection_status": selection_status,
            "selection_reason": reason,
            "calibration_status": "not_calibrated",
            "probability_method": "1 - exp(-(lambda_home + lambda_away)) * (1 + lambda_home + lambda_away)",
            "history_cutoff_exclusive_utc": source.get("history_cutoff_exclusive_utc"),
        }

    current = (now or datetime.now(UTC)).astimezone(UTC)
    return {
        "schema_version": 1,
        "engine": "O15 V1",
        "model": "independent_poisson_total_goals_v1",
        "market": "over_1_5",
        "generated_at_utc": current.isoformat().replace("+00:00", "Z"),
        "source": "data/processed/goal-predictions.json",
        "selection_parameters": {
            "minimum_probability_pct": threshold,
            "minimum_matches_per_team": minimum_matches,
            "status": "initial_provisional_settings",
        },
        "calibration_status": "not_calibrated",
        "matches": matches,
        "quality": counts,
    }


def write_o15_predictions(root: Path = ROOT, now: datetime | None = None) -> dict[str, Any]:
    base = Path(root)
    source = _read_json(base / "data/processed/goal-predictions.json")
    config = _read_json(base / "config/o15-v1.json") or DEFAULT_CONFIG
    payload = build_o15_predictions(source, config, now)
    output = base / "data/processed/o15-v1-predictions.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return payload


def main() -> None:
    payload = write_o15_predictions()
    quality = payload["quality"]
    print(
        f"O15 V1 : {quality['selection_candidates']} candidats, "
        f"{quality['probabilities_available']} probabilités, "
        f"{quality['insufficient_history']} historiques insuffisants. "
        "Probabilités non calibrées."
    )


if __name__ == "__main__":
    main()
