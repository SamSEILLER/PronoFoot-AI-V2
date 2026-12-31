"""V5 expérimental : V4 Lissé corrigé des buteurs absents.

λ V5 = λ V4 × (1 − 0,5 × part des buts de l'équipe marqués par les absents).
La baisse est limitée à 25 %. Un absent n'est pénalisé que s'il a marqué lors des
6 derniers matchs de son équipe : sinon, V4 tient déjà compte en partie de son absence. Seules les absences relevées avant le coup d'envoi
comptent, et seuls les buts marqués avant le coup d'envoi sont utilisés.
Le coefficient 0,5 est une hypothèse à tester, pas une valeur validée.
"""
from __future__ import annotations

import argparse
import json
import unicodedata
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pronofoot.historical_v3 import _probabilities
from pronofoot.status import ROOT
from pronofoot.v4_smoothed import (
    TESTED_COMPETITIONS, _kickoff, _read_rows, calculate_smoothed_lambdas,
)

OUTPUT_NAME = "data/processed/absences/v5-predictions.json"
REPLACEMENT_EFFECT = 0.5
MAX_REDUCTION = 0.25
MIN_TEAM_GOALS = 5
RECENT_MATCHES = 6


def _name(value: Any) -> str:
    text = unicodedata.normalize("NFD", str(value or ""))
    return "".join(c for c in text.casefold() if c.isalnum())


def _weight(fact: dict[str, Any]) -> float:
    """1 pour un absent, 0,5 pour un incertain, 0 sinon."""
    status = fact.get("status")
    if status == "unavailable":
        return 0.5 if fact.get("confidence") == "uncertain" else 1.0
    return 0.5 if status == "doubtful" else 0.0


def _goals(rows: list[dict[str, Any]], team_id: str, kickoff: datetime) -> list[str]:
    """Buteurs de l'équipe (un nom par but) avant le coup d'envoi."""
    scorers = []
    for match in rows:
        played = _kickoff(match.get("kickoff_utc"))
        if played is None or played >= kickoff:
            continue
        for period in (match.get("shots") or {}).get("periods") or []:
            for shot in period.get("shots") or []:
                # Un but contre son camp ne fait pas un buteur.
                if (str(shot.get("event_type")).lower() == "goal" and not shot.get("is_own_goal")
                        and str(shot.get("team_id")) == team_id):
                    scorers.append(_name((shot.get("player") or {}).get("name")))
    return scorers


def _recent(rows: list[dict[str, Any]], team_id: str, kickoff: datetime) -> list[dict[str, Any]]:
    """Les derniers matchs de l'équipe avant le coup d'envoi."""
    played = [(when, row) for row in rows
              if (when := _kickoff(row.get("kickoff_utc"))) is not None and when < kickoff
              and team_id in (str(row.get("home_team_id")), str(row.get("away_team_id")))]
    played.sort(key=lambda item: item[0], reverse=True)
    return [row for _, row in played[:RECENT_MATCHES]]


def _adjust(lambda_value: float, facts: list[dict[str, Any]], scorers: list[str],
            recent_scorers: list[str]):
    if len(scorers) < MIN_TEAM_GOALS:
        return lambda_value, []
    weights = {_name(f["player_name"]): (_weight(f), f["player_name"]) for f in facts}
    absent, share = [], 0.0
    for key, (weight, player) in sorted(weights.items()):
        goals = scorers.count(key)
        if weight and goals and key in recent_scorers:
            share += weight * goals / len(scorers)
            absent.append({"player_name": player, "goals": goals, "weight": weight})
    reduction = min(REPLACEMENT_EFFECT * share, MAX_REDUCTION)
    return round(lambda_value * (1 - reduction), 4), absent


def build_predictions(root: Path = ROOT, generated_at: datetime | None = None) -> dict[str, Any]:
    current = (generated_at or datetime.now(UTC)).astimezone(UTC)
    processed = root / "data/processed"
    path = processed / "absences/absences.json"
    records = json.loads(path.read_text(encoding="utf-8"))["records"] if path.is_file() else []
    cache: dict[str, tuple] = {}
    matches: dict[str, Any] = {}
    for record in records:
        slug, match_id = record.get("competition_slug"), str(record.get("match_id"))
        if slug not in cache:
            history = _read_rows(processed / "matches" / f"{slug}.json")
            upcoming = _read_rows(processed / "matches_future" / f"{slug}.json")
            shots = []
            for chunk in sorted((processed / "match-analytics").glob(f"*/{slug}/*.json")):
                data = json.loads(chunk.read_text(encoding="utf-8"))
                shots += data.get("matches", []) if isinstance(data, dict) else data
            fixtures = {str(r.get("match_id") or r.get("provider_match_id")): r for r in upcoming + history}
            cache[slug] = history, fixtures, shots
        history, fixtures, shots = cache[slug]
        fixture = fixtures.get(match_id)
        kickoff = _kickoff((fixture or {}).get("kickoff_utc"))
        checked = _kickoff(record.get("checked_at_utc"))
        if kickoff is None or checked is None or checked >= kickoff:
            continue
        base = calculate_smoothed_lambdas(history, fixture)
        if base["status"] != "estimated":
            continue
        adjusted, absent = {}, {}
        for side in ("home", "away"):
            facts = [f for f in record.get("facts", []) if f.get("team_side") == side]
            scorers = _goals(shots, str(fixture.get(f"{side}_team_id")), kickoff)
            team_id = str(fixture.get(f"{side}_team_id"))
            recent = _goals(_recent(shots, team_id, kickoff), team_id, kickoff)
            adjusted[side], absent[side] = _adjust(base[f"lambda_{side}"], facts, scorers, recent)
        item = {
            "match_id": match_id, "competition_slug": slug,
            "kickoff_utc": fixture.get("kickoff_utc"), "season": fixture.get("season"),
            "tested_competition": slug in TESTED_COMPETITIONS,
            "home_team": fixture.get("home_team"), "away_team": fixture.get("away_team"),
            "absences_checked_at_utc": record.get("checked_at_utc"),
            "coverage": record.get("coverage"),
            "v4": {"lambda_home": base["lambda_home"], "lambda_away": base["lambda_away"],
                   "markets": _probabilities(base["lambda_home"], base["lambda_away"])},
            "lambda_home": adjusted["home"], "lambda_away": adjusted["away"],
            "markets": _probabilities(adjusted["home"], adjusted["away"]),
            "absent_scorers": absent,
        }
        if fixture.get("home_score") is not None and fixture.get("away_score") is not None:
            item["actual_score"] = {"home": fixture["home_score"], "away": fixture["away_score"]}
        matches[match_id] = item
    return {"schema_version": 1, "engine": "v5_absences",
            "generated_at_utc": current.isoformat().replace("+00:00", "Z"), "matches": matches}


def main() -> int:
    argparse.ArgumentParser().parse_args()
    target = ROOT / OUTPUT_NAME
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = build_predictions()
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"V5 absences : {len(payload['matches'])} matchs")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
