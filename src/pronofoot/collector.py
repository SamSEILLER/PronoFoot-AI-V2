"""Fonctions de persistance de collecte.

La résolution des IDs fournisseur, du catalogue et des routes reste à finaliser
après vérification du contrat Pitch API actuel. Aucune requête n'est lancée ici.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .normalizer import normalize_matches


def select_latest_seasons(available_seasons: list[dict[str, Any]], limit: int = 3) -> list[dict[str, Any]]:
    """Retourne au plus N saisons du catalogue, triées par date/année décroissante."""
    def sort_key(item: dict[str, Any]) -> str:
        return str(item.get("start_date") or item.get("year") or item.get("season") or "")
    return sorted(available_seasons, key=sort_key, reverse=True)[:limit]


def extract_match_records(payload: Any) -> list[dict[str, Any]]:
    """Extrait une liste de matchs depuis les enveloppes courantes les plus simples.

    À adapter au schéma officiel Pitch API si le catalogue ou l'endpoint utilise
    une autre enveloppe. Les payloads originaux sont toujours archivés intacts.
    """
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        for key in ("matches", "data", "results"):
            value = payload.get(key)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]
    raise ValueError("Format de réponse historique non reconnu ; payload conservé pour diagnostic.")


def save_season_payload(
    payload: Any,
    competition: dict[str, Any],
    season: str | int,
    raw_root: Path = Path("data/raw/pitchapi"),
) -> Path:
    slug = str(competition["slug"])
    destination = raw_root / slug / f"{season}.json"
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
        existing = json.loads(destination.read_text(encoding="utf-8"))
    normalized = normalize_matches(records, competition, season, str(raw_file))
    by_id = {str(item.get("provider_match_id")): item for item in existing}
    for item in normalized:
        key = item.get("provider_match_id")
        if key is None:
            existing.append(item)
        else:
            by_id[str(key)] = item
    merged = list(by_id.values()) if by_id else existing
    destination.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
    return destination
