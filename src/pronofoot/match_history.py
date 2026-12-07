"""Construction des historiques de forme récente et de confrontations directes.

Les sorties sont des données descriptives vérifiées, pas des prédictions.
Seuls les matchs terminés avec deux scores numériques sont pris en compte.
"""
from __future__ import annotations

import json
import re
import unicodedata
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


FINISHED_STATUSES = {"finished", "full_time", "fulltime", "ended", "completed",
                     "after_extra_time", "after_penalties"}


def normalize_team_name(value: Any) -> str:
    """Normalise un nom pour rapprocher les mêmes équipes entre compétitions."""
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(char for char in text if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]+", " ", text.casefold()).strip()


def _date_key(match: dict[str, Any]) -> str:
    return str(match.get("kickoff_utc") or match.get("date") or "")


def _is_finished(match: dict[str, Any]) -> bool:
    status = str(match.get("status") or "").strip().casefold().replace(" ", "_")
    return status in FINISHED_STATUSES


def _valid_match(match: dict[str, Any]) -> bool:
    if match.get("match_category") not in (None, "past") or not _is_finished(match):
        return False
    if not match.get("home_team") or not match.get("away_team") or not _date_key(match):
        return False
    try:
        int(match.get("home_score"))
        int(match.get("away_score"))
    except (TypeError, ValueError):
        return False
    return True


def _load_matches(matches_root: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    seen: set[str] = set()
    for path in sorted(matches_root.glob("*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, list):
            raise ValueError(f"Fichier historique invalide (liste attendue) : {path}")
        for match in payload:
            if not isinstance(match, dict) or not _valid_match(match):
                continue
            identity = str(match.get("provider_match_id") or match.get("match_id") or "")
            if not identity:
                identity = "|".join((_date_key(match), str(match.get("home_team")),
                                     str(match.get("away_team")), str(match.get("home_score")),
                                     str(match.get("away_score"))))
            if identity in seen:
                continue
            seen.add(identity)
            records.append(match)
    return records


def build_match_history(
    matches_root: Path = Path("data/processed/matches"),
    output_root: Path = Path("data/processed"),
    recent_limit: int = 5,
    future_root: Path | None = None,
) -> dict[str, Any]:
    """Écrit recent-form.json et head-to-head.json et retourne les compteurs."""
    if recent_limit < 1:
        raise ValueError("recent_limit doit être supérieur ou égal à 1.")

    matches = _load_matches(matches_root)
    matches.sort(key=_date_key)

    # Les fichiers publics ne contiennent que les équipes et affiches à venir.
    # Cela évite de transférer tout l'historique de toutes les compétitions.
    upcoming_teams: set[str] = set()
    upcoming_pairs: set[str] = set()
    if future_root is not None and future_root.exists():
        for path in sorted(future_root.glob("*.json")):
            payload = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(payload, list):
                raise ValueError(f"Fichier de matchs futurs invalide (liste attendue) : {path}")
            for item in payload:
                if not isinstance(item, dict):
                    continue
                home_key = normalize_team_name(item.get("home_team"))
                away_key = normalize_team_name(item.get("away_team"))
                if home_key and away_key:
                    upcoming_teams.update((home_key, away_key))
                    if home_key != away_key:
                        upcoming_pairs.add("|".join(sorted((home_key, away_key))))

    teams: dict[str, dict[str, Any]] = {}
    team_matches: dict[str, list[dict[str, Any]]] = defaultdict(list)
    pairs: dict[str, dict[str, Any]] = {}

    def add_team(name: str, item: dict[str, Any]) -> None:
        key = normalize_team_name(name)
        if not key:
            return
        team_matches[key].append(item)
        teams.setdefault(key, {"name": name, "matches": []})

    for match in matches:
        home = str(match["home_team"])
        away = str(match["away_team"])
        home_score = int(match["home_score"])
        away_score = int(match["away_score"])
        date = _date_key(match)
        competition_id = match.get("competition_slug") or ""
        competition_name = match.get("competition") or competition_id or "Compétition inconnue"
        home_result = "V" if home_score > away_score else "D" if home_score < away_score else "N"
        away_result = "V" if away_score > home_score else "D" if away_score < home_score else "N"

        add_team(home, {
            "date": date, "result": home_result, "score": f"{home_score}-{away_score}",
            "opponent": away, "home_team": home, "away_team": away,
            "home_score": home_score, "away_score": away_score,
            "competition_id": competition_id,
        })
        add_team(away, {
            "date": date, "result": away_result, "score": f"{away_score}-{home_score}",
            "opponent": home, "home_team": home, "away_team": away,
            "home_score": home_score, "away_score": away_score,
            "competition_id": competition_id,
        })

        home_key, away_key = normalize_team_name(home), normalize_team_name(away)
        if not home_key or not away_key or home_key == away_key:
            continue
        pair_key = "|".join(sorted((home_key, away_key)))
        if upcoming_pairs and pair_key not in upcoming_pairs:
            continue
        pair = pairs.setdefault(pair_key, {
            "team_a": min((home, away), key=normalize_team_name),
            "team_b": max((home, away), key=normalize_team_name),
            "matches": [],
        })
        pair["matches"].append({
            "date": date,
            "home": home,
            "away": away,
            "score_home": home_score,
            "score_away": away_score,
            "competition_id": competition_id,
            "competition_name": competition_name,
        })

    if upcoming_teams:
        teams = {key: item for key, item in teams.items() if key in upcoming_teams}

    for key, item in teams.items():
        # Conserver les derniers matchs par compétition : l'interface pourra
        # sélectionner les 5 du championnat de la rencontre, puis 2 autres.
        by_competition: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for historical_match in team_matches[key]:
            competition_key = str(historical_match.get("competition_id") or "")
            by_competition[competition_key].append(historical_match)
        selected: list[dict[str, Any]] = []
        for competition_matches in by_competition.values():
            selected.extend(competition_matches[-recent_limit:])
        item["matches"] = sorted(selected, key=lambda historical_match: historical_match.get("date") or "")

    for pair in pairs.values():
        pair["matches"].sort(key=lambda item: item["date"], reverse=True)

    generated_at = datetime.now(UTC).isoformat()
    output_root.mkdir(parents=True, exist_ok=True)
    recent_payload = {
        "provider": "pitchapi_processed_history",
        "generated_at_utc": generated_at,
        "recent_limit_per_competition": recent_limit,
        "matches_considered": len(matches),
        "teams": teams,
    }
    h2h_payload = {
        "provider": "pitchapi_processed_history",
        "generated_at_utc": generated_at,
        "matches_considered": len(matches),
        "pairs": pairs,
    }
    (output_root / "recent-form.json").write_text(
        json.dumps(recent_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (output_root / "head-to-head.json").write_text(
        json.dumps(h2h_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return {
        "matches_considered": len(matches),
        "teams": len(teams),
        "pairs": len(pairs),
        "upcoming_teams": len(upcoming_teams) if upcoming_teams else len(teams),
        "upcoming_pairs": len(upcoming_pairs) if upcoming_pairs else len(pairs),
        "recent_limit": recent_limit,
        "generated_at_utc": generated_at,
    }


def main() -> None:
    print(json.dumps(build_match_history(future_root=Path("data/processed/matches_future")), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
