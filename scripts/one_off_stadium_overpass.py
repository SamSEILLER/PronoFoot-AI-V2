"""One-shot OSM lookup for missing stadium coordinates; remove after the data import."""
from __future__ import annotations

import json
import re
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

REGISTRY = Path("data/reference/stadiums.json")
CONFIG = Path("config/competitions.json")
REPORT = Path("data/processed/stadium_coordinates_import_report.json")
ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]
USER_AGENT = "PronoFoot-AI/1.0 (one-time stadium coordinate import; public GitHub project)"


def normalize(value: str) -> str:
    value = unicodedata.normalize("NFKD", value)
    value = "".join(char for char in value if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()


def country_for_team(team: dict[str, Any], countries: dict[str, str]) -> str | None:
    for slug in team.get("competitions", []):
        code = countries.get(slug)
        if code and code != "INT-2":
            return code
    return None


def build_query(names: list[str]) -> str:
    def quote_regex(value: str) -> str:
        # Escape only PCRE metacharacters; Overpass regex does not need escaped spaces.
        special = r".^$*+?{}[]\|()"
        return "".join("\\" + char if char in special else char for char in value)

    escaped = [quote_regex(name) for name in sorted(set(names), key=len, reverse=True)]
    pattern = "|".join("^" + name + "$" for name in escaped)
    return (
        "[out:json][timeout:60];\n"
        "(\n"
        f'  nwr["name"~"{pattern}",i]["leisure"="stadium"];\n'
        f'  nwr["name"~"{pattern}",i]["building"="stadium"];\n'
        f'  nwr["name"~"{pattern}",i]["sport"~"soccer|football",i];\n'
        ");\n"
        "out center tags;"
    )


def fetch_overpass(query: str) -> dict[str, Any]:
    last_error: Exception | None = None
    for endpoint in ENDPOINTS:
        try:
            response = requests.post(
                endpoint,
                data={"data": query},
                headers={"User-Agent": USER_AGENT},
                timeout=60,
            )
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict) or not isinstance(payload.get("elements"), list):
                raise ValueError("Réponse Overpass invalide.")
            return payload
        except (requests.RequestException, ValueError) as exc:
            last_error = exc
            time.sleep(2)
    raise RuntimeError(f"Impossible de récupérer les objets OSM : {last_error}")


def coordinates(element: dict[str, Any]) -> tuple[float, float] | None:
    lat = element.get("lat")
    lon = element.get("lon")
    if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)):
        center = element.get("center") or {}
        lat, lon = center.get("lat"), center.get("lon")
    if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)):
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return float(lat), float(lon)


def element_names(tags: dict[str, Any]) -> set[str]:
    values: set[str] = set()
    for key in ("name", "alt_name", "official_name", "old_name", "short_name"):
        raw = tags.get(key)
        if isinstance(raw, str):
            values.update(normalize(part) for part in re.split(r"[;|]", raw) if part.strip())
    return values


def country_matches(tags: dict[str, Any], expected: str | None) -> bool | None:
    if not expected:
        return None
    expected = expected.upper()
    code = str(tags.get("addr:country_code") or tags.get("ISO3166-1:alpha2") or "").upper()
    if code:
        # PitchAPI competition country codes use ENG/GER/ESP/ITA/FRA/BEL/POR/JPN/USA.
        aliases = {
            "ENG": {"GB", "GBR"}, "GER": {"DE", "DEU"}, "ESP": {"ES", "ESP"},
            "ITA": {"IT", "ITA"}, "FRA": {"FR", "FRA"}, "BEL": {"BE", "BEL"},
            "POR": {"PT", "PRT"}, "JPN": {"JP", "JPN"}, "USA": {"US", "USA"},
        }
        return code in aliases.get(expected, {expected})
    country = normalize(str(tags.get("addr:country") or ""))
    country_names = {
        "ENG": {"england", "united kingdom"}, "GER": {"germany"},
        "ESP": {"spain"}, "ITA": {"italy"}, "FRA": {"france"},
        "BEL": {"belgium"}, "POR": {"portugal"}, "JPN": {"japan"},
        "USA": {"united states", "united states of america"},
    }
    return country in country_names.get(expected, set()) if country else None


def run() -> dict[str, Any]:
    registry = json.loads(REGISTRY.read_text(encoding="utf-8"))
    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    countries = {
        item["slug"]: item.get("provider_country_code")
        for item in config.get("competitions", [])
        if item.get("slug")
    }
    teams = registry["teams"]
    missing = {
        team_id: team for team_id, team in teams.items()
        if not isinstance(team.get("stadium_coordinates"), dict)
        and isinstance(team.get("stadium_name"), str)
        and team["stadium_name"].strip()
    }
    query = build_query([team["stadium_name"] for team in missing.values()])
    payload = fetch_overpass(query)

    index: dict[str, list[dict[str, Any]]] = {}
    for element in payload["elements"]:
        tags = element.get("tags") or {}
        point = coordinates(element)
        if not point:
            continue
        for name in element_names(tags):
            index.setdefault(name, []).append({
                "lat": point[0],
                "lon": point[1],
                "type": element.get("type"),
                "id": element.get("id"),
                "tags": tags,
            })

    updated: list[dict[str, Any]] = []
    ambiguous: list[dict[str, Any]] = []
    not_found: list[str] = []
    for team_id, team in missing.items():
        key = normalize(team["stadium_name"])
        candidates = index.get(key, [])
        # Deduplicate node/way/relation representations of the same physical point.
        unique: dict[tuple[float, float], dict[str, Any]] = {}
        for candidate in candidates:
            unique[(round(candidate["lat"], 5), round(candidate["lon"], 5))] = candidate
        candidates = list(unique.values())
        expected_country = country_for_team(team, countries)
        if expected_country and len(candidates) > 1:
            matched = [
                candidate for candidate in candidates
                if country_matches(candidate["tags"], expected_country) is True
            ]
            if matched:
                candidates = matched
        if len(candidates) == 1:
            candidate = candidates[0]
            tags = candidate["tags"]
            team["stadium_coordinates"] = {
                "latitude": candidate["lat"],
                "longitude": candidate["lon"],
            }
            team["city"] = (
                tags.get("addr:city") or tags.get("addr:town")
                or tags.get("addr:village") or tags.get("addr:municipality")
                or team.get("city")
            )
            team["location_status"] = "stadium_coordinates_verified_openstreetmap"
            team["location_source"] = {
                "provider": "OpenStreetMap",
                "object_type": candidate["type"],
                "object_id": candidate["id"],
                "url": f"https://www.openstreetmap.org/{candidate['type']}/{candidate['id']}",
                "license": "ODbL 1.0",
                "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
            }
            updated.append({
                "team": team.get("team_name", team_id),
                "stadium": team["stadium_name"],
                "latitude": candidate["lat"],
                "longitude": candidate["lon"],
                "osm_url": team["location_source"]["url"],
            })
        elif candidates:
            ambiguous.append({
                "team": team.get("team_name", team_id),
                "stadium": team["stadium_name"],
                "candidates": [
                    {
                        "latitude": item["lat"], "longitude": item["lon"],
                        "type": item["type"], "id": item["id"],
                        "country": item["tags"].get("addr:country"),
                        "city": item["tags"].get("addr:city") or item["tags"].get("addr:town"),
                    }
                    for item in candidates[:10]
                ],
            })
        else:
            not_found.append(team.get("team_name", team_id))

    registry["provider"] = "Static project registry"
    registry["generated_at_utc"] = datetime.now(timezone.utc).isoformat()
    REGISTRY.write_text(json.dumps(registry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    report = {
        "provider": "OpenStreetMap Overpass API",
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "teams_total": len(teams),
        "teams_already_had_stadium_coordinates": len(teams) - len(missing),
        "teams_checked": len(missing),
        "teams_updated": len(updated),
        "ambiguous": len(ambiguous),
        "not_found": len(not_found),
        "updated": updated,
        "ambiguous_details": ambiguous,
        "not_found_teams": not_found,
        "policy": "Only exact stadium-name matches were accepted; ambiguous and missing results remain null.",
        "license": "OpenStreetMap data © OpenStreetMap contributors, ODbL 1.0.",
    }
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        key: report[key] for key in (
            "teams_total", "teams_already_had_stadium_coordinates",
            "teams_checked", "teams_updated", "ambiguous", "not_found",
        )
    }, ensure_ascii=False, indent=2))
    return report


if __name__ == "__main__":
    run()
