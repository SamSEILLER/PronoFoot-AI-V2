"""Enrichit le registre des stades avec les détails des matchs PitchAPI."""
from __future__ import annotations

import json
import re
import time
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .pitchapi import PitchAPIClient


def norm(value: str) -> str:
    value = unicodedata.normalize("NFKD", value)
    value = "".join(c for c in value if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()


def run(
    registry_path: Path = Path("data/reference/stadiums.json"),
    matches_root: Path = Path("data/processed/matches"),
    report_path: Path = Path("data/processed/stadium_pitchapi_report.json"),
    matches_per_team: int = 6,
) -> dict[str, Any]:
    registry = json.loads(registry_path.read_text(encoding="utf-8"))
    teams = registry.get("teams", {})
    candidates: dict[str, list[dict[str, Any]]] = defaultdict(list)

    # Les matchs historiques contiennent déjà les identifiants équipe/match.
    for path in sorted(matches_root.glob("*.json")):
        try:
            records = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(records, list):
            continue
        for match in records:
            if not isinstance(match, dict):
                continue
            team_id = match.get("home_team_id")
            match_id = match.get("provider_match_id") or match.get("match_id")
            if not team_id or not match_id:
                continue
            if str(team_id) not in teams:
                continue
            date = str(match.get("kickoff_utc") or match.get("date") or "")
            candidates[str(team_id)].append({
                "match_id": str(match_id),
                "date": date,
                "competition": match.get("competition"),
                "home_team": match.get("home_team"),
            })

    selected: dict[str, list[dict[str, Any]]] = {}
    for team_id, games in candidates.items():
        unique = {g["match_id"]: g for g in games}
        selected[team_id] = sorted(
            unique.values(), key=lambda g: g["date"], reverse=True
        )[:matches_per_team]

    client = PitchAPIClient()
    evidence: dict[str, list[dict[str, Any]]] = defaultdict(list)
    errors: list[dict[str, str]] = []
    calls = 0
    for team_id, games in selected.items():
        for game in games:
            try:
                payload = client.get_json(f"/v1/matches/{game['match_id']}")
                detail = payload.get("data")
                if not isinstance(detail, dict):
                    continue
                home = detail.get("home_team") or {}
                stadium = detail.get("stadium")
                # Vérification stricte : l'équipe du registre doit être à domicile.
                if str(home.get("id") or "") != team_id:
                    continue
                if isinstance(stadium, str) and stadium.strip():
                    evidence[team_id].append({
                        "stadium": stadium.strip(),
                        "match_id": game["match_id"],
                        "date": detail.get("time_utc") or detail.get("date") or game["date"],
                        "competition": game.get("competition"),
                    })
            except Exception as exc:
                errors.append({"team_id": team_id, "match_id": game["match_id"], "error": str(exc)[:240]})
            calls += 1
            if calls % 25 == 0:
                time.sleep(0.5)

    updated = []
    unchanged = 0
    insufficient = []
    for team_id, item in teams.items():
        records = evidence.get(team_id, [])
        if not records:
            insufficient.append(item.get("team_name", team_id))
            continue
        counts = Counter(norm(row["stadium"]) for row in records)
        # Ne valider un stade que si au moins deux matchs récents le confirment.
        best_key, best_count = counts.most_common(1)[0]
        if best_count < 2:
            insufficient.append(item.get("team_name", team_id))
            continue
        matching = [row for row in records if norm(row["stadium"]) == best_key]
        chosen = sorted(matching, key=lambda row: str(row.get("date") or ""), reverse=True)[0]
        old_name = item.get("stadium_name")
        if old_name and norm(old_name) == best_key:
            unchanged += 1
            continue
        item["stadium_name"] = chosen["stadium"]
        # Les coordonnées ne sont conservées que si elles correspondent au même stade.
        item["stadium_coordinates"] = None
        item["location_status"] = "stadium_name_verified_pitchapi_coordinates_pending"
        item["location_source"] = {
            "provider": "PitchAPI match details",
            "match_ids": [row["match_id"] for row in matching],
            "matches_confirming": best_count,
            "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        }
        updated.append({
            "team": item.get("team_name", team_id),
            "stadium": chosen["stadium"],
            "matches_confirming": best_count,
        })

    registry["provider"] = "Static project registry (PitchAPI stadium enrichment)"
    registry["generated_at_utc"] = datetime.now(timezone.utc).isoformat()
    registry_path.write_text(json.dumps(registry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    report = {
        "provider": "PitchAPI",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "teams_total": len(teams),
        "teams_with_recent_home_matches": len(selected),
        "matches_detail_requested": calls,
        "teams_updated": len(updated),
        "teams_unchanged": unchanged,
        "teams_without_two_confirming_matches": len(insufficient),
        "updated": updated,
        "insufficient_evidence": insufficient,
        "errors_count": len(errors),
        "errors_sample": errors[:50],
        "policy": "Stadium name accepted only when at least two recent home-match details agree; coordinates cleared when stadium identity changes.",
    }
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: report[k] for k in (
        "teams_total", "teams_with_recent_home_matches", "matches_detail_requested",
        "teams_updated", "teams_unchanged", "teams_without_two_confirming_matches", "errors_count"
    )}, ensure_ascii=False, indent=2))
    return report


if __name__ == "__main__":
    run()
