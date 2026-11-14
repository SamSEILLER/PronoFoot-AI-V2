"""Collecte les prévisions Open-Meteo à J-7 et J-2 pour les matchs PitchAPI."""
from __future__ import annotations

import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

import requests

ROOT = Path(os.getenv("PRONOFOOT_PROJECT_ROOT") or Path.cwd()).resolve()
FIXTURES_DIR = ROOT / "data/processed/matches_future"
STADIUMS_FILE = ROOT / "data/reference/stadiums.json"
WEATHER_DIR = ROOT / "data/processed/weather"
WIKIDATA_ENDPOINT = "https://query.wikidata.org/sparql"
OPEN_METEO_ENDPOINT = "https://api.open-meteo.com/v1/forecast"
HOURLY_VARIABLES = [
    "temperature_2m", "apparent_temperature", "relative_humidity_2m",
    "precipitation_probability", "precipitation", "rain", "showers",
    "snowfall", "weather_code", "cloud_cover", "wind_speed_10m",
    "wind_gusts_10m", "wind_direction_10m",
]
USER_AGENT = "PronoFoot-AI/1.0 (match weather; contact via project repository)"
REQUEST_TIMEOUT = 15
WEATHER_WORKERS = 4


def parse_datetime(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(UTC)


def load_stadium_registry(path: Path = STADIUMS_FILE) -> dict[str, Any]:
    if not path.exists():
        return {"schema_version": 1, "provider": "Wikidata", "teams": {}}
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("teams", {}), dict):
        raise ValueError(f"Référentiel des stades invalide : {path}")
    payload.setdefault("schema_version", 1)
    payload.setdefault("provider", "Wikidata")
    payload.setdefault("teams", {})
    return payload


def save_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def parse_wikidata_point(value: str) -> tuple[float, float] | None:
    match = re.fullmatch(r"Point\(([-+0-9.]+) ([-+0-9.]+)\)", value.strip())
    if not match:
        return None
    longitude, latitude = map(float, match.groups())
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        return None
    return latitude, longitude


def lookup_stadium_wikidata(team_name: str, language: str = "en") -> dict[str, Any]:
    # Résolution stricte par libellé exact du club puis propriété P115 (home venue).
    safe_name = team_name.replace("\\", "\\\\").replace('"', '\\"')
    query = f"""
    SELECT DISTINCT ?team ?teamLabel ?stadium ?stadiumLabel ?coord WHERE {{
      ?team wdt:P31/wdt:P279* wd:Q476028;
            rdfs:label ?teamLabel;
            wdt:P115 ?stadium.
      FILTER(LCASE(STR(?teamLabel)) = LCASE("{safe_name}") && LANG(?teamLabel) = "{language}")
      ?stadium wdt:P625 ?coord.
      SERVICE wikibase:label {{ bd:serviceParam wikibase:language "{language},en". }}
    }} LIMIT 5
    """
    time.sleep(1.0)  # Respecte une cadence prudente sur Wikidata Query Service.
    response = requests.get(
        WIKIDATA_ENDPOINT,
        params={"query": query, "format": "json"},
        headers={"User-Agent": USER_AGENT, "Accept": "application/sparql-results+json"},
        timeout=REQUEST_TIMEOUT,
    )
    response.raise_for_status()
    bindings = response.json().get("results", {}).get("bindings", [])
    candidates = []
    for item in bindings:
        point = parse_wikidata_point(item.get("coord", {}).get("value", ""))
        if not point:
            continue
        latitude, longitude = point
        candidates.append({
            "team_uri": item.get("team", {}).get("value"),
            "stadium_uri": item.get("stadium", {}).get("value"),
            "stadium_name": item.get("stadiumLabel", {}).get("value"),
            "latitude": latitude,
            "longitude": longitude,
            "source": "Wikidata (P115 home venue, P625 coordinates)",
            "source_url": item.get("stadium", {}).get("value"),
            "status": "verified",
        })
    unique = {(x["stadium_uri"], x["latitude"], x["longitude"]): x for x in candidates}
    if len(unique) == 1:
        return next(iter(unique.values()))
    return {
        "status": "unverified",
        "reason": "no_exact_verified_stadium" if not unique else "ambiguous_stadium_candidates",
        "source": "Wikidata",
        "candidates": list(unique.values()),
    }


def resolve_stadium(team: dict[str, Any], registry: dict[str, Any]) -> dict[str, Any]:
    team_id = str(team.get("home_team_id") or "")
    if not team_id:
        return {"status": "unverified", "reason": "missing_pitchapi_team_id"}
    cached = registry["teams"].get(team_id)
    if isinstance(cached, dict):
        # Les localisations non vérifiées sont également mises en cache afin
        # d'éviter de répéter les mêmes requêtes Wikidata à chaque exécution.
        # Elles seront réévaluées après 7 jours.
        resolved_at = parse_datetime(cached.get("resolved_at_utc"))
        age_days = (datetime.now(UTC) - resolved_at).total_seconds() / 86400 if resolved_at else 999
        if cached.get("status") == "verified" or age_days < 7:
            return cached
    name = str(team.get("home_team") or "").strip()
    if not name:
        return {"status": "unverified", "reason": "missing_team_name"}
    result = lookup_stadium_wikidata(name, "en")
    if result.get("status") != "verified":
        # Certains labels sont publiés uniquement dans la langue du pays ; on
        # ne fait pas de recherche approximative et on garde un statut explicite.
        result_fr = lookup_stadium_wikidata(name, "fr")
        if result_fr.get("status") == "verified":
            result = result_fr
    result.update({
        "pitchapi_team_id": team_id,
        "team_name": name,
        "resolved_at_utc": datetime.now(UTC).isoformat(),
    })
    registry["teams"][team_id] = result
    return result


def target_stage(kickoff: datetime, now: datetime) -> str | None:
    # J-7 est la collecte initiale, J-2 l'actualisation. Entre les deux,
    # on accepte uniquement les matchs qui n'ont encore aucune prévision.
    days = (kickoff.date() - now.date()).days
    if 2 <= days <= 7:
        return f"J-{days}"
    return None


def fetch_match_forecast(stadium: dict[str, Any], kickoff: datetime) -> dict[str, Any]:
    params = {
        "latitude": stadium["latitude"],
        "longitude": stadium["longitude"],
        "hourly": ",".join(HOURLY_VARIABLES),
        "forecast_days": 16,
        "timezone": "auto",
        "timeformat": "unixtime",
        "temperature_unit": "celsius",
        "wind_speed_unit": "kmh",
        "precipitation_unit": "mm",
    }
    response = requests.get(OPEN_METEO_ENDPOINT, params=params, timeout=REQUEST_TIMEOUT)
    response.raise_for_status()
    payload = response.json()
    times = payload.get("hourly", {}).get("time", [])
    if not isinstance(times, list):
        raise ValueError("Réponse Open-Meteo invalide : hourly.time absent.")
    target_utc = kickoff.replace(minute=0, second=0, microsecond=0)
    index = None
    for i, unix_value in enumerate(times):
        try:
            forecast_utc = datetime.fromtimestamp(int(unix_value), UTC)
        except (TypeError, ValueError, OverflowError):
            continue
        if forecast_utc == target_utc:
            index = i
            break
    if index is None:
        raise ValueError("Créneau horaire exact du coup d'envoi absent de la prévision.")
    hourly = payload["hourly"]
    from zoneinfo import ZoneInfo
    tz_name = payload.get("timezone")
    local_time = datetime.fromtimestamp(int(times[index]), UTC).astimezone(ZoneInfo(tz_name)).isoformat() if tz_name else None
    selected = {"time_local": local_time, "time_utc": target_utc.isoformat()}
    for key in HOURLY_VARIABLES:
        values = hourly.get(key)
        selected[key] = values[index] if isinstance(values, list) and index < len(values) else None
    return {
        "provider": "Open-Meteo",
        "retrieved_at_utc": datetime.now(UTC).isoformat(),
        "latitude": payload.get("latitude"),
        "longitude": payload.get("longitude"),
        "timezone": payload.get("timezone"),
        "utc_offset_seconds": payload.get("utc_offset_seconds"),
        "elevation_m": payload.get("elevation"),
        "forecast_hour": selected,
        "attribution": "Open-Meteo; CC BY 4.0",
    }


def archive_played_weather(weather_dir: Path, past_root: Path) -> tuple[int, int, list[dict[str, str]]]:
    """Transfère la dernière prévision des matchs joués dans leur historique."""
    past_by_id: dict[str, tuple[Path, dict[str, Any]]] = {}
    loaded_files: dict[Path, list[dict[str, Any]]] = {}
    errors: list[dict[str, str]] = []
    for past_path in sorted(past_root.glob("*.json")):
        try:
            records = json.loads(past_path.read_text(encoding="utf-8"))
            if not isinstance(records, list):
                raise ValueError("L'historique doit être une liste de matchs.")
            loaded_files[past_path] = records
            for match in records:
                if isinstance(match, dict) and match.get("provider_match_id") is not None:
                    past_by_id[str(match["provider_match_id"])] = (past_path, match)
        except (OSError, ValueError) as exc:
            errors.append({"file": str(past_path), "error": str(exc)})
    archived = deleted = 0
    for weather_path in sorted(weather_dir.glob("*.json")):
        if weather_path.name == "collection-report.json":
            continue
        target = past_by_id.get(weather_path.stem)
        if target is None:
            continue
        try:
            weather_record = json.loads(weather_path.read_text(encoding="utf-8"))
            if not isinstance(weather_record, dict):
                raise ValueError("Le fichier météo doit contenir un objet JSON.")
            past_path, past_match = target
            if not isinstance(past_match.get("weather"), dict):
                past_match["weather"] = {"forecast": weather_record}
                archived += 1
            save_json(past_path, loaded_files[past_path])
            weather_path.unlink()
            deleted += 1
        except (OSError, ValueError) as exc:
            errors.append({"match_id": weather_path.stem, "status": "WEATHER_ARCHIVE_FAILED", "error": str(exc)})
    return archived, deleted, errors


def run_collection(now: datetime | None = None) -> dict[str, Any]:
    started = time.perf_counter()
    current = (now or datetime.now(UTC)).astimezone(UTC)
    registry = load_stadium_registry()
    report = {
        "provider": "Open-Meteo",
        "generated_at_utc": current.isoformat(),
        "status": "COMPLETE",
        "fixtures_considered": 0,
        "forecasts_saved": 0,
        "j7_created": 0,
        "j2_replaced": 0,
        "intermediate_created": 0,
        "already_forecasted_skipped": 0,
        "archived_to_past": 0,
        "temporary_files_deleted": 0,
        "unverified_stadiums": 0,
        "timings_seconds": {},
        "errors": [],
    }

    phase = time.perf_counter()
    candidates: list[tuple[dict[str, Any], datetime, str, str]] = []
    for path in sorted(FIXTURES_DIR.glob("*.json")):
        try:
            records = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(records, list):
                raise ValueError("Le fichier de matchs futurs doit être une liste.")
        except (OSError, ValueError) as exc:
            report["errors"].append({"file": str(path.relative_to(ROOT)), "error": str(exc)})
            continue
        for match in records:
            if not isinstance(match, dict) or match.get("match_category") != "future":
                continue
            kickoff = parse_datetime(match.get("kickoff_utc"))
            stage = target_stage(kickoff, current) if kickoff else None
            if not stage:
                continue
            match_id = str(match.get("provider_match_id") or "")
            if not match_id:
                report["errors"].append({"file": str(path), "error": "Match sans provider_match_id."})
                continue
            destination = WEATHER_DIR / f"{match_id}.json"
            existing = {}
            if destination.exists():
                try:
                    existing = json.loads(destination.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    existing = {}
            # J-2 actualise toujours. Entre J-7 et J-3, on ne collecte que
            # les matchs sans fichier météo : cela rattrape les absents sans
            # remplacer une prévision déjà enregistrée.
            if stage != "J-2" and existing:
                report["already_forecasted_skipped"] += 1
                continue
            candidates.append((match, kickoff, stage, match_id))
    report["timings_seconds"]["identification"] = round(time.perf_counter() - phase, 3)
    report["fixtures_considered"] = len(candidates)

    phase = time.perf_counter()
    located: list[tuple[dict[str, Any], datetime, str, str, dict[str, Any]]] = []
    for match, kickoff, stage, match_id in candidates:
        try:
            stadium = resolve_stadium(match, registry)
        except (requests.RequestException, ValueError) as exc:
            report["errors"].append({
                "match_id": match_id, "team": match.get("home_team"),
                "stage": stage, "status": "STADIUM_LOOKUP_FAILED", "error": str(exc),
            })
            continue
        if stadium.get("status") != "verified":
            report["unverified_stadiums"] += 1
            report["errors"].append({
                "match_id": match_id, "team": match.get("home_team"),
                "stage": stage, "status": "LOCATION_NOT_VERIFIED", "details": stadium,
            })
            continue
        located.append((match, kickoff, stage, match_id, stadium))
    report["timings_seconds"]["localisation"] = round(time.perf_counter() - phase, 3)

    phase = time.perf_counter()
    def collect_one(item):
        match, kickoff, stage, match_id, stadium = item
        return item, fetch_match_forecast(stadium, kickoff)

    with ThreadPoolExecutor(max_workers=WEATHER_WORKERS) as executor:
        futures = {executor.submit(collect_one, item): item for item in located}
        for future in as_completed(futures):
            match, kickoff, stage, match_id, stadium = futures[future]
            try:
                _, forecast = future.result()
                destination = WEATHER_DIR / f"{match_id}.json"
                save_json(destination, {
                    "schema_version": 1,
                    "match_id": match_id,
                    "competition": match.get("competition"),
                    "competition_slug": match.get("competition_slug"),
                    "home_team": match.get("home_team"),
                    "away_team": match.get("away_team"),
                    "kickoff_utc": kickoff.isoformat(),
                    "collection_stage": stage,
                    "stadium": stadium,
                    **forecast,
                    "updated_at_utc": datetime.now(UTC).isoformat(),
                })
                report["forecasts_saved"] += 1
                if stage == "J-7":
                    report["j7_created"] += 1
                elif stage == "J-2":
                    report["j2_replaced"] += 1
                else:
                    report["intermediate_created"] += 1
            except (requests.RequestException, ValueError, KeyError) as exc:
                report["errors"].append({
                    "match_id": match_id, "stage": stage, "error": str(exc),
                })
    report["timings_seconds"]["previsions_open_meteo"] = round(time.perf_counter() - phase, 3)

    phase = time.perf_counter()
    archived, deleted, archive_errors = archive_played_weather(
        WEATHER_DIR, ROOT / "data/processed/matches"
    )
    report["archived_to_past"] = archived
    report["temporary_files_deleted"] = deleted
    report["errors"].extend(archive_errors)
    report["timings_seconds"]["archivage"] = round(time.perf_counter() - phase, 3)

    save_json(STADIUMS_FILE, registry)
    if report["errors"]:
        report["status"] = "PARTIAL"
    report["timings_seconds"]["total"] = round(time.perf_counter() - started, 3)
    save_json(ROOT / "data/processed/weather/collection-report.json", report)
    return report

def main() -> None:
    report = run_collection()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report["status"] == "FAILED":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
