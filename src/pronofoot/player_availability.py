"""Export/import manuel et historisé des informations de disponibilité des joueurs.

Aucune absence n'est déduite d'un champ vide. Chaque fait importé doit avoir une
source vérifiable et les observations sont conservées sans écrasement historique.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

DEFAULT_MATCHES_ROOT = Path("data/processed/matches_future")
DEFAULT_PENDING = Path("data/processed/player-availability/pending.json")
DEFAULT_COMPLETED = Path("data/processed/player-availability/completed.json")
DEFAULT_HISTORY = Path("data/processed/player-availability/chatgpt-history.json")
DEFAULT_LATEST = Path("data/processed/player-availability/chatgpt-latest.json")
CATEGORIES = {"injury", "suspension", "coach_decision", "doubtful", "return", "other"}
STATUSES = {"available", "unavailable", "doubtful", "unknown"}
CONFIDENCE = {"confirmed", "probable", "uncertain"}
COVERAGE = {"checked_no_issue", "issues_found", "partial", "not_checked"}


def _read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def _kickoff(match: dict[str, Any]) -> datetime | None:
    raw = match.get("kickoff_utc")
    if not isinstance(raw, str):
        return None
    try:
        value = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _all_future_matches(root: Path) -> list[dict[str, Any]]:
    result = []
    for path in sorted(root.glob("*.json")):
        try:
            payload = _read_json(path, [])
        except (OSError, ValueError):
            continue
        if isinstance(payload, list):
            for item in payload:
                if isinstance(item, dict):
                    result.append(item)
    return result


def export_pending(
    matches_root: Path = DEFAULT_MATCHES_ROOT,
    output_path: Path = DEFAULT_PENDING,
    history_path: Path = DEFAULT_HISTORY,
    now: datetime | None = None,
    window_days: int = 7,
    collection_stage: str = "J-2",
) -> dict[str, Any]:
    """Construit le fichier à transmettre à ChatGPT pour les 7 jours à venir."""
    if window_days < 1 or window_days > 14:
        raise ValueError("window_days doit être compris entre 1 et 14.")
    if collection_stage not in {"AUTO", "J-2", "J-1"}:
        raise ValueError("collection_stage doit être AUTO, J-2 ou J-1.")
    current = (now or datetime.now(UTC)).astimezone(UTC)
    end = current + timedelta(days=window_days)
    history = _read_json(history_path, {"records": []})
    previous: dict[str, list[dict[str, Any]]] = {}
    for record in history.get("records", []):
        previous.setdefault(str(record.get("match_id")), []).append(record)

    matches = []
    seen: set[str] = set()
    for match in _all_future_matches(matches_root):
        match_id = match.get("provider_match_id") or match.get("match_id")
        kickoff = _kickoff(match)
        if match_id is None or kickoff is None or not (current < kickoff <= end):
            continue
        days_to_kickoff = (kickoff.date() - current.date()).days
        stage = collection_stage
        if stage == "AUTO":
            if days_to_kickoff == 2:
                stage = "J-2"
            elif days_to_kickoff == 1:
                stage = "J-1"
            else:
                continue
        key = str(match_id)
        if key in seen:
            continue
        seen.add(key)
        prior = [
            {field: value for field, value in record.items() if field != "previous_observations"}
            for record in sorted(
                previous.get(key, []),
                key=lambda x: x.get("checked_at_utc", ""),
            )[-5:]
        ]
        matches.append({
            "match_id": key,
            "provider_match_id": key,
            "competition": match.get("competition"),
            "competition_slug": match.get("competition_slug"),
            "season": match.get("season"),
            "kickoff_utc": kickoff.isoformat(),
            "home_team": {"name": match.get("home_team"), "team_id": match.get("home_team_id")},
            "away_team": {"name": match.get("away_team"), "team_id": match.get("away_team_id")},
            "collection_stage": stage,
            "research_status": "not_researched",
            "checked_at_utc": None,
            "coverage": {"home": "not_checked", "away": "not_checked"},
            "facts": [],
            "sources": [],
            "previous_observations": prior,
        })
    matches.sort(key=lambda x: x["kickoff_utc"])
    payload = {
        "schema_version": 1,
        "document_type": "pronofoot_chatgpt_player_availability",
        "generated_at_utc": current.isoformat(),
        "window": {"start_utc": current.isoformat(), "end_utc": end.isoformat(), "days": window_days},
        "instructions": {
            "do_not_infer_absence_from_missing_information": True,
            "allowed_coverage": sorted(COVERAGE),
            "fact_fields": ["player_name", "team_side", "category", "status", "confidence", "position", "importance", "minutes_share", "details", "source_url", "source_title", "published_at_utc"],
            "source_rule": "Chaque fait doit être appuyé par une URL consultable. Sans source, ne pas ajouter le fait.",
            "empty_rule": "Si rien n'est trouvé, utiliser coverage=partial ou not_checked, jamais checked_no_issue sans vérification explicite.",
            "history_rule": "Les faits sourcés des observations précédentes restent documentés tant qu'aucune source plus récente ne les contredit explicitement. Une recherche vide, partielle ou not_checked ne supprime jamais ces faits. Conserver leur date et leur source ; un retour ou une disponibilité explicitement documenté(e) peut remplacer un ancien signalement pour le même joueur.",
        },
        "matches": matches,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return payload


def _validate_match(match: Any) -> list[str]:
    errors = []
    if not isinstance(match, dict) or not isinstance(match.get("match_id"), str) or not match["match_id"]:
        return ["match_id manquant ou invalide"]
    if match.get("research_status") not in {"completed", "partial"}:
        errors.append(f"{match['match_id']}: research_status invalide")
    checked_at = match.get("checked_at_utc")
    if not isinstance(checked_at, str) or not checked_at:
        errors.append(f"{match['match_id']}: checked_at_utc obligatoire")
    else:
        try:
            datetime.fromisoformat(checked_at.replace("Z", "+00:00"))
        except ValueError:
            errors.append(f"{match['match_id']}: checked_at_utc doit être une date ISO-8601")
    coverage = match.get("coverage", {})
    if not isinstance(coverage, dict) or any(coverage.get(side) not in COVERAGE for side in ("home", "away")):
        errors.append(f"{match['match_id']}: coverage home/away invalide")
    facts = match.get("facts", [])
    if not isinstance(facts, list):
        errors.append(f"{match['match_id']}: facts doit être une liste")
        return errors
    for index, fact in enumerate(facts):
        prefix = f"{match['match_id']}: facts[{index}]"
        if not isinstance(fact, dict):
            errors.append(prefix + " doit être un objet")
            continue
        required = ("player_name", "team_side", "category", "status", "confidence", "source_url")
        for field in required:
            if not fact.get(field):
                errors.append(f"{prefix}: {field} obligatoire")
        if fact.get("team_side") not in {"home", "away"}:
            errors.append(prefix + ": team_side doit être home ou away")
        if fact.get("category") not in CATEGORIES:
            errors.append(prefix + ": category invalide")
        if fact.get("status") not in STATUSES:
            errors.append(prefix + ": status invalide")
        if fact.get("confidence") not in CONFIDENCE:
            errors.append(prefix + ": confidence invalide")
        if fact.get("position") is not None and fact.get("position") not in {"goalkeeper", "defender", "midfielder", "attacker"}:
            errors.append(prefix + ": position invalide")
        if fact.get("importance") is not None and fact.get("importance") not in {"key", "secondary"}:
            errors.append(prefix + ": importance invalide")
        minutes = fact.get("minutes_share")
        if minutes is not None and (isinstance(minutes, bool) or not isinstance(minutes, (int, float)) or not 0 <= minutes <= 1):
            errors.append(prefix + ": minutes_share doit être compris entre 0 et 1")
        if fact.get("source_url") and not str(fact["source_url"]).startswith(("https://", "http://")):
            errors.append(prefix + ": source_url doit être une URL HTTP(S)")
    sources = match.get("sources", [])
    if not isinstance(sources, list):
        errors.append(f"{match['match_id']}: sources doit être une liste")
    return errors


def import_completed(
    input_path: Path = DEFAULT_COMPLETED,
    history_path: Path = DEFAULT_HISTORY,
    latest_path: Path = DEFAULT_LATEST,
) -> dict[str, Any]:
    """Valide puis ajoute des observations ; aucune donnée historique n'est écrasée."""
    payload = _read_json(input_path, None)
    if not isinstance(payload, dict) or payload.get("schema_version") != 1:
        raise ValueError("Fichier complété invalide : schema_version=1 attendu.")
    matches = payload.get("matches")
    if not isinstance(matches, list) or not matches:
        raise ValueError("Le fichier complété ne contient aucun match.")
    errors = []
    ids: set[str] = set()
    for match in matches:
        errors.extend(_validate_match(match))
        if isinstance(match, dict) and isinstance(match.get("match_id"), str):
            if match["match_id"] in ids:
                errors.append(f"match_id dupliqué : {match['match_id']}")
            ids.add(match["match_id"])
    if errors:
        raise ValueError("Import refusé :\n- " + "\n- ".join(errors))

    history = _read_json(history_path, {"schema_version": 1, "records": []})
    records = history.get("records")
    if not isinstance(records, list):
        raise ValueError("Historique existant invalide : records doit être une liste.")
    known = {record.get("observation_id") for record in records if isinstance(record, dict)}
    added = 0
    for match in matches:
        canonical = json.dumps(match, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        observation_id = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        if observation_id in known:
            continue
        record = dict(match)
        record["observation_id"] = observation_id
        record["provider"] = "ChatGPT"
        record["imported_at_utc"] = datetime.now(UTC).isoformat()
        records.append(record)
        known.add(observation_id)
        added += 1

    observations_by_id: dict[str, list[dict[str, Any]]] = {}
    for record in records:
        match_id = str(record.get("match_id", ""))
        if match_id:
            observations_by_id.setdefault(match_id, []).append(record)

    latest_by_id: dict[str, dict[str, Any]] = {}
    for match_id, observations in observations_by_id.items():
        ordered = sorted(observations, key=lambda x: str(x.get("checked_at_utc", "")))
        latest_record = dict(ordered[-1])
        # Une recherche vide ou non effectuée ne supprime jamais un fait sourcé antérieur.
        # Un fait plus récent sur le même joueur (ex. retour) remplace le signalement ancien.
        facts_by_player: dict[tuple[str, str], dict[str, Any]] = {}
        for observation in ordered:
            checked_at = observation.get("checked_at_utc")
            for fact in observation.get("facts", []) or []:
                if not isinstance(fact, dict):
                    continue
                player_key = " ".join(str(fact.get("player_name", "")).casefold().split())
                side = str(fact.get("team_side", ""))
                if not player_key or side not in {"home", "away"}:
                    continue
                enriched = dict(fact)
                enriched["fact_checked_at_utc"] = checked_at
                enriched["fact_observation_id"] = observation.get("observation_id")
                facts_by_player[(side, player_key)] = enriched
        latest_record["facts"] = sorted(
            facts_by_player.values(),
            key=lambda fact: (fact.get("team_side", ""), fact.get("player_name", "")),
        )
        latest_record["facts_preserved_from_history"] = any(
            fact.get("fact_checked_at_utc") != latest_record.get("checked_at_utc")
            for fact in latest_record["facts"]
        )
        latest_by_id[match_id] = latest_record
    history_path.parent.mkdir(parents=True, exist_ok=True)
    history_path.write_text(json.dumps(history, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    latest = {
        "schema_version": 1,
        "provider": "ChatGPT",
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "records": sorted(latest_by_id.values(), key=lambda x: (x.get("kickoff_utc") or "", x.get("match_id") or "")),
    }
    latest_path.parent.mkdir(parents=True, exist_ok=True)
    latest_path.write_text(json.dumps(latest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"status": "COMPLETE", "received": len(matches), "added": added, "duplicates_ignored": len(matches) - added, "history_records": len(records), "latest_matches": len(latest["records"])}


def main() -> None:
    parser = argparse.ArgumentParser(description="Export/import manuel des disponibilités joueurs ChatGPT")
    parser.add_argument("action", choices=("export", "import"))
    parser.add_argument("--matches-root", type=Path, default=DEFAULT_MATCHES_ROOT)
    parser.add_argument("--pending", type=Path, default=DEFAULT_PENDING)
    parser.add_argument("--completed", type=Path, default=DEFAULT_COMPLETED)
    parser.add_argument("--history", type=Path, default=DEFAULT_HISTORY)
    parser.add_argument("--latest", type=Path, default=DEFAULT_LATEST)
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--stage", choices=("AUTO", "J-2", "J-1"), default="AUTO")
    args = parser.parse_args()
    if args.action == "export":
        result = export_pending(args.matches_root, args.pending, args.history, window_days=args.days, collection_stage=args.stage)
        print(json.dumps({"status": "COMPLETE", "matches_exported": len(result["matches"]), "file": str(args.pending)}, ensure_ascii=False))
    else:
        print(json.dumps(import_completed(args.completed, args.history, args.latest), ensure_ascii=False))


if __name__ == "__main__":
    main()
