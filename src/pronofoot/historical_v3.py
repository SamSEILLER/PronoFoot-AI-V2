"""V3 opponent-strength-corrected Poisson snapshots for the current season.

Upcoming fixtures retain their prospective snapshots. Finished current-season
matches receive explicitly labelled retrospective calculations using only
same-season results strictly earlier than the original kickoff.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pronofoot.btts_v2 import btts_probability
from pronofoot.lambda_reference import calculate_base_lambdas
from pronofoot.opponent_strength import calculate_opponent_strength
from pronofoot.corrected_lambdas import calculate_corrected_lambdas
from pronofoot.over_1_5_v2 import over_1_5_probability
from pronofoot.over_2_5_v2 import over_2_5_probability
from pronofoot.status import ROOT

FIXTURE_STATUSES = {"scheduled", "upcoming", "not_started", "not started", "not-started", "timed", "ns"}
FINISHED_STATUSES = {
    "finished", "ft", "full_time", "full-time", "fulltime", "ended",
    "completed", "played", "after_extra_time", "after_penalties",
}
MATCH_DIR = ROOT / "data/processed/matches"
OUTPUT_PATH = ROOT / "data/processed/historical-v3-predictions.json"


def _read_rows(path: Path) -> list[dict[str, Any]]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        return []
    return [row for row in payload if isinstance(row, dict)] if isinstance(payload, list) else []


def _read_previous(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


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


def _season_key(value: str) -> tuple[int, str]:
    digits = "".join(char for char in value if char.isdigit())
    return (int(digits[:4]) if len(digits) >= 4 else 0, value)


def build_historical_predictions(
    root: Path = ROOT, generated_at: datetime | None = None
) -> dict[str, Any]:
    """Rebuild current-season retrospective records and retain prospective snapshots.

    Every historical calculation is cutoff strictly before kickoff. Genuine
    future snapshots are retained and recalculated with the current V3 grid.
    """
    current = (generated_at or datetime.now(UTC)).astimezone(UTC)
    match_dir = root / "data/processed/matches"
    future_dir = root / "data/processed/matches_future"
    output_path = root / "data/processed/historical-v3-predictions.json"
    previous = _read_previous(output_path)
    previous_matches = previous.get("matches", {})
    previous_matches = previous_matches if isinstance(previous_matches, dict) else {}

    history_files = sorted(match_dir.glob("*.json")) if match_dir.exists() else []
    future_files = sorted(future_dir.glob("*.json")) if future_dir.exists() else []
    rows_by_competition: dict[str, list[dict[str, Any]]] = {}
    finished_by_id: dict[str, dict[str, Any]] = {}
    future_rows_by_competition: dict[str, list[dict[str, Any]]] = {}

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
                finished_by_id[str(match_id)] = normalized

    for path in future_files:
        for row in _read_rows(path):
            competition = str(row.get("competition_slug") or path.stem)
            future_rows_by_competition.setdefault(competition, []).append(row)

    seasons_by_competition: dict[str, set[str]] = {}
    for competition, rows in rows_by_competition.items():
        seasons_by_competition.setdefault(competition, set()).update(
            str(row.get("season") or "").strip() for row in rows
            if str(row.get("season") or "").strip()
        )
    for competition, rows in future_rows_by_competition.items():
        seasons_by_competition.setdefault(competition, set()).update(
            str(row.get("season") or "").strip() for row in rows
            if str(row.get("season") or "").strip()
        )
    current_seasons = {
        competition: max(seasons, key=_season_key)
        for competition, seasons in seasons_by_competition.items() if seasons
    }

    future_fixtures: list[dict[str, Any]] = []
    fixtures_by_id: dict[str, dict[str, Any]] = {}
    for rows in rows_by_competition.values():
        for row in rows:
            mid = row.get("match_id") or row.get("provider_match_id")
            if mid is not None:
                fixtures_by_id[str(mid)] = row
    for path in future_files:
        for row in _read_rows(path):
            mid = row.get("match_id") or row.get("provider_match_id")
            if mid is not None:
                fixture = dict(row)
                fixture["competition_slug"] = str(row.get("competition_slug") or path.stem)
                fixtures_by_id[str(mid)] = fixture

    results: dict[str, Any] = {}
    retained_snapshots = 0
    retained_with_score = 0
    historical_with_score = 0
    recalculated_existing = 0
    recalculation_unavailable = 0

    # Recalculate every retained V3 snapshot with the current correction grid.
    # Historical inputs are still strictly cutoff at the original kickoff.
    for match_id, old in previous_matches.items():
        if not isinstance(old, dict) or old.get("match_category") != "future":
            continue
        old_competition = str(old.get("competition_slug") or "")
        old_season = str(old.get("season") or "").strip()
        if (current_seasons.get(old_competition) and old_season
                and old_season != current_seasons[old_competition]):
            continue
        key = str(old.get("match_id") or match_id)
        fixture = fixtures_by_id.get(key)
        if fixture is None:
            snapshot = dict(old)
            recalculation_unavailable += 1
        else:
            competition = str(fixture.get("competition_slug") or old.get("competition_slug") or "")
            history = rows_by_competition.get(competition, [])
            base_lambdas = calculate_base_lambdas(history, fixture)
            opponent_strength = calculate_opponent_strength(history, fixture)
            lambdas = calculate_corrected_lambdas(base_lambdas, opponent_strength)
            snapshot = dict(old)
            snapshot.update({
                "competition_slug": competition,
                "season": fixture.get("season"),
                "kickoff_utc": fixture.get("kickoff_utc"),
                "home_team": fixture.get("home_team"),
                "away_team": fixture.get("away_team"),
                "base_lambdas": base_lambdas,
                "opponent_strength": opponent_strength,
                "lambda_status": lambdas.get("status"),
                "opponent_strength_model": opponent_strength.get("model"),
                "opponent_strength_coefficients": opponent_strength.get("coefficients", {}),
                "opponent_strength_warnings": opponent_strength.get("warnings", []),
            })
            if lambdas.get("status") == "estimated":
                lh, la = float(lambdas["lambda_home"]), float(lambdas["lambda_away"])
                snapshot.update({
                    "status": "available", "lambda_home": lh, "lambda_away": la,
                    "lambda_total": float(lambdas["lambda_total"]),
                    "lambda_samples": lambdas.get("samples", {}),
                    "competition_baselines": lambdas.get("competition_baselines", {}),
                    "corrected_team_rates": lambdas.get("corrected_team_rates", {}),
                    "team_rates": lambdas.get("team_rates", {}),
                    "team_reference_matches": lambdas.get("team_reference_matches"),
                    "competition_reference_matches": lambdas.get("competition_reference_matches"),
                    "history_cutoff_exclusive_utc": base_lambdas.get("history_cutoff_exclusive_utc") or fixture.get("kickoff_utc"),
                    "markets": _probabilities(lh, la),
                })
            else:
                snapshot.update({"status": "unavailable", "reason": lambdas.get("reason", "corrected_lambdas_unavailable"), "markets": {}})
                recalculation_unavailable += 1
            recalculated_existing += 1
        # A match may have moved from the prospective archive into the
        # retrospective loop since the last run. Count only those scores that
        # remain attached to retained prospective snapshots; historical rows
        # are counted by the historical loop below.
        finished = finished_by_id.get(key)
        if finished:
            snapshot["actual_score"] = {"home": finished["home_score"], "away": finished["away_score"]}
        snapshot["current_season"] = True
        results[key] = snapshot
        if isinstance(snapshot.get("actual_score"), dict):
            retained_with_score += 1
        retained_snapshots += 1

    historical_loaded = 0
    historical_available = 0
    for competition, rows in rows_by_competition.items():
        current_season = current_seasons.get(competition)
        for fixture in rows:
            season = str(fixture.get("season") or "").strip()
            status = str(fixture.get("status") or "").strip().lower()
            match_id = fixture.get("match_id") or fixture.get("provider_match_id")
            kickoff = _kickoff(fixture.get("kickoff_utc"))
            if (not current_season or season != current_season
                    or status not in FINISHED_STATUSES
                    or match_id is None or not str(match_id).strip()
                    or kickoff is None or kickoff.astimezone(UTC) > current
                    or not _valid_score(fixture.get("home_score"))
                    or not _valid_score(fixture.get("away_score"))):
                continue
            key = str(match_id)
            if key in results:
                continue
            base_lambdas = calculate_base_lambdas(rows, fixture)
            opponent_strength = calculate_opponent_strength(rows, fixture)
            lambdas = calculate_corrected_lambdas(base_lambdas, opponent_strength)
            record: dict[str, Any] = {
                "match_id": key,
                "match_category": "historical",
                "current_season": True,
                "historical_recalculated": True,
                "snapshot_stage": "historical_backfill",
                "recalculated_at_utc": current.isoformat().replace("+00:00", "Z"),
                "competition_slug": competition,
                "season": season,
                "kickoff_utc": fixture.get("kickoff_utc"),
                "home_team": fixture.get("home_team"),
                "away_team": fixture.get("away_team"),
                "actual_score": {"home": fixture["home_score"], "away": fixture["away_score"]},
                "lambda_status": lambdas.get("status"),
                "base_lambdas": base_lambdas,
                "opponent_strength": opponent_strength,
            }
            if lambdas.get("status") != "estimated":
                record["status"] = "unavailable"
                record["reason"] = lambdas.get("reason", "corrected_lambdas_unavailable")
                record["lambda_samples"] = lambdas.get("samples", {})
                record["markets"] = {}
            else:
                lambda_home = float(lambdas["lambda_home"])
                lambda_away = float(lambdas["lambda_away"])
                record.update({
                    "status": "available",
                    "lambda_home": lambda_home,
                    "lambda_away": lambda_away,
                    "lambda_total": float(lambdas["lambda_total"]),
                    "lambda_samples": lambdas.get("samples", {}),
                    "competition_baselines": lambdas.get("competition_baselines", {}),
                    "corrected_team_rates": lambdas.get("corrected_team_rates", {}),
                    "team_rates": lambdas.get("team_rates", {}),
                    "opponent_strength_model": opponent_strength.get("model"),
                    "opponent_strength_coefficients": opponent_strength.get("coefficients", {}),
                    "opponent_strength_warnings": opponent_strength.get("warnings", []),
                    "team_reference_matches": lambdas.get("team_reference_matches"),
                    "competition_reference_matches": lambdas.get("competition_reference_matches"),
                    "history_cutoff_exclusive_utc": base_lambdas.get("history_cutoff_exclusive_utc") or fixture.get("kickoff_utc"),
                    "markets": _probabilities(lambda_home, lambda_away),
                })
                historical_available += 1
            results[key] = record
            if isinstance(record.get("actual_score"), dict):
                historical_with_score += 1
            historical_loaded += 1

    future_fixtures: list[dict[str, Any]] = []
    for competition, rows in future_rows_by_competition.items():
        for row in rows:
            status = str(row.get("status") or "").strip().lower()
            match_id = row.get("match_id") or row.get("provider_match_id")
            kickoff = _kickoff(row.get("kickoff_utc"))
            season = str(row.get("season") or "").strip()
            if (
                season != current_seasons.get(competition)
                or status not in FIXTURE_STATUSES
                or match_id is None or not str(match_id).strip()
                or kickoff is None or kickoff.astimezone(UTC) <= current
            ):
                continue
            fixture = dict(row)
            fixture["competition_slug"] = competition
            fixture["match_id"] = str(match_id)
            future_fixtures.append(fixture)

    new_fixtures = 0
    new_available = 0

    def add_record(fixture: dict[str, Any]) -> None:
        nonlocal new_fixtures, new_available
        competition = str(fixture["competition_slug"])
        match_id = str(fixture["match_id"])
        if match_id in results:
            return
        history = rows_by_competition.get(competition, [])
        base_lambdas = calculate_base_lambdas(history, fixture)
        opponent_strength = calculate_opponent_strength(history, fixture)
        lambdas = calculate_corrected_lambdas(base_lambdas, opponent_strength)
        record: dict[str, Any] = {
            "match_id": match_id,
            "match_category": "future",
            "current_season": True,
            "competition_slug": competition,
            "season": fixture.get("season"),
            "kickoff_utc": fixture.get("kickoff_utc"),
            "home_team": fixture.get("home_team"),
            "away_team": fixture.get("away_team"),
            "lambda_status": lambdas.get("status"),
            "base_lambdas": base_lambdas,
            "opponent_strength": opponent_strength,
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
                "lambda_total": float(lambdas["lambda_total"]),
                "lambda_samples": lambdas.get("samples", {}),
                "competition_baselines": lambdas.get("competition_baselines", {}),
                "corrected_team_rates": lambdas.get("corrected_team_rates", {}),
                "opponent_strength_model": opponent_strength.get("model"),
                "opponent_strength_coefficients": opponent_strength.get("coefficients", {}),
                "opponent_strength_warnings": opponent_strength.get("warnings", []),
                "team_rates": lambdas.get("team_rates", {}),
                "team_reference_matches": lambdas.get("team_reference_matches"),
                "competition_reference_matches": lambdas.get("competition_reference_matches"),
                "history_cutoff_exclusive_utc": base_lambdas.get("history_cutoff_exclusive_utc") or fixture.get("kickoff_utc"),
                "markets": _probabilities(lambda_home, lambda_away),
            })
            new_available += 1
        results[match_id] = record
        new_fixtures += 1

    for fixture in future_fixtures:
        add_record(fixture)

    available = sum(item.get("status") == "available" for item in results.values())
    unavailable = len(results) - available
    return {
        "schema_version": 1,
        "engine": "historical_v3",
        "model": "opponent_strength_corrected_lambdas_independent_poisson",
        "generated_at_utc": current.isoformat().replace("+00:00", "Z"),
        "method": "first_seen_pre_kickoff_opponent_strength_corrected_lambdas_then_market_specific_poisson_probability",
        "selection_rules": "none",
        "adjustments": "opponent_strength_ppm_corrected_goal_rates",
        "opponent_strength_grid": "v2_moderate",
        "markets": ["o15", "o25", "btts"],
        "matches": results,
        "quality": {
            "fixtures_loaded": len(results),
            "fixtures_with_probabilities": available,
            "fixtures_without_corrected_lambdas": unavailable,
            "historical_fixtures_loaded": historical_loaded,
            "historical_fixtures_with_probabilities": historical_available,
            "historical_fixtures_without_probabilities": historical_loaded - historical_available,
            "future_fixtures_loaded": new_fixtures,
            "future_fixtures_with_probabilities": new_available,
            "future_fixtures_without_corrected_lambdas": new_fixtures - new_available,
            "previous_future_snapshots_retained": retained_snapshots,
            "retained_snapshots_with_actual_score": retained_with_score,
            "historical_fixtures_with_actual_score": historical_with_score,
            "total_fixtures_with_actual_score": retained_with_score + historical_with_score,
            "retroactive_historical_calculations": historical_loaded,
            "existing_snapshots_recalculated": recalculated_existing,
            "existing_snapshots_unavailable_after_recalculation": recalculation_unavailable,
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
        "V3 Hist. :",
        payload["quality"]["fixtures_with_probabilities"],
        "snapshots disponibles sur",
        payload["quality"]["fixtures_loaded"],
        "rencontres suivies ; nouveaux matchs :",
        payload["quality"]["future_fixtures_loaded"],
        "; matchs historiques recalculés :",
        payload["quality"]["retroactive_historical_calculations"],
        "; snapshots futurs recalculés :",
        payload["quality"]["existing_snapshots_recalculated"],
    )


if __name__ == "__main__":
    main()
