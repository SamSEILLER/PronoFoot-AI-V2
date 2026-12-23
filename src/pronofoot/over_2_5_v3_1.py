"""O2.5 V3.1 — independent opponent-strength-corrected Poisson engine."""
from __future__ import annotations

import json
import math
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pronofoot.lambda_reference import calculate_base_lambdas
from pronofoot.opponent_strength import calculate_opponent_strength
from pronofoot.corrected_lambdas import calculate_corrected_lambdas
from pronofoot.status import ROOT

THRESHOLD_PCT = 70.0
FIXTURE_STATUSES = {"scheduled", "upcoming", "not_started", "not started", "not-started", "timed", "ns"}


def over_2_5_probability(lambda_home: float, lambda_away: float) -> float:
    values = (lambda_home, lambda_away)
    if any(isinstance(v, bool) or not isinstance(v, (int, float))
           or not math.isfinite(v) or v < 0 for v in values):
        raise ValueError("Les lambdas doivent être des nombres finis positifs ou nuls.")
    total = float(lambda_home) + float(lambda_away)
    return max(0.0, min(1.0, 1.0 - math.exp(-total) * (1.0 + total + total * total / 2.0)))


def predict_o25(corrected_lambdas: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(corrected_lambdas, dict) or corrected_lambdas.get("status") != "estimated":
        return {"status": "unavailable", "reason": "corrected_lambdas_unavailable"}
    try:
        probability = round(over_2_5_probability(
            float(corrected_lambdas["lambda_home"]),
            float(corrected_lambdas["lambda_away"]),
        ) * 100.0, 2)
    except (KeyError, TypeError, ValueError):
        return {"status": "unavailable", "reason": "invalid_corrected_lambdas"}
    # Seul le seuil OUI de 70 % est défini. En dessous : NEUTRE, pas NON.
    return {
        "status": "available",
        "market": "over_2_5",
        "probability_yes": probability,
        "probability_no": round(100.0 - probability, 2),
        "threshold_pct": THRESHOLD_PCT,
        "selection": "OUI" if probability >= THRESHOLD_PCT else "NEUTRE",
        "selection_rule": "yes_if_probability_at_least_70_else_neutral",
        "calibration_status": "not_calibrated",
    }


def build_predictions(root: Path = ROOT, now: datetime | None = None) -> dict[str, Any]:
    config = json.loads((root / "config/competitions.json").read_text(encoding="utf-8"))
    strength_path = root / "data/processed/opponent-strength-predictions.json"
    try:
        strength_payload = json.loads(strength_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        strength_payload = {}
    strength_matches = strength_payload.get("matches", {}) if isinstance(strength_payload, dict) else {}
    current = (now or datetime.now(UTC)).astimezone(UTC)
    results: dict[str, Any] = {}
    skipped = 0
    loaded = 0
    for competition in config.get("competitions", []) if isinstance(config, dict) else []:
        if not isinstance(competition, dict) or not competition.get("slug"):
            continue
        slug = str(competition["slug"])
        def rows(path: Path) -> list[dict[str, Any]]:
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return []
            return [x for x in payload if isinstance(x, dict)] if isinstance(payload, list) else []
        history = rows(root / "data/processed/matches" / f"{slug}.json")
        future = rows(root / "data/processed/matches_future" / f"{slug}.json")
        seasons = {str(x.get("season") or "").strip() for x in history + future if str(x.get("season") or "").strip()}
        if not seasons:
            continue
        def season_key(value: str) -> tuple[int, str]:
            digits = "".join(c for c in value if c.isdigit())
            return (int(digits[:4]) if len(digits) >= 4 else 0, value)
        season = max(seasons, key=season_key)
        season_history = [x for x in history if str(x.get("season") or "").strip() == season]
        for fixture in future:
            if str(fixture.get("season") or "").strip() != season or str(fixture.get("status") or "").strip().lower() not in FIXTURE_STATUSES:
                continue
            kickoff_raw = fixture.get("kickoff_utc")
            try:
                kickoff = datetime.fromisoformat(str(kickoff_raw).replace("Z", "+00:00"))
            except ValueError:
                skipped += 1
                continue
            if kickoff.tzinfo is None or kickoff.astimezone(UTC) <= current:
                continue
            match_id = fixture.get("match_id") or fixture.get("provider_match_id")
            if match_id is None or not str(match_id).strip():
                skipped += 1
                continue
            key = str(match_id)
            base = calculate_base_lambdas(season_history, fixture)
            strength = strength_matches.get(key)
            if not isinstance(strength, dict):
                strength = calculate_opponent_strength(season_history, fixture)
            corrected = calculate_corrected_lambdas(base, strength)
            market = predict_o25(corrected)
            item = {
                "match_id": key, "competition_slug": slug, "season": season,
                "kickoff_utc": kickoff_raw, "home_team": fixture.get("home_team"),
                "away_team": fixture.get("away_team"), "status": market.get("status"),
                "base_lambdas": base, "opponent_strength": strength,
                "corrected_lambdas": corrected, "market": market,
            }
            if market.get("status") == "available":
                item.update({
                    "lambda_home": corrected["lambda_home"],
                    "lambda_away": corrected["lambda_away"],
                    "lambda_total": corrected["lambda_total"],
                    "probability_yes": market["probability_yes"],
                    "probability_no": market["probability_no"],
                    "threshold_pct": THRESHOLD_PCT,
                    "selection": market["selection"],
                    "selection_rule": market["selection_rule"],
                    "calibration_status": "not_calibrated",
                })
            else:
                item["reason"] = market.get("reason")
            results[key] = item
            loaded += 1
    return {
        "schema_version": 1, "engine": "o25_v3_1",
        "model": "opponent_strength_corrected_lambdas_independent_poisson_o25_v3_1",
        "generated_at_utc": current.isoformat().replace("+00:00", "Z"),
        "market": "o25", "threshold_pct": THRESHOLD_PCT,
        "selection_rule": "OUI si P(O2.5) >= 70 % ; NEUTRE sinon ; aucun seuil NON",
        "adjustments": "opponent_strength_ppm_corrected_goal_rates_only",
        "calibration_status": "not_calibrated", "matches": results,
        "quality": {"fixtures_loaded": loaded, "fixtures_skipped": skipped,
                    "fixtures_with_probabilities": sum(x.get("status") == "available" for x in results.values()),
                    "fixtures_unavailable": sum(x.get("status") != "available" for x in results.values())},
    }


def main() -> None:
    payload = build_predictions()
    output = ROOT / "data/processed/o25-v3-1-predictions.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("O2.5 V3.1 :", payload["quality"]["fixtures_with_probabilities"], "prédictions disponibles sur", payload["quality"]["fixtures_loaded"], "matchs.")


if __name__ == "__main__":
    main()
