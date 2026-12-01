"""Collecte indépendante des compositions PitchAPI pour les matchs à venir.

Les instantanés J-7/J-2/J-1 sont immuables : une collecte ultérieure ne remplace
jamais une observation antérieure. Les réponses fournisseur sont conservées
brutes et les absences ne sont jamais déduites d'une composition incomplète.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .pitchapi import PitchAPIClient


def _parse_kickoff(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        stamp = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp.astimezone(timezone.utc)


def _snapshot_for(hours: float) -> str | None:
    # J-7/J-2/J-1 restent des instantanés historiques. J0 est rafraîchi
    # régulièrement jusqu'au coup d'envoi pour suivre l'arrivée des titulaires.
    if 156 <= hours < 180:
        return "J-7"
    if 36 <= hours < 60:
        return "J-2"
    if 12 < hours < 36:
        return "J-1"
    if 0 < hours <= 12:
        return "J0"
    return None


def _read_future_matches(root: Path) -> list[dict[str, Any]]:
    matches: list[dict[str, Any]] = []
    for path in sorted(root.glob("*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(payload, list):
            matches.extend(item for item in payload if isinstance(item, dict))
    return matches


def _extract_lineup_data(payload: dict[str, Any]) -> Any:
    return payload.get("data")


def _has_lineup_players(data: Any) -> bool:
    if not isinstance(data, dict):
        return False
    for side in ("home", "away"):
        team_data = data.get(side)
        if not isinstance(team_data, dict):
            continue
        for field in ("starters", "subs"):
            players = team_data.get(field)
            if isinstance(players, list) and players:
                return True
    return False


def probe_recent_pitchapi_lineups(
    matches_root: Path = Path("data/processed/matches_future"),
    output_path: Path = Path("data/processed/compositions/pitchapi-recent-probe.json"),
    now: datetime | None = None,
    limit: int = 25,
    max_hours: float = 72,
) -> dict[str, Any]:
    """Sonde les matchs proches et conserve une observation LATEST distincte."""
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    candidates = []
    for match in _read_future_matches(matches_root):
        match_id = match.get("provider_match_id") or match.get("match_id")
        kickoff = _parse_kickoff(match.get("kickoff_utc"))
        if match_id is None or kickoff is None or kickoff <= current:
            continue
        hours_to_kickoff = (kickoff - current).total_seconds() / 3600
        if hours_to_kickoff > max_hours:
            continue
        candidates.append((kickoff, str(match_id), match))
    candidates.sort(key=lambda item: item[0])
    client = PitchAPIClient()
    results = []
    for kickoff, match_id, match in candidates[:limit]:
        item = {
            "match_id": match_id,
            "kickoff_utc": kickoff.isoformat(),
            "competition": match.get("competition"),
            "home_team": match.get("home_team"),
            "away_team": match.get("away_team"),
        }
        try:
            payload = client.get_match_lineups(match_id)
            data = _extract_lineup_data(payload)
            has_players = _has_lineup_players(data)
            status = "players_provided" if has_players else "metadata_only" if data not in (None, [], {}) else "not_provided"
            item.update({
                "status": status,
                "has_players": has_players,
                "response_data": data,
            })
            # Dernière observation séparée : aucun instantané historique n'est écrasé.
            latest_record = {
                "schema_version": 1,
                "provider": "PitchAPI",
                "match_id": match_id,
                "snapshot": "LATEST",
                "kickoff_utc": kickoff.isoformat(),
                "collected_at_utc": current.isoformat(),
                "competition": match.get("competition"),
                "home_team": match.get("home_team"),
                "away_team": match.get("away_team"),
                "status": "provided" if has_players else status,
                "lineups": data,
                "message": None if has_players else "Dernière observation : PitchAPI ne fournit pas encore de listes de joueurs.",
                "raw_response": payload,
            }
            latest_path = output_path.parent / "pitchapi" / match_id / "LATEST.json"
            latest_path.parent.mkdir(parents=True, exist_ok=True)
            latest_path.write_text(json.dumps(latest_record, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")
        except Exception as exc:
            item.update({
                "status": "collection_error",
                "has_players": False,
                "error": type(exc).__name__,
                "detail": str(exc)[:500],
            })
        results.append(item)
    report = {
        "provider": "PitchAPI",
        "probe_type": "nearest_upcoming_matches",
        "generated_at_utc": current.isoformat(),
        "matches_considered": len(candidates),
        "matches_probed": len(results),
        "results": results,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def collect_pitchapi_compositions(
    matches_root: Path = Path("data/processed/matches_future"),
    output_root: Path = Path("data/processed/compositions/pitchapi"),
    now: datetime | None = None,
) -> dict[str, Any]:
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    matches = _read_future_matches(matches_root)
    client = PitchAPIClient()
    report: dict[str, Any] = {
        "provider": "PitchAPI",
        "generated_at_utc": current.isoformat(),
        "status": "COMPLETE",
        "matches_seen": len(matches),
        "snapshots_created": 0,
        "already_collected": 0,
        "not_due": 0,
        "snapshots_with_players": 0,
        "metadata_only": 0,
        "not_provided": 0,
        "migrated_records": 0,
        "errors": [],
    }

    for match in matches:
        match_id = match.get("provider_match_id") or match.get("match_id")
        kickoff = _parse_kickoff(match.get("kickoff_utc"))
        if match_id is None or kickoff is None:
            report["errors"].append({
                "match_id": match_id,
                "status": "invalid_match_identity_or_kickoff",
            })
            continue
        hours = (kickoff - current).total_seconds() / 3600
        snapshot = _snapshot_for(hours)
        if snapshot is None:
            report["not_due"] += 1
            continue

        destination = output_root / str(match_id) / f"{snapshot}.json"
        previous_j0 = {}
        if destination.exists():
            report["already_collected"] += 1
            try:
                previous = json.loads(destination.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                previous = {}
            # Migration : une réponse sans listes de joueurs reste metadata_only.
            if previous.get("status") == "provided" and previous.get("lineups") is not None:
                if not _has_lineup_players(previous.get("lineups")):
                    previous["status"] = "metadata_only"
                    previous["message"] = "Endpoint accessible, mais aucun titulaire ni remplaçant n'est fourni à cette échéance."
                    destination.write_text(json.dumps(previous, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                    report["migrated_records"] += 1
                    report["metadata_only"] += 1
            # J-7/J-2/J-1 sont immuables. J0 seul est re-sondé à chaque exécution
            # tant que PitchAPI ne renvoie pas de titulaires/remplaçants.
            if snapshot != "J0" or _has_lineup_players(previous.get("lineups")):
                if previous.get("status") == "metadata_only":
                    report["metadata_only"] += 1
                elif previous.get("status") == "provided":
                    report["snapshots_with_players"] += 1
                continue
            previous_j0 = previous

        record: dict[str, Any] = {
            "schema_version": 1,
            "provider": "PitchAPI",
            "match_id": str(match_id),
            "snapshot": snapshot,
            "kickoff_utc": kickoff.isoformat(),
            "collected_at_utc": current.isoformat(),
            "competition": match.get("competition"),
            "home_team": match.get("home_team"),
            "away_team": match.get("away_team"),
            "status": "not_available",
            "lineups": None,
            "message": "Aucune réponse de composition exploitable reçue.",
        }
        try:
            payload = client.get_match_lineups(str(match_id))
            data = _extract_lineup_data(payload)
            if data is None or data == [] or data == {}:
                report["not_provided"] += 1
                record.update({
                    "status": "not_provided",
                    "message": "PitchAPI n'a pas fourni de données de composition.",
                    "raw_response": payload,
                })
            elif _has_lineup_players(data):
                report["snapshots_with_players"] += 1
                record.update({
                    "status": "provided",
                    "lineups": data,
                    "message": None,
                    "raw_response": payload,
                })
            else:
                report["metadata_only"] += 1
                record.update({
                    "status": "metadata_only",
                    "lineups": data,
                    "message": "Endpoint accessible, mais aucun titulaire ni remplaçant n'est fourni à cette échéance.",
                    "raw_response": payload,
                })
        except Exception as exc:  # une erreur par match ne bloque pas les autres matchs
            record.update({
                "status": "collection_error",
                "message": f"Erreur PitchAPI : {type(exc).__name__}",
            })
            report["errors"].append({
                "match_id": str(match_id),
                "snapshot": snapshot,
                "error": type(exc).__name__,
                "detail": str(exc),
            })

        # En cas d'erreur temporaire pendant un rafraîchissement J0, conserver
        # la dernière réponse exploitable plutôt que la remplacer par un état vide.
        if snapshot == "J0" and record["status"] == "collection_error" and previous_j0:
            report["errors"].append({
                "match_id": str(match_id),
                "snapshot": snapshot,
                "error": record["status"],
                "detail": record.get("message"),
            })
            continue
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(
            json.dumps(record, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        if previous_j0:
            report["j0_refreshed"] = report.get("j0_refreshed", 0) + 1
        else:
            report["snapshots_created"] += 1

    if report["errors"] or report["metadata_only"] or report["not_provided"]:
        report["status"] = "PARTIAL"
    output_root.mkdir(parents=True, exist_ok=True)
    report_path = output_root.parent / "pitchapi-report.json"
    if report["snapshots_created"] or report["errors"] or report["migrated_records"] or not report_path.exists():
        report_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    return report


def build_public_compositions(
    root: Path = Path("data/processed/compositions"),
    output: Path = Path("data/processed/compositions.json"),
) -> dict[str, Any]:
    records: list[dict[str, Any]] = []
    for path in sorted((root / "pitchapi").glob("*/*.json")):
        try:
            item = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(item, dict):
            records.append(item)
    def _report_status(path: Path, default: str) -> str:
        try:
            return json.loads(path.read_text(encoding="utf-8")).get("status", default)
        except (OSError, ValueError):
            return default
    payload = {
        "schema_version": 1,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "sources": {
            "pitchapi": {
                "status": _report_status(root / "pitchapi-report.json", "not_tested"),
                "message": "Source active des compositions à venir ; les instantanés J-7/J-2/J-1 distinguent les listes de joueurs des réponses ne contenant que des métadonnées.",
            },
        },
        "records": records,
    }
    try:
        previous = json.loads(output.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        previous = {}
    if previous.get("records") == payload["records"] and previous.get("sources") == payload["sources"]:
        payload["generated_at_utc"] = previous.get("generated_at_utc", payload["generated_at_utc"])
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return payload


def main() -> None:
    probe_report = None
    # La sonde proche du coup d'envoi est activée à chaque collecte automatisée.
    probe_report = probe_recent_pitchapi_lineups()
    report = collect_pitchapi_compositions()
    public = build_public_compositions()
    print(json.dumps({
        "pitchapi_recent_probe": probe_report,
        "pitchapi": report,
        "public_records": len(public["records"]),
        "active_providers": list(public["sources"]),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
