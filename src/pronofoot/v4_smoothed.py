"""V4 Lissé : moteur parallèle, sans effet sur V1, V2 et V3.

λ calculés sur tous les matchs de la saison en cours (domicile pour l'équipe qui
reçoit, extérieur pour l'équipe qui visite), mélangés à la moyenne du championnat
qui compte pour ``PRIOR_WEIGHT`` matchs. Ni repos ni météo.

Les matchs à venir sont recalculés jusqu'au coup d'envoi, puis le dernier calcul
est figé. Aucun pronostic n'est reconstitué après coup.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pronofoot.historical_v3 import (
    FINISHED_STATUSES,
    FIXTURE_STATUSES,
    _kickoff,
    _probabilities,
    _read_previous,
    _read_rows,
    _season_key,
    _valid_score,
)
from pronofoot.status import ROOT

OUTPUT_NAME = "data/processed/v4-smoothed-predictions.json"
PRIOR_WEIGHT = 30
MIN_VENUE_MATCHES = 2
LEAGUE_REFERENCE_MATCHES = 80
# Championnats sur lesquels la méthode a été testée (2024/2025 puis 2025/2026).
TESTED_COMPETITIONS = frozenset({
    "gb-premier-league", "de-bundesliga", "es-la-liga",
    "it-serie-a", "fr-ligue-1", "pt-primeira-liga",
})


def calculate_smoothed_lambdas(
    history: list[dict[str, Any]], fixture: dict[str, Any]
) -> dict[str, Any]:
    """λ lissés à partir des seuls matchs antérieurs au coup d'envoi.

    ``history`` contient les matchs d'une seule compétition.
    """
    kickoff = _kickoff(fixture.get("kickoff_utc"))
    season = str(fixture.get("season") or "").strip()
    home_id = str(fixture.get("home_team_id") or "")
    away_id = str(fixture.get("away_team_id") or "")
    if kickoff is None or not season or not home_id or not away_id:
        return {"status": "unavailable", "reason": "invalid_fixture_context"}

    prior = []
    for row in history:
        played = _kickoff(row.get("kickoff_utc"))
        if (
            played is None or played >= kickoff
            or str(row.get("season") or "").strip() != season
            or str(row.get("status") or "").strip().lower() not in FINISHED_STATUSES
            or not _valid_score(row.get("home_score"))
            or not _valid_score(row.get("away_score"))
        ):
            continue
        prior.append((played, row))
    prior.sort(key=lambda item: item[0], reverse=True)
    rows = [row for _, row in prior]

    home_rows = [r for r in rows if str(r.get("home_team_id") or "") == home_id]
    away_rows = [r for r in rows if str(r.get("away_team_id") or "") == away_id]
    samples = {"home_venue": len(home_rows), "away_venue": len(away_rows),
               "competition": min(len(rows), LEAGUE_REFERENCE_MATCHES)}
    if min(len(home_rows), len(away_rows)) < MIN_VENUE_MATCHES:
        return {"status": "unavailable", "reason": "insufficient_team_venue_history",
                "samples": samples}

    reference = rows[:LEAGUE_REFERENCE_MATCHES]
    league_home = sum(r["home_score"] for r in reference) / len(reference)
    league_away = sum(r["away_score"] for r in reference) / len(reference)
    if league_home <= 0 or league_away <= 0:
        return {"status": "unavailable", "reason": "invalid_competition_baseline",
                "samples": samples}

    def smoothed(matches: list[dict[str, Any]], key: str, league: float) -> float:
        total = sum(r[key] for r in matches)
        return (total + PRIOR_WEIGHT * league) / (len(matches) + PRIOR_WEIGHT)

    lambda_home = (smoothed(home_rows, "home_score", league_home)
                   * smoothed(away_rows, "home_score", league_home) / league_home)
    lambda_away = (smoothed(away_rows, "away_score", league_away)
                   * smoothed(home_rows, "away_score", league_away) / league_away)
    return {
        "status": "estimated",
        "lambda_home": round(lambda_home, 4),
        "lambda_away": round(lambda_away, 4),
        "lambda_total": round(lambda_home + lambda_away, 4),
        "samples": samples,
        # Totaux bruts, pour que le site puisse détailler le calcul.
        "team_totals": {
            "home_scored": sum(r["home_score"] for r in home_rows),
            "home_conceded": sum(r["away_score"] for r in home_rows),
            "away_scored": sum(r["away_score"] for r in away_rows),
            "away_conceded": sum(r["home_score"] for r in away_rows),
        },
        "competition_baselines": {
            "home_goals_per_match": round(league_home, 4),
            "away_goals_per_match": round(league_away, 4),
        },
    }


def build_predictions(root: Path = ROOT, generated_at: datetime | None = None) -> dict[str, Any]:
    current = (generated_at or datetime.now(UTC)).astimezone(UTC)
    history: dict[str, list[dict[str, Any]]] = {}
    future: dict[str, list[dict[str, Any]]] = {}
    for folder, target in (("matches", history), ("matches_future", future)):
        for path in sorted((root / "data/processed" / folder).glob("*.json")):
            target[path.stem] = _read_rows(path)

    seasons: dict[str, str] = {}
    for slug in set(history) | set(future):
        values = {str(r.get("season") or "").strip()
                  for r in history.get(slug, []) + future.get(slug, [])} - {""}
        if values:
            seasons[slug] = max(values, key=_season_key)

    finished = {
        str(r.get("match_id") or r.get("provider_match_id")): r
        for rows in history.values() for r in rows
        if str(r.get("status") or "").strip().lower() in FINISHED_STATUSES
        and _valid_score(r.get("home_score")) and _valid_score(r.get("away_score"))
    }

    # Reprendre les calculs déjà publiés de la saison en cours.
    previous = _read_previous(root / OUTPUT_NAME).get("matches", {})
    matches: dict[str, Any] = {}
    for match_id, old in (previous.items() if isinstance(previous, dict) else []):
        if not isinstance(old, dict):
            continue
        slug = str(old.get("competition_slug") or "")
        if slug in seasons and str(old.get("season") or "").strip() != seasons[slug]:
            continue
        record = dict(old)
        score = finished.get(str(match_id))
        if score:
            record["match_category"] = "historical"
            record["actual_score"] = {"home": score["home_score"], "away": score["away_score"]}
        matches[str(match_id)] = record

    # Recalculer uniquement les matchs qui n'ont pas commencé.
    for slug, rows in future.items():
        for fixture in rows:
            match_id = str(fixture.get("match_id") or fixture.get("provider_match_id") or "").strip()
            kickoff = _kickoff(fixture.get("kickoff_utc"))
            if (
                not match_id or match_id in finished
                or str(fixture.get("season") or "").strip() != seasons.get(slug)
                or str(fixture.get("status") or "").strip().lower() not in FIXTURE_STATUSES
                or kickoff is None or kickoff.astimezone(UTC) <= current
            ):
                continue
            lambdas = calculate_smoothed_lambdas(history.get(slug, []), fixture)
            estimated = lambdas["status"] == "estimated"
            record = {
                "match_id": match_id,
                "match_category": "future",
                "current_season": True,
                "competition_slug": slug,
                "season": fixture.get("season"),
                "kickoff_utc": fixture.get("kickoff_utc"),
                "home_team": fixture.get("home_team"),
                "away_team": fixture.get("away_team"),
                "tested_competition": slug in TESTED_COMPETITIONS,
                "snapshot_at_utc": current.isoformat().replace("+00:00", "Z"),
                **lambdas,
                "status": "available" if estimated else "unavailable",
                "markets": _probabilities(lambdas["lambda_home"], lambdas["lambda_away"]) if estimated else {},
            }
            matches[match_id] = record

    return {
        "schema_version": 1,
        "engine": "v4_smoothed",
        "model": "season_venue_lambdas_shrunk_to_league_average_poisson",
        "prior_weight_matches": PRIOR_WEIGHT,
        "generated_at_utc": current.isoformat().replace("+00:00", "Z"),
        "tested_competitions": sorted(TESTED_COMPETITIONS),
        "matches": matches,
    }


def main() -> None:
    payload = build_predictions()
    output = ROOT / OUTPUT_NAME
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    available = sum(m.get("status") == "available" for m in payload["matches"].values())
    print(f"V4 Lissé : {available} matchs avec probabilités sur {len(payload['matches'])} suivis.")


if __name__ == "__main__":
    main()
