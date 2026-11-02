"""Normalisation prudente des matchs ; provider_record conserve les champs source."""
from __future__ import annotations

from typing import Any


def normalize_match(
    record: dict[str, Any],
    competition: dict[str, Any],
    season: str | int,
    raw_file: str,
    match_category: str = "past",
) -> dict[str, Any]:
    if match_category not in {"past", "future"}:
        raise ValueError("match_category doit être 'past' ou 'future'.")
    home = record.get("home_team")
    away = record.get("away_team")
    league = record.get("league")
    home = home if isinstance(home, dict) else {}
    away = away if isinstance(away, dict) else {}
    league = league if isinstance(league, dict) else {}

    return {
        "match_id": record.get("id"),
        "provider_match_id": record.get("id"),
        "match_category": match_category,
        "competition": competition.get("name"),
        "competition_slug": competition.get("slug"),
        "provider_competition_id": competition.get("provider_id") or league.get("id"),
        "season": str(season),
        "date": record.get("date"),
        "kickoff_utc": record.get("time_utc"),
        "home_team": home.get("name"),
        "home_team_id": home.get("id"),
        "away_team": away.get("name"),
        "away_team_id": away.get("id"),
        "home_score": record.get("score_home"),
        "away_score": record.get("score_away"),
        "status": record.get("status"),
        "raw_file": raw_file,
        "provider_record": record,
    }


def normalize_matches(
    records: list[dict[str, Any]],
    competition: dict[str, Any],
    season: str | int,
    raw_file: str,
    match_category: str = "past",
) -> list[dict[str, Any]]:
    return [
        normalize_match(record, competition, season, raw_file, match_category)
        for record in records
    ]
