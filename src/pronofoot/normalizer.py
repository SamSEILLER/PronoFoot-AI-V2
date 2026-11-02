"""Normalisation prudente des objets match sans supprimer la réponse fournisseur."""
from __future__ import annotations

from typing import Any


def _first(record: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        value = record.get(key)
        if value is not None:
            return value
    return None


def normalize_match(
    record: dict[str, Any],
    competition: dict[str, Any],
    season: str | int,
    raw_file: str,
) -> dict[str, Any]:
    """Construit un noyau commun ; provider_record conserve tous les champs source."""
    home = _first(record, "home_team", "home", "team_home")
    away = _first(record, "away_team", "away", "team_away")
    home_name = home.get("name") if isinstance(home, dict) else home
    away_name = away.get("name") if isinstance(away, dict) else away

    return {
        "match_id": _first(record, "id", "match_id", "fixture_id"),
        "provider_match_id": _first(record, "id", "match_id", "fixture_id"),
        "competition": competition.get("name"),
        "competition_slug": competition.get("slug"),
        "season": str(season),
        "date": _first(record, "date", "match_date", "datetime", "kickoff"),
        "home_team": home_name,
        "away_team": away_name,
        "home_score": _first(record, "home_score", "score_home", "goals_home"),
        "away_score": _first(record, "away_score", "score_away", "goals_away"),
        "status": _first(record, "status", "match_status"),
        "raw_file": raw_file,
        "provider_record": record,
    }


def normalize_matches(
    records: list[dict[str, Any]],
    competition: dict[str, Any],
    season: str | int,
    raw_file: str,
) -> list[dict[str, Any]]:
    return [
        normalize_match(record, competition, season, raw_file)
        for record in records
        if isinstance(record, dict)
    ]
