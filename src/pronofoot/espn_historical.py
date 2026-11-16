"""Rapprochement historique PitchAPI/ESPN (diagnostic en lecture seule).

Le rapport relie les identifiants de matchs PitchAPI aux événements ESPN passés,
puis décrit séparément les statistiques d'équipe et les compositions trouvées.
Il ne modifie jamais les données de production ni les entrées des modèles.
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests

from .espn_audit import BASE, LEAGUES, find_match, get_json, read_fixtures, event_teams
from .pitchapi import PitchAPIClient

MAX_MATCHES_PER_LEAGUE = int(os.getenv("ESPN_HISTORICAL_MATCHES_PER_LEAGUE", "5"))
FINISHED = {"finished", "ft", "full_time", "fulltime", "played", "completed",
            "after_extra_time", "after_penalties"}


def read_historical_matches(root: Path) -> dict[str, list[dict[str, Any]]]:
    """Load only finished, scored PitchAPI matches, newest first."""
    fixtures = read_fixtures(root)
    output: dict[str, list[dict[str, Any]]] = {}
    for slug, rows in fixtures.items():
        valid = []
        for row in rows:
            status = str(row.get("status") or "").strip().casefold().replace(" ", "_")
            try:
                int(row.get("home_score"))
                int(row.get("away_score"))
                stamp = datetime.fromisoformat(str(row.get("kickoff_utc")).replace("Z", "+00:00"))
                if stamp.tzinfo is None:
                    stamp = stamp.replace(tzinfo=timezone.utc)
            except (TypeError, ValueError):
                continue
            if status in FINISHED and row.get("home_team") and row.get("away_team"):
                valid.append(row)
        valid.sort(key=lambda item: str(item.get("kickoff_utc") or ""), reverse=True)
        output[slug] = valid[:MAX_MATCHES_PER_LEAGUE]
    return output


def read_pitchapi_analytics(path: Path) -> dict[str, dict[str, Any]]:
    """Index existing PitchAPI historical stats/shots by the provider match ID."""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    output: dict[str, dict[str, Any]] = {}
    for competition in payload.get("competitions", []) if isinstance(payload, dict) else []:
        for match in competition.get("matches", []) if isinstance(competition, dict) else []:
            if isinstance(match, dict) and match.get("match_id"):
                output[str(match["match_id"])] = match
    return output


def _metric_paths(value: Any, path: str = "$") -> list[str]:
    """Return scalar metric paths only; values stay in the source file."""
    if isinstance(value, dict):
        output = []
        for key, child in value.items():
            output.extend(_metric_paths(child, path + "." + str(key)))
        return output
    if isinstance(value, list):
        output = []
        for index, child in enumerate(value[:40]):
            output.extend(_metric_paths(child, f"{path}[{index}]"))
        return output
    if value is None or isinstance(value, (str, int, float, bool)):
        return [path]
    return []

def _pitchapi_player_name(item: Any) -> str | None:
    if isinstance(item, str) and item.strip():
        return item.strip()
    if not isinstance(item, dict):
        return None
    for key in ("name", "display_name", "displayName", "full_name", "fullName"):
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    for key in ("player", "athlete"):
        nested = item.get(key)
        if isinstance(nested, dict):
            name = _pitchapi_player_name(nested)
            if name:
                return name
    return None


def summarize_pitchapi_lineups(payload: dict[str, Any]) -> dict[str, Any]:
    """Summarize historical PitchAPI lineups without treating metadata as player data."""
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict) or not data:
        return {"status": "not_provided", "has_players": False, "home": {}, "away": {}}
    result: dict[str, Any] = {"status": "metadata_only", "has_players": False}
    for side in ("home", "away"):
        team = data.get(side) if isinstance(data.get(side), dict) else {}
        starters = team.get("starters") if isinstance(team.get("starters"), list) else []
        substitutes = team.get("subs") if isinstance(team.get("subs"), list) else (
            team.get("substitutes") if isinstance(team.get("substitutes"), list) else []
        )
        starter_names = [name for name in (_pitchapi_player_name(x) for x in starters) if name]
        substitute_names = [name for name in (_pitchapi_player_name(x) for x in substitutes) if name]
        result[side] = {
            "formation": team.get("formation") or None,
            "confirmed": team.get("confirmed") if isinstance(team.get("confirmed"), bool) else None,
            "starters_count": len(starters),
            "substitutes_count": len(substitutes),
            "starter_names": starter_names[:20],
            "substitute_names": substitute_names[:20],
        }
        result["has_players"] = result["has_players"] or bool(starter_names or substitute_names)
    result["status"] = "players_provided" if result["has_players"] else "metadata_only"
    return result

def _event_score(event: dict[str, Any]) -> tuple[int | None, int | None]:
    for competition in event.get("competitions", []) or []:
        home = away = None
        for competitor in competition.get("competitors", []) or []:
            try:
                score = int(competitor.get("score"))
            except (TypeError, ValueError):
                continue
            if competitor.get("homeAway") == "home":
                home = score
            elif competitor.get("homeAway") == "away":
                away = score
        if home is not None and away is not None:
            return home, away
    return None, None


def _team_statistics(summary: dict[str, Any]) -> list[dict[str, Any]]:
    boxscore = summary.get("boxscore")
    if not isinstance(boxscore, dict):
        return []
    teams = boxscore.get("teams")
    if not isinstance(teams, list):
        return []
    output = []
    for item in teams:
        if not isinstance(item, dict):
            continue
        team = item.get("team") if isinstance(item.get("team"), dict) else {}
        stats = item.get("statistics")
        if not isinstance(stats, list):
            stats = []
        values = {}
        for stat in stats:
            if not isinstance(stat, dict):
                continue
            key = stat.get("name") or stat.get("label") or stat.get("displayName")
            if key:
                values[str(key)] = stat.get("displayValue", stat.get("value"))
        output.append({
            "team_id": team.get("id"),
            "team": team.get("displayName") or team.get("name"),
            "statistics_count": len(values),
            "statistics": values,
        })
    return output


def _player_name(item: Any) -> str | None:
    if not isinstance(item, dict):
        return None
    athlete = item.get("athlete") if isinstance(item.get("athlete"), dict) else {}
    for value in (athlete.get("displayName"), athlete.get("fullName"),
                  item.get("displayName"), item.get("fullName"), item.get("name")):
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _lineup_arrays(value: Any, path: str = "$") -> list[dict[str, Any]]:
    """Extract roster arrays and separately identify explicit starting-XI arrays."""
    found = []
    player_keys = {"athletes", "players", "starters", "substitutes", "roster", "lineup"}
    starting_keys = {"starters", "starting", "startingxi", "lineup"}
    if isinstance(value, dict):
        for key, child in value.items():
            child_path = path + "." + key
            if isinstance(child, list) and key.casefold() in player_keys:
                names = []
                starter_names = []
                first_keys = sorted(child[0].keys()) if child and isinstance(child[0], dict) else []
                for row in child:
                    name = _player_name(row)
                    if name:
                        names.append(name)
                    if isinstance(row, dict) and (
                        row.get("starter") is True or row.get("isStarter") is True
                        or row.get("starting") is True
                    ):
                        if name:
                            starter_names.append(name)
                found.append({
                    "path": child_path,
                    "count": len(child),
                    "player_names": names[:30],
                    "first_item_keys": first_keys[:40],
                    "starter_count": len(starter_names),
                    "starter_names": starter_names[:20],
                    "is_starting_lineup": (
                        key.casefold() in starting_keys or len(starter_names) >= 7
                    ),
                })
            if isinstance(child, (dict, list)):
                found.extend(_lineup_arrays(child, child_path))
    elif isinstance(value, list):
        for index, child in enumerate(value[:20]):
            if isinstance(child, (dict, list)):
                found.extend(_lineup_arrays(child, f"{path}[{index}]"))
    return found

def _summary_for_event(session: requests.Session, league_id: str, event_id: str) -> dict[str, Any]:
    probes = []
    selected = None
    for route, url in (
        ("league_scoped", f"{BASE}/{league_id}/summary"),
        ("unscoped", f"{BASE}/summary"),
    ):
        probe = get_json(session, url, {"event": event_id})
        probes.append({
            "route": route,
            "http_status": probe.get("http_status"),
            "json": probe.get("json", False),
            "top_level_keys": probe.get("top_level_keys"),
        })
        if probe.get("http_status") == 200 and isinstance(probe.get("payload"), dict):
            selected = probe
            break
        time.sleep(0.1)
    payload = selected.get("payload", {}) if selected else {}
    stats = _team_statistics(payload)
    lineups = _lineup_arrays(payload.get("rosters", {})) if isinstance(payload, dict) else []
    return {
        "http_status": selected.get("http_status") if selected else (probes[-1]["http_status"] if probes else None),
        "route_probes": probes,
        "top_level_keys": sorted(payload.keys()) if isinstance(payload, dict) else [],
        "team_statistics_available": bool(stats),
        "team_statistics": stats,
        "lineup_arrays": lineups,
        "roster_players_available": any(x["player_names"] for x in lineups),
        "starting_lineup_available": any(x["is_starting_lineup"] for x in lineups),
        "rosters_structure_keys": sorted(payload.get("rosters", {}).keys())
            if isinstance(payload.get("rosters"), dict) else [],
        "boxscore_structure_keys": sorted(payload.get("boxscore", {}).keys())
            if isinstance(payload.get("boxscore"), dict) else [],
    }


def reconcile_historical(
    matches_root: Path = Path("data/processed/matches"),
    output_path: Path = Path("data/processed/espn-pitchapi-historical.json"),
    session: requests.Session | None = None,
    pitchapi_analytics_path: Path = Path("data/processed/match-analytics.json"),
) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    historical = read_historical_matches(matches_root)
    pitchapi_analytics = read_pitchapi_analytics(pitchapi_analytics_path)
    pitchapi_client = PitchAPIClient() if os.getenv("PITCHAPI_KEY") else None
    http = session or requests.Session()
    report: dict[str, Any] = {
        "schema_version": 1,
        "provider": "ESPN public site API (unofficial) + PitchAPI",
        "generated_at_utc": now.isoformat(),
        "mode": "read_only_historical_reconciliation",
        "matches_per_league": MAX_MATCHES_PER_LEAGUE,
        "summary": {
            "competitions_tested": 0, "pitchapi_matches_checked": 0,
            "matches_matched": 0, "matches_unmatched": 0,
            "espn_summary_http_200": 0, "matches_with_team_statistics": 0,
            "pitchapi_stats_available": 0, "pitchapi_shots_available": 0,
            "pitchapi_lineups_players_available": 0, "pitchapi_lineups_metadata_only": 0,
            "pitchapi_lineups_errors": 0,
            "matches_with_both_providers_stats": 0,
            "matches_with_roster_players": 0, "matches_with_starting_lineups": 0,
            "score_conflicts": 0,
        },
        "competitions": [],
    }

    for slug, (competition, league_id) in LEAGUES.items():
        fixtures = historical.get(slug, [])
        item: dict[str, Any] = {
            "slug": slug, "competition": competition, "espn_league_id": league_id,
            "historical_matches_available": len(fixtures), "matches": [],
        }
        scoreboards: dict[str, list[dict[str, Any]]] = {}

        def load_scoreboard(date_key: str) -> list[dict[str, Any]]:
            if date_key not in scoreboards:
                response = get_json(http, f"{BASE}/{league_id}/scoreboard",
                                    {"dates": date_key, "limit": 100})
                payload = response.get("payload", {})
                events = payload.get("events", []) if isinstance(payload, dict) else []
                scoreboards[date_key] = events if isinstance(events, list) else []
                item.setdefault("scoreboards", []).append({
                    "date": date_key, "http_status": response.get("http_status"),
                    "event_count": len(scoreboards[date_key]),
                })
                time.sleep(0.12)
            return scoreboards[date_key]

        for fixture in fixtures:
            report["summary"]["pitchapi_matches_checked"] += 1
            kickoff = datetime.fromisoformat(str(fixture["kickoff_utc"]).replace("Z", "+00:00"))
            if kickoff.tzinfo is None:
                kickoff = kickoff.replace(tzinfo=timezone.utc)
            date_key = kickoff.astimezone(timezone.utc).strftime("%Y%m%d")
            events = load_scoreboard(date_key)
            event, confidence = find_match(events, fixture)
            searched = [date_key]
            if event is None:
                for offset in (-1, 1):
                    adjacent = (kickoff + timedelta(days=offset)).strftime("%Y%m%d")
                    searched.append(adjacent)
                    event, confidence = find_match(load_scoreboard(adjacent), fixture)
                    if event is not None:
                        break

            pitchapi_match_id = str(fixture.get("provider_match_id") or fixture.get("match_id") or "")
            pitchapi_analytics_row = pitchapi_analytics.get(pitchapi_match_id, {})
            pitchapi_stats = pitchapi_analytics_row.get("team_stats")
            pitchapi_shots = pitchapi_analytics_row.get("shots")
            pitchapi_stats_available = pitchapi_analytics_row.get("stats_status") == "available" and pitchapi_stats is not None
            pitchapi_shots_available = pitchapi_analytics_row.get("shots_status") == "available" and pitchapi_shots is not None
            report["summary"]["pitchapi_stats_available"] += bool(pitchapi_stats_available)
            report["summary"]["pitchapi_shots_available"] += bool(pitchapi_shots_available)
            if pitchapi_client is None:
                pitchapi_lineups = {"status": "not_configured", "has_players": False}
            else:
                try:
                    pitchapi_lineups = summarize_pitchapi_lineups(
                        pitchapi_client.get_match_lineups(pitchapi_match_id)
                    )
                except Exception as exc:
                    pitchapi_lineups = {
                        "status": "collection_error", "has_players": False,
                        "error": type(exc).__name__,
                    }
            report["summary"]["pitchapi_lineups_players_available"] += (
                pitchapi_lineups.get("status") == "players_provided"
            )
            report["summary"]["pitchapi_lineups_metadata_only"] += (
                pitchapi_lineups.get("status") == "metadata_only"
            )
            report["summary"]["pitchapi_lineups_errors"] += (
                pitchapi_lineups.get("status") == "collection_error"
            )
            row = {
                "pitchapi_match_id": pitchapi_match_id,
                "date": fixture.get("date"), "kickoff_utc": fixture.get("kickoff_utc"),
                "season": fixture.get("season"),
                "home_team": fixture.get("home_team"), "away_team": fixture.get("away_team"),
                "pitchapi_score": [fixture.get("home_score"), fixture.get("away_score")],
                "espn_match_confidence": round(confidence, 3),
                "scoreboard_dates_searched": searched,
                "matched": event is not None,
                "pitchapi_lineups": pitchapi_lineups,
                "pitchapi_analytics": {
                    "stats_status": pitchapi_analytics_row.get("stats_status", "not_collected_for_match"),
                    "shots_status": pitchapi_analytics_row.get("shots_status", "not_collected_for_match"),
                    "stats_metric_paths": _metric_paths(pitchapi_stats)[:100],
                    "shots_metric_paths": _metric_paths(pitchapi_shots)[:100],
                },
            }
            if event is None:
                report["summary"]["matches_unmatched"] += 1
            else:
                report["summary"]["matches_matched"] += 1
                event_id = str(event.get("id") or "")
                espn_home, espn_away, _ = event_teams(event)
                espn_score = _event_score(event)
                score_conflict = (
                    espn_score != (int(fixture["home_score"]), int(fixture["away_score"]))
                    if espn_score[0] is not None and espn_score[1] is not None else None
                )
                details = _summary_for_event(http, league_id, event_id) if event_id else {}
                report["summary"]["espn_summary_http_200"] += details.get("http_status") == 200
                report["summary"]["matches_with_team_statistics"] += bool(details.get("team_statistics_available"))
                report["summary"]["matches_with_both_providers_stats"] += bool(
                    details.get("team_statistics_available") and pitchapi_stats_available
                )
                report["summary"]["matches_with_roster_players"] += bool(details.get("roster_players_available"))
                report["summary"]["matches_with_starting_lineups"] += bool(details.get("starting_lineup_available"))
                report["summary"]["score_conflicts"] += score_conflict is True
                row.update({
                    "espn_event_id": event_id, "espn_home_team": espn_home,
                    "espn_away_team": espn_away,
                    "espn_score": list(espn_score) if espn_score[0] is not None else None,
                    "score_consistent": None if score_conflict is None else not score_conflict,
                    "details": details,
                })
            item["matches"].append(row)

        report["summary"]["competitions_tested"] += bool(fixtures)
        report["competitions"].append(item)

    checked = report["summary"]["pitchapi_matches_checked"]
    report["summary"]["match_match_rate"] = (
        round(report["summary"]["matches_matched"] / checked, 3) if checked else None
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["summary"], ensure_ascii=False, indent=2))
    print(f"Rapport complet : {output_path}")
    return report


def main() -> None:
    reconcile_historical()


if __name__ == "__main__":
    main()
