"""Collecte API-Football : effectifs, absences et rapprochement de matchs.

Les effectifs courants sont résolus via teams/search puis players/squads.
Les blessures/suspensions sont demandées par fixture uniquement lorsque le plan
API-Football autorise la date du match. Les compositions officielles sont
reportées à une collecte dédiée proche du coup d'envoi.
"""
from __future__ import annotations

import json
import os
import re
import unicodedata
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests

BASE_URL = "https://v3.football.api-sports.io"
SQUAD_CACHE_TTL = timedelta(days=7)
INJURY_CACHE_TTL = timedelta(hours=4)
API_FOOTBALL_FREE_MAX_INJURY_SEASON = int(os.getenv("API_FOOTBALL_MAX_INJURY_SEASON", "2024"))
COMPETITION_COUNTRY = {
    "Premier League": "England",
    "Bundesliga": "Germany",
    "La Liga": "Spain",
    "Serie A": "Italy",
    "Ligue 1": "France",
    "Ligue 2": "France",
    "Belgian Pro League": "Belgium",
    "Primeira Liga": "Portugal",
    "MLS": "USA",
    "J1 League": "Japan",
}


def _team_key_strict(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "", text.casefold())


def _team_key(value: Any) -> str:
    key = _team_key_strict(value)
    for suffix in ("fc", "cf", "ud"):
        if key.endswith(suffix) and len(key) > len(suffix) + 2:
            key = key[:-len(suffix)]
            break
    return key


class APIFootballClient:
    def __init__(self, api_key: str | None = None, session: requests.Session | None = None):
        self.api_key = api_key if api_key is not None else os.getenv("API_FOOTBALL_KEY", "")
        if not self.api_key:
            raise ValueError("API_FOOTBALL_KEY est requis.")
        self.session = session or requests.Session()
        self.session.headers.update({"x-apisports-key": self.api_key, "Accept": "application/json"})
        self._last_request_at = 0.0
        self._minimum_request_interval = 6.2  # forfait actuel : 10 requêtes/minute

    def get(self, endpoint: str, params: dict[str, Any]) -> dict[str, Any]:
        for attempt in range(2):
            elapsed = time.monotonic() - self._last_request_at
            if self._last_request_at and elapsed < self._minimum_request_interval:
                time.sleep(self._minimum_request_interval - elapsed)
            self._last_request_at = time.monotonic()
            try:
                response = self.session.get(
                    f"{BASE_URL}/{endpoint.lstrip('/')}", params=params, timeout=30
                )
                if response.status_code == 429 and attempt == 0:
                    time.sleep(65)
                    continue
                response.raise_for_status()
                payload = response.json()
            except requests.HTTPError as exc:
                status = exc.response.status_code if exc.response is not None else "inconnu"
                if status == 429 and attempt == 0:
                    time.sleep(65)
                    continue
                raise RuntimeError(f"API-Football HTTP {status}") from exc
            except (requests.RequestException, ValueError) as exc:
                raise RuntimeError(f"API-Football : {type(exc).__name__}") from exc
            if not isinstance(payload, dict):
                raise RuntimeError("Réponse API-Football invalide : objet JSON attendu.")
            errors = payload.get("errors")
            if errors:
                if isinstance(errors, dict) and "rateLimit" in errors and attempt == 0:
                    time.sleep(65)
                    continue
                raise RuntimeError("API-Football a retourné une erreur fournisseur : " + str(errors)[:500])
            return payload
        raise RuntimeError("API-Football : limite de requêtes atteinte après une nouvelle tentative.")


def _parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _fixture_for_match(
    fixtures: list[dict[str, Any]], match: dict[str, Any]
) -> dict[str, Any] | None:
    home = _team_key(match.get("home_team"))
    away = _team_key(match.get("away_team"))
    kickoff = _parse_time(match.get("kickoff_utc"))
    if not home or not away or kickoff is None:
        return None
    candidates = []
    for fixture in fixtures:
        teams = fixture.get("teams") if isinstance(fixture.get("teams"), dict) else {}
        api_home = _team_key((teams.get("home") or {}).get("name"))
        api_away = _team_key((teams.get("away") or {}).get("name"))
        api_kickoff = _parse_time((fixture.get("fixture") or {}).get("date"))
        if api_home != home or api_away != away or api_kickoff is None:
            continue
        delta = abs((api_kickoff - kickoff).total_seconds())
        if delta <= 2 * 3600:
            candidates.append((delta, fixture))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0])
    if len(candidates) > 1 and candidates[0][0] == candidates[1][0]:
        return None
    return candidates[0][1]


def _read_cached_squad(path: Path, now: datetime) -> dict[str, Any] | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    collected = _parse_time(payload.get("collected_at_utc"))
    if collected is None or now - collected > SQUAD_CACHE_TTL:
        return None
    return payload


def _collect_team_squad(
    client: APIFootballClient,
    team_name: str | None,
    cache_root: Path,
    now: datetime,
    memory_cache: dict[str, dict[str, Any]],
    country: str | None = None,
) -> dict[str, Any]:
    key = _team_key(team_name)
    if not key:
        return {"status": "team_name_missing", "team_name": team_name, "players": None}
    if key in memory_cache:
        return memory_cache[key]

    cache_path = cache_root / f"{key}.json"
    cached = _read_cached_squad(cache_path, now)
    if cached is not None:
        memory_cache[key] = cached
        return cached

    result: dict[str, Any] = {
        "team_name": team_name,
        "team_id": None,
        "status": "not_available",
        "players": None,
        "collected_at_utc": now.isoformat(),
        "message": None,
    }
    try:
        search_terms = [str(team_name)]
        for suffix in (" FC", " CF", " UD"):
            if str(team_name).upper().endswith(suffix):
                search_terms.append(str(team_name)[:-len(suffix)].strip())
                break
        teams = []
        candidates = []
        strict_key = _team_key_strict(team_name)
        for search_term in search_terms:
            search_payload = client.get("teams", {"search": search_term})
            search_items = search_payload.get("response", [])
            found_teams = [
                item.get("team") for item in search_items
                if isinstance(item, dict) and isinstance(item.get("team"), dict)
            ]
            teams.extend(found_teams)
            candidates = [team for team in found_teams if _team_key_strict(team.get("name")) == strict_key]
            if not candidates:
                candidates = [team for team in found_teams if _team_key(team.get("name")) == key]
            if candidates:
                break
        candidates_by_id = {team.get("id"): team for team in candidates if team.get("id") is not None}
        candidates = list(candidates_by_id.values())
        if len(candidates) > 1 and country:
            country_matches = [team for team in candidates if team.get("country") == country]
            if len(country_matches) == 1:
                candidates = country_matches
        if len(candidates) != 1:
            result["status"] = "team_mapping_ambiguous" if len(candidates) > 1 else "team_mapping_not_found"
            result["message"] = "Correspondance d'équipe API-Football non univoque ou équipe non trouvée."
            result["candidate_details"] = [{"id": team.get("id"), "name": team.get("name"), "country": team.get("country")} for team in candidates[:10]]
        else:
            team = candidates[0]
            result["team_id"] = team["id"]
            squad_payload = client.get("players/squads", {"team": team["id"]})
            response = squad_payload.get("response")
            if isinstance(response, list) and response:
                squad_item = response[0]
                players = squad_item.get("players") if isinstance(squad_item, dict) else None
                if isinstance(players, list) and players:
                    result.update({
                        "status": "provided",
                        "players": players,
                        "team": squad_item.get("team", team),
                        "raw_response": squad_payload,
                    })
                else:
                    result["status"] = "not_provided"
                    result["message"] = "API-Football n'a retourné aucun joueur pour cet effectif."
            else:
                result["status"] = "not_provided"
                result["message"] = "API-Football n'a pas fourni d'effectif."
    except Exception as exc:
        result["status"] = "collection_error"
        result["message"] = f"Erreur effectif API-Football : {type(exc).__name__}"
        result["error_detail"] = str(exc)[:500]

    if result["status"] == "provided":
        cache_root.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    memory_cache[key] = result
    return result


def _collect_team_injuries(
    client: APIFootballClient,
    squad: dict[str, Any],
    season: int,
    target_date: str,
    cache_root: Path,
    now: datetime,
    memory_cache: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    team_id = squad.get("team_id")
    if team_id is None:
        return {"status": "team_id_unavailable", "records": [], "message": "Identifiant API-Football de l'équipe indisponible."}
    cache_key = f"{team_id}_{season}"
    if cache_key in memory_cache:
        cached = memory_cache[cache_key]
    else:
        cache_path = cache_root / f"injuries_{cache_key}.json"
        cached = None
        try:
            candidate = json.loads(cache_path.read_text(encoding="utf-8"))
            collected = _parse_time(candidate.get("collected_at_utc"))
            if collected is not None and now - collected <= INJURY_CACHE_TTL:
                cached = candidate
        except (OSError, ValueError):
            cached = None
        if cached is None:
            try:
                payload = client.get("injuries", {"team": team_id, "season": season})
                cached = {
                    "collected_at_utc": now.isoformat(),
                    "response": payload.get("response", []),
                    "status": "fetched",
                }
                cache_root.mkdir(parents=True, exist_ok=True)
                cache_path.write_text(json.dumps(cached, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")
            except Exception as exc:
                return {
                    "status": "collection_error",
                    "records": [],
                    "message": f"Erreur API-Football injuries équipe : {type(exc).__name__}",
                    "error_detail": str(exc)[:500],
                }
        memory_cache[cache_key] = cached

    values = cached.get("response", [])
    if not isinstance(values, list):
        values = []
    matching = []
    for item in values:
        if not isinstance(item, dict):
            continue
        item_team = item.get("team") if isinstance(item.get("team"), dict) else {}
        fixture = item.get("fixture") if isinstance(item.get("fixture"), dict) else {}
        fixture_time = _parse_time(fixture.get("date"))
        if item_team.get("id") == team_id and fixture_time is not None and fixture_time.date().isoformat() == target_date:
            matching.append(item)
    if matching:
        status = "provided"
        message = None
    elif values:
        status = "no_match_specific_records"
        message = "L'API a retourné des signalements pour l'équipe, mais aucun n'est rattaché à la date de ce match."
    else:
        status = "not_provided"
        message = "Aucun signalement d'indisponibilité retourné pour cette équipe et cette saison."
    return {
        "status": status,
        "records": matching,
        "team_records_count": len(values),
        "collected_at_utc": cached.get("collected_at_utc"),
        "message": message,
    }


def collect_api_football_compositions(
    matches: list[dict[str, Any]],
    output_root: Path = Path("data/processed/compositions/api_football"),
    now: datetime | None = None,
) -> dict[str, Any]:
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    api_key = os.getenv("API_FOOTBALL_KEY", "")
    if not api_key:
        return {
            "provider": "API-Football",
            "status": "not_configured",
            "message": "Secret API_FOOTBALL_KEY absent des variables du workflow.",
            "snapshots_created": 0,
        }

    from .compositions import _parse_kickoff, _snapshot_for

    client = APIFootballClient(api_key=api_key)
    fixtures_by_date: dict[str, list[dict[str, Any]]] = {}
    memory_cache: dict[str, dict[str, Any]] = {}
    injury_memory_cache: dict[str, dict[str, Any]] = {}
    cache_root = output_root.parent / "api_football_cache"
    injury_cache_root = output_root.parent / "api_football_injuries_cache"
    report: dict[str, Any] = {
        "provider": "API-Football",
        "status": "COMPLETE",
        "snapshots_created": 0,
        "squads_provided": 0,
        "squads_partial": 0,
        "injuries_provided": 0,
        "team_injuries_provided": 0,
        "team_injuries_errors": 0,
        "team_injuries_plan_limited": 0,
        "mapping_not_found": 0,
        "plan_limited": 0,
        "errors": [],
    }

    for match in matches:
        match_id = match.get("provider_match_id") or match.get("match_id")
        kickoff = _parse_kickoff(match.get("kickoff_utc"))
        if match_id is None or kickoff is None:
            continue
        hours = (kickoff - current).total_seconds() / 3600
        snapshot = _snapshot_for(hours)
        if snapshot is None:
            continue
        destination = output_root / str(match_id) / f"{snapshot}.json"
        if destination.exists():
            try:
                previous = json.loads(destination.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                previous = {}
            # Un instantané complet ne doit jamais être remplacé.
            if previous.get("squads_status") == "provided" and previous.get("team_injuries_status") in {"provided", "not_provided", "plan_limited"} and previous.get("snapshot") == snapshot:
                continue

        home_squad = _collect_team_squad(
            client, match.get("home_team"), cache_root, current, memory_cache,
            COMPETITION_COUNTRY.get(match.get("competition")),
        )
        away_squad = _collect_team_squad(
            client, match.get("away_team"), cache_root, current, memory_cache,
            COMPETITION_COUNTRY.get(match.get("competition")),
        )
        squads_status = (
            "provided" if home_squad.get("status") == "provided" and away_squad.get("status") == "provided"
            else "partial" if home_squad.get("status") == "provided" or away_squad.get("status") == "provided"
            else "not_provided"
        )
        if squads_status == "provided":
            report["squads_provided"] += 1
        elif squads_status == "partial":
            report["squads_partial"] += 1
        target_date = kickoff.date().isoformat()
        season = kickoff.year
        if season > API_FOOTBALL_FREE_MAX_INJURY_SEASON:
            limited = {
                "status": "plan_limited",
                "records": [],
                "message": f"Le forfait API-Football actuel ne donne pas accès aux blessures de la saison {season} (saisons autorisées annoncées par l'API : 2022 à 2024).",
            }
            home_team_injuries = dict(limited)
            away_team_injuries = dict(limited)
        else:
            home_team_injuries = _collect_team_injuries(
                client, home_squad, season, target_date, injury_cache_root, current, injury_memory_cache
            )
            away_team_injuries = _collect_team_injuries(
                client, away_squad, season, target_date, injury_cache_root, current, injury_memory_cache
            )
        team_injuries_status = (
            "provided" if home_team_injuries.get("status") == "provided" or away_team_injuries.get("status") == "provided"
            else "collection_error" if home_team_injuries.get("status") == "collection_error" or away_team_injuries.get("status") == "collection_error"
            else "plan_limited" if home_team_injuries.get("status") == "plan_limited" or away_team_injuries.get("status") == "plan_limited"
            else "not_provided"
        )
        if team_injuries_status == "provided":
            report["team_injuries_provided"] += 1
        elif team_injuries_status == "plan_limited":
            report["team_injuries_plan_limited"] += 1
        elif team_injuries_status == "collection_error":
            report["team_injuries_errors"] += 1
        for side, squad in (("home", home_squad), ("away", away_squad)):
            if squad.get("status") == "collection_error":
                report["errors"].append({
                    "match_id": str(match_id),
                    "snapshot": snapshot,
                    "stage": f"{side}_squad",
                    "detail": squad.get("error_detail"),
                })
        for side, injury_data in (("home", home_team_injuries), ("away", away_team_injuries)):
            if injury_data.get("status") == "collection_error":
                report["errors"].append({
                    "match_id": str(match_id),
                    "snapshot": snapshot,
                    "stage": f"{side}_team_injuries",
                    "detail": injury_data.get("error_detail"),
                })

        date_key = kickoff.date().isoformat()
        record: dict[str, Any] = {
            "schema_version": 1,
            "provider": "API-Football",
            "match_id": str(match_id),
            "snapshot": snapshot,
            "kickoff_utc": kickoff.isoformat(),
            "collected_at_utc": current.isoformat(),
            "competition": match.get("competition"),
            "home_team": match.get("home_team"),
            "away_team": match.get("away_team"),
            "status": "provided" if squads_status == "provided" else "partial" if squads_status == "partial" else "not_available",
            "fixture_id": None,
            "mapping_status": "not_checked",
            "squads_status": squads_status,
            "team_injuries_status": team_injuries_status,
            "home_team_injuries": home_team_injuries,
            "away_team_injuries": away_team_injuries,
            "home_squad": home_squad,
            "away_squad": away_squad,
            "lineups_status": "not_collected_until_official_lineup_window",
            "injuries_status": "not_available",
            "injuries": None,
            "message": None,
        }

        # Le plan gratuit observé limite l'endpoint fixtures à J-1/J/J+1.
        if (kickoff.date() - current.date()).days > 1 or kickoff.date() < current.date():
            record.update({
                "mapping_status": "outside_plan_window",
                "injuries_status": "plan_limited",
                "message": "Plan API-Football actuel : les fixtures sont accessibles uniquement autour de la date courante (J-1 à J+1). Le forfait actuel limite aussi les blessures de saison aux saisons 2022–2024 ; les absences match-spécifiques seront retestées à J-1.",
            })
            report["plan_limited"] += 1
            if squads_status == "not_provided":
                record["status"] = "plan_limited"
        else:
            if date_key not in fixtures_by_date:
                try:
                    payload = client.get("fixtures", {"date": date_key})
                    fixtures_by_date[date_key] = payload.get("response", [])
                except Exception as exc:
                    fixtures_by_date[date_key] = []
                    report["errors"].append({
                        "date": date_key, "endpoint": "fixtures",
                        "error": type(exc).__name__, "detail": str(exc)[:500],
                    })
            fixture = _fixture_for_match(fixtures_by_date[date_key], match)
            if fixture is None:
                record["mapping_status"] = "not_found"
                record["message"] = "Match API-Football non rapproché ; effectifs conservés séparément."
                report["mapping_not_found"] += 1
            else:
                fixture_id = (fixture.get("fixture") or {}).get("id")
                record.update({"fixture_id": fixture_id, "mapping_status": "matched"})
                if fixture_id is None:
                    record["mapping_status"] = "invalid_fixture_id"
                else:
                    try:
                        injury_payload = client.get("injuries", {"fixture": fixture_id})
                        injuries = injury_payload.get("response")
                        if isinstance(injuries, list) and injuries:
                            record["injuries"] = injuries
                            record["injuries_status"] = "provided"
                            report["injuries_provided"] += 1
                        else:
                            record["injuries_status"] = "not_provided"
                    except Exception as exc:
                        record["injuries_status"] = "collection_error"
                        report["errors"].append({
                            "match_id": str(match_id), "snapshot": snapshot,
                            "endpoint": "injuries", "error": type(exc).__name__,
                            "detail": str(exc)[:500],
                        })

        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(
            json.dumps(record, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        report["snapshots_created"] += 1

    if report["errors"] or report["mapping_not_found"] or report["plan_limited"] or report["squads_partial"]:
        report["status"] = "PARTIAL"
    output_root.mkdir(parents=True, exist_ok=True)
    report_path = output_root.parent / "api-football-report.json"
    if report["snapshots_created"] or report["errors"] or report["mapping_not_found"] or report["plan_limited"] or not report_path.exists():
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report
