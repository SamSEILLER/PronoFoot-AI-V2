"""Independent opponent-strength correction for team goal averages.

This module is deliberately separate from every prediction market engine.
It reads processed match history and writes its own public JSON artifact.
"""
from __future__ import annotations

import json
import math
from datetime import UTC, datetime
from itertools import groupby
from pathlib import Path
from typing import Any

from pronofoot.lambda_reference import FINISHED_STATUSES
from pronofoot.status import ROOT
FIXTURE_STATUSES = {"scheduled", "upcoming", "not_started", "not started", "not-started", "timed", "ns"}
LOW_SAMPLE_MATCHES = 3



def _kickoff(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        return parsed if parsed.tzinfo is not None else None
    except ValueError:
        return None


def _valid_score(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _read_rows(path: Path) -> list[dict[str, Any]]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [row for row in payload if isinstance(row, dict)] if isinstance(payload, list) else []


def _level(delta_ppm: float) -> tuple[str, float, float]:
    """Moderate opponent-strength grid: wider neutral band, smaller coefficients."""
    if delta_ppm <= -0.75:
        return "very_weak", 0.90, 1.10
    if delta_ppm <= -0.25:
        return "weak", 0.95, 1.05
    if delta_ppm < 0.25:
        return "average", 1.00, 1.00
    if delta_ppm < 0.75:
        return "strong", 1.05, 0.95
    return "very_strong", 1.10, 0.90


def _valid_history_row(row: dict[str, Any], competition: str, season: str) -> bool:
    return (
        row.get("competition_slug") == competition
        and str(row.get("season") or "").strip() == season
        and str(row.get("status") or "").strip().lower() in FINISHED_STATUSES
        and bool(str(row.get("home_team_id") or "").strip())
        and bool(str(row.get("away_team_id") or "").strip())
        and _kickoff(row.get("kickoff_utc")) is not None
        and _valid_score(row.get("home_score"))
        and _valid_score(row.get("away_score"))
    )


def _team_average(team_id: str, rows: list[dict[str, Any]], selected_rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Correct selected venue matches using both teams' pre-match PPM."""
    stats: dict[str, dict[str, float]] = {}
    selected_ids = {str(row.get("match_id") or row.get("provider_match_id") or "") for row in selected_rows}
    scored_total = 0.0
    conceded_total = 0.0
    played = 0
    low_sample_opponents: list[dict[str, Any]] = []

    ordered = sorted(rows, key=lambda row: _kickoff(row.get("kickoff_utc")) or datetime.min.replace(tzinfo=UTC))
    for _, same_kickoff_rows in groupby(ordered, key=lambda row: _kickoff(row.get("kickoff_utc"))):
        kickoff_group = list(same_kickoff_rows)
        for row in kickoff_group:
            match_key = str(row.get("match_id") or row.get("provider_match_id") or "")
            if match_key not in selected_ids:
                continue
            home_id = str(row.get("home_team_id") or "")
            away_id = str(row.get("away_team_id") or "")
            if team_id not in (home_id, away_id):
                continue
            is_home = team_id == home_id
            opponent_id = away_id if is_home else home_id
            opponent_name = str((row.get("away_team") if is_home else row.get("home_team")) or opponent_id)
            own_before = stats.get(team_id, {"points": 0.0, "played": 0.0})
            opponent_before = stats.get(opponent_id, {"points": 0.0, "played": 0.0})
            if own_before["played"] > 0 and opponent_before["played"] > 0:
                own_ppm = own_before["points"] / own_before["played"]
                opponent_ppm = opponent_before["points"] / opponent_before["played"]
                _, scored_coefficient, conceded_coefficient = _level(opponent_ppm - own_ppm)
            else:
                scored_coefficient, conceded_coefficient = 1.0, 1.0

            hs, aws = int(row["home_score"]), int(row["away_score"])
            goals_scored = hs if is_home else aws
            goals_conceded = aws if is_home else hs
            scored_total += goals_scored * scored_coefficient
            conceded_total += goals_conceded * conceded_coefficient
            played += 1
            if (own_before["played"] < LOW_SAMPLE_MATCHES
                    or opponent_before["played"] < LOW_SAMPLE_MATCHES):
                low_sample_opponents.append({
                    "match_id": match_key,
                    "team_id": team_id,
                    "team": str((row.get("home_team") if is_home else row.get("away_team")) or team_id),
                    "team_matches_before_match": int(own_before["played"]),
                    "opponent_id": opponent_id,
                    "opponent": opponent_name,
                    "opponent_matches_before_match": int(opponent_before["played"]),
                })

        # Update the full season table only after every same-kickoff match is evaluated.
        for row in kickoff_group:
            home_id = str(row.get("home_team_id") or "")
            away_id = str(row.get("away_team_id") or "")
            home = stats.setdefault(home_id, {"points": 0.0, "played": 0.0})
            away = stats.setdefault(away_id, {"points": 0.0, "played": 0.0})
            hs, aws = int(row["home_score"]), int(row["away_score"])
            if hs > aws:
                home["points"] += 3
            elif hs < aws:
                away["points"] += 3
            else:
                home["points"] += 1
                away["points"] += 1
            home["played"] += 1
            away["played"] += 1

    if played == 0:
        return {"status": "unavailable", "reason": "no_prior_team_venue_matches", "played": 0}
    final = stats.get(team_id, {"points": 0.0, "played": 0.0})
    return {
        "status": "estimated",
        "played": played,
        "points_per_match": round(final["points"] / final["played"], 4) if final["played"] else None,
        "goals_scored_corrected_per_match": round(scored_total / played, 4),
        "goals_conceded_corrected_per_match": round(conceded_total / played, 4),
        "low_sample_opponents_count": len(low_sample_opponents),
        "low_sample_opponents": low_sample_opponents,
    }


def calculate_opponent_strength(
    history: list[dict[str, Any]], fixture: dict[str, Any]
) -> dict[str, Any]:
    """Calculate corrected season goal averages independently for both fixture teams."""
    kickoff = _kickoff(fixture.get("kickoff_utc"))
    competition = str(fixture.get("competition_slug") or "")
    season = str(fixture.get("season") or "").strip()
    home_id = str(fixture.get("home_team_id") or "")
    away_id = str(fixture.get("away_team_id") or "")
    if kickoff is None or not competition or not season or not home_id or not away_id:
        return {"status": "unavailable", "reason": "invalid_fixture_context"}

    eligible = [
        row for row in history
        if _valid_history_row(row, competition, season)
        and (_kickoff(row.get("kickoff_utc")) or kickoff) < kickoff
    ]
    eligible.sort(key=lambda row: _kickoff(row.get("kickoff_utc")) or kickoff)

    home_current = _current_ppm(home_id, eligible)
    away_current = _current_ppm(away_id, eligible)
    warnings = []
    if away_current["played"] < LOW_SAMPLE_MATCHES:
        warnings.append({
            "team_id": away_id, "team": str(fixture.get("away_team") or away_id),
            "played": away_current["played"], "message": "Moins de 3 matchs joués : PPM de l'adversaire peu fiable."
        })
    if home_current["played"] < LOW_SAMPLE_MATCHES:
        warnings.append({
            "team_id": home_id, "team": str(fixture.get("home_team") or home_id),
            "played": home_current["played"], "message": "Moins de 3 matchs joués : PPM de l'adversaire peu fiable."
        })

    # Match the base calculation's venue-specific sample: last 5 home matches
    # for the home team and last 5 away matches for the away team.
    latest_first = sorted(
        eligible,
        key=lambda row: _kickoff(row.get("kickoff_utc")) or kickoff,
        reverse=True,
    )
    home_rows = [row for row in latest_first if str(row.get("home_team_id") or "") == home_id][:5]
    away_rows = [row for row in latest_first if str(row.get("away_team_id") or "") == away_id][:5]

    home = _team_average(home_id, eligible, home_rows)
    away = _team_average(away_id, eligible, away_rows)
    if home.get("status") != "estimated" or away.get("status") != "estimated":
        return {
            "status": "unavailable",
            "reason": "insufficient_team_history",
            "home": home,
            "away": away,
            "current_ppm": {"home": home_current, "away": away_current},
            "low_sample_warning": bool(warnings),
            "warnings": warnings,
            "sample_warning_threshold_matches": LOW_SAMPLE_MATCHES,
        }

    return {
        "status": "estimated",
        "model": "opponent_ppm_goal_correction_v2_moderate",
        "home": home,
        "away": away,
        "current_ppm": {"home": home_current, "away": away_current},
        "low_sample_warning": bool(warnings),
        "warnings": warnings,
        "method": "last_5_home_and_away_venue_matches_corrected_match_by_match_using_full_pre_match_season_ppm",
        "coefficients": {
            "very_weak": {"goals_scored": 0.90, "goals_conceded": 1.10},
            "weak": {"goals_scored": 0.95, "goals_conceded": 1.05},
            "average": {"goals_scored": 1.00, "goals_conceded": 1.00},
            "strong": {"goals_scored": 1.05, "goals_conceded": 0.95},
            "very_strong": {"goals_scored": 1.10, "goals_conceded": 0.90},
        },
        "sample_warning_threshold_matches": LOW_SAMPLE_MATCHES,
        "team_reference_matches": 5,
        "ppm_history_scope": "all_eligible_same_season_matches_before_each_historical_kickoff",
        "history_cutoff_exclusive_utc": fixture.get("kickoff_utc"),
    }


def _current_ppm(team_id: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    points = 0
    played = 0
    for row in rows:
        home_id, away_id = str(row.get("home_team_id") or ""), str(row.get("away_team_id") or "")
        if team_id not in (home_id, away_id):
            continue
        hs, aws = int(row["home_score"]), int(row["away_score"])
        if team_id == home_id:
            points += 3 if hs > aws else 1 if hs == aws else 0
        else:
            points += 3 if aws > hs else 1 if aws == hs else 0
        played += 1
    return {"played": played, "points": points, "ppm": round(points / played, 4) if played else None}


def build_predictions(root: Path = ROOT, now: datetime | None = None) -> dict[str, Any]:
    config = json.loads((root / "config/competitions.json").read_text(encoding="utf-8"))
    competitions = config.get("competitions", []) if isinstance(config, dict) else []
    matches_by_competition: dict[str, list[dict[str, Any]]] = {}
    fixtures: list[dict[str, Any]] = []
    for item in competitions:
        if not isinstance(item, dict) or not item.get("slug"):
            continue
        slug = str(item["slug"])
        historical_rows = _read_rows(root / "data/processed/matches" / f"{slug}.json")
        future_rows = _read_rows(root / "data/processed/matches_future" / f"{slug}.json")
        seasons = {
            str(row.get("season") or "").strip()
            for row in historical_rows + future_rows
            if str(row.get("season") or "").strip()
        }
        if not seasons:
            continue
        def season_order(value: str) -> tuple[int, str]:
            digits = "".join(char for char in value if char.isdigit())
            return (int(digits[:4]) if len(digits) >= 4 else 0, value)
        selected_season = max(seasons, key=season_order)
        matches_by_competition[slug] = [
            row for row in historical_rows if str(row.get("season") or "").strip() == selected_season
        ]
        fixtures.extend(
            row for row in future_rows if str(row.get("season") or "").strip() == selected_season
        )

    results: dict[str, Any] = {}
    skipped = 0
    for fixture in fixtures:
        if str(fixture.get("status") or "").strip().lower() not in FIXTURE_STATUSES:
            continue
        match_id = fixture.get("match_id") or fixture.get("provider_match_id")
        if match_id is None or not str(match_id).strip():
            skipped += 1
            continue
        key = str(match_id)
        result = calculate_opponent_strength(
            matches_by_competition.get(str(fixture.get("competition_slug") or ""), []),
            fixture,
        )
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
        "model": "opponent_ppm_goal_correction_v2_moderate",
        "generated_at_utc": current.isoformat().replace("+00:00", "Z"),
        "matches": results,
        "quality": {"fixtures_loaded": len(fixtures), "fixtures_with_records": len(results), "fixtures_skipped": skipped},
    }


def main() -> None:
    payload = build_predictions()
    output = ROOT / "data/processed/opponent-strength-predictions.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Force des adversaires : {payload['quality']['fixtures_with_records']} matchs publiés.")


if __name__ == "__main__":
    main()
