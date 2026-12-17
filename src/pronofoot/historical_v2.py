"""Historical V2 market probabilities using base V2 lambdas and Poisson only.

This module evaluates past fixtures with the same pre-match base-lambda
reference used by the live V2 engines. It deliberately does not apply market
selection thresholds, verdict rules, rest/weather adjustments, or opponent
strength corrections.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pronofoot.btts_v2 import btts_probability
from pronofoot.lambda_reference import calculate_base_lambdas
from pronofoot.over_1_5_v2 import over_1_5_probability
from pronofoot.over_2_5_v2 import over_2_5_probability
from pronofoot.status import ROOT

FINISHED_STATUSES = {
    "finished", "ft", "full_time", "full-time", "fulltime", "ended",
    "completed", "played", "after_extra_time", "after_penalties",
}
MATCH_DIR = ROOT / "data/processed/matches"
OUTPUT_PATH = ROOT / "data/processed/historical-v2-predictions.json"


def _read_rows(path: Path) -> list[dict[str, Any]]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        return []
    return [row for row in payload if isinstance(row, dict)] if isinstance(payload, list) else []


def _valid_score(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _probabilities(lambda_home: float, lambda_away: float) -> dict[str, dict[str, float]]:
    """Return OUI/NON probabilities only; no selection threshold or verdict."""
    values = {
        "o15": over_1_5_probability(lambda_home, lambda_away),
        "o25": over_2_5_probability(lambda_home, lambda_away),
        "btts": btts_probability(lambda_home, lambda_away),
    }
    return {
        market: {
            "probability_yes": round(probability * 100, 2),
            "probability_no": round((1.0 - probability) * 100, 2),
        }
        for market, probability in values.items()
    }


def build_historical_predictions(
    root: Path = ROOT, generated_at: datetime | None = None
) -> dict[str, Any]:
    """Recalculate every stored finished match from information before kickoff."""
    match_dir = root / "data/processed/matches"
    files = sorted(match_dir.glob("*.json")) if match_dir.exists() else []
    rows_by_competition: dict[str, list[dict[str, Any]]] = {}
    fixtures: list[dict[str, Any]] = []

    for path in files:
        rows = _read_rows(path)
        for row in rows:
            competition = str(row.get("competition_slug") or path.stem)
            rows_by_competition.setdefault(competition, []).append(row)
            status = str(row.get("status") or "").strip().lower()
            match_id = row.get("match_id") or row.get("provider_match_id")
            if (
                status in FINISHED_STATUSES
                and match_id is not None and str(match_id).strip()
                and _valid_score(row.get("home_score"))
                and _valid_score(row.get("away_score"))
            ):
                fixture = dict(row)
                fixture["competition_slug"] = competition
                fixtures.append(fixture)

    results: dict[str, Any] = {}
    unavailable = 0
    for fixture in fixtures:
        competition = str(fixture["competition_slug"])
        match_id = str(fixture.get("match_id") or fixture.get("provider_match_id"))
        lambdas = calculate_base_lambdas(rows_by_competition.get(competition, []), fixture)
        record: dict[str, Any] = {
            "match_id": match_id,
            "competition_slug": competition,
            "season": fixture.get("season"),
            "kickoff_utc": fixture.get("kickoff_utc"),
            "home_team": fixture.get("home_team"),
            "away_team": fixture.get("away_team"),
            "actual_score": {
                "home": fixture.get("home_score"),
                "away": fixture.get("away_score"),
            },
            "lambda_status": lambdas.get("status"),
        }
        if lambdas.get("status") != "estimated":
            record["status"] = "unavailable"
            record["reason"] = lambdas.get("reason", "base_lambdas_unavailable")
            record["markets"] = {}
            unavailable += 1
        else:
            lambda_home = float(lambdas["lambda_home"])
            lambda_away = float(lambdas["lambda_away"])
            record.update({
                "status": "available",
                "lambda_home": lambda_home,
                "lambda_away": lambda_away,
                "lambda_total": round(lambda_home + lambda_away, 4),
                "lambda_samples": lambdas.get("samples", {}),
                "markets": _probabilities(lambda_home, lambda_away),
            })
        results[match_id] = record

    current = (generated_at or datetime.now(UTC)).astimezone(UTC)
    return {
        "schema_version": 1,
        "engine": "historical_v2",
        "model": "base_v2_lambdas_independent_poisson",
        "generated_at_utc": current.isoformat().replace("+00:00", "Z"),
        "method": "pre_kickoff_base_v2_lambdas_then_market_specific_poisson_probability",
        "selection_rules": "none",
        "adjustments": "none",
        "markets": ["o15", "o25", "btts"],
        "matches": results,
        "quality": {
            "fixtures_loaded": len(fixtures),
            "fixtures_with_probabilities": len(fixtures) - unavailable,
            "fixtures_without_base_lambdas": unavailable,
        },
    }


def main() -> None:
    payload = build_historical_predictions()
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\\n",
        encoding="utf-8",
    )
    print(
        "Historique V2 :",
        payload["quality"]["fixtures_with_probabilities"],
        "matchs calculés sur",
        payload["quality"]["fixtures_loaded"],
    )


if __name__ == "__main__":
    main()
