"""Absences des joueurs (blessés, suspendus, incertains). Information seulement.

``todo``  : liste les matchs à vérifier.
``merge`` : contrôle un fichier de recherche et l'ajoute à ``absences.json``,
le seul fichier publié sur le site. Aucun fait sans source.
"""
from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from pronofoot.historical_v3 import _kickoff, _read_rows
from pronofoot.status import ROOT

OUTPUT_NAME = "data/processed/absences/absences.json"
CATEGORIES = {"injury", "suspension", "coach_decision", "doubtful", "return", "other"}
STATUSES = {"available", "unavailable", "doubtful", "unknown"}
CONFIDENCE = {"confirmed", "probable", "uncertain"}
COVERAGE = {"checked_no_issue", "issues_found", "partial", "not_checked"}
KEEP_DAYS = 3


def _future(root: Path) -> dict[str, dict[str, Any]]:
    matches = {}
    for path in sorted((root / "data/processed/matches_future").glob("*.json")):
        for row in _read_rows(path):
            match_id = str(row.get("match_id") or row.get("provider_match_id") or "").strip()
            if match_id and _kickoff(row.get("kickoff_utc")):
                matches[match_id] = {**row, "competition_slug": row.get("competition_slug") or path.stem}
    return matches


def _load(root: Path) -> dict[str, dict[str, Any]]:
    path = root / OUTPUT_NAME
    if not path.exists():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    return {record["match_id"]: record for record in payload.get("records", [])}


def todo(root: Path = ROOT, competition: str = "gb-premier-league", days: int = 4,
         now: datetime | None = None) -> list[dict[str, Any]]:
    current = (now or datetime.now(UTC)).astimezone(UTC)
    known = _load(root)
    result = []
    for match_id, row in _future(root).items():
        kickoff = _kickoff(row["kickoff_utc"])
        if row["competition_slug"] != competition or not current < kickoff <= current + timedelta(days=days):
            continue
        result.append({"match_id": match_id, "kickoff_utc": row["kickoff_utc"],
                       "home_team": row.get("home_team"), "away_team": row.get("away_team"),
                       "last_checked_at_utc": known.get(match_id, {}).get("checked_at_utc")})
    return sorted(result, key=lambda item: (item["kickoff_utc"], item["match_id"]))


def _errors(entry: Any) -> list[str]:
    if not isinstance(entry, dict) or not entry.get("match_id"):
        return ["entrée sans match_id"]
    name = entry["match_id"]
    errors = []
    coverage = entry.get("coverage")
    if not isinstance(coverage, dict) or any(coverage.get(s) not in COVERAGE for s in ("home", "away")):
        errors.append(f"{name}: coverage home/away invalide")
    if not isinstance(entry.get("facts"), list):
        return errors + [f"{name}: facts doit être une liste"]
    for index, fact in enumerate(entry["facts"]):
        label = f"{name}: facts[{index}]"
        if not isinstance(fact, dict) or not fact.get("player_name"):
            errors.append(label + " sans player_name")
            continue
        for field, allowed in (("team_side", {"home", "away"}), ("category", CATEGORIES),
                               ("status", STATUSES), ("confidence", CONFIDENCE)):
            if fact.get(field) not in allowed:
                errors.append(f"{label}: {field} invalide")
        if not str(fact.get("source_url") or "").startswith(("https://", "http://")):
            errors.append(label + ": source_url obligatoire")
    return errors


def merge(entries: list[dict[str, Any]], root: Path = ROOT, now: datetime | None = None) -> dict[str, Any]:
    """Ajoute une recherche. Tout est contrôlé avant la moindre écriture."""
    current = (now or datetime.now(UTC)).astimezone(UTC)
    if not entries:
        raise ValueError("Aucun match dans le fichier de recherche.")
    future = _future(root)
    records = _load(root)
    errors = [error for entry in entries for error in _errors(entry)]
    errors += [f"{e['match_id']}: match inconnu" for e in entries
               if isinstance(e, dict) and e.get("match_id")
               and e["match_id"] not in future and e["match_id"] not in records]
    if errors:
        raise ValueError("Import refusé :\n- " + "\n- ".join(errors))

    stamp = current.isoformat().replace("+00:00", "Z")
    for entry in entries:
        match_id = entry["match_id"]
        old = records.get(match_id, {})
        match = future.get(match_id) or old
        facts, coverage = entry["facts"], entry["coverage"]
        # Une recherche vide et incomplète n'efface pas les absences déjà documentées.
        if not facts and "checked_no_issue" not in coverage.values():
            facts, coverage = old.get("facts", []), old.get("coverage", coverage)
        sources = {f["source_url"]: f.get("source_title") or f["source_url"] for f in facts}
        records[match_id] = {
            "match_id": match_id,
            "competition_slug": match.get("competition_slug"),
            "kickoff_utc": match.get("kickoff_utc"),
            "home_team": match.get("home_team"),
            "away_team": match.get("away_team"),
            "checked_at_utc": entry.get("checked_at_utc") or stamp,
            "coverage": coverage,
            "facts": facts,
            "sources": [{"url": url, "title": title} for url, title in sources.items()],
        }

    limit = current - timedelta(days=KEEP_DAYS)
    kept = [r for r in records.values() if (_kickoff(r.get("kickoff_utc")) or current) >= limit]
    payload = {"schema_version": 1, "generated_at_utc": stamp,
               "records": sorted(kept, key=lambda r: (r.get("kickoff_utc") or "", r["match_id"]))}
    path = root / OUTPUT_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Absences des joueurs")
    commands = parser.add_subparsers(dest="action", required=True)
    listing = commands.add_parser("todo")
    listing.add_argument("--competition", default="gb-premier-league")
    listing.add_argument("--days", type=int, default=4)
    adding = commands.add_parser("merge")
    adding.add_argument("file", type=Path)
    args = parser.parse_args()
    if args.action == "todo":
        print(json.dumps(todo(competition=args.competition, days=args.days), ensure_ascii=False, indent=2))
    else:
        search = json.loads(args.file.read_text(encoding="utf-8"))
        payload = merge(search.get("matches", []))
        print(f"Absences : {len(payload['records'])} matchs publiables.")


if __name__ == "__main__":
    main()
