"""Moteur spécialisé BTTS V1 — fréquences historiques pré-match, sans Poisson.

La valeur combinée est le produit des deux fréquences : les deux équipes doivent marquer.
Sélection : OUI si elle atteint 65 % ; NON si elle est strictement inférieure à 50 % ;
sinon NEUTRE si l’historique est suffisant.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pronofoot.over_1_5_v1 import _load_future_fixtures, _load_historical_matches, _parse_utc, _read_json
from pronofoot.status import ROOT

DEFAULT_CONFIG = {
    "schema_version": 1,
    "engine": "BTTS V1 · équipe marque",
    "market": "team_to_score",
    "model": "historical_same_competition_season_venue_team_scoring_frequency_v1",
    "selection": {"minimum_frequency_pct": 65, "no_threshold_pct": 50, "minimum_matches_per_team": 2},
}


def _selection_config(config: dict[str, Any]) -> tuple[float, float, int]:
    selection = config.get("selection")
    if not isinstance(selection, dict):
        selection = {}
    threshold = selection.get("minimum_frequency_pct", 65)
    no_threshold = selection.get("no_threshold_pct", 50)
    minimum = selection.get("minimum_matches_per_team", 2)
    if isinstance(threshold, bool) or not isinstance(threshold, (int, float)) or not 0 <= threshold <= 100:
        raise ValueError("selection.minimum_frequency_pct doit être compris entre 0 et 100.")
    if isinstance(no_threshold, bool) or not isinstance(no_threshold, (int, float)) or not 0 <= no_threshold < threshold:
        raise ValueError("selection.no_threshold_pct doit être compris entre 0 et le seuil OUI (exclu).")
    if isinstance(minimum, bool) or not isinstance(minimum, int) or minimum < 1:
        raise ValueError("selection.minimum_matches_per_team doit être un entier positif.")
    return float(threshold), float(no_threshold), minimum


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

    # Au plus les dix rencontres admissibles les plus récentes dans le bon contexte.
    eligible.sort(key=lambda item: item[0], reverse=True)
    selected = [row for _, row in eligible[:10]]
    played = len(selected)
    scored = sum(
        int(row["home_score"] if venue == "home" else row["away_score"]) >= 1
        for row in selected
    )
    return {
        "venue": venue, "team_scored_count": scored, "matches_count": played,
        "sample_limit": 10,
        "frequency_pct": round(scored * 100 / played, 2) if played else None,
    }


def build_btts_predictions(
    goal_predictions: dict[str, Any], history_matches: list[dict[str, Any]],
    config: dict[str, Any] | None = None, now: datetime | None = None,
) -> dict[str, Any]:
    """Build BTTS candidates from earlier same-competition/season home and away frequencies."""
    settings = config if isinstance(config, dict) else DEFAULT_CONFIG
    threshold, no_threshold, minimum = _selection_config(settings)
    source_matches = goal_predictions.get("matches", {})
    if not isinstance(source_matches, dict):
        source_matches = {}
    output: dict[str, dict[str, Any]] = {}
    quality = {"fixtures_received": len(source_matches), "fixtures_evaluated": 0,
               "selection_candidates": 0, "below_threshold": 0,
               "selection_no_verdicts": 0, "selection_neutral_verdicts": 0,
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
            home["frequency_pct"] * away["frequency_pct"] / 100, 2
        )
        home_pct, away_pct = home["frequency_pct"], away["frequency_pct"]
        if min(home["matches_count"], away["matches_count"]) < minimum or combined is None:
            status = "insufficient_history"
            reason = "Historique domicile ou extérieur insuffisant dans cette compétition et cette saison."
            selection_rule = "insufficient_history"
            quality["insufficient_history"] += 1
        elif combined >= threshold:
            status = "candidate"
            reason = f"Le produit des deux fréquences historiques atteint le seuil OUI de {threshold:g} %."
            selection_rule = "combined_product_gte_threshold"
            quality["selection_candidates"] += 1
        elif combined < no_threshold:
            status = "below_threshold"
            reason = f"Le produit des deux fréquences historiques est strictement inférieur au seuil NON de {no_threshold:g} %."
            selection_rule = "combined_product_lt_no_threshold"
            quality["below_threshold"] += 1
            quality["selection_no_verdicts"] += 1
        else:
            status = "below_threshold"
            reason = f"Le produit est compris entre {no_threshold:g} % inclus et {threshold:g} % exclu : NEUTRE."
            selection_rule = "combined_product_between_thresholds_neutral"
            quality["below_threshold"] += 1
            quality["selection_neutral_verdicts"] += 1
        selection_verdict = None
        if status != "insufficient_history":
            selection_verdict = "yes" if combined >= threshold else "no" if combined < no_threshold else "neutral"
        quality["fixtures_evaluated"] += 1
        output[str(match_id)] = {
            "match_id": str(fixture.get("match_id") or match_id),
            "competition_slug": competition, "season": season,
            "kickoff_utc": fixture.get("kickoff_utc"),
            "home_team": fixture.get("home_team"), "away_team": fixture.get("away_team"),
            "market": "team_to_score",
            "historical_frequency": {"home_team_home": home, "away_team_away": away,
                                     "combined_mean_pct": combined, "combination": "product"},
            "selection_threshold_pct": threshold, "selection_no_threshold_pct": no_threshold,
            "minimum_matches_per_side": minimum,
            "selection_status": status, "selection_verdict": selection_verdict, "selection_reason": reason,
            "selection_rule": selection_rule,
            "metric_type": "historical_frequency_not_prediction_probability",
            "calibration_status": "not_applicable_no_probability_model",
            "history_cutoff_exclusive_utc": fixture.get("kickoff_utc"),
            "history_scope": "up_to_10_most_recent_same_competition_same_season_venue_matches_strictly_before_kickoff",
            "history_sample_limit": 10,
        }
    current = (now or datetime.now(UTC)).astimezone(UTC)
    return {
        "schema_version": 1, "engine": "BTTS V1",
        "model": "historical_same_competition_season_venue_team_scoring_frequency_v1",
        "market": "team_to_score",
        "generated_at_utc": current.isoformat().replace("+00:00", "Z"),
        "source": "data/processed/matches/*.json + data/processed/matches_future/*.json",
        "selection_parameters": {
            "minimum_frequency_pct": threshold,
            "no_threshold_pct": no_threshold,
            "minimum_matches_per_team": minimum,
            "maximum_matches_per_team": 10,
            "aggregation": "product_home_venue_and_away_venue_frequencies",
            "standard_rule": "combined_product_gte_threshold",
            "no_rule": "combined_product_strictly_lt_no_threshold",
            "neutral_rule": "combined_product_gte_no_threshold_and_lt_threshold",
        },
        "metric_type": "historical_frequency_not_prediction_probability",
        "matches": output, "quality": quality,
    }


def write_btts_predictions(root: Path = ROOT, now: datetime | None = None) -> dict[str, Any]:
    base = Path(root)
    fixtures, fixture_quality = _load_future_fixtures(base / "data/processed/matches_future", now)
    config = _read_json(base / "config/btts-v1.json", DEFAULT_CONFIG)
    history, history_quality = _load_historical_matches(base / "data/processed/matches")
    payload = build_btts_predictions(fixtures, history, config, now)
    payload["history_quality"] = history_quality
    payload["fixture_quality"] = fixture_quality
    output = base / "data/processed/btts-v1-predictions.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return payload


def main() -> None:
    payload = write_btts_predictions()
    q = payload["quality"]
    print(f"BTTS V1 : {q['selection_candidates']} candidats, {q['fixtures_evaluated']} matchs évalués, "
          f"{q['insufficient_history']} historiques insuffisants. Fréquences historiques, sans Poisson.")


if __name__ == "__main__":
    main()
