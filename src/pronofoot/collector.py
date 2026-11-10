"""Sélection, normalisation et persistance des matchs PitchAPI."""
from __future__ import annotations

import json
import re
import unicodedata
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .normalizer import normalize_matches


def _catalogue_name(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value)
    normalized = "".join(char for char in normalized if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]+", " ", normalized.casefold()).strip()


def resolve_competition_catalogue(configured_competitions: list[dict[str, Any]], catalogue_payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Valide les IDs configurés ; le repli nom/alias est filtré par pays."""
    data = catalogue_payload.get("data")
    leagues = data.get("leagues") if isinstance(data, dict) else None
    if not isinstance(leagues, list):
        raise ValueError("Catalogue PitchAPI invalide : data.leagues est absent.")
    if not all(isinstance(league, dict) for league in leagues):
        raise ValueError("Catalogue PitchAPI invalide : une entrée n'est pas un objet.")

    resolved: list[dict[str, Any]] = []
    for competition in configured_competitions:
        names = [competition.get("name", ""), *competition.get("aliases", [])]
        accepted = {_catalogue_name(name) for name in names if isinstance(name, str) and name}
        expected_country = competition.get("provider_country_code")
        configured_id = competition.get("provider_id")

        if configured_id:
            matches = [league for league in leagues if league.get("id") == configured_id]
            if not matches:
                status, league = "provider_id_not_found", None
            elif len(matches) > 1:
                status, league = "ambiguous_provider_id", None
            else:
                league = matches[0]
                actual_country = league.get("country_code")
                actual_name = _catalogue_name(str(league.get("name") or ""))
                if expected_country and actual_country != expected_country:
                    status, league = "provider_country_mismatch", None
                elif accepted and actual_name not in accepted:
                    status, league = "provider_name_mismatch", None
                elif not league.get("id"):
                    status, league = "missing_provider_id", None
                else:
                    status = "matched"
        else:
            # Le catalogue PitchAPI peut exposer un nom officiel différent
            # du libellé commercial configuré. Pour éviter un faux match,
            # conserver le matching exact, mais tracer les candidats du pays
            # dans le rapport lorsque le nom/alias exact échoue.
            country_candidates = [
                league for league in leagues
                if isinstance(league.get("name"), str)
                and (not expected_country or league.get("country_code") == expected_country)
            ]
            matches = [
                league for league in country_candidates
                if _catalogue_name(league["name"]) in accepted
            ]
            if len(matches) == 1 and matches[0].get("id"):
                league, status = matches[0], "matched"
            else:
                league = None
                status = "not_found" if not matches else "missing_provider_id" if len(matches) == 1 else "ambiguous"

        if league is not None:
            resolved.append({
                **competition,
                "provider_id": league.get("id"),
                "provider_name": league.get("name"),
                "provider_country_code": league.get("country_code"),
                "available_seasons": league.get("seasons", []),
                "mapping_status": status,
            })
        else:
            resolved.append({
                **competition, "provider_id": None, "provider_name": None,
                "available_seasons": [], "mapping_status": status,
                "catalogue_candidates": [
                    {"id": league.get("id"), "name": league.get("name"),
                     "country_code": league.get("country_code"),
                     "seasons": league.get("seasons", [])}
                    for league in (
                        country_candidates if not configured_id and 'country_candidates' in locals() else []
                    )
                ],
            })
    return resolved


def _season_sort_key(item: str | int | dict[str, Any]) -> tuple[int, str]:
    if isinstance(item, dict):
        value = item.get("start_date") or item.get("year") or item.get("season") or ""
    else:
        value = item
    text = str(value)
    match = re.search(r"(19|20)\d{2}", text)
    return (int(match.group(0)) if match else -1, text)


def select_latest_seasons(available_seasons: list[str | int | dict[str, Any]], limit: int = 3) -> list[str | int | dict[str, Any]]:
    """Sélectionne les saisons les plus récentes."""
    if limit < 1:
        raise ValueError("limit doit être supérieur ou égal à 1.")
    return sorted(available_seasons, key=_season_sort_key, reverse=True)[:limit]


def extract_match_records(payload: Any) -> list[dict[str, Any]]:
    """Extrait data.matches sans filtrage silencieux."""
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
    raise ValueError("Format de réponse PitchAPI non reconnu.")


def _safe_season_filename(season: str | int) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", str(season)).strip("-")


def save_season_payload(payload: Any, competition: dict[str, Any], season: str | int, raw_root: Path = Path("data/raw/pitchapi")) -> Path:
    destination = raw_root / str(competition["slug"]) / f"{_safe_season_filename(season)}.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    document = {
        "provider": "pitchapi", "competition": competition, "season": str(season),
        "collected_at": datetime.now(timezone.utc).isoformat(), "response": payload,
    }
    destination.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
    return destination


def merge_normalized_records(existing: list[dict[str, Any]], incoming: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Déduplique par ID fournisseur ; les entrées sans ID restent traçables."""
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


def _load_match_file(destination: Path) -> list[dict[str, Any]]:
    if not destination.exists():
        return []
    loaded = json.loads(destination.read_text(encoding="utf-8"))
    if not isinstance(loaded, list) or not all(isinstance(item, dict) for item in loaded):
        raise ValueError(f"Fichier normalisé invalide : {destination}")
    return loaded


def _write_match_file(destination: Path, matches: list[dict[str, Any]]) -> Path:
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(matches, ensure_ascii=False, indent=2), encoding="utf-8")
    return destination


def save_normalized_matches(
    records: list[dict[str, Any]], competition: dict[str, Any], season: str | int,
    raw_file: Path, output_root: Path = Path("data/processed/matches"),
    match_category: str = "past",
) -> Path:
    destination = output_root / f"{competition['slug']}.json"
    existing = _load_match_file(destination)
    # Migration douce des historiques déjà versionnés : ils sont tous classés "past".
    for item in existing:
        item["match_category"] = "past"
    normalized = normalize_matches(records, competition, season, str(raw_file), match_category=match_category)
    return _write_match_file(destination, merge_normalized_records(existing, normalized))


def _kickoff_date_utc(value: Any) -> date | None:
    """Retourne la date UTC d'un kickoff ISO-8601 ; None si absent/invalide."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).date()


def sync_future_matches(
    records: list[dict[str, Any]], competition: dict[str, Any], season: str | int,
    raw_file: Path, played_match_ids: set[str],
    output_root: Path = Path("data/processed/matches_future"),
    collection_date: date | None = None,
) -> tuple[Path, int]:
    """Synchronise les futurs dans la fenêtre UTC du jour de collecte à J+13 inclus.

    Les payloads bruts restent complets pour la traçabilité. Les enregistrements
    sans kickoff exploitable ou hors fenêtre ne sont pas publiés comme futurs.
    """
    destination = output_root / f"{competition['slug']}.json"
    existing = _load_match_file(destination)
    for item in existing:
        item["match_category"] = "future"
    incoming = normalize_matches(records, competition, season, str(raw_file), match_category="future")
    merged = merge_normalized_records(existing, incoming)
    reference_date = collection_date or datetime.now(timezone.utc).date()
    end_date = reference_date + timedelta(days=13)
    remaining = [
        item for item in merged
        if (
            (item.get("provider_match_id") is None
             or str(item.get("provider_match_id")) not in played_match_ids)
            and (kickoff_date := _kickoff_date_utc(item.get("kickoff_utc"))) is not None
            and reference_date <= kickoff_date <= end_date
        )
    ]
    moved = len(merged) - len(remaining)
    return _write_match_file(destination, remaining), moved
