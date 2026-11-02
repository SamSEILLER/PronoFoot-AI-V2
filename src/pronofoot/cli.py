"""Point d'entrée de la collecte historique PitchAPI."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .collector import (
    extract_match_records,
    resolve_competition_catalogue,
    save_normalized_matches,
    save_season_payload,
    select_latest_seasons,
)
from .pitchapi import PitchAPIClient


def _season_value(item: Any) -> str:
    if isinstance(item, dict):
        value = item.get("season") or item.get("year") or item.get("name") or item.get("start_date")
        if value is None:
            raise ValueError(f"Format de saison non reconnu : {item!r}")
        return str(value)
    return str(item)


def run_historical_collection(
    config_path: Path = Path("config/competitions.json"),
    raw_root: Path = Path("data/raw/pitchapi"),
    processed_root: Path = Path("data/processed/matches"),
) -> dict[str, Any]:
    """Collecte les saisons historiques configurées ; aucune donnée future n'est demandée."""
    config = json.loads(config_path.read_text(encoding="utf-8"))
    competitions = config.get("competitions")
    if not isinstance(competitions, list) or not competitions:
        raise ValueError("Aucune compétition configurée.")

    client = PitchAPIClient()
    catalogue = client.list_leagues()
    resolved = resolve_competition_catalogue(competitions, catalogue)
    seasons_setting = config.get("seasons_per_competition", "all")
    limit = None if seasons_setting == "all" else int(seasons_setting)

    report: dict[str, Any] = {
        "provider": "pitchapi",
        "mode": "historical_only",
        "seasons_limit": limit,
        "seasons_policy": "all_available" if limit is None else "latest_limited",
        "competitions": [],
    }

    for competition in resolved:
        item_report = {
            "name": competition.get("name"),
            "slug": competition.get("slug"),
            "mapping_status": competition.get("mapping_status"),
            "seasons": [],
        }
        report["competitions"].append(item_report)

        if competition.get("mapping_status") != "matched" or not competition.get("provider_id"):
            item_report["status"] = "skipped_unresolved_competition"
            continue

        available = competition.get("available_seasons", [])
        seasons = select_latest_seasons(available, len(available) or 1) if limit is None else select_latest_seasons(available, limit)
        if not seasons:
            item_report["status"] = "skipped_no_season"
            continue

        for season_item in seasons:
            season = _season_value(season_item)
            payload = client.get_league_matches(
                str(competition["provider_id"]), season=season, status="played"
            )
            raw_file = save_season_payload(payload, competition, season, raw_root=raw_root)
            records = extract_match_records(payload)
            normalized_file = save_normalized_matches(
                records, competition, season, raw_file, output_root=processed_root
            )
            item_report["seasons"].append({
                "season": season,
                "matches": len(records),
                "raw_file": str(raw_file),
                "normalized_file": str(normalized_file),
            })
        item_report["status"] = "collected"

    summary_path = processed_root.parent / "collection_report.json"
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main() -> None:
    report = run_historical_collection()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    unresolved = [
        item for item in report["competitions"]
        if item.get("status") != "collected"
    ]
    if unresolved:
        raise SystemExit(
            f"Collecte terminée avec {len(unresolved)} compétition(s) non collectée(s). "
            "Consulter collection_report.json."
        )


if __name__ == "__main__":
    main()
