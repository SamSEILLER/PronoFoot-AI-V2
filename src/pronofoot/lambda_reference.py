"""Single source of truth for the V2 base expected-goals lambdas."""
from __future__ import annotations

import math
from datetime import datetime
from typing import Any

FINISHED_STATUSES = {"finished", "ft", "full_time", "full-time", "fulltime", "ended", "completed"}
MIN_TEAM_REFERENCE_MATCHES = 1
TEAM_REFERENCE_MATCHES = 5
MIN_COMPETITION_REFERENCE_MATCHES = 1
COMPETITION_REFERENCE_MATCHES = 80


def _kickoff(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        return parsed if parsed.tzinfo is not None else None
    except ValueError:
        return None


def _score(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def calculate_base_lambdas(
    history: list[dict[str, Any]], fixture: dict[str, Any]
) -> dict[str, Any]:
    """Calculate shared lambdas from the last 5 team venue matches and last 80
    finished competition matches, strictly before kickoff and in the same season.
    At least one match per team and one competition match are required.
    Smaller samples than the 5/80 targets are used as-is; previous seasons are excluded.
    """
    kickoff = _kickoff(fixture.get("kickoff_utc"))
    competition = fixture.get("competition_slug")
    season = str(fixture.get("season") or "").strip()
    home_id = str(fixture.get("home_team_id") or "")
    away_id = str(fixture.get("away_team_id") or "")
    if kickoff is None or not competition or not season or not home_id or not away_id:
        return {"status": "unavailable", "reason": "invalid_fixture_context"}

    eligible = []
    for row in history:
        row_kickoff = _kickoff(row.get("kickoff_utc"))
        if (
            row.get("competition_slug") != competition
            or str(row.get("season") or "").strip() != season
            or row_kickoff is None or row_kickoff >= kickoff
            or str(row.get("status", "")).strip().lower() not in FINISHED_STATUSES
            or not _score(row.get("home_score"))
            or not _score(row.get("away_score"))
        ):
            continue
        eligible.append(row)
    eligible.sort(key=lambda row: _kickoff(row["kickoff_utc"]), reverse=True)

    competition_rows = eligible[:COMPETITION_REFERENCE_MATCHES]
    home_rows = [
        row for row in eligible if str(row.get("home_team_id") or "") == home_id
    ][:TEAM_REFERENCE_MATCHES]
    away_rows = [
        row for row in eligible if str(row.get("away_team_id") or "") == away_id
    ][:TEAM_REFERENCE_MATCHES]

    if len(competition_rows) == 0:
        return {"status": "unavailable", "reason": "no_competition_history",
                "samples": {"home_venue": len(home_rows), "away_venue": len(away_rows),
                            "competition": len(competition_rows)},
                "minimums": {"team_venue": MIN_TEAM_REFERENCE_MATCHES,
                             "competition": MIN_COMPETITION_REFERENCE_MATCHES}}
    if len(competition_rows) < MIN_COMPETITION_REFERENCE_MATCHES:
        return {"status": "unavailable", "reason": "insufficient_competition_history",
                "samples": {"home_venue": len(home_rows), "away_venue": len(away_rows),
                            "competition": len(competition_rows)},
                "minimums": {"team_venue": MIN_TEAM_REFERENCE_MATCHES,
                             "competition": MIN_COMPETITION_REFERENCE_MATCHES}}
    if (len(home_rows) < MIN_TEAM_REFERENCE_MATCHES
            or len(away_rows) < MIN_TEAM_REFERENCE_MATCHES):
        return {"status": "unavailable", "reason": "insufficient_team_venue_history",
                "samples": {"home_venue": len(home_rows), "away_venue": len(away_rows),
                            "competition": len(competition_rows)},
                "minimums": {"team_venue": MIN_TEAM_REFERENCE_MATCHES,
                             "competition": MIN_COMPETITION_REFERENCE_MATCHES}}

    league_home = sum(row["home_score"] for row in competition_rows) / len(competition_rows)
    league_away = sum(row["away_score"] for row in competition_rows) / len(competition_rows)
    if league_home <= 0 or league_away <= 0:
        return {"status": "unavailable", "reason": "invalid_competition_baseline"}

    home_scored = sum(row["home_score"] for row in home_rows) / len(home_rows)
    home_conceded = sum(row["away_score"] for row in home_rows) / len(home_rows)
    away_scored = sum(row["away_score"] for row in away_rows) / len(away_rows)
    away_conceded = sum(row["home_score"] for row in away_rows) / len(away_rows)

    lambda_home = home_scored * away_conceded / league_home
    lambda_away = away_scored * home_conceded / league_away
    if not all(math.isfinite(value) and value >= 0 for value in (lambda_home, lambda_away)):
        return {"status": "unavailable", "reason": "invalid_expected_goals"}

    return {
        "status": "estimated",
        "model": "shared_base_lambdas_v1",
        "lambda_home": round(lambda_home, 4),
        "lambda_away": round(lambda_away, 4),
        "lambda_total": round(lambda_home + lambda_away, 4),
        "samples": {
            "home_venue": len(home_rows),
            "away_venue": len(away_rows),
            "competition": len(competition_rows),
        },
        "competition_baselines": {
            "home_goals_per_match": round(league_home, 4),
            "away_goals_per_match": round(league_away, 4),
        },
        "team_rates": {
            "home_scored_per_match": round(home_scored, 4),
            "home_conceded_per_match": round(home_conceded, 4),
            "away_scored_per_match": round(away_scored, 4),
            "away_conceded_per_match": round(away_conceded, 4),
        },
        "method": "last_5_home_and_away_team_matches_times_opponent_conceded_divided_by_last_80_competition_venue_average",
        "team_reference_matches": TEAM_REFERENCE_MATCHES,
        "competition_reference_matches": COMPETITION_REFERENCE_MATCHES,
        "season_scope": season,
        "history_cutoff_exclusive_utc": fixture.get("kickoff_utc"),
    }
