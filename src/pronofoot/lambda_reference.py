"""Single source of truth for the V2 base expected-goals lambdas."""
from __future__ import annotations

import math
from datetime import datetime
from typing import Any

FINISHED_STATUSES = {"finished", "ft", "full_time", "full-time", "fulltime", "ended", "completed"}
TEAM_REFERENCE_MATCHES = 5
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
    Smaller available samples are used as-is; previous seasons are excluded.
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

    if not competition_rows:
        return {"status": "unavailable", "reason": "no_competition_history",
                "samples": {"home_venue": len(home_rows), "away_venue": len(away_rows), "competition": 0}}
    if not home_rows or not away_rows:
        return {"status": "unavailable", "reason": "no_team_venue_history",
                "samples": {"home_venue": len(home_rows), "away_venue": len(away_rows),
                            "competition": len(competition_rows)}}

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

OPPONENT_STRENGTH_MULTIPLIERS = {
    "very_weak": 0.75,
    "weak": 0.85,
    "average": 1.00,
    "strong": 1.15,
    "very_strong": 1.25,
}


def calculate_opponent_weighted_lambdas(
    history: list[dict[str, Any]], fixture: dict[str, Any]
) -> dict[str, Any]:
    """Informational-only lambdas weighting each scored goal by the opponent's
    pre-match overall-table position and points per match. Never used by markets.
    """
    base = calculate_base_lambdas(history, fixture)
    if base.get("status") != "estimated":
        return {"status": "unavailable", "reason": "base_lambdas_unavailable"}

    kickoff = _kickoff(fixture.get("kickoff_utc"))
    competition = fixture.get("competition_slug")
    season = str(fixture.get("season") or "").strip()
    home_id = str(fixture.get("home_team_id") or "")
    away_id = str(fixture.get("away_team_id") or "")
    if kickoff is None:
        return {"status": "unavailable", "reason": "invalid_fixture_context"}

    eligible = []
    for row in history:
        dt = _kickoff(row.get("kickoff_utc"))
        if (row.get("competition_slug") == competition
                and str(row.get("season") or "").strip() == season
                and dt is not None and dt < kickoff
                and str(row.get("status", "")).strip().lower() in FINISHED_STATUSES
                and _score(row.get("home_score")) and _score(row.get("away_score"))):
            eligible.append(row)
    eligible.sort(key=lambda row: _kickoff(row["kickoff_utc"]), reverse=True)
    home_rows = [r for r in eligible if str(r.get("home_team_id") or "") == home_id][:TEAM_REFERENCE_MATCHES]
    away_rows = [r for r in eligible if str(r.get("away_team_id") or "") == away_id][:TEAM_REFERENCE_MATCHES]
    if not home_rows or not away_rows:
        return {"status": "unavailable", "reason": "insufficient_team_venue_history"}

    def opponent_multiplier(opponent_id: str, match_dt: datetime) -> tuple[float, str | None]:
        table: dict[str, dict[str, Any]] = {}
        for played in eligible:
            played_dt = _kickoff(played.get("kickoff_utc"))
            if played_dt is None or played_dt >= match_dt:
                continue
            h_id, a_id = str(played.get("home_team_id") or ""), str(played.get("away_team_id") or "")
            if not h_id or not a_id:
                continue
            h = table.setdefault(h_id, {"points": 0, "played": 0, "gf": 0, "ga": 0, "name": str(played.get("home_team") or h_id)})
            a = table.setdefault(a_id, {"points": 0, "played": 0, "gf": 0, "ga": 0, "name": str(played.get("away_team") or a_id)})
            hs, aws = int(played["home_score"]), int(played["away_score"])
            h["played"] += 1; a["played"] += 1
            h["gf"] += hs; h["ga"] += aws
            a["gf"] += aws; a["ga"] += hs
            if hs > aws:
                h["points"] += 3
            elif hs < aws:
                a["points"] += 3
            else:
                h["points"] += 1; a["points"] += 1
        if len(table) < 5 or opponent_id not in table:
            return 1.0, None
        rows = list(table.items())
        rows.sort(key=lambda item: (-item[1]["points"], -(item[1]["gf"] - item[1]["ga"]), -item[1]["gf"], item[1]["name"].casefold()))
        ppg_values = sorted(v["points"] / v["played"] for _, v in rows if v["played"])
        if not ppg_values:
            return 1.0, None
        n = len(rows)
        ranked = []
        for position, (team_id, stats) in enumerate(rows, start=1):
            ppg = stats["points"] / stats["played"] if stats["played"] else 0.0
            rank_score = (n - position) / (n - 1)
            ppg_rank = sum(1 for value in ppg_values if value <= ppg) / len(ppg_values)
            strength = (rank_score + ppg_rank) / 2
            ranked.append((team_id, strength))
        strength_map = dict(ranked)
        score = strength_map[opponent_id]
        quintile = min(4, int(score * 5))
        levels = ["very_weak", "weak", "average", "strong", "very_strong"]
        level = levels[quintile]
        return OPPONENT_STRENGTH_MULTIPLIERS[level], level

    def weighted_rate(rows: list[dict[str, Any]], scored_side: str) -> tuple[float, list[dict[str, Any]], int]:
        weighted = 0.0
        details = []
        unranked = 0
        for row in rows:
            dt = _kickoff(row.get("kickoff_utc"))
            opponent_id = str(row.get("away_team_id") if scored_side == "home" else row.get("home_team_id") or "")
            if scored_side == "home":
                opponent_id = str(row.get("away_team_id") or "")
                goals = int(row["home_score"])
            else:
                opponent_id = str(row.get("home_team_id") or "")
                goals = int(row["away_score"])
            multiplier, level = opponent_multiplier(opponent_id, dt) if dt else (1.0, None)
            if level is None:
                unranked += 1
            weighted += goals * multiplier
            details.append({"opponent_id": opponent_id, "goals": goals,
                            "strength": level or "unranked_neutral",
                            "multiplier": multiplier})
        return weighted / len(rows), details, unranked

    home_weighted, home_details, home_unranked = weighted_rate(home_rows, "home")
    away_weighted, away_details, away_unranked = weighted_rate(away_rows, "away")
    rates = base["team_rates"]
    league = base["competition_baselines"]
    lambda_home = home_weighted * rates["away_conceded_per_match"] / league["home_goals_per_match"]
    lambda_away = away_weighted * rates["home_conceded_per_match"] / league["away_goals_per_match"]
    if not all(math.isfinite(v) and v >= 0 for v in (lambda_home, lambda_away)):
        return {"status": "unavailable", "reason": "invalid_weighted_lambdas"}
    return {
        "status": "estimated",
        "model": "opponent_strength_weighted_informational_v1",
        "lambda_home": round(lambda_home, 4),
        "lambda_away": round(lambda_away, 4),
        "lambda_total": round(lambda_home + lambda_away, 4),
        "samples": {"home_venue": len(home_rows), "away_venue": len(away_rows)},
        "unranked_matches_neutral": home_unranked + away_unranked,
        "strength_method": "competition_quintiles_of_equal_weight_overall_position_and_points_per_match_at_each_historical_match_date",
        "multipliers": OPPONENT_STRENGTH_MULTIPLIERS,
        "home_scoring_matches": home_details,
        "away_scoring_matches": away_details,
        "informational_only": True,
        "used_in_probabilities": False,
        "used_in_selections": False,
    }

