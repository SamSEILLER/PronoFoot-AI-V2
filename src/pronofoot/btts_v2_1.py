"""BTTS V2.1 — BTTS V2 baseline adjusted only by rest-time fatigue."""
from __future__ import annotations

import json
import re
import unicodedata
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pronofoot.status import ROOT
from pronofoot.selection_rules import NO_RULE_TEXT, apply_frequency_selection

DEFAULT_CONFIG = {
    "schema_version": 2,
    "engine": "BTTS V2.1",
    "market": "btts",
    "selection": {"minimum_probability_pct": 70.0},
    "fatigue": {
        "penalties_points": {
            "very_high": -4.0, "high": -3.0, "moderate": -2.0,
            "low": -1.0, "very_low": 0.0,
        },
        "rest_bands_days": [1, 2, 3, 4, 7],
        "maximum_team_matches_per_competition": 5,
    },
}


def _read(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def _name(value: Any) -> str:
    value = unicodedata.normalize("NFKD", str(value or "").casefold())
    value = "".join(c for c in value if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", value).strip()


def _date(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        date = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return date.astimezone(UTC) if date.tzinfo else None
    except ValueError:
        return None


def assess_team_rest(team_name: str, kickoff: datetime,
                     team_index: dict[str, Any],
                     penalties: dict | None = None) -> dict:
    penalties = penalties or DEFAULT_CONFIG["fatigue"]["penalties_points"]
    team = team_index.get(_name(team_name))
    if not isinstance(team, dict) or not isinstance(team.get("matches"), list):
        return {
            "status": "unavailable", "category": "indisponible",
            "rest_days": None, "rest_hours": None, "points": 0.0,
            "coverage": "unavailable",
        }
    dates = []
    for match in team["matches"]:
        if not isinstance(match, dict):
            continue
        date = _date(match.get("date"))
        if date and date < kickoff:
            dates.append(date)
    dates = sorted(set(dates))
    if not dates:
        return {
            "status": "unavailable", "category": "indisponible",
            "rest_days": None, "rest_hours": None, "points": 0.0,
            "coverage": "partial_5_per_competition",
        }
    hours = (kickoff - dates[-1]).total_seconds() / 3600
    days = hours / 24
    if days <= 1:
        category, key = "très élevé", "very_high"
    elif days <= 2:
        category, key = "élevé", "high"
    elif days <= 3:
        category, key = "modéré", "moderate"
    elif days <= 4:
        category, key = "faible", "low"
    else:
        category, key = "très faible", "very_low"
    return {
        "status": "available", "category": category,
        "rest_days": round(days, 2), "rest_hours": round(hours, 1),
        "points": float(penalties.get(key, 0)), "penalty_level": key,
        "coverage": "partial_5_per_competition",
    }


def adjust_probability(base: float, home: dict, away: dict,
                       threshold: float = 70.0) -> dict:
    fatigue = round(float(home.get("points", 0)) + float(away.get("points", 0)), 2)
    final = max(0.0, min(100.0, round(base + fatigue, 2)))
    return {
        "status": "available", "market": "btts",
        "base_probability_yes": round(base, 2),
        "fatigue_adjustment_points": fatigue,
        "probability_yes": final, "probability_no": round(100 - final, 2),
        "threshold_pct": threshold,
        "selection": "OUI" if final >= threshold else "NON" if final <= 100 - threshold else "NEUTRE" if final <= 100 - threshold else "NEUTRE",
        "calibration_status": "not_calibrated",
    }


def build_predictions(root: Path | str | None = None) -> dict:
    base = Path(root) if root is not None else ROOT
    config = _read(base / "config/btts-v2-1.json") or DEFAULT_CONFIG
    threshold = float(config.get("selection", {}).get("minimum_probability_pct", 70))
    penalties = config.get("fatigue", {}).get(
        "penalties_points", DEFAULT_CONFIG["fatigue"]["penalties_points"]
    )
    v2 = _read(base / "data/processed/btts-v2-predictions.json")
    recent = _read(base / "data/processed/recent-form.json")
    teams = {
        _name(key): value for key, value in recent.get("teams", {}).items()
    } if isinstance(recent.get("teams"), dict) else {}
    output = {}
    for match_id, item in v2.get("matches", {}).items():
        if not isinstance(item, dict):
            continue
        kickoff = _date(item.get("kickoff_utc"))
        if kickoff is None:
            continue
        if item.get("status") != "available" or not isinstance(item.get("probability_yes"), (int, float)):
            output[str(match_id)] = {
                "match_id": str(match_id), "status": "unavailable",
                "reason": "btts_v2_unavailable",
            }
            continue
        home = assess_team_rest(item.get("home_team"), kickoff, teams, penalties)
        away = assess_team_rest(item.get("away_team"), kickoff, teams, penalties)
        result = adjust_probability(float(item["probability_yes"]), home, away, threshold)
        result=apply_frequency_selection(result,item.get("historical_frequencies"),threshold,"btts")
        output[str(match_id)] = {
            "match_id": str(match_id),
            "competition_slug": item.get("competition_slug"),
            "season": item.get("season"),
            "kickoff_utc": item.get("kickoff_utc"),
            "home_team": item.get("home_team"),
            "away_team": item.get("away_team"),
            "expected_goals": item.get("expected_goals", {}),
            **result,
            "base_engine": "BTTS V2",
            "fatigue": {"home": home, "away": away},
            "coverage_note": (
                "Historique partiel : 5 matchs récents maximum par compétition ; "
                "repos potentiellement sous-estimé si d'autres compétitions ne sont pas couvertes."
            ),
        }
    current = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    available = sum(item.get("status") == "available" for item in output.values())
    return {
        "schema_version": 2, "engine": "BTTS V2.1",
        "model": "btts_v2_1_baseline_rest_time_fatigue",
        "generated_at_utc": current, "threshold": threshold,
        "base_engine": "BTTS V2",
        "adjustment_method": "additive_percentage_points_per_team",
        "calibration_status": "not_calibrated", "matches": output,
        "quality": {
            "matches_total": len(output), "matches_available": available,
            "matches_with_missing_fatigue_data": sum(
                item.get("status") == "available"
                and (item["fatigue"]["home"]["status"] != "available"
                     or item["fatigue"]["away"]["status"] != "available")
                for item in output.values()
            ),
        },
    }


def main() -> None:
    payload = build_predictions()
    output = ROOT / "data/processed/btts-v2-1-predictions.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    quality = payload["quality"]
    print(f"BTTS V2.1 : {quality['matches_available']}/{quality['matches_total']} prédictions.")


if __name__ == "__main__":
    main()
