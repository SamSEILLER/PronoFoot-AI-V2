"""Audit manuel du catalogue PitchAPI, sans lancer de collecte de matchs."""
from __future__ import annotations

import json
import re
import unicodedata
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from .collector import resolve_competition_catalogue
from .pitchapi import PitchAPIClient


def normalize_name(value: str) -> str:
    value = unicodedata.normalize("NFKD", value)
    value = "".join(char for char in value if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()


def build_catalogue_audit(
    configured_competitions: list[dict[str, Any]],
    catalogue_payload: dict[str, Any],
) -> dict[str, Any]:
    data = catalogue_payload.get("data")
    leagues = data.get("leagues") if isinstance(data, dict) else None
    if not isinstance(leagues, list) or not all(isinstance(item, dict) for item in leagues):
        raise ValueError("Catalogue PitchAPI invalide : data.leagues doit être une liste d'objets.")

    catalogue = [
        {
            "id": league.get("id"),
            "name": league.get("name"),
            "country_code": league.get("country_code"),
            "seasons": league.get("seasons", []),
        }
        for league in leagues
    ]

    resolved = resolve_competition_catalogue(configured_competitions, catalogue_payload)
    mappings = []
    for configured, item in zip(configured_competitions, resolved):
        mappings.append({
            "configured_name": item.get("name"),
            "configured_provider_id": configured.get("provider_id"),
            "mapping_status": item.get("mapping_status"),
            "resolved_provider_id": item.get("provider_id"),
            "resolved_provider_name": item.get("provider_name"),
            "resolved_country_code": item.get("provider_country_code"),
            "available_seasons": item.get("available_seasons", []),
        })

    suggestions = []
    for competition in configured_competitions:
        local_names = [competition.get("name", ""), *competition.get("aliases", [])]
        normalized_local = [normalize_name(str(name)) for name in local_names if name]
        scored = []
        for league in catalogue:
            provider_name = str(league.get("name") or "")
            score = max(
                (
                    SequenceMatcher(None, local_name, normalize_name(provider_name)).ratio()
                    for local_name in normalized_local
                ),
                default=0.0,
            )
            scored.append({**league, "name_similarity": round(score * 100, 1)})
        scored.sort(key=lambda item: (-item["name_similarity"], str(item.get("name") or "")))
        suggestions.append({
            "configured_name": competition.get("name"),
            "configured_country": competition.get("country"),
            "configured_slug": competition.get("slug"),
            "configured_provider_id": competition.get("provider_id"),
            "configured_provider_country_code": competition.get("provider_country_code"),
            "candidates": scored[:5],
        })

    matched_count = sum(item["mapping_status"] == "matched" for item in mappings)
    return {
        "provider": "pitchapi",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "catalogue_count": len(catalogue),
        "configured_competitions_count": len(configured_competitions),
        "matched_competitions_count": matched_count,
        "mappings": mappings,
        "catalogue": catalogue,
        "suggestions": suggestions,
        "warning": (
            "Les suggestions de similarité sont indicatives. Les correspondances validées "
            "utilisent l'ID configuré et contrôlent le nom ainsi que country_code."
        ),
    }


def run_catalogue_audit(
    config_path: Path = Path("config/competitions.json"),
    raw_path: Path = Path("data/raw/pitchapi/league_catalogue.json"),
    report_path: Path = Path("data/processed/league_catalogue_audit.json"),
) -> dict[str, Any]:
    config = json.loads(config_path.read_text(encoding="utf-8"))
    competitions = config.get("competitions")
    if not isinstance(competitions, list):
        raise ValueError("config/competitions.json doit contenir une liste competitions.")

    payload = PitchAPIClient().list_leagues()
    audit = build_catalogue_audit(competitions, payload)

    raw_path.parent.mkdir(parents=True, exist_ok=True)
    raw_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")

    print(json.dumps({
        "catalogue_count": audit["catalogue_count"],
        "configured_competitions_count": audit["configured_competitions_count"],
        "matched_competitions_count": audit["matched_competitions_count"],
        "raw_catalogue": str(raw_path),
        "audit_report": str(report_path),
    }, ensure_ascii=False, indent=2))
    return audit


if __name__ == "__main__":
    run_catalogue_audit()
