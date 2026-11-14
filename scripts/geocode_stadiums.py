"""Enrichit progressivement le référentiel des stades via OpenStreetMap Nominatim.

Usage: python scripts/geocode_stadiums.py --offset 0 --limit 30
Respecte la politique Nominatim : une requête au maximum par seconde.
Les coordonnées déjà renseignées ne sont jamais écrasées.
"""
from __future__ import annotations

import argparse
import json
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import requests

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / "data/reference/stadiums.json"
ENDPOINT = "https://nominatim.openstreetmap.org/search"
USER_AGENT = "PronoFoot-AI/1.0 (stadium registry; https://github.com/SamSEILLER/PronoFoot-AI-V2)"
TIMEOUT = 20
DELAY_SECONDS = 1.1


def valid_coordinates(value: Any) -> bool:
    if not isinstance(value, dict):
        return False
    try:
        lat, lon = float(value["latitude"]), float(value["longitude"])
    except (KeyError, TypeError, ValueError):
        return False
    return -90 <= lat <= 90 and -180 <= lon <= 180 and not (lat == 0 and lon == 0)


def nominatim_search(query: str, session: requests.Session) -> list[dict[str, Any]]:
    response = session.get(
        ENDPOINT,
        params={"q": query, "format": "jsonv2", "addressdetails": 1, "limit": 5},
        headers={"User-Agent": USER_AGENT},
        timeout=TIMEOUT,
    )
    response.raise_for_status()
    payload = response.json()
    return payload if isinstance(payload, list) else []


def coordinates(item: dict[str, Any]) -> dict[str, float] | None:
    try:
        lat, lon = float(item["lat"]), float(item["lon"])
    except (KeyError, TypeError, ValueError):
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
        return None
    return {"latitude": round(lat, 6), "longitude": round(lon, 6)}


def find_stadium(results: list[dict[str, Any]]) -> dict[str, Any] | None:
    for item in results:
        if (item.get("category") or item.get("class")) == "leisure" and item.get("type") == "stadium":
            coords = coordinates(item)
            if coords:
                return {"item": item, "coordinates": coords}
    return None


def find_city(results: list[dict[str, Any]]) -> dict[str, Any] | None:
    city_types = {"city", "town", "village", "municipality"}
    for item in results:
        if (item.get("category") or item.get("class")) == "place" and item.get("type") in city_types:
            coords = coordinates(item)
            if coords:
                return {"item": item, "coordinates": coords}
    return None


def enrich(offset: int, limit: int) -> dict[str, Any]:
    payload = json.loads(REGISTRY.read_text(encoding="utf-8"))
    teams = list(payload.get("teams", {}).values())
    batch = teams[offset : offset + limit]
    session = requests.Session()
    updated_stadiums = updated_cities = unresolved = skipped = 0
    errors: list[dict[str, str]] = []

    for entry in batch:
        if valid_coordinates(entry.get("stadium_coordinates")) or valid_coordinates(entry.get("city_coordinates")):
            skipped += 1
            continue

        name = str(entry.get("team_name") or "").strip()
        if not name:
            unresolved += 1
            continue

        try:
            stadium = find_stadium(nominatim_search(f"{name} football stadium", session))
            time.sleep(DELAY_SECONDS)
            if stadium:
                item = stadium["item"]
                entry["stadium_name"] = item.get("name") or item.get("namedetails", {}).get("name") or entry.get("stadium_name")
                entry["stadium_coordinates"] = stadium["coordinates"]
                entry["location_status"] = "stadium_verified_osm"
                entry["location_source"] = {
                    "provider": "OpenStreetMap Nominatim",
                    "url": item.get("osm_id") and f"https://www.openstreetmap.org/{item.get('osm_type', 'way')}/{item['osm_id']}",
                    "retrieved_at_utc": datetime.now(UTC).isoformat(),
                }
                updated_stadiums += 1
                continue

            city = find_city(nominatim_search(name, session))
            time.sleep(DELAY_SECONDS)
            if city:
                item = city["item"]
                address = item.get("address", {})
                entry["city"] = (address.get("city") or address.get("town") or address.get("village") or item.get("name"))
                entry["city_coordinates"] = city["coordinates"]
                entry["location_status"] = "city_verified_osm"
                entry["location_source"] = {
                    "provider": "OpenStreetMap Nominatim",
                    "url": item.get("osm_id") and f"https://www.openstreetmap.org/{item.get('osm_type', 'way')}/{item['osm_id']}",
                    "retrieved_at_utc": datetime.now(UTC).isoformat(),
                }
                updated_cities += 1
            else:
                unresolved += 1
        except (requests.RequestException, ValueError, KeyError) as exc:
            errors.append({"team": name, "error": str(exc)})
            unresolved += 1

    payload["generated_at_utc"] = datetime.now(UTC).isoformat()
    payload["geocoding"] = {
        "provider": "OpenStreetMap Nominatim",
        "batch_offset": offset,
        "batch_limit": limit,
        "updated_stadiums": updated_stadiums,
        "updated_cities": updated_cities,
        "unresolved": unresolved,
        "skipped_already_located": skipped,
        "errors": errors,
    }
    REGISTRY.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return payload["geocoding"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--limit", type=int, default=30)
    args = parser.parse_args()
    if args.offset < 0 or args.limit < 1 or args.limit > 50:
        parser.error("offset doit être >= 0 et limit compris entre 1 et 50.")
    print(json.dumps(enrich(args.offset, args.limit), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
