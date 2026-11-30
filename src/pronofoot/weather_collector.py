"""Collecte les prévisions Open-Meteo à J-7, J-2 et J-1 pour les matchs PitchAPI."""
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
MATCH_VENUES_FILE = ROOT / "data/reference/match_venues.json"
WEATHER_DIR = ROOT / "data/processed/weather"
OPEN_METEO_ENDPOINT = "https://api.open-meteo.com/v1/forecast"
HOURLY_VARIABLES = [
    "temperature_2m", "apparent_temperature", "relative_humidity_2m",
    "precipitation_probability", "precipitation", "rain", "showers",
    "snowfall", "weather_code", "cloud_cover", "wind_speed_10m",
    "wind_gusts_10m", "wind_direction_10m",
]
USER_AGENT = "PronoFoot-AI/1.0 (match weather; contact via project repository)"
REQUEST_TIMEOUT = 30
REQUEST_MAX_RETRIES = 3
REQUEST_BACKOFF_SECONDS = 2.0
RETRYABLE_HTTP_STATUSES = {429, 500, 502, 503, 504}
WEATHER_WORKERS = 2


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
        raise FileNotFoundError(f"Référentiel statique des clubs introuvable : {path}")
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("teams"), dict):
        raise ValueError(f"Référentiel des clubs invalide : {path}")
    if payload.get("provider") != "Static project registry":
        raise ValueError("Le référentiel météo doit être statique et indépendant de Wikidata.")
    return payload



def load_match_venue_registry(path: Path = MATCH_VENUES_FILE) -> dict[str, Any]:
    """Charge les lieux spécifiques de match, indépendamment des fiches club."""
    if not path.exists():
        return {"schema_version": 1, "matches": {}}
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("matches"), dict):
        raise ValueError(f"Référentiel des lieux de match invalide : {path}")
    return payload

def save_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _valid_coordinates(value: Any) -> bool:
    if not isinstance(value, dict):
        return False
    try:
        latitude = float(value["latitude"])
        longitude = float(value["longitude"])
    except (KeyError, TypeError, ValueError):
        return False
    return -90 <= latitude <= 90 and -180 <= longitude <= 180


def resolve_stadium(team: dict[str, Any], registry: dict[str, Any], match_venue: dict[str, Any] | None = None) -> dict[str, Any]:
    """Résout une localisation depuis le référentiel statique, sans appel externe."""
    team_id = str(team.get("home_team_id") or "")
    if not team_id:
        return {"status": "unverified", "reason": "missing_pitchapi_team_id"}
    entry = registry.get("teams", {}).get(team_id)
    if not isinstance(entry, dict):
        return {"status": "unverified", "reason": "team_not_in_static_registry", "pitchapi_team_id": team_id}
    home_stadium = entry.get("home_stadium") if isinstance(entry.get("home_stadium"), dict) else {
        "name": entry.get("stadium_name"), "city": entry.get("city"),
        "coordinates": entry.get("stadium_coordinates"),
        "city_coordinates": entry.get("city_coordinates"),
        "status": entry.get("location_status", "legacy_registry"),
        "source": entry.get("location_source"),
    }
    match_venue = match_venue if isinstance(match_venue, dict) else (team.get("match_venue") if isinstance(team.get("match_venue"), dict) else None)
    # Match-specific override only when explicitly verified. Current PitchAPI
    # normalized fixtures do not expose a venue, so use the regular home ground.
    selected = match_venue if match_venue and match_venue.get("status") == "verified" and _valid_coordinates(match_venue.get("coordinates")) else home_stadium
    selected_is_match_venue = selected is match_venue
    common = {
        "pitchapi_team_id": team_id,
        "team_name": entry.get("team_name") or team.get("home_team"),
        "stadium_name": selected.get("name"),
        "city": selected.get("city"),
        "home_stadium_name": home_stadium.get("name"),
        "home_stadium_city": home_stadium.get("city"),
        "venue_type": "match_venue" if selected_is_match_venue else "regular_home_stadium",
        "location_status": selected.get("status"),
        "location_source_details": selected.get("source"),
    }
    stadium_coords = selected.get("coordinates")
    if _valid_coordinates(stadium_coords):
        return {
            **common, "status": "verified", "location_source": "stadium",
            "latitude": float(stadium_coords["latitude"]),
            "longitude": float(stadium_coords["longitude"]),
            "coordinates": stadium_coords,
        }
    city_coords = selected.get("city_coordinates")
    if _valid_coordinates(city_coords):
        return {
            **common, "status": "verified", "location_source": "city",
            "latitude": float(city_coords["latitude"]),
            "longitude": float(city_coords["longitude"]),
            "coordinates": city_coords,
        }
    return {
        **common, "status": "unverified", "reason": "no_verified_stadium_or_city_coordinates",
        "location_status": selected.get("status", "pending_verification"),
    }



def fixture_has_unresolved_participant(match: dict[str, Any]) -> bool:
    """True when a fixture participant is a playoff/placeholder composite, not a confirmed club."""
    participant_names = (match.get("home_team"), match.get("away_team"))
    for name in participant_names:
        if not isinstance(name, str):
            continue
        normalized = name.strip().lower()
        if "/" in normalized or normalized in {"tbd", "to be determined", "winner", "loser"}:
            return True
        if any(token in normalized for token in ("winner of", "loser of", "playoff winner", "playoff loser")):
            return True
    return False

def target_stage(kickoff: datetime, now: datetime) -> str | None:
    # J-7 est la collecte initiale, J-2 et J-1 sont les actualisations.
    # Entre J-7 et J-3, on rattrape uniquement les matchs sans prévision.
    days = (kickoff.date() - now.date()).days
    if 1 <= days <= 7:
        return f"J-{days}"
    return None


def _request_open_meteo(params: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """Appelle Open-Meteo avec retries bornés sur les erreurs transitoires."""
    last_error: requests.RequestException | None = None
    for attempt in range(1, REQUEST_MAX_RETRIES + 2):
        try:
            response = requests.get(OPEN_METEO_ENDPOINT, params=params, timeout=REQUEST_TIMEOUT, headers={"User-Agent": USER_AGENT})
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict):
                raise ValueError("Réponse Open-Meteo invalide : objet JSON attendu.")
            return payload, attempt
        except (requests.Timeout, requests.ConnectionError, requests.HTTPError) as exc:
            last_error = exc
            response = getattr(exc, "response", None)
            status = getattr(response, "status_code", None)
            retryable = isinstance(exc, (requests.Timeout, requests.ConnectionError)) or status in RETRYABLE_HTTP_STATUSES
            if not retryable or attempt > REQUEST_MAX_RETRIES:
                setattr(exc, "request_attempts", attempt)
                raise
            retry_after = None
            if response is not None:
                try:
                    retry_after = float(response.headers.get("Retry-After", ""))
                except (TypeError, ValueError):
                    retry_after = None
            delay = min(20.0, max(0.0, retry_after)) if retry_after is not None else REQUEST_BACKOFF_SECONDS * (2 ** (attempt - 1))
            time.sleep(delay)
    if last_error:
        raise last_error
    raise RuntimeError("Appel Open-Meteo interrompu sans réponse.")

def forecast_days_for_kickoff(kickoff: datetime, now: datetime) -> int:
    """Calcule la fenêtre minimale en jours, avec marge pour le fuseau du stade."""
    kickoff_utc = kickoff.astimezone(UTC)
    now_utc = now.astimezone(UTC)
    utc_day_distance = (kickoff_utc.date() - now_utc.date()).days
    # Open-Meteo démarre à 00:00 dans le fuseau du lieu. La marge de 2 jours
    # couvre le décalage de date entre UTC et le fuseau local (±1 jour).
    return max(1, min(16, utc_day_distance + 2))


def fetch_match_forecast(
    stadium: dict[str, Any], kickoff: datetime, now: datetime | None = None
) -> dict[str, Any]:
    request_now = (now or datetime.now(UTC)).astimezone(UTC)
    requested_forecast_days = forecast_days_for_kickoff(kickoff, request_now)
    params = {
        "latitude": stadium["latitude"],
        "longitude": stadium["longitude"],
        "hourly": ",".join(HOURLY_VARIABLES),
        "forecast_days": requested_forecast_days,
        "timezone": "auto",
        "timeformat": "unixtime",
        "temperature_unit": "celsius",
        "wind_speed_unit": "kmh",
        "precipitation_unit": "mm",
    }
    payload, request_attempts = _request_open_meteo(params)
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
        "request_attempts": request_attempts,
        "forecast_days_requested": requested_forecast_days,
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
    match_venues = load_match_venue_registry()
    report = {
        "provider": "Open-Meteo",
        "generated_at_utc": current.isoformat(),
        "status": "COMPLETE",
        "fixtures_considered": 0,
        "forecasts_saved": 0,
        "http_requests": 0,
        "http_retries": 0,
        "j7_created": 0,
        "j2_replaced": 0,
        "j1_replaced": 0,
        "intermediate_created": 0,
        "already_forecasted_skipped": 0,
        "archived_to_past": 0,
        "temporary_files_deleted": 0,
        "unverified_stadiums": 0,
        "unresolved_fixtures_skipped": 0,
        "unresolved_fixture_details": [],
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
            if fixture_has_unresolved_participant(match):
                report["unresolved_fixtures_skipped"] += 1
                report["unresolved_fixture_details"].append({
                    "match_id": match.get("provider_match_id"),
                    "home_team": match.get("home_team"),
                    "away_team": match.get("away_team"),
                    "reason": "playoff_placeholder_or_composite_participant; venue cannot be verified yet",
                })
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
            # J-2 et J-1 actualisent toujours. Entre J-7 et J-3, on ne
            # collecte que les matchs sans fichier météo pour éviter les appels inutiles.
            if stage not in {"J-2", "J-1"} and existing:
                report["already_forecasted_skipped"] += 1
                continue
            candidates.append((match, kickoff, stage, match_id))
    report["timings_seconds"]["identification"] = round(time.perf_counter() - phase, 3)
    report["fixtures_considered"] = len(candidates)

    phase = time.perf_counter()
    located: list[tuple[dict[str, Any], datetime, str, str, dict[str, Any]]] = []
    for match, kickoff, stage, match_id in candidates:
        try:
            # Le fichier est enveloppé dans {"matches": {...}} : récupérer la dérogation par ID.
            stadium = resolve_stadium(match, registry, match_venues.get("matches", {}).get(match_id))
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
        return item, fetch_match_forecast(stadium, kickoff, current)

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
                attempts = int(forecast.get("request_attempts", 1))
                report["http_requests"] += attempts
                report["http_retries"] += max(0, attempts - 1)
                if stage == "J-7":
                    report["j7_created"] += 1
                elif stage == "J-2":
                    report["j2_replaced"] += 1
                elif stage == "J-1":
                    report["j1_replaced"] += 1
                else:
                    report["intermediate_created"] += 1
            except (requests.RequestException, ValueError, KeyError) as exc:
                attempts = int(getattr(
                    exc, "request_attempts",
                    1 if isinstance(exc, (ValueError, KeyError)) else 0,
                ))
                report["http_requests"] += attempts
                report["http_retries"] += max(0, attempts - 1)
                report["errors"].append({
                    "match_id": match_id, "stage": stage, "status": "WEATHER_FETCH_FAILED",
                    "attempts": attempts or None, "error": str(exc),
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
    if report["status"] != "COMPLETE":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
