"""Reconstruction complète des matchs joués de la saison active via PitchAPI.

Cette commande remplace uniquement la saison active de chaque compétition configurée.
Les saisons antérieures et les autres compétitions restent inchangées.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4
from typing import Any

from .collector import (
    extract_match_records,
    resolve_competition_catalogue,
    save_season_payload,
    select_latest_seasons,
)
from .normalizer import normalize_matches
from .pitchapi import PitchAPIClient


def _read_match_file(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, list) or not all(isinstance(row, dict) for row in payload):
        raise ValueError(f"Historique normalisé invalide : {path}")
    return payload


def _atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def rebuild_current_season(
    config_path: Path = Path("config/competitions.json"),
    raw_root: Path = Path("data/raw/pitchapi"),
    processed_root: Path = Path("data/processed/matches"),
    report_path: Path = Path("data/processed/current-season-rebuild-report.json"),
    client: Any | None = None,
) -> dict[str, Any]:
    """Télécharge puis remplace exclusivement la saison la plus récente exposée par PitchAPI."""
    config = json.loads(config_path.read_text(encoding="utf-8"))
    configured = config.get("competitions")
    if not isinstance(configured, list) or not configured:
        raise ValueError("Aucune compétition configurée.")

    rebuild_id = uuid4().hex
    rebuilt_at_utc = datetime.now(UTC).isoformat()
    api = client or PitchAPIClient()
    resolved = resolve_competition_catalogue(configured, api.list_leagues())
    prepared: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []

    for competition in resolved:
        slug = str(competition.get("slug") or "")
        if competition.get("mapping_status") != "matched" or not competition.get("provider_id"):
            raise ValueError(
                f"Compétition non résolue ({slug}): {competition.get('mapping_status')}"
            )
        available = competition.get("available_seasons") or []
        if not available:
            raise ValueError(f"Aucune saison PitchAPI disponible pour {slug}.")
        selected = select_latest_seasons(available, 1)
        season_item = selected[0]
        if isinstance(season_item, dict):
            season_value = (
                season_item.get("season") or season_item.get("year")
                or season_item.get("name") or season_item.get("start_date")
            )
            if season_value is None:
                raise ValueError(f"Saison active illisible pour {slug}: {season_item!r}")
            season = str(season_value)
        else:
            season = str(season_item)

        payload = api.get_league_matches(
            str(competition["provider_id"]), season=season, status="played"
        )
        records = extract_match_records(payload)
        if not records:
            raise ValueError(
                f"PitchAPI a retourné zéro match joué pour {slug}/{season}; "
                "aucune donnée existante ne sera remplacée."
            )
        ids = [str(row.get("id")) for row in records if row.get("id") is not None]
        if len(ids) != len(records):
            raise ValueError(f"Identifiant fournisseur absent dans {slug}/{season}.")
        if len(ids) != len(set(ids)):
            raise ValueError(f"Identifiants fournisseur dupliqués dans {slug}/{season}.")

        prepared.append({
            "competition": competition,
            "season": season,
            "payload": payload,
            "records": records,
        })

    # Aucun fichier normalisé n'est touché avant la réussite de tous les appels API.
    results: list[dict[str, Any]] = []
    for item in prepared:
        competition = item["competition"]
        slug = str(competition["slug"])
        season = item["season"]
        raw_file = save_season_payload(
            item["payload"], competition, season, raw_root=raw_root
        )
        destination = processed_root / f"{slug}.json"
        existing = _read_match_file(destination)
        preserved = [
            row for row in existing if str(row.get("season") or "") != season
        ]
        rebuilt = normalize_matches(
            item["records"], competition, season, str(raw_file), match_category="past"
        )
        for row in rebuilt:
            row["rebuild_id"] = rebuild_id
            row["rebuilt_at_utc"] = rebuilt_at_utc
        _atomic_write_json(destination, [*preserved, *rebuilt])
        results.append({
            "competition": competition.get("name"),
            "slug": slug,
            "season": season,
            "matches_downloaded": len(item["records"]),
            "matches_preserved_other_seasons": len(preserved),
            "normalized_file": str(destination),
            "raw_file": str(raw_file),
        })

    report = {
        "provider": "pitchapi",
        "rebuild_id": rebuild_id,
        "rebuilt_at_utc": rebuilt_at_utc,
        "mode": "full_rebuild_active_season_only",
        "status": "COMPLETE",
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "selection_rule": "latest_season_returned_by_pitchapi_catalogue_per_competition",
        "competitions_total": len(results),
        "matches_downloaded": sum(row["matches_downloaded"] for row in results),
        "competitions": results,
        "skipped": skipped,
        "preservation": "all records from seasons other than the selected active season are retained",
    }
    _atomic_write_json(report_path, report)
    return report


def main() -> None:
    report = rebuild_current_season()
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
