"""Independent expected-goals lambdas using opponent-strength-corrected goal rates."""
from __future__ import annotations

import json
import math
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pronofoot.lambda_reference import calculate_base_lambdas
from pronofoot.status import ROOT

FIXTURE_STATUSES = {"scheduled", "upcoming", "not_started", "not started", "not-started", "timed", "ns"}


def _read_rows(path: Path) -> list[dict[str, Any]]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [row for row in payload if isinstance(row, dict)] if isinstance(payload, list) else []


def calculate_corrected_lambdas(
    base_lambdas: dict[str, Any], opponent_strength: dict[str, Any]
) -> dict[str, Any]:
    """Reuse competition baselines from the base model and replace only team rates."""
    if base_lambdas.get("status") != "estimated":
        return {"status": "unavailable", "reason": "base_lambdas_unavailable"}

    if opponent_strength.get("status") != "estimated":
        return {"status": "unavailable", "reason": "opponent_strength_unavailable"}

    home = opponent_strength.get("home")
    away = opponent_strength.get("away")
    baselines = base_lambdas.get("competition_baselines")
    if not isinstance(home, dict) or not isinstance(away, dict) or not isinstance(baselines, dict):
        return {"status": "unavailable", "reason": "missing_required_inputs"}
    if home.get("status") != "estimated" or away.get("status") != "estimated":
        return {"status": "unavailable", "reason": "corrected_team_rates_unavailable"}

    try:
        home_scored = float(home["goals_scored_corrected_per_match"])
        home_conceded = float(home["goals_conceded_corrected_per_match"])
        away_scored = float(away["goals_scored_corrected_per_match"])
        away_conceded = float(away["goals_conceded_corrected_per_match"])
        league_home = float(baselines["home_goals_per_match"])
        league_away = float(baselines["away_goals_per_match"])
    except (KeyError, TypeError, ValueError):
        return {"status": "unavailable", "reason": "invalid_required_inputs"}

    values = (home_scored, home_conceded, away_scored, away_conceded, league_home, league_away)
    if not all(math.isfinite(value) and value >= 0 for value in values):
        return {"status": "unavailable", "reason": "invalid_required_inputs"}
    if league_home <= 0 or league_away <= 0:
        return {"status": "unavailable", "reason": "invalid_competition_baseline"}

    lambda_home = home_scored * away_conceded / league_home
    lambda_away = away_scored * home_conceded / league_away
    if not all(math.isfinite(value) and value >= 0 for value in (lambda_home, lambda_away)):
        return {"status": "unavailable", "reason": "invalid_expected_goals"}

    return {
        "status": "estimated",
        "model": "opponent_strength_corrected_lambdas_v2_moderate",
        "lambda_home": round(lambda_home, 4),
        "lambda_away": round(lambda_away, 4),
        "lambda_total": round(lambda_home + lambda_away, 4),
        "corrected_team_rates": {
            "home_scored_per_match": round(home_scored, 4),
            "home_conceded_per_match": round(home_conceded, 4),
            "away_scored_per_match": round(away_scored, 4),
            "away_conceded_per_match": round(away_conceded, 4),
        },
        "competition_baselines": baselines,
        "samples": base_lambdas.get("samples", {}),
        "method": "corrected_home_scored_times_corrected_away_conceded_divided_by_base_home_competition_average_and_corrected_away_scored_times_corrected_home_conceded_divided_by_base_away_competition_average",
    }


def build_predictions(root: Path = ROOT, now: datetime | None = None) -> dict[str, Any]:
    config = json.loads((root / "config/competitions.json").read_text(encoding="utf-8"))
    competitions = config.get("competitions", []) if isinstance(config, dict) else []
    strength_path = root / "data/processed/opponent-strength-predictions.json"
    try:
        strength_payload = json.loads(strength_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        strength_payload = {}
    strength_matches = strength_payload.get("matches", {}) if isinstance(strength_payload, dict) else {}

    results: dict[str, Any] = {}
    skipped = 0
    fixtures_loaded = 0
    for item in competitions:
        if not isinstance(item, dict) or not item.get("slug"):
            continue
        slug = str(item["slug"])
        history = _read_rows(root / "data/processed/matches" / f"{slug}.json")
        future = _read_rows(root / "data/processed/matches_future" / f"{slug}.json")
        seasons = {
            str(row.get("season") or "").strip()
            for row in history + future
            if str(row.get("season") or "").strip()
        }
        if not seasons:
            continue

        def season_order(value: str) -> tuple[int, str]:
            digits = "".join(char for char in value if char.isdigit())
            return (int(digits[:4]) if len(digits) >= 4 else 0, value)

        selected_season = max(seasons, key=season_order)
        season_history = [
            row for row in history
            if str(row.get("season") or "").strip() == selected_season
        ]
        for fixture in future:
            if str(fixture.get("season") or "").strip() != selected_season:
                continue
            if str(fixture.get("status") or "").strip().lower() not in FIXTURE_STATUSES:
                continue
            match_id = fixture.get("match_id") or fixture.get("provider_match_id")
            if match_id is None or not str(match_id).strip():
                skipped += 1
                continue
            fixtures_loaded += 1
            key = str(match_id)
            base = calculate_base_lambdas(season_history, fixture)
            strength_record = strength_matches.get(key)
            strength = strength_record if isinstance(strength_record, dict) else {}
            result = calculate_corrected_lambdas(base, strength)
            results[key] = {
                "match_id": key,
                "competition_slug": fixture.get("competition_slug"),
                "season": fixture.get("season"),
                "kickoff_utc": fixture.get("kickoff_utc"),
                "home_team": fixture.get("home_team"),
                "away_team": fixture.get("away_team"),
                **result,
            }

    current = (now or datetime.now(UTC)).astimezone(UTC)
    return {
        "schema_version": 1,
        "model": "opponent_strength_corrected_lambdas_v2_moderate",
        "generated_at_utc": current.isoformat().replace("+00:00", "Z"),
        "matches": results,
        "quality": {
            "fixtures_loaded": fixtures_loaded,
            "fixtures_with_records": len(results),
            "fixtures_skipped": skipped,
        },
    }


def main() -> None:
    payload = build_predictions()
    output = ROOT / "data/processed/corrected-lambdas-predictions.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Lambda corrigés : {payload['quality']['fixtures_with_records']} matchs publiés.")


if __name__ == "__main__":
    main()
