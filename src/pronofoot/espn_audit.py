"""Audit public ESPN soccer endpoints against PronoFoot-AI future fixtures.

This is a read-only pilot: it never changes production datasets or prediction inputs.
The ESPN site API is unofficial and may change without notice.
"""
from __future__ import annotations

import difflib
import json
import re
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests

BASE = "https://site.api.espn.com/apis/site/v2/sports/soccer"
LEAGUES = {
    "gb-premier-league": ("Premier League", "eng.1"),
    "de-bundesliga": ("Bundesliga", "ger.1"),
    "es-la-liga": ("La Liga", "esp.1"),
    "it-serie-a": ("Serie A", "ita.1"),
    "fr-ligue-1": ("Ligue 1", "fra.1"),
    "fr-ligue-2": ("Ligue 2", "fra.2"),
    "be-first-division-a": ("Belgian Pro League", "bel.1"),
    "pt-primeira-liga": ("Primeira Liga", "por.1"),
    "us-mls": ("MLS", "usa.1"),
    "uefa-champions-league": ("Ligue des champions UEFA", "uefa.champions"),
    "uefa-europa-league": ("Ligue Europa UEFA", "uefa.europa"),
    "jp-j1-league": ("J1 League", "jpn.1"),
}
TIMEOUT = 20
MAX_MATCHES_PER_LEAGUE = 2
HEADERS = {"User-Agent": "PronoFoot-AI-ESPN-Audit/1.0", "Accept": "application/json"}


# Canonical aliases are deliberately limited to well-known display-name variants.
# They improve provider reconciliation without changing source team names or IDs.
TEAM_ALIASES = {
    "bayernmunchen": "bayernmunich",
    "bayernmunich": "bayernmunich",
    "1fckoln": "fckoln",
    "fckoln": "fckoln",
    "fccologne": "fckoln",
    "fcologne": "fckoln",
    "alaves": "alaves",
    "deportivoalaves": "alaves",
    "deportivoacoruna": "deportivolacoruna",
    "deportivolacoruna": "deportivolacoruna",
    "deportivodelacoruna": "deportivolacoruna",
    "sttruiden": "sinttruiden",
    "sinttruiden": "sinttruiden",
    "sinttruidense": "sinttruiden",
}


def norm(value: Any) -> str:
    value = unicodedata.normalize("NFKD", str(value or ""))
    value = "".join(c for c in value if not unicodedata.combining(c))
    normalized = re.sub(r"[^a-z0-9]", "", value.casefold())
    return TEAM_ALIASES.get(normalized, normalized)


def parse_event_datetime(event: dict[str, Any]) -> datetime | None:
    raw = event.get("date")
    if not raw:
        return None
    try:
        return datetime.fromisoformat(str(raw).replace("Z", "+00:00")).astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def get_json(session: requests.Session, url: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    try:
        response = session.get(url, params=params, headers=HEADERS, timeout=TIMEOUT)
    except requests.RequestException as exc:
        return {"http_status": None, "url": url, "json": False,
                "network_error": type(exc).__name__, "error_excerpt": str(exc)[:250]}
    result: dict[str, Any] = {"http_status": response.status_code, "url": response.url}
    try:
        payload = response.json()
    except ValueError:
        result.update({"json": False, "content_type": response.headers.get("content-type"), "body_excerpt": response.text[:250]})
        return result
    result["json"] = isinstance(payload, dict)
    if isinstance(payload, dict):
        result["payload"] = payload
        result["top_level_keys"] = sorted(payload.keys())
    return result


def read_fixtures(root: Path) -> dict[str, list[dict[str, Any]]]:
    output = {}
    for slug in LEAGUES:
        path = root / f"{slug}.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            output[slug] = []
            continue
        rows = data if isinstance(data, list) else []
        rows = [x for x in rows if isinstance(x, dict) and x.get("kickoff_utc")]
        rows.sort(key=lambda x: str(x.get("kickoff_utc")))
        output[slug] = rows
    return output


def event_teams(event: dict[str, Any]) -> tuple[str, str, list[dict[str, Any]]]:
    competitors = []
    for comp in event.get("competitions", []) or []:
        competitors = comp.get("competitors", []) or []
        if competitors:
            break
    home = away = ""
    for team in competitors:
        name = ((team.get("team") or {}).get("displayName")
                or (team.get("team") or {}).get("name") or "")
        if team.get("homeAway") == "home":
            home = name
        elif team.get("homeAway") == "away":
            away = name
    return home, away, competitors


def find_match(events: list[dict[str, Any]], fixture: dict[str, Any]) -> tuple[dict[str, Any] | None, float]:
    target = (norm(fixture.get("home_team")), norm(fixture.get("away_team")))
    kickoff = None
    try:
        kickoff = datetime.fromisoformat(str(fixture.get("kickoff_utc")).replace("Z", "+00:00")).astimezone(timezone.utc)
    except (TypeError, ValueError):
        pass

    best, best_score = None, 0.0
    for event in events:
        event_time = parse_event_datetime(event)
        # ESPN's scoreboard date is league-local, while fixture files use UTC.
        # Adjacent-day candidates are accepted only when kickoff timestamps agree.
        if kickoff is not None and event_time is not None:
            if abs((event_time - kickoff).total_seconds()) > 8 * 60 * 60:
                continue
        home, away, _ = event_teams(event)
        score = (difflib.SequenceMatcher(None, target[0], norm(home)).ratio()
                 + difflib.SequenceMatcher(None, target[1], norm(away)).ratio()) / 2
        if score > best_score:
            best, best_score = event, score
    return (best, best_score) if best_score >= 0.78 else (None, best_score)


def inspect_players(value: Any, path: str = "$") -> list[dict[str, Any]]:
    found = []
    if isinstance(value, dict):
        athletes = value.get("athletes")
        if isinstance(athletes, list) and athletes:
            found.append({"path": path + ".athletes", "count": len(athletes)})
        for key, child in value.items():
            if key in {"starters", "substitutes", "substitutions"} and isinstance(child, list) and child:
                found.append({"path": path + "." + key, "count": len(child)})
            if isinstance(child, (dict, list)):
                found.extend(inspect_players(child, path + "." + key))
    elif isinstance(value, list):
        for index, child in enumerate(value[:30]):
            if isinstance(child, (dict, list)):
                found.extend(inspect_players(child, f"{path}[{index}]"))
    return found


def describe_structure(value: Any, path: str = "$", depth: int = 0) -> list[dict[str, Any]]:
    """Return a compact structural map without copying player personal data."""
    if depth > 5:
        return []
    rows: list[dict[str, Any]] = []
    if isinstance(value, dict):
        rows.append({"path": path, "type": "object", "keys": sorted(value.keys())[:80]})
        for key, child in value.items():
            if isinstance(child, (dict, list)):
                rows.extend(describe_structure(child, path + "." + key, depth + 1))
    elif isinstance(value, list):
        row: dict[str, Any] = {"path": path, "type": "array", "count": len(value)}
        if value and isinstance(value[0], dict):
            row["first_item_keys"] = sorted(value[0].keys())[:80]
        rows.append(row)
        for index, child in enumerate(value[:3]):
            if isinstance(child, (dict, list)):
                rows.extend(describe_structure(child, f"{path}[{index}]", depth + 1))
    return rows


def collect_player_like_arrays(value: Any, path: str = "$") -> list[dict[str, Any]]:
    """Find plausible player arrays, distinguishing actual roster structures from generic arrays."""
    found: list[dict[str, Any]] = []
    player_keys = {"athlete", "athletes", "player", "players", "starter", "starters",
                   "substitute", "substitutes", "roster", "lineup", "lineups"}
    if isinstance(value, dict):
        for key, child in value.items():
            child_path = path + "." + key
            if isinstance(child, list):
                item_keys = set()
                if child and isinstance(child[0], dict):
                    item_keys = set(child[0].keys())
                likely = key.casefold() in player_keys or bool(
                    item_keys.intersection({"athlete", "athleteId", "displayName", "fullName", "shortName"})
                )
                if likely:
                    found.append({"path": child_path, "count": len(child),
                                  "first_item_keys": sorted(item_keys)[:60]})
            if isinstance(child, (dict, list)):
                found.extend(collect_player_like_arrays(child, child_path))
    elif isinstance(value, list):
        for index, child in enumerate(value[:25]):
            if isinstance(child, (dict, list)):
                found.extend(collect_player_like_arrays(child, f"{path}[{index}]"))
    return found


def main() -> None:
    now = datetime.now(timezone.utc)
    fixtures = read_fixtures(Path("data/processed/matches_future"))
    session = requests.Session()
    report: dict[str, Any] = {
        "provider": "ESPN public site API (unofficial)",
        "generated_at_utc": now.isoformat(),
        "purpose": "read-only pilot; no production data modified",
        "limits": {"matches_per_league": MAX_MATCHES_PER_LEAGUE, "timeout_seconds": TIMEOUT},
        "summary": {"competitions_configured": len(LEAGUES), "competitions_tested": 0,
                    "scoreboard_http_200": 0, "matches_checked": 0,
                    "matches_matched": 0, "summary_http_200": 0,
                    "roster_http_200": 0, "injuries_http_200": 0},
        "competitions": [],
        "suspensions": {"status": "not_tested_no_confirmed_dedicated_endpoint",
                        "note": "No dedicated public ESPN suspension endpoint was established by this pilot."},
    }

    for slug, (competition, league_id) in LEAGUES.items():
        league_result: dict[str, Any] = {
            "competition": competition, "slug": slug, "espn_league_id": league_id,
            "fixtures_available": len(fixtures.get(slug, [])), "scoreboards": [],
            "matches": [], "status": "not_tested",
        }
        candidates = [m for m in fixtures.get(slug, [])
                      if str(m.get("kickoff_utc", ""))[:10] >= now.date().isoformat()][:MAX_MATCHES_PER_LEAGUE]
        by_date: dict[str, list[dict[str, Any]]] = {}
        for fixture in candidates:
            date_key = str(fixture.get("kickoff_utc", ""))[:10].replace("-", "")
            by_date.setdefault(date_key, []).append(fixture)

        events_by_date: dict[str, list[dict[str, Any]]] = {}

        def load_scoreboard(date_key: str) -> list[dict[str, Any]]:
            if date_key in events_by_date:
                return events_by_date[date_key]
            result = get_json(session, f"{BASE}/{league_id}/scoreboard", {"dates": date_key, "limit": 100})
            payload = result.get("payload", {})
            events = payload.get("events", []) if isinstance(payload, dict) else []
            events_by_date[date_key] = events if isinstance(events, list) else []
            league_result["scoreboards"].append({
                "date": date_key, "http_status": result.get("http_status"),
                "json": result.get("json", False), "event_count": len(events_by_date[date_key]),
                "top_level_keys": result.get("top_level_keys"),
                "error_excerpt": result.get("body_excerpt"),
                "lookup_reason": "fixture_utc_date_or_adjacent_local_date",
            })
            if result.get("http_status") == 200:
                report["summary"]["scoreboard_http_200"] += 1
            time.sleep(0.15)
            return events_by_date[date_key]

        for date_key in by_date:
            load_scoreboard(date_key)

        for fixture in candidates:
            report["summary"]["matches_checked"] += 1
            date_key = str(fixture.get("kickoff_utc", ""))[:10].replace("-", "")
            event, confidence = find_match(events_by_date.get(date_key, []), fixture)
            searched_dates = [date_key]
            if event is None:
                base_date = datetime.strptime(date_key, "%Y%m%d")
                for offset in (-1, 1):
                    adjacent_key = (base_date + timedelta(days=offset)).strftime("%Y%m%d")
                    searched_dates.append(adjacent_key)
                    adjacent_events = load_scoreboard(adjacent_key)
                    event, confidence = find_match(adjacent_events, fixture)
                    if event is not None:
                        break
            match_result: dict[str, Any] = {
                "pitchapi_match_id": fixture.get("provider_match_id") or fixture.get("match_id"),
                "date": fixture.get("date"), "kickoff_utc": fixture.get("kickoff_utc"),
                "home_team": fixture.get("home_team"), "away_team": fixture.get("away_team"),
                "espn_match_confidence": round(confidence, 3), "matched": event is not None,\n                "scoreboard_dates_searched": searched_dates,
            }
            if event is not None:
                report["summary"]["matches_matched"] += 1
                event_id = str(event.get("id", ""))
                espn_home, espn_away, competitors = event_teams(event)
                match_result.update({"espn_event_id": event_id, "espn_home": espn_home, "espn_away": espn_away})
                # ESPN's summary route may be scoped to the competition. Probe both
                # variants explicitly instead of assuming the unscoped route is valid.
                summary_routes = [
                    ("league_scoped", f"{BASE}/{league_id}/summary"),
                    ("unscoped", f"{BASE}/summary"),
                ]
                summary_probes = []
                summary_result = None
                for route_name, route_url in summary_routes:
                    probe = get_json(session, route_url, {"event": event_id})
                    summary_probes.append({
                        "route": route_name,
                        "http_status": probe.get("http_status"),
                        "json": probe.get("json", False),
                        "top_level_keys": probe.get("top_level_keys"),
                        "error_code": (probe.get("payload") or {}).get("code")
                            if isinstance(probe.get("payload"), dict) else None,
                        "error_excerpt": probe.get("body_excerpt"),
                    })
                    if probe.get("http_status") == 200 and summary_result is None:
                        summary_result = probe
                    time.sleep(0.1)
                if summary_result is None:
                    summary_result = probe
                summary_payload = summary_result.get("payload", {})
                if summary_result.get("http_status") == 200:
                    report["summary"]["summary_http_200"] += 1
                player_paths = inspect_players(summary_payload)
                match_result["summary"] = {
                    "http_status": summary_result.get("http_status"),
                    "json": summary_result.get("json", False),
                    "top_level_keys": summary_result.get("top_level_keys"),
                    "player_list_paths": player_paths,
                    "has_player_lists": bool(player_paths),
                    "player_like_arrays": collect_player_like_arrays(summary_payload),
                    "structure": {
                        "boxscore": describe_structure(summary_payload.get("boxscore", {}), "$.boxscore"),
                        "rosters": describe_structure(summary_payload.get("rosters", {}), "$.rosters"),
                        "header": describe_structure(summary_payload.get("header", {}), "$.header"),
                    } if isinstance(summary_payload, dict) else {},
                    "route_probes": summary_probes,
                    "error_code": (summary_payload or {}).get("code")
                        if isinstance(summary_payload, dict) else None,
                    "error_excerpt": summary_result.get("body_excerpt"),
                }
                if summary_result.get("http_status") != 200 or not isinstance(summary_payload, dict):
                    summary_payload = {}

                team_tests = []
                seen_team_ids = set()
                for competitor in competitors:
                    team = competitor.get("team") or {}
                    team_id = str(team.get("id", ""))
                    if not team_id or team_id in seen_team_ids:
                        continue
                    seen_team_ids.add(team_id)
                    for endpoint in ("roster", "injuries"):
                        probe = get_json(session, f"{BASE}/{league_id}/teams/{team_id}/{endpoint}")
                        if endpoint == "roster" and probe.get("http_status") == 200:
                            report["summary"]["roster_http_200"] += 1
                        if endpoint == "injuries" and probe.get("http_status") == 200:
                            report["summary"]["injuries_http_200"] += 1
                        body = probe.get("payload", {})
                        team_tests.append({
                            "team": team.get("displayName") or team.get("name"),
                            "team_id": team_id, "endpoint": endpoint,
                            "http_status": probe.get("http_status"),
                            "json": probe.get("json", False),
                            "top_level_keys": probe.get("top_level_keys"),
                            "player_list_paths": inspect_players(body),
                            "error_excerpt": probe.get("body_excerpt"),
                        })
                        time.sleep(0.15)
                match_result["team_endpoint_tests"] = team_tests
                match_result["lineup_data_present_in_summary"] = bool(player_paths)
                time.sleep(0.15)
            league_result["matches"].append(match_result)

        tested = len(league_result["scoreboards"])
        matched = sum(1 for x in league_result["matches"] if x["matched"])
        if not candidates:
            league_result["status"] = "no_future_fixture"
        elif any(x.get("http_status") == 200 for x in league_result["scoreboards"]):
            league_result["status"] = "scoreboard_ok_match_found" if matched else "scoreboard_ok_no_match"
        else:
            league_result["status"] = "scoreboard_unavailable"
        report["summary"]["competitions_tested"] += int(bool(tested))
        report["competitions"].append(league_result)

    report["summary"]["match_match_rate"] = (
        round(report["summary"]["matches_matched"] / report["summary"]["matches_checked"], 3)
        if report["summary"]["matches_checked"] else None
    )
    report["summary"]["scoreboard_success_rate"] = (
        round(report["summary"]["scoreboard_http_200"] /
              sum(len(x["scoreboards"]) for x in report["competitions"]), 3)
        if any(x["scoreboards"] for x in report["competitions"]) else None
    )
    output = Path("data/processed/espn-audit.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["summary"], ensure_ascii=False, indent=2))
    print(f"Rapport complet : {output}")


if __name__ == "__main__":
    main()
