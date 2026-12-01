"""Collecte ciblée des statistiques d'équipe et tirs des matchs récents utiles aux prochaines affiches."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _load_matches(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise ValueError(f"Fichier de matchs invalide : {path}")
    return [item for item in payload if isinstance(item, dict)]


def _kickoff_key(match: dict[str, Any]) -> str:
    return str(match.get("kickoff_utc") or match.get("date") or "")


def _standings_positions_before(
    target: dict[str, Any], matches: list[dict[str, Any]]
) -> tuple[int | None, int | None]:
    """Return each team's league position using only finished matches before kickoff."""
    kickoff = _kickoff_key(target)
    season = str(target.get("season") or "")
    table: dict[str, dict[str, Any]] = {}
    finished_statuses = {"finished", "ft", "full_time", "played"}

    for item in matches:
        if str(item.get("season") or "") != season:
            continue
        if str(item.get("status") or "").strip().lower() not in finished_statuses:
            continue
        item_kickoff = _kickoff_key(item)
        if not item_kickoff or item_kickoff >= kickoff:
            continue
        home_id = str(item.get("home_team_id") or "")
        away_id = str(item.get("away_team_id") or "")
        home_name = str(item.get("home_team") or "").strip()
        away_name = str(item.get("away_team") or "").strip()
        try:
            home_score = int(item.get("home_score"))
            away_score = int(item.get("away_score"))
        except (TypeError, ValueError):
            continue
        if not home_id or not away_id or not home_name or not away_name or home_score < 0 or away_score < 0:
            continue

        home = table.setdefault(home_id, {
            "team_name": home_name, "played": 0, "points": 0,
            "goals_for": 0, "goals_against": 0,
        })
        away = table.setdefault(away_id, {
            "team_name": away_name, "played": 0, "points": 0,
            "goals_for": 0, "goals_against": 0,
        })
        home["played"] += 1
        away["played"] += 1
        home["goals_for"] += home_score
        home["goals_against"] += away_score
        away["goals_for"] += away_score
        away["goals_against"] += home_score
        if home_score > away_score:
            home["points"] += 3
        elif away_score > home_score:
            away["points"] += 3
        else:
            home["points"] += 1
            away["points"] += 1

    ordered = sorted(
        table.items(),
        key=lambda entry: (
            -entry[1]["points"],
            -(entry[1]["goals_for"] - entry[1]["goals_against"]),
            -entry[1]["goals_for"],
            entry[1]["team_name"].casefold(),
        ),
    )
    positions = {team_id: rank for rank, (team_id, _) in enumerate(ordered, start=1)}
    return (
        positions.get(str(target.get("home_team_id") or "")),
        positions.get(str(target.get("away_team_id") or "")),
    )


def collect_recent_match_analytics(
    client: Any,
    competitions: list[dict[str, Any]],
    matches_root: Path = Path("data/processed/matches"),
    future_root: Path = Path("data/processed/matches_future"),
    output_path: Path = Path("data/processed/match-analytics.json"),
    matches_per_team: int = 10,
) -> dict[str, Any]:
    """Collecte stats et tirs pour les 10 derniers matchs de chaque équipe à venir.

    Les endpoints sont appelés une seule fois par match unique. Les indisponibilités
    analytiques sont consignées sans interrompre la collecte générale.
    """
    if matches_per_team < 1:
        raise ValueError("matches_per_team doit être supérieur ou égal à 1.")

    result: dict[str, Any] = {
        "schema_version": 1,
        "provider": "pitchapi",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "scope": "last_matches_same_competition_same_season",
        "matches_per_team": matches_per_team,
        "competitions": [],
        "summary": {"matches_selected": 0, "stats_available": 0, "shots_available": 0},
    }

    for competition in competitions:
        slug = competition.get("slug")
        if not slug:
            continue
        future = _load_matches(future_root / f"{slug}.json")
        past = _load_matches(matches_root / f"{slug}.json")
        future_seasons = {str(item.get("season") or "") for item in future}
        if not future_seasons:
            continue

        selected_ids: set[str] = set()
        teams: dict[str, dict[str, Any]] = {}
        for season in future_seasons:
            fixtures = [item for item in future if str(item.get("season") or "") == season]
            historical = [
                item for item in past
                if str(item.get("season") or "") == season
                and item.get("status") in {"finished", "FT", "full_time", "played"}
                and item.get("provider_match_id")
            ]
            team_ids = {
                str(team_id)
                for fixture in fixtures
                for team_id in (fixture.get("home_team_id"), fixture.get("away_team_id"))
                if team_id
            }
            for team_id in team_ids:
                team_matches = [
                    item for item in historical
                    if team_id in {str(item.get("home_team_id") or ""), str(item.get("away_team_id") or "")}
                ]
                team_matches.sort(key=_kickoff_key, reverse=True)
                chosen = team_matches[:matches_per_team]
                team_name = next((
                    item.get("home_team") if str(item.get("home_team_id")) == team_id else item.get("away_team")
                    for item in fixtures
                    if team_id in {str(item.get("home_team_id") or ""), str(item.get("away_team_id") or "")}
                ), None)
                team_entry = teams.setdefault(team_id, {
                    "team_id": team_id, "team_name": team_name, "recent_match_ids": [],
                    "season_matches_count": len(team_matches),
                })
                team_entry["season_matches_count"] = max(
                    int(team_entry.get("season_matches_count") or 0), len(team_matches)
                )
                team_entry["recent_match_ids"] = list(dict.fromkeys(
                    [*team_entry["recent_match_ids"], *[
                        str(item["provider_match_id"]) for item in chosen
                    ]]
                ))
                selected_ids.update(team_entry["recent_match_ids"])

        historical_by_id = {
            str(item.get("provider_match_id")): item
            for item in past
            if item.get("provider_match_id") and str(item.get("season") or "") in future_seasons
        }
        match_results = []
        for match_id in sorted(selected_ids):
            match = historical_by_id.get(match_id)
            if not match:
                continue
            home_position, away_position = _standings_positions_before(match, historical)
            item: dict[str, Any] = {
                "match_id": match_id,
                "season": match.get("season"),
                "kickoff_utc": match.get("kickoff_utc"),
                "home_team": match.get("home_team"),
                "home_team_id": match.get("home_team_id"),
                "away_team": match.get("away_team"),
                "away_team_id": match.get("away_team_id"),
                "home_score": match.get("home_score"),
                "away_score": match.get("away_score"),
                "home_position_before": home_position,
                "away_position_before": away_position,
                "stats_status": "unavailable",
                "shots_status": "unavailable",
            }
            for endpoint, status_key in (
                (client.get_match_stats, "stats_status"),
                (client.get_match_shots, "shots_status"),
            ):
                try:
                    payload = endpoint(match_id)
                    data = payload.get("data") if isinstance(payload, dict) else None
                    if isinstance(data, dict):
                        item[status_key] = "available"
                        item["team_stats" if status_key == "stats_status" else "shots"] = data
                    else:
                        item[status_key] = "invalid_response"
                except Exception as exc:  # analytics indisponibles ne doivent pas bloquer les matchs
                    message = str(exc)
                    item[status_key] = "unavailable"
                    item[status_key + "_reason"] = (
                        "ANALYTICS_UNAVAILABLE" if "ANALYTICS_UNAVAILABLE" in message
                        else "provider_error"
                    )
            result["summary"]["matches_selected"] += 1
            result["summary"]["stats_available"] += item["stats_status"] == "available"
            result["summary"]["shots_available"] += item["shots_status"] == "available"
            match_results.append(item)

        result["competitions"].append({
            "id": slug,
            "name": competition.get("name"),
            "teams": list(teams.values()),
            "matches": match_results,
        })

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


def write_match_analytics_partitions(
    analytics: dict[str, Any],
    output_root: Path = Path("data/processed/match-analytics"),
    manifest_path: Path = Path("data/processed/match-analytics-manifest.json"),
    max_matches_per_chunk: int = 50,
    max_bytes_per_chunk: int = 450_000,
) -> dict[str, Any]:
    """Write season/competition partitions with bounded chunks and a manifest.

    The legacy aggregate remains untouched for backward compatibility.
    """
    import re
    import shutil

    if max_matches_per_chunk < 1 or max_bytes_per_chunk < 10_000:
        raise ValueError("Chunk limits are too small or invalid.")
    if output_root.exists():
        shutil.rmtree(output_root)
    output_root.mkdir(parents=True, exist_ok=True)

    partitions = []
    totalFiles = 0
    totalMatches = 0
    competitions = analytics.get("competitions", [])
    for competition in competitions if isinstance(competitions, list) else []:
        compId = str(competition.get("id") or "unknown")
        compName = str(competition.get("name") or compId)
        matches = competition.get("matches", [])
        if not isinstance(matches, list):
            continue
        seasons = sorted({str(item.get("season") or "unknown") for item in matches if isinstance(item, dict)})
        teams = competition.get("teams", [])
        for season in seasons:
            seasonMatches = [item for item in matches if isinstance(item, dict) and str(item.get("season") or "unknown") == season]
            matchIds = {str(item.get("match_id")) for item in seasonMatches if item.get("match_id") is not None}
            seasonTeams = []
            for team in teams if isinstance(teams, list) else []:
                recentIds = [str(mid) for mid in team.get("recent_match_ids", []) if str(mid) in matchIds]
                if recentIds:
                    seasonTeams.append({**team, "recent_match_ids": recentIds})
            slug = re.sub(r"[^a-zA-Z0-9._-]+", "-", compId).strip("-") or "unknown"
            seasonSlug = re.sub(r"[^a-zA-Z0-9._-]+", "-", season).strip("-") or "unknown"
            base = output_root / seasonSlug / slug
            chunks, current = [], []
            for record in seasonMatches:
                trial = current + [record]
                trialPayload = {"schema_version": 1, "competition": {"id": compId, "name": compName}, "season": season, "teams": seasonTeams, "matches": trial}
                trialSize = len(json.dumps(trialPayload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
                if current and (len(trial) > max_matches_per_chunk or trialSize > max_bytes_per_chunk):
                    chunks.append(current)
                    current = [record]
                else:
                    current = trial
            if current:
                chunks.append(current)
            files = []
            for index, chunk in enumerate(chunks, start=1):
                relative = Path(seasonSlug) / slug / f"chunk-{index:03d}.json"
                destination = output_root / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                payload = {"schema_version": 1, "competition": {"id": compId, "name": compName}, "season": season, "teams": seasonTeams, "matches": chunk}
                destination.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
                size = destination.stat().st_size
                files.append({"path": relative.as_posix(), "matches": len(chunk), "size_bytes": size})
                totalFiles += 1
                totalMatches += len(chunk)
            if files:
                partitions.append({"season": season, "competition_id": compId, "competition_name": compName, "files": files})
    manifest = {"schema_version": 1, "provider": analytics.get("provider"), "generated_at_utc": analytics.get("generated_at_utc"), "total_matches": totalMatches, "total_files": totalFiles, "partitions": partitions}
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest
