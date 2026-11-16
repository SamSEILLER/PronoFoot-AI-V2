"""Synchronisation incrémentale des résultats via l'endpoint PitchAPI par date."""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from .collector import extract_match_records, save_normalized_matches


def _read_records(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, list) or not all(isinstance(item, dict) for item in payload):
        raise ValueError(f"Fichier de matchs invalide : {path}")
    return payload


def _load_future_season_index(
    competition: dict[str, Any], future_root: Path, future_raw_root: Path
) -> dict[str, str]:
    """Map known fixture IDs to seasons before the upcoming snapshots are refreshed."""
    slug = str(competition["slug"])
    index: dict[str, str] = {}
    for item in _read_records(future_root / f"{slug}.json"):
        match_id, season = item.get("provider_match_id"), item.get("season")
        if match_id is not None and season:
            index[str(match_id)] = str(season)

    season_dir = future_raw_root / slug
    if season_dir.exists():
        for raw_path in sorted(season_dir.glob("*.json")):
            try:
                envelope = json.loads(raw_path.read_text(encoding="utf-8"))
                season = str(envelope.get("season") or raw_path.stem)
                records = extract_match_records(envelope.get("response"))
            except (OSError, ValueError, TypeError):
                continue
            for record in records:
                match_id = record.get("id")
                if match_id is not None:
                    index[str(match_id)] = season
    return index


def sync_played_matches_incrementally(
    client: Any,
    competitions: list[dict[str, Any]],
    seasons_by_slug: dict[str, list[str]],
    matches_root: Path = Path("data/processed/matches"),
    future_root: Path = Path("data/processed/matches_future"),
    future_raw_root: Path = Path("data/raw/pitchapi_future"),
    raw_root: Path = Path("data/raw/pitchapi_dates"),
    state_path: Path = Path("data/processed/pitchapi-incremental-state.json"),
    now: datetime | None = None,
    initial_lookback_days: int = 14,
    overlap_days: int = 7,
) -> dict[str, Any]:
    """Fetch only recent calendar days, merge by provider ID, and advance cursor last.

    The first run scans a bounded recent window. Later runs resume from the last
    successful date with an overlap to catch delayed final scores and reschedules.
    A failed date request never advances the cursor.
    """
    if initial_lookback_days < 1 or overlap_days < 0:
        raise ValueError("Les fenêtres de synchronisation sont invalides.")
    current = (now or datetime.now(UTC)).astimezone(UTC).date()
    state: dict[str, Any] = {}
    if state_path.exists():
        try:
            loaded = json.loads(state_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                state = loaded
        except (OSError, ValueError):
            state = {}

    last_successful = state.get("last_successful_date")
    try:
        last_date = date.fromisoformat(str(last_successful)) if last_successful else None
    except ValueError:
        last_date = None
    start = (
        max(date.min, last_date - timedelta(days=overlap_days))
        if last_date else current - timedelta(days=initial_lookback_days)
    )
    if start > current:
        start = current

    by_provider_id = {
        str(item["provider_id"]): item
        for item in competitions
        if item.get("mapping_status") == "matched" and item.get("provider_id")
    }
    if not by_provider_id:
        raise ValueError("Aucune compétition PitchAPI résolue pour la synchronisation incrémentale.")
    existing_by_competition: dict[str, dict[str, str]] = {}
    future_by_competition: dict[str, dict[str, str]] = {}
    latest_season_by_competition: dict[str, str] = {}
    for competition in by_provider_id.values():
        slug = str(competition["slug"])
        existing = _read_records(matches_root / f"{slug}.json")
        existing_by_competition[slug] = {
            str(item["provider_match_id"]): str(item["season"])
            for item in existing
            if item.get("provider_match_id") is not None and item.get("season")
        }
        future_by_competition[slug] = _load_future_season_index(
            competition, future_root, future_raw_root
        )
        seasons = seasons_by_slug.get(slug, [])
        if seasons:
            latest_season_by_competition[slug] = str(seasons[0])

    grouped: dict[tuple[str, str, date], list[dict[str, Any]]] = defaultdict(list)
    dates_scanned = 0
    api_matches_received = 0
    relevant_matches = 0
    unresolved_matches: list[str] = []
    season_assignment_fallbacks: list[str] = []
    date_payloads: list[tuple[date, dict[str, Any]]] = []

    day = start
    while day <= current:
        payload = client.get_matches_by_date(day.isoformat(), status="played")
        records = extract_match_records(payload)
        date_payloads.append((day, payload))
        dates_scanned += 1
        api_matches_received += len(records)
        for record in records:
            league = record.get("league")
            league = league if isinstance(league, dict) else {}
            competition = by_provider_id.get(str(league.get("id") or ""))
            if competition is None:
                continue
            relevant_matches += 1
            match_id = record.get("id")
            if match_id is None:
                unresolved_matches.append(f"{day.isoformat()}:match_id_missing")
                continue
            slug = str(competition["slug"])
            key = str(match_id)
            known_season = (
                existing_by_competition[slug].get(key)
                or future_by_competition[slug].get(key)
            )
            season = known_season or latest_season_by_competition.get(slug)
            if not known_season and season:
                season_assignment_fallbacks.append(f"{day.isoformat()}:{slug}:{key}:{season}")
            if not season:
                unresolved_matches.append(f"{day.isoformat()}:{slug}:{key}:season_missing")
                continue
            group_key = (slug, season, day)
            grouped[group_key].append(record)
        day += timedelta(days=1)

    if unresolved_matches:
        raise ValueError(
            "Résultats PitchAPI impossibles à rattacher à une saison : "
            + ", ".join(unresolved_matches[:10])
        )

    raw_root.mkdir(parents=True, exist_ok=True)
    for match_date, payload in date_payloads:
        (raw_root / f"{match_date.isoformat()}.json").write_text(
            json.dumps({
                "provider": "pitchapi",
                "endpoint": f"/v1/date/{match_date.isoformat()}",
                "collected_at_utc": datetime.now(UTC).isoformat(),
                "response": payload,
            }, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    new_matches = 0
    updated_matches = 0
    counted_new_ids: set[tuple[str, str]] = set()
    counted_updated_ids: set[tuple[str, str]] = set()
    for (slug, season, match_date), records in grouped.items():
        competition = next(item for item in by_provider_id.values() if item["slug"] == slug)
        existing_ids = set(existing_by_competition[slug])
        incoming_ids = {str(item["id"]) for item in records if item.get("id") is not None}
        counted_new_ids.update((slug, match_id) for match_id in incoming_ids - existing_ids)
        counted_updated_ids.update((slug, match_id) for match_id in incoming_ids & existing_ids)
        save_normalized_matches(
            records,
            competition,
            season,
            raw_root / f"{match_date.isoformat()}.json",
            output_root=matches_root,
            match_category="past",
        )
    new_matches = len(counted_new_ids)
    updated_matches = len(counted_updated_ids)

    # The cursor is committed only after every date has been fetched and merged.
    state_path.parent.mkdir(parents=True, exist_ok=True)
    next_state = {
        "schema_version": 1,
        "provider": "pitchapi",
        "last_successful_date": current.isoformat(),
        "previous_successful_date": last_successful.isoformat() if isinstance(last_successful, date) else last_successful,
        "updated_at_utc": datetime.now(UTC).isoformat(),
        "initial_lookback_days": initial_lookback_days,
        "overlap_days": overlap_days,
    }
    state_path.write_text(json.dumps(next_state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return {
        "mode": "date_endpoint_incremental",
        "start_date": start.isoformat(),
        "end_date": current.isoformat(),
        "dates_scanned": dates_scanned,
        "api_requests": dates_scanned,
        "api_matches_received": api_matches_received,
        "configured_competition_matches": relevant_matches,
        "new_matches": new_matches,
        "existing_matches_refreshed": updated_matches,
        "unresolved_matches": len(unresolved_matches),
        "season_assignment_fallback_count": len(season_assignment_fallbacks),
        "season_assignment_fallbacks": season_assignment_fallbacks,
        "last_successful_date": current.isoformat(),
        "state_file": str(state_path),
    }
