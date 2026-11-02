"""Fonctions de sélection et de persistance des historiques PitchAPI.

Aucune collecte automatique n'est lancée par ce module.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .normalizer import normalize_matches


def _season_sort_key(item: str | int | dict[str, Any]) -> tuple[int, str]:
    if isinstance(item, dict):
        value = item.get("start_date") or item.get("year") or item.get("season") or ""
    else:
        value = item
    text = str(value)
    match = re.search(r"(19|20)\d{2}", text)
    year = int(match.group(0)) if match else -1
    return year, text


def select_latest_seasons(
    available_seasons: list[str | int | dict[str, Any]],
    limit: int = 3,
) -> list[str | int | dict[str, Any]]:
    """Sélectionne les saisons les plus récentes, y compris le format '2025/2026'."""
    if limit < 1:
        raise ValueError("limit doit être supérieur ou égal à 1.")
    return sorted(available_seasons, key=_season_sort_key, reverse=True)[:limit]


def extract_match_records(payload: Any) -> list[dict[str, Any]]:
    """Extrait data.matches selon l'enveloppe officielle PitchAPI, sans filtrage silencieux."""
    if isinstance(payload, dict):
        data = payload.get("data", payload)
        if isinstance(data, dict):
            records = data.get("matches")
            if isinstance(records, list):
                if not all(isinstance(item, dict) for item in records):
                    raise ValueError("La liste data.matches contient des éléments non objets.")
                return records
        if isinstance(data, list):
            if not all(isinstance(item, dict) for item in data):
                raise ValueError("La liste data contient des éléments non objets.")
            return data
    elif isinstance(payload, list):
        if not all(isinstance(item, dict) for item in payload):
            raise ValueError("La liste de matchs contient des éléments non objets.")
        return payload
    raise ValueError("Format de réponse historique PitchAPI non reconnu.")


def _safe_season_filename(season: str | int) -> str:
    # Les saisons européennes contiennent '/', qui ne doit pas devenir un séparateur de dossier.
    return re.sub(r"[^A-Za-z0-9._-]+", "-", str(season)).strip("-")


def save_season_payload(
    payload: Any,
    competition: dict[str, Any],
    season: str | int,
    raw_root: Path = Path("data/raw/pitchapi"),
) -> Path:
    slug = str(competition["slug"])
    destination = raw_root / slug / f"{_safe_season_filename(season)}.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    document = {
        "provider": "pitchapi",
        "competition": competition,
        "season": str(season),
        "collected_at": datetime.now(timezone.utc).isoformat(),
        "response": payload,
    }
    destination.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
    return destination


def merge_normalized_records(
    existing: list[dict[str, Any]],
    incoming: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Déduplique par ID fournisseur sans perdre les matchs dépourvus d'ID."""
    merged: list[dict[str, Any]] = []
    positions: dict[str, int] = {}

    for item in [*existing, *incoming]:
        match_id = item.get("provider_match_id")
        if match_id is None:
            merged.append(item)
            continue
        key = str(match_id)
        if key in positions:
            merged[positions[key]] = item
        else:
            positions[key] = len(merged)
            merged.append(item)
    return merged


def save_normalized_matches(
    records: list[dict[str, Any]],
    competition: dict[str, Any],
    season: str | int,
    raw_file: Path,
    output_root: Path = Path("data/processed/matches"),
) -> Path:
    output_root.mkdir(parents=True, exist_ok=True)
    destination = output_root / f"{competition['slug']}.json"
    existing: list[dict[str, Any]] = []
    if destination.exists():
        loaded = json.loads(destination.read_text(encoding="utf-8"))
        if not isinstance(loaded, list) or not all(isinstance(item, dict) for item in loaded):
            raise ValueError(f"Fichier normalisé invalide : {destination}")
        existing = loaded

    normalized = normalize_matches(records, competition, season, str(raw_file))
    merged = merge_normalized_records(existing, normalized)
    destination.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
    return destination
