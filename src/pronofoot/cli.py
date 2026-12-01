"""Point d'entrée de synchronisation quotidienne des matchs PitchAPI."""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from .collector import (
    extract_match_records,
    resolve_competition_catalogue,
    save_normalized_matches,
    save_season_payload,
    select_latest_seasons,
    sync_future_matches,
)
from .pitchapi import PitchAPIClient
from .match_history import build_match_history
from .match_analytics import collect_recent_match_analytics, write_match_analytics_partitions
from .incremental import sync_played_matches_incrementally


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
    future_raw_root: Path = Path("data/raw/pitchapi_future"),
    future_processed_root: Path = Path("data/processed/matches_future"),
    incremental_raw_root: Path = Path("data/raw/pitchapi_dates"),
    incremental_state_path: Path = Path("data/processed/pitchapi-incremental-state.json"),
) -> dict[str, Any]:
    """Collecte les matchs joués et, si activé, les matchs à venir."""
    config = json.loads(config_path.read_text(encoding="utf-8"))
    competitions = config.get("competitions")
    if not isinstance(competitions, list) or not competitions:
        raise ValueError("Aucune compétition configurée.")
    match_futur = config.get("match_futur", False)
    if not isinstance(match_futur, bool):
        raise ValueError("Le paramètre match_futur doit être un booléen.")

    client = PitchAPIClient()
    resolved = resolve_competition_catalogue(competitions, client.list_leagues())
    seasons_setting = config.get("seasons_per_competition", "all")
    limit = None if seasons_setting == "all" else int(seasons_setting)

    collection_date_utc = datetime.now(UTC).date()
    report: dict[str, Any] = {
        "provider": "pitchapi",
        "future_window": {
            "timezone": "UTC",
            "start_date": collection_date_utc.isoformat(),
            "end_date_inclusive": (collection_date_utc + timedelta(days=13)).isoformat(),
        },
        "mode": "daily_match_sync",
        "started_at_utc": datetime.now(UTC).isoformat(),
        "match_futur": match_futur,
        "seasons_limit": limit,
        "seasons_policy": "all_available" if limit is None else "latest_limited",
        "competitions": [],
    }

    # Bootstrap uniquement les saisons absentes/incomplètes. Les saisons déjà
    # présentes et conformes au dernier rapport ne sont jamais rechargées intégralement.
    previous_report_path = processed_root.parent / "collection_report.json"
    previous_report: dict[str, Any] = {}
    if previous_report_path.exists():
        try:
            loaded_report = json.loads(previous_report_path.read_text(encoding="utf-8"))
            if isinstance(loaded_report, dict):
                previous_report = loaded_report
        except (OSError, ValueError):
            previous_report = {}

    previous_counts: dict[tuple[str, str], int] = {}
    for previous_competition in previous_report.get("competitions", []):
        if not isinstance(previous_competition, dict):
            continue
        for previous_season in previous_competition.get("seasons", []):
            if isinstance(previous_season, dict) and previous_season.get("season") is not None:
                previous_counts[(str(previous_competition.get("slug")), str(previous_season["season"]))] = int(
                    previous_season.get("played_matches") or 0
                )

    seasons_by_slug: dict[str, list[str]] = {}
    bootstrap_report: list[dict[str, Any]] = []
    for competition in resolved:
        if competition.get("mapping_status") != "matched" or not competition.get("provider_id"):
            continue
        available = competition.get("available_seasons", [])
        seasons = (
            select_latest_seasons(available, len(available) or 1)
            if limit is None else select_latest_seasons(available, limit)
        )
        season_values = [_season_value(item) for item in seasons]
        seasons_by_slug[str(competition["slug"])] = season_values
        destination = processed_root / f"{competition['slug']}.json"
        existing_records: list[dict[str, Any]] = []
        if destination.exists():
            loaded = json.loads(destination.read_text(encoding="utf-8"))
            if not isinstance(loaded, list) or not all(isinstance(item, dict) for item in loaded):
                raise ValueError(f"Historique normalisé invalide : {destination}")
            existing_records = loaded

        for season in season_values:
            existing_count = sum(
                str(item.get("season") or "") == season
                for item in existing_records
            )
            expected_count = previous_counts.get((str(competition["slug"]), season))
            needs_bootstrap = (
                existing_count == 0 and (expected_count is None or expected_count > 0)
            ) or (
                expected_count is not None and existing_count < expected_count
            )
            if not needs_bootstrap:
                continue

            played_payload = client.get_league_matches(
                str(competition["provider_id"]), season=season, status="played"
            )
            played_raw = save_season_payload(
                played_payload, competition, season, raw_root=raw_root
            )
            played_records = extract_match_records(played_payload)
            past_file = save_normalized_matches(
                played_records, competition, season, played_raw,
                output_root=processed_root, match_category="past",
            )
            existing_records = json.loads(past_file.read_text(encoding="utf-8"))
            bootstrap_report.append({
                "competition": competition.get("slug"),
                "season": season,
                "reason": "missing_or_incomplete_local_season",
                "existing_matches_before": existing_count,
                "previous_report_expected": expected_count,
                "matches_downloaded": len(played_records),
            })

    incremental_report = sync_played_matches_incrementally(
        client,
        resolved,
        seasons_by_slug,
        matches_root=processed_root,
        future_root=future_processed_root,
        future_raw_root=future_raw_root,
        raw_root=incremental_raw_root,
        state_path=incremental_state_path,
        now=datetime.now(UTC),
    )
    report["bootstrap_seasons"] = bootstrap_report
    report["incremental_played_sync"] = incremental_report

    for competition in resolved:
        item_report: dict[str, Any] = {
            "name": competition.get("name"),
            "slug": competition.get("slug"),
            "mapping_status": competition.get("mapping_status"),
            "catalogue_candidates": competition.get("catalogue_candidates", []),
            "seasons": [],
        }
        report["competitions"].append(item_report)

        if competition.get("mapping_status") != "matched" or not competition.get("provider_id"):
            item_report["status"] = "skipped_unresolved_competition"
            continue

        season_values = seasons_by_slug.get(str(competition["slug"]), [])
        if not season_values:
            item_report["status"] = "skipped_no_season"
            continue

        item_report["status"] = "collected"
        latest_season = season_values[0]
        destination = processed_root / f"{competition['slug']}.json"
        past_records = json.loads(destination.read_text(encoding="utf-8")) if destination.exists() else []
        played_ids = {
            str(record["provider_match_id"])
            for record in past_records
            if record.get("provider_match_id") is not None
        }

        for season in season_values:
            season_past = [
                record for record in past_records
                if str(record.get("season") or "") == season
            ]
            season_report: dict[str, Any] = {
                "season": season,
                "played_matches": len(season_past),
                "past_file": str(destination),
                "future_matches": None,
                "moved_from_future": 0,
                "played_sync_mode": (
                    "bootstrap" if any(
                        item["competition"] == competition["slug"] and item["season"] == season
                        for item in bootstrap_report
                    ) else "incremental"
                ),
            }

            # Les saisons anciennes ne peuvent plus avoir de fixtures à venir.
            # Un seul appel upcoming est donc nécessaire pour la saison courante.
            if match_futur and season == latest_season:
                future_payload = client.get_league_matches(
                    str(competition["provider_id"]), season=season, status="upcoming"
                )
                future_raw = save_season_payload(
                    future_payload, competition, season, raw_root=future_raw_root
                )
                future_records = extract_match_records(future_payload)
                future_file, moved = sync_future_matches(
                    future_records, competition, season, future_raw, played_ids,
                    output_root=future_processed_root,
                    collection_date=collection_date_utc,
                )
                processed_future = json.loads(future_file.read_text(encoding="utf-8"))
                future_season_matches = sum(
                    item.get("season") == season for item in processed_future
                )
                season_report.update({
                    "future_source_matches": len(future_records),
                    "future_matches": future_season_matches,
                    "future_file": str(future_file),
                    "moved_from_future": moved,
                })
            elif match_futur:
                season_report.update({
                    "future_source_matches": 0,
                    "future_matches": 0,
                    "future_file": str(future_processed_root / f"{competition['slug']}.json"),
                    "future_collection_skipped": "season_not_current",
                })

            item_report["seasons"].append(season_report)

    analytics = collect_recent_match_analytics(
        client,
        resolved,
        matches_root=processed_root,
        future_root=future_processed_root,
        output_path=processed_root.parent / "match-analytics.json",
        matches_per_team=10,
    )
    report["match_analytics"] = analytics["summary"]
    report["match_analytics_file"] = str(processed_root.parent / "match-analytics.json")\n    partition_manifest = write_match_analytics_partitions(analytics, output_root=processed_root.parent / "match-analytics", manifest_path=processed_root.parent / "match-analytics-manifest.json")\n    report["match_analytics_partitions"] = {"files": partition_manifest["total_files"], "matches": partition_manifest["total_matches"], "manifest_file": str(processed_root.parent / "match-analytics-manifest.json")}

    summary_path = processed_root.parent / "collection_report.json"
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    report["completed_at_utc"] = datetime.now(UTC).isoformat()
    report["generated_at_utc"] = report["completed_at_utc"]
    report["competitions_total"] = len(report["competitions"])
    report["competitions_collected"] = sum(item.get("status") == "collected" for item in report["competitions"])
    report["competitions_failed"] = report["competitions_total"] - report["competitions_collected"]
    report["past_matches"] = sum(season.get("played_matches", 0) for item in report["competitions"] for season in item.get("seasons", []))
    report["historical_api_requests"] = {
        "incremental_date_requests": incremental_report.get("api_requests", 0),
        "full_season_bootstrap_requests": len(bootstrap_report),
    }
    report["future_matches"] = sum(season.get("future_matches") or 0 for item in report["competitions"] for season in item.get("seasons", []))
    report["status"] = "COMPLETE" if report["competitions_failed"] == 0 else "PARTIAL"
    report["last_successful_collection_at_utc"] = report["completed_at_utc"] if report["status"] == "COMPLETE" else None
    report["match_history"] = build_match_history(
        matches_root=processed_root, future_root=future_processed_root
    )
    summary_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main() -> None:
    try:
        report = run_historical_collection()
    except Exception as exc:
        summary_path = Path("data/processed/collection_report.json")
        summary_path.parent.mkdir(parents=True, exist_ok=True)
        previous = {}
        if summary_path.exists():
            try:
                previous = json.loads(summary_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                previous = {}
        failed_at = datetime.now(UTC).isoformat()
        failure_report = {
            "provider": "pitchapi",
            "mode": "daily_match_sync",
            "status": "FAILED",
            "started_at_utc": failed_at,
            "generated_at_utc": failed_at,
            "completed_at_utc": failed_at,
            "last_successful_collection_at_utc": previous.get("last_successful_collection_at_utc"),
            "competitions": previous.get("competitions", []),
            "competitions_total": previous.get("competitions_total", len(previous.get("competitions", []))),
            "competitions_collected": previous.get("competitions_collected", 0),
            "competitions_failed": previous.get("competitions_failed", 0),
            "errors": [{"stage": "collection", "error": str(exc)}],
        }
        summary_path.write_text(json.dumps(failure_report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(failure_report, ensure_ascii=False, indent=2))
        raise SystemExit(1) from exc

    print(json.dumps(report, ensure_ascii=False, indent=2))
    unresolved = [item for item in report["competitions"] if item.get("status") != "collected"]
    if unresolved:
        raise SystemExit(
            f"Synchronisation terminée avec {len(unresolved)} compétition(s) non collectée(s). "
            "Consulter collection_report.json."
        )


if __name__ == "__main__":
    main()
