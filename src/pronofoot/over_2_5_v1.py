"""Moteur spécialisé O25 V1 — fréquences historiques pré-match, sans Poisson."""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pronofoot.over_1_5_v1 import _load_historical_matches, _parse_utc, _read_json
from pronofoot.status import ROOT

DEFAULT_CONFIG = {
    "schema_version": 1,
    "engine": "O25 V1",
    "market": "over_2_5",
    "model": "historical_same_competition_season_venue_frequency_v1",
    "selection": {"minimum_frequency_pct": 65, "exception_frequency_pct": 75, "exception_floor_pct": 60, "exception_inclusive": True, "minimum_matches_per_team": 2},
}


def _selection_config(config: dict[str, Any]) -> tuple[float, float, float, bool, int]:
    selection = config.get("selection")
    if not isinstance(selection, dict):
        selection = {}
    threshold = selection.get("minimum_frequency_pct", 65)
    exception_threshold = selection.get("exception_frequency_pct", 75)
    exception_floor = selection.get("exception_floor_pct", 60)
    exception_inclusive = selection.get("exception_inclusive", True)
    minimum = selection.get("minimum_matches_per_team", 5)
    if isinstance(threshold, bool) or not isinstance(threshold, (int, float)) or not 0 <= threshold <= 100:
        raise ValueError("selection.minimum_frequency_pct doit être compris entre 0 et 100.")
    if isinstance(minimum, bool) or not isinstance(minimum, int) or minimum < 1:
        raise ValueError("selection.minimum_matches_per_team doit être un entier positif.")
    for name, value in (("exception_frequency_pct", exception_threshold), ("exception_floor_pct", exception_floor)):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 100:
            raise ValueError(f"selection.{name} doit être compris entre 0 et 100.")
    if not isinstance(exception_inclusive, bool):
        raise ValueError("selection.exception_inclusive doit être un booléen.")
    return float(threshold), float(exception_threshold), float(exception_floor), exception_inclusive, minimum


def _side_frequency(
    history: list[dict[str, Any]], competition: str, season: str, team_id: str,
    venue: str, cutoff: datetime,
) -> dict[str, Any]:
    eligible: list[tuple[datetime, dict[str, Any]]] = []
    for row in history:
        if row.get("competition_slug") != competition or row.get("season") != season:
            continue
        kickoff = _parse_utc(row.get("kickoff_utc"))
        if kickoff is None or kickoff >= cutoff:
            continue
        relevant = (
            str(row.get("home_team_id")) == team_id if venue == "home"
            else str(row.get("away_team_id")) == team_id
        )
        if relevant:
            eligible.append((kickoff, row))
    # Les dix rencontres admissibles les plus récentes dans le bon contexte uniquement.
    eligible.sort(key=lambda item: item[0], reverse=True)
    selected = [row for _, row in eligible[:10]]
    played = len(selected)
    over = sum(
        1 for row in selected
        if int(row["home_score"]) + int(row["away_score"]) >= 3
    )
    return {
        "venue": venue, "over_2_5_count": over, "matches_count": played,
        "sample_limit": 10,
        "frequency_pct": round(over * 100 / played, 2) if played else None,
    }


def build_o25_predictions(
    goal_predictions: dict[str, Any], history_matches: list[dict[str, Any]],
    config: dict[str, Any] | None = None, now: datetime | None = None,
) -> dict[str, Any]:
    """Build O25 candidates from earlier same-competition/season home and away frequencies."""
    settings = config if isinstance(config, dict) else DEFAULT_CONFIG
    threshold, exception_threshold, exception_floor, exception_inclusive, minimum = _selection_config(settings)
    source_matches = goal_predictions.get("matches", {})
    if not isinstance(source_matches, dict):
        source_matches = {}
    output: dict[str, dict[str, Any]] = {}
    quality = {"fixtures_received": len(source_matches), "fixtures_evaluated": 0,
               "selection_candidates": 0, "below_threshold": 0,
               "insufficient_history": 0, "invalid_fixtures": 0}
    for match_id, fixture in source_matches.items():
        if not isinstance(fixture, dict):
            quality["invalid_fixtures"] += 1
            continue
        kickoff = _parse_utc(fixture.get("kickoff_utc"))
        competition, season = fixture.get("competition_slug"), fixture.get("season")
        home_id, away_id = fixture.get("home_team_id"), fixture.get("away_team_id")
        if not (kickoff and isinstance(competition, str) and isinstance(season, str)
                and home_id and away_id):
            quality["invalid_fixtures"] += 1
            continue
        home = _side_frequency(history_matches, competition, season, str(home_id), "home", kickoff)
        away = _side_frequency(history_matches, competition, season, str(away_id), "away", kickoff)
        combined = None if home["frequency_pct"] is None or away["frequency_pct"] is None else round(
            (home["frequency_pct"] + away["frequency_pct"]) / 2, 2
        )
        home_pct, away_pct = home["frequency_pct"], away["frequency_pct"]
        if min(home["matches_count"], away["matches_count"]) < minimum or combined is None:
            status = "insufficient_history"
            reason = "Historique domicile ou extérieur insuffisant dans cette compétition et cette saison."
            selection_rule = "insufficient_history"
            quality["insufficient_history"] += 1
        elif home_pct >= threshold and away_pct >= threshold:
            status = "candidate"
            reason = "Les deux fréquences historiques atteignent le seuil du marché."
            selection_rule = "both_sides_at_threshold"
            quality["selection_candidates"] += 1
        elif (((home_pct >= exception_threshold if exception_inclusive else home_pct > exception_threshold) and away_pct >= exception_floor)
              or ((away_pct >= exception_threshold if exception_inclusive else away_pct > exception_threshold) and home_pct >= exception_floor)):
            status = "candidate"
            reason = "Exception : une fréquence atteint au moins 75 % et l'autre reste au moins à 60 %."
            selection_rule = "one_side_at_least_75_other_at_least_60"
            quality["selection_candidates"] += 1
        else:
            status = "below_threshold"
            reason = "Les deux fréquences n'atteignent pas le seuil et les conditions de l'exception >=75 % / >=60 % ne sont pas réunies."
            selection_rule = "threshold_and_exception_not_met"
            quality["below_threshold"] += 1
        selection_verdict = None
        if status != "insufficient_history":
            normal_yes = home_pct >= threshold and away_pct >= threshold
            trigger_home = home_pct >= exception_threshold if exception_inclusive else home_pct > exception_threshold
            trigger_away = away_pct >= exception_threshold if exception_inclusive else away_pct > exception_threshold
            exception_yes = (trigger_home and away_pct >= exception_floor) or (trigger_away and home_pct >= exception_floor)
            if normal_yes or exception_yes:
                selection_verdict = "yes"
            elif home_pct <= 100 - threshold and away_pct <= 100 - threshold:
                selection_verdict = "no"
            else:
                selection_verdict = "neutral"
        quality["fixtures_evaluated"] += 1
        output[str(match_id)] = {
            "match_id": str(fixture.get("match_id") or match_id),
            "competition_slug": competition, "season": season,
            "kickoff_utc": fixture.get("kickoff_utc"),
            "home_team": fixture.get("home_team"), "away_team": fixture.get("away_team"),
            "market": "over_2_5",
            "historical_frequency": {"home_team_home": home, "away_team_away": away,
                                     "combined_mean_pct": combined},
            "selection_threshold_pct": threshold, "minimum_matches_per_side": minimum,
            "selection_status": status, "selection_verdict": selection_verdict, "selection_reason": reason,
            "selection_rule": selection_rule,
            "metric_type": "historical_frequency_not_prediction_probability",
            "calibration_status": "not_applicable_no_probability_model",
            "history_cutoff_exclusive_utc": fixture.get("kickoff_utc"),
            "history_scope": "same_competition_same_season_venue_last_10_strictly_before_kickoff",
        }
    current = (now or datetime.now(UTC)).astimezone(UTC)
    return {
        "schema_version": 1, "engine": "O25 V1",
        "model": "historical_same_competition_season_venue_frequency_v1",
        "market": "over_2_5",
        "generated_at_utc": current.isoformat().replace("+00:00", "Z"),
        "source": "data/processed/matches/*.json + data/processed/goal-predictions.json",
        "selection_parameters": {"minimum_frequency_pct": threshold,
                                 "minimum_matches_per_team": minimum,
                                 "maximum_matches_per_team": 10,
                                 "aggregation": "simple_mean_home_venue_and_away_venue_frequencies",
                                 "standard_rule": "both_side_frequencies_gte_threshold",
                                 "exception_rule": "one_side_gte_75_and_other_side_gte_60"},
        "metric_type": "historical_frequency_not_prediction_probability",
        "matches": output, "quality": quality,
    }


def write_o25_predictions(root: Path = ROOT, now: datetime | None = None) -> dict[str, Any]:
    base = Path(root)
    fixtures = _read_json(base / "data/processed/goal-predictions.json", {})
    config = _read_json(base / "config/o25-v1.json", DEFAULT_CONFIG)
    history, history_quality = _load_historical_matches(base / "data/processed/matches")
    payload = build_o25_predictions(fixtures, history, config, now)
    payload["history_quality"] = history_quality
    output = base / "data/processed/o25-v1-predictions.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return payload


def main() -> None:
    payload = write_o25_predictions()
    q = payload["quality"]
    print(f"O25 V1 : {q['selection_candidates']} candidats, {q['fixtures_evaluated']} matchs évalués, "
          f"{q['insufficient_history']} historiques insuffisants. Fréquences historiques, sans Poisson.")


if __name__ == "__main__":
    main()
