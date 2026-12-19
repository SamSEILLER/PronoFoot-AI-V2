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

FIXTURE_STATUSES = {"scheduled", "upcoming", "not_started", "not started", "not-started", "timed", "ns"}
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


def _kickoff(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        return parsed if parsed.tzinfo is not None else None
    except ValueError:
        return None


def build_historical_predictions(
    root: Path = ROOT, generated_at: datetime | None = None
) -> dict[str, Any]:
    """Build historical snapshots and upcoming base-lambda predictions.

    Historical fixtures retain their pre-kickoff reconstruction. Future fixtures
    use the exact same shared base-lambda function as O15, O25 and BTTS V2.
    This file deliberately remains independent from those market engines'
    selection thresholds and rest/weather adjustments.
    """
    current = (generated_at or datetime.now(UTC)).astimezone(UTC)
    match_dir = root / "data/processed/matches"
    future_dir = root / "data/processed/matches_future"
    history_files = sorted(match_dir.glob("*.json")) if match_dir.exists() else []
    future_files = sorted(future_dir.glob("*.json")) if future_dir.exists() else []
    rows_by_competition: dict[str, list[dict[str, Any]]] = {}
    historical_fixtures: list[dict[str, Any]] = []
    future_fixtures: list[dict[str, Any]] = []

    for path in history_files:
        for row in _read_rows(path):
            competition = str(row.get("competition_slug") or path.stem)
            normalized = dict(row)
            normalized["competition_slug"] = competition
            rows_by_competition.setdefault(competition, []).append(normalized)
            status = str(row.get("status") or "").strip().lower()
            match_id = row.get("match_id") or row.get("provider_match_id")
            if (
                status in FINISHED_STATUSES
                and match_id is not None and str(match_id).strip()
                and _valid_score(row.get("home_score"))
                and _valid_score(row.get("away_score"))
            ):
                fixture = dict(normalized)
                fixture["match_id"] = str(match_id)
                historical_fixtures.append(fixture)

    for path in future_files:
        for row in _read_rows(path):
            competition = str(row.get("competition_slug") or path.stem)
            status = str(row.get("status") or "").strip().lower()
            match_id = row.get("match_id") or row.get("provider_match_id")
            kickoff = _kickoff(row.get("kickoff_utc"))
            if (
                status not in FIXTURE_STATUSES
                or match_id is None or not str(match_id).strip()
                or kickoff is None or kickoff.astimezone(UTC) <= current
            ):
                continue
            fixture = dict(row)
            fixture["competition_slug"] = competition
            fixture["match_id"] = str(match_id)
            future_fixtures.append(fixture)

    results: dict[str, Any] = {}

    def add_record(fixture: dict[str, Any], category: str) -> None:
        competition = str(fixture["competition_slug"])
        match_id = str(fixture["match_id"])
        lambdas = calculate_base_lambdas(
            rows_by_competition.get(competition, []), fixture
        )
        record: dict[str, Any] = {
            "match_id": match_id,
            "match_category": category,
            "competition_slug": competition,
            "season": fixture.get("season"),
            "kickoff_utc": fixture.get("kickoff_utc"),
            "home_team": fixture.get("home_team"),
            "away_team": fixture.get("away_team"),
            "lambda_status": lambdas.get("status"),
        }
        if category == "historical":
            record["actual_score"] = {
                "home": fixture.get("home_score"),
                "away": fixture.get("away_score"),
            }
        if lambdas.get("status") != "estimated":
            record["status"] = "unavailable"
            record["reason"] = lambdas.get("reason", "base_lambdas_unavailable")
            record["lambda_samples"] = lambdas.get("samples", {})
            record["markets"] = {}
        else:
            lambda_home = float(lambdas["lambda_home"])
            lambda_away = float(lambdas["lambda_away"])
            record.update({
                "status": "available",
                "lambda_home": lambda_home,
                "lambda_away": lambda_away,
                "lambda_total": round(lambda_home + lambda_away, 4),
                "lambda_samples": lambdas.get("samples", {}),
                "competition_baselines": lambdas.get("competition_baselines", {}),
                "team_rates": lambdas.get("team_rates", {}),
                "team_reference_matches": lambdas.get("team_reference_matches"),
                "competition_reference_matches": lambdas.get("competition_reference_matches"),
                "history_cutoff_exclusive_utc": lambdas.get("history_cutoff_exclusive_utc"),
                "markets": _probabilities(lambda_home, lambda_away),
            })
        results[match_id] = record

    for fixture in historical_fixtures:
        add_record(fixture, "historical")
    for fixture in future_fixtures:
        add_record(fixture, "future")

    historical_available = sum(
        item.get("match_category") == "historical" and item.get("status") == "available"
        for item in results.values()
    )
    future_available = sum(
        item.get("match_category") == "future" and item.get("status") == "available"
        for item in results.values()
    )
    total_available = historical_available + future_available
    total_fixtures = len(historical_fixtures) + len(future_fixtures)
    return {
        "schema_version": 2,
        "engine": "historical_v2",
        "model": "base_v2_lambdas_independent_poisson",
        "generated_at_utc": current.isoformat().replace("+00:00", "Z"),
        "method": "shared_pre_kickoff_base_v2_lambdas_then_market_specific_poisson_probability",
        "selection_rules": "none",
        "adjustments": "none",
        "markets": ["o15", "o25", "btts"],
        "matches": results,
        "quality": {
            "fixtures_loaded": total_fixtures,
            "fixtures_with_probabilities": total_available,
            "fixtures_without_base_lambdas": total_fixtures - total_available,
            "historical_fixtures_loaded": len(historical_fixtures),
            "historical_fixtures_with_probabilities": historical_available,
            "future_fixtures_loaded": len(future_fixtures),
            "future_fixtures_with_probabilities": future_available,
            "future_fixtures_without_base_lambdas": len(future_fixtures) - future_available,
        },
    }

def main() -> None:
    payload = build_historical_predictions()
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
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
