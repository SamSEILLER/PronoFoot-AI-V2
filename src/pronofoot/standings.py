"""Build competition tables from already-collected, finished match JSON files.

No provider calls are made here. Only versioned data/processed/matches/*.json is read.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pronofoot.status import ROOT

def _read_matches(path: Path) -> list[dict[str, Any]]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return payload if isinstance(payload, list) else []

def _is_finished(match: dict[str, Any]) -> bool:
    return str(match.get("status", "")).strip().lower() in {"finished", "ft", "full_time", "full-time"}

def _score(value: Any) -> int | None:
    # Reject booleans, missing scores, strings and negative values.
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value

def _team_info(match: dict[str, Any], side: str) -> tuple[str, str | None, str | None] | None:
    name = match.get(f"{side}_team")
    if not isinstance(name, str) or not name.strip():
        return None
    team_id = match.get(f"{side}_team_id")
    provider = match.get("provider_record")
    nested = provider.get(f"{side}_team", {}) if isinstance(provider, dict) else {}
    logo = nested.get("image_url") if isinstance(nested, dict) else None
    return str(team_id or name.strip()), name.strip(), logo if isinstance(logo, str) else None

def _season_key(season: str, latest_date: str) -> tuple[int, str]:
    # Season labels such as 2026/2027; fallback to the latest match date.
    digits = "".join(ch for ch in season if ch.isdigit())
    year = int(digits[:4]) if len(digits) >= 4 else 0
    return year, latest_date

def build_standings(root: Path = ROOT, now: datetime | None = None) -> dict[str, Any]:
    config_path = root / "config/competitions.json"
    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        config = {}
    configured = config.get("competitions", []) if isinstance(config, dict) else []
    competitions: list[dict[str, Any]] = []
    base = root / "data/processed/matches"

    for item in configured:
        if not isinstance(item, dict) or not item.get("slug"):
            continue
        slug = str(item["slug"])
        path = base / f"{slug}.json"
        matches = _read_matches(path)
        by_season: dict[str, list[dict[str, Any]]] = {}
        for match in matches:
            if not isinstance(match, dict) or not _is_finished(match):
                continue
            season = match.get("season")
            if isinstance(season, str) and season.strip():
                by_season.setdefault(season.strip(), []).append(match)
        if not by_season:
            continue

        def season_sort(entry: tuple[str, list[dict[str, Any]]]) -> tuple[int, str]:
            season, rows = entry
            latest = max((str(row.get("date", "")) for row in rows), default="")
            return _season_key(season, latest)
        season, season_matches = max(by_season.items(), key=season_sort)

        teams: dict[str, dict[str, Any]] = {}
        for match in season_matches:
            home_score = _score(match.get("home_score"))
            away_score = _score(match.get("away_score"))
            if home_score is None or away_score is None:
                continue
            home = _team_info(match, "home")
            away = _team_info(match, "away")
            if home is None or away is None:
                continue
            for info in (home, away):
                key, name, logo = info
                team = teams.setdefault(key, {
                    "team_id": key, "team_name": name, "team_logo": logo,
                    "played": 0, "wins": 0, "draws": 0, "losses": 0,
                    "goals_for": 0, "goals_against": 0, "points": 0,
                })
                if not team.get("team_logo") and logo:
                    team["team_logo"] = logo
            home_row, away_row = teams[home[0]], teams[away[0]]
            home_row["played"] += 1
            away_row["played"] += 1
            home_row["goals_for"] += home_score
            home_row["goals_against"] += away_score
            away_row["goals_for"] += away_score
            away_row["goals_against"] += home_score
            if home_score > away_score:
                home_row["wins"] += 1
                home_row["points"] += 3
                away_row["losses"] += 1
            elif home_score < away_score:
                away_row["wins"] += 1
                away_row["points"] += 3
                home_row["losses"] += 1
            else:
                home_row["draws"] += 1
                away_row["draws"] += 1
                home_row["points"] += 1
                away_row["points"] += 1

        table = list(teams.values())
        for row in table:
            row["goal_difference"] = row["goals_for"] - row["goals_against"]
        table.sort(key=lambda row: (
            -row["points"], -row["goal_difference"], -row["goals_for"],
            row["team_name"].casefold(),
        ))
        for position, row in enumerate(table, start=1):
            row["position"] = position

        if table:
            competitions.append({
                "id": slug,
                "name": str(item.get("name") or slug),
                "country": str(item.get("country") or ""),
                "season": season,
                "standings": table,
                "matches_counted": sum(row["played"] for row in table) // 2,
            })

    current = (now or datetime.now(UTC)).astimezone(UTC)
    return {
        "schema_version": 1,
        "generated_at": current.isoformat().replace("+00:00", "Z"),
        "updated_at": current.isoformat().replace("+00:00", "Z"),
        "season": None,
        "competitions": competitions,
        "notes": [
            "Classements calculés depuis les matchs terminés présents dans les fichiers locaux.",
            "Départage : points, différence de buts, buts marqués, puis nom de l’équipe.",
            "Les critères de confrontation directe ne sont pas appliqués."
        ],
    }

def main() -> None:
    output = ROOT / "data/processed/standings.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    payload = build_standings()
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{output}: {len(payload['competitions'])} compétitions publiables")

if __name__ == "__main__":
    main()
