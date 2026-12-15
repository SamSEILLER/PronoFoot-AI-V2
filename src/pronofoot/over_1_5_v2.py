"""O15 V2 — dedicated, leakage-safe Poisson engine.

The model estimates venue-specific expected goals using smoothed attack and
opponent-defence rates relative to the same competition's pre-match venue
baselines. It deliberately does not call the legacy shared V2 market engine.
"""
from __future__ import annotations

import json
import math
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pronofoot.season_stats import (
    _pre_match_kickoff,
    _read_json,
    _season_key,
    build_pre_match_features,
)
from pronofoot.status import ROOT
from pronofoot.selection_rules import NO_RULE_TEXT, apply_frequency_selection, build_historical_frequencies

DEFAULT_CONFIG: dict[str, Any] = {
    "schema_version": 1,
    "engine": "O15 V2",
    "market": "over_1_5",
    "model": "interface_base_lambdas_plus_independent_poisson_o15_v1",
    "selection": {"minimum_probability_pct": 65.0},
    "estimation": {
        "minimum_team_venue_matches": 2,
        "maximum_team_venue_matches": 4,
        "prior_matches": 5.0,
    },
}
FINISHED_STATUSES = {"finished", "ft", "full_time", "full-time", "fulltime", "ended", "completed"}
FIXTURE_STATUSES = {"scheduled", "upcoming", "not_started", "not started", "not-started", "timed", "ns"}


def _valid_rate(value: Any) -> bool:
    return (
        isinstance(value, (int, float)) and not isinstance(value, bool)
        and math.isfinite(value) and value >= 0
    )


def over_1_5_probability(lambda_home: float, lambda_away: float) -> float:
    """Return P(total goals >= 2) for independent Poisson team goal counts."""
    if not _valid_rate(lambda_home) or not _valid_rate(lambda_away):
        raise ValueError("Les lambdas doivent être des nombres finis positifs ou nuls.")
    total = float(lambda_home) + float(lambda_away)
    return max(0.0, min(1.0, 1.0 - math.exp(-total) * (1.0 + total)))


def _smoothed_rate(stats: dict[str, Any], field: str, baseline: float,
                   prior_matches: float) -> float | None:
    played = stats.get("played")
    rate = stats.get(field)
    if not isinstance(played, int) or isinstance(played, bool) or played < 0:
        return None
    if not _valid_rate(baseline) or not _valid_rate(prior_matches) or prior_matches <= 0:
        return None
    if played == 0:
        return float(baseline)
    if not _valid_rate(rate):
        return None
    return (float(rate) * played + float(baseline) * prior_matches) / (played + prior_matches)


def _sample_level(home_n: int, away_n: int, league_n: int) -> str:
    smallest = min(home_n, away_n)
    if smallest >= 10 and league_n >= 20:
        return "high"
    if smallest >= 5 and league_n >= 10:
        return "medium"
    return "low"


def estimate_expected_goals(
    features: dict[str, Any],
    *,
    minimum_team_venue_matches: int = 2,
    prior_matches: float = 5.0,
) -> dict[str, Any]:
    """Estimate home/away lambdas from pre-match venue rates and league baselines.

    Home lambda = league home-goal baseline × home attack strength × away
    defensive weakness. Away lambda is calculated symmetrically.
    Every rate is smoothed toward the matching competition venue baseline.
    """
    if not isinstance(features, dict):
        raise TypeError("features doit être un dictionnaire.")
    if (isinstance(minimum_team_venue_matches, bool)
            or not isinstance(minimum_team_venue_matches, int)
            or minimum_team_venue_matches < 1):
        raise ValueError("minimum_team_venue_matches doit être un entier positif.")
    if not _valid_rate(prior_matches) or prior_matches <= 0:
        raise ValueError("prior_matches doit être strictement positif.")

    home = features.get("home")
    away = features.get("away")
    competition = features.get("competition")
    if not all(isinstance(item, dict) for item in (home, away, competition)):
        return {"status": "unavailable", "reason": "invalid_features"}

    home_venue = home.get("venue")
    away_venue = away.get("venue")
    league_home = competition.get("home")
    league_away = competition.get("away")
    if not all(isinstance(item, dict) for item in (home_venue, away_venue, league_home, league_away)):
        return {"status": "unavailable", "reason": "missing_venue_features"}

    home_n, away_n = home_venue.get("played"), away_venue.get("played")
    league_home_n, league_away_n = league_home.get("played"), league_away.get("played")
    if any(isinstance(n, bool) or not isinstance(n, int) for n in
           (home_n, away_n, league_home_n, league_away_n)):
        return {"status": "unavailable", "reason": "invalid_sample_counts"}
    league_n = min(league_home_n, league_away_n)
    if home_n < minimum_team_venue_matches or away_n < minimum_team_venue_matches:
        return {"status": "unavailable", "reason": "insufficient_team_venue_history",
                "samples": {"home": home_n, "away": away_n, "competition": league_n}}

    baseline_home = league_home.get("goals_for_per_match")
    baseline_away = league_away.get("goals_for_per_match")
    if not _valid_rate(baseline_home) or not _valid_rate(baseline_away) or baseline_home <= 0 or baseline_away <= 0:
        return {"status": "unavailable", "reason": "invalid_competition_baseline"}

    home_attack = _smoothed_rate(home_venue, "goals_for_per_match", baseline_home, prior_matches)
    away_defence = _smoothed_rate(away_venue, "goals_against_per_match", baseline_home, prior_matches)
    away_attack = _smoothed_rate(away_venue, "goals_for_per_match", baseline_away, prior_matches)
    home_defence = _smoothed_rate(home_venue, "goals_against_per_match", baseline_away, prior_matches)
    rates = (home_attack, away_defence, away_attack, home_defence)
    if any(value is None for value in rates):
        return {"status": "unavailable", "reason": "invalid_team_rates"}

    lambda_home = float(baseline_home) * (home_attack / baseline_home) * (away_defence / baseline_home)
    lambda_away = float(baseline_away) * (away_attack / baseline_away) * (home_defence / baseline_away)
    if not all(math.isfinite(value) and value >= 0 for value in (lambda_home, lambda_away)):
        return {"status": "unavailable", "reason": "invalid_expected_goals"}

    return {
        "status": "estimated",
        "model": DEFAULT_CONFIG["model"],
        "lambda_home": round(lambda_home, 4),
        "lambda_away": round(lambda_away, 4),
        "lambda_total": round(lambda_home + lambda_away, 4),
                "samples": {"home_venue": home_n, "away_venue": away_n, "competition": league_n},
        "sample_level": _sample_level(home_n, away_n, league_n),
        "prior_matches": float(prior_matches),
        "competition_baselines": {
            "home_goals_per_match": round(float(baseline_home), 4),
            "away_goals_per_match": round(float(baseline_away), 4),
        },
        "method": "league_venue_baseline_times_smoothed_attack_strength_times_smoothed_opponent_defensive_weakness",
        "calibration_status": "not_calibrated",
    }


def predict_o15(
    expected_goals: dict[str, Any],
    minimum_probability_pct: float = 65.0,
) -> dict[str, Any]:
    if (not _valid_rate(minimum_probability_pct) or minimum_probability_pct > 100):
        raise ValueError("minimum_probability_pct doit être compris entre 0 et 100.")
    if not isinstance(expected_goals, dict) or expected_goals.get("status") != "estimated":
        return {"status": "unavailable", "reason": "expected_goals_unavailable"}
    try:
        probability = over_1_5_probability(
            expected_goals.get("lambda_home"), expected_goals.get("lambda_away")
        )
    except ValueError:
        return {"status": "unavailable", "reason": "invalid_expected_goals"}
    percentage = round(probability * 100, 2)
    return {
        "status": "available",
        "market": "over_1_5",
        "probability_yes": percentage,
        "probability_no": round(100 - percentage, 2),
        "threshold_pct": float(minimum_probability_pct),
        "selection": "OUI" if percentage >= minimum_probability_pct else "NON" if round(100 - percentage, 2) > 70.0 else "NEUTRE",
        "calibration_status": "not_calibrated",
    }


def _load_competition_rows(base: Path, configured: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    history: list[dict[str, Any]] = []
    fixtures: list[dict[str, Any]] = []
    quality = {"source_files_missing": [], "source_files_invalid": [], "competitions_loaded": 0}
    for item in configured:
        slug = item.get("slug") if isinstance(item, dict) else None
        if not isinstance(slug, str) or not slug:
            continue
        loaded: dict[str, list[dict[str, Any]]] = {"matches": [], "matches_future": []}
        for folder in loaded:
            label = f"data/processed/{folder}/{slug}.json"
            path = base / label
            if not path.exists():
                quality["source_files_missing"].append(label)
                continue
            rows = _read_json(path, [], quality, label)
            if not isinstance(rows, list):
                quality["source_files_invalid"].append(label)
                continue
            loaded[folder] = [row for row in rows if isinstance(row, dict)]
        seasons = {
            str(row.get("season")).strip()
            for row in loaded["matches"] + loaded["matches_future"]
            if isinstance(row.get("season"), str) and row.get("season").strip()
        }
        if not seasons:
            continue
        selected = max(seasons, key=_season_key)
        history.extend(row for row in loaded["matches"]
                       if str(row.get("season", "")).strip() == selected)
        fixtures.extend(row for row in loaded["matches_future"]
                        if str(row.get("season", "")).strip() == selected)
        quality["competitions_loaded"] += 1
    return history, fixtures, quality


def _interface_base_expected_goals(
    history: list[dict[str, Any]], fixture: dict[str, Any], *,
    minimum_team_venue_matches: int = 2, maximum_team_venue_matches: int = 4,
    prior_matches: float = 5.0, 
) -> dict[str, Any]:
    """Mirror the interface base-lambda calculation exactly for O15 V2.

    Competition reference: 80 latest finished matches; team form: 4 latest
    home appearances for the home team and 4 latest away appearances for the
    away team. All rows must belong to the same competition and season and
    have a kickoff strictly earlier than the target fixture.
    """
    kickoff = _pre_match_kickoff(fixture.get("kickoff_utc"))
    competition = fixture.get("competition_slug")
    season = str(fixture.get("season") or "")
    if kickoff is None or not competition or not season:
        return {"status": "unavailable", "reason": "invalid_fixture_context"}
    eligible = []
    for row in history:
        row_kickoff = _pre_match_kickoff(row.get("kickoff_utc"))
        if (row.get("competition_slug") != competition
                or str(row.get("season") or "") != season
                or row_kickoff is None or row_kickoff >= kickoff
                or str(row.get("status", "")).strip().lower() not in FINISHED_STATUSES
                or not _valid_rate(row.get("home_score"))
                or not _valid_rate(row.get("away_score"))):
            continue
        eligible.append(row)
    eligible.sort(key=lambda row: _pre_match_kickoff(row["kickoff_utc"]), reverse=True)
    league = eligible[:80]
    home_id, away_id = str(fixture.get("home_team_id") or ""), str(fixture.get("away_team_id") or "")
    home_rows = [row for row in eligible if str(row.get("home_team_id") or "") == home_id][:maximum_team_venue_matches]
    away_rows = [row for row in eligible if str(row.get("away_team_id") or "") == away_id][:maximum_team_venue_matches]
    if len(league) < 30:
        return {"status": "unavailable", "reason": "insufficient_competition_history",
                "samples": {"home_venue": len(home_rows), "away_venue": len(away_rows),
                            "competition": len(league)}}
    if len(home_rows) < minimum_team_venue_matches or len(away_rows) < minimum_team_venue_matches:
        return {"status": "unavailable", "reason": "insufficient_team_venue_history",
                "samples": {"home_venue": len(home_rows), "away_venue": len(away_rows),
                            "competition": len(league)}}

    league_home_avg = sum(float(row["home_score"]) for row in league) / len(league)
    league_away_avg = sum(float(row["away_score"]) for row in league) / len(league)
    if league_home_avg <= 0 or league_away_avg <= 0:
        return {"status": "unavailable", "reason": "invalid_competition_baseline"}

    def strength(rows: list[dict[str, Any]], goals_field: str, baseline: float) -> float:
        goals = sum(float(row[goals_field]) for row in rows)
        count = len(rows)
        return ((goals + prior_matches * baseline) / (count + prior_matches)) / baseline

    home_attack = strength(home_rows, "home_score", league_home_avg)
    away_defence = strength(away_rows, "home_score", league_home_avg)
    away_attack = strength(away_rows, "away_score", league_away_avg)
    home_defence = strength(home_rows, "away_score", league_away_avg)
    lambda_home = league_home_avg * home_attack * away_defence
    lambda_away = league_away_avg * away_attack * home_defence
    return {
        "status": "estimated", "model": "interface_base_lambdas_v1",
        "lambda_home": round(lambda_home, 4), "lambda_away": round(lambda_away, 4),
        "lambda_total": round(lambda_home + lambda_away, 4),
        "strengths": {
            "home_attack": round(home_attack, 4),
            "away_defence": round(away_defence, 4),
            "away_attack": round(away_attack, 4),
            "home_defence": round(home_defence, 4),
        },
        "samples": {"home_venue": len(home_rows), "away_venue": len(away_rows),
                    "competition": len(league)},
        "sample_level": _sample_level(len(home_rows), len(away_rows), len(league)),
        "prior_matches": float(prior_matches),
        "competition_baselines": {
            "home_goals_per_match": round(league_home_avg, 4),
            "away_goals_per_match": round(league_away_avg, 4),
        },
        "method": "interface_base_80_competition_matches_4_team_venue_matches_smoothed_prior_5",
        "calibration_status": "not_calibrated",
    }


def build_predictions(root: Path | str | None = None, now: datetime | None = None) -> dict[str, Any]:
    base = Path(root) if root is not None else ROOT
    config = _read_json(base / "config/o15-v2.json", DEFAULT_CONFIG)
    if not isinstance(config, dict):
        config = DEFAULT_CONFIG
    selection = config.get("selection") if isinstance(config.get("selection"), dict) else {}
    estimation = config.get("estimation") if isinstance(config.get("estimation"), dict) else {}
    threshold = selection.get("minimum_probability_pct", 65.0)
    minimum_team = estimation.get("minimum_team_venue_matches", 2)
    maximum_team = estimation.get("maximum_team_venue_matches", 4)
    prior = estimation.get("prior_matches", 5.0)
    # Validate settings before processing a potentially large fixture set.
    if not _valid_rate(threshold) or threshold > 100:
        raise ValueError("Configuration O15 V2: seuil invalide.")
    if (isinstance(minimum_team, bool) or not isinstance(minimum_team, int) or minimum_team < 1
            or isinstance(maximum_team, bool) or not isinstance(maximum_team, int)
            or maximum_team < minimum_team
            or not _valid_rate(prior) or prior <= 0):
        raise ValueError("Configuration O15 V2: paramètres d'estimation invalides.")

    competitions_config = _read_json(base / "config/competitions.json", {})
    if not isinstance(competitions_config, dict) or not isinstance(competitions_config.get("competitions"), list):
        raise ValueError("config/competitions.json absent ou invalide.")
    history, fixtures, source_quality = _load_competition_rows(
        base, competitions_config["competitions"]
    )
    feature_payload = build_pre_match_features([*history, *fixtures])
    predictions: dict[str, Any] = {}
    skipped = 0
    for fixture in fixtures:
        if str(fixture.get("status", "")).strip().lower() not in FIXTURE_STATUSES:
            continue
        match_id = fixture.get("match_id") or fixture.get("provider_match_id")
        if match_id is None or not str(match_id).strip():
            skipped += 1
            continue
        key = str(match_id)
        feature = feature_payload["matches"].get(key)
        if feature is None:
            skipped += 1
            continue
        # O15 V2 must consume the same base lambdas as the web interface.
        # The feature builder remains the source for historical-frequency rules only.
        expected = _interface_base_expected_goals(
            history, fixture,
            minimum_team_venue_matches=minimum_team,
            maximum_team_venue_matches=maximum_team,
            prior_matches=float(prior),
        )
        frequencies = build_historical_frequencies(feature, "over_1_5")
        market = predict_o15(expected, float(threshold))
        market = apply_frequency_selection(market, frequencies, float(threshold), "over_1_5")
        predictions[key] = {
            "match_id": key,
            "competition_slug": fixture.get("competition_slug"),
            "season": fixture.get("season"),
            "kickoff_utc": fixture.get("kickoff_utc"),
            "home_team": fixture.get("home_team"),
            "away_team": fixture.get("away_team"),
            "history_cutoff_exclusive_utc": fixture.get("kickoff_utc"),
            "expected_goals": expected,
            **market,
        }

    current = (now or datetime.now(UTC)).astimezone(UTC)
    available = sum(item.get("status") == "available" for item in predictions.values())
    selected = sum(item.get("selection") == "OUI" for item in predictions.values())
    selected_non = sum(item.get("selection") == "NON" for item in predictions.values())
    selected_neutral = sum(item.get("selection") == "NEUTRE" for item in predictions.values())
    return {
        "schema_version": 1,
        "engine": "O15 V2",
        "model": DEFAULT_CONFIG["model"],
        "generated_at_utc": current.isoformat().replace("+00:00", "Z"),
        "scope": "same_competition_same_season_strictly_prior_matches",
        "selection": {"minimum_probability_pct": float(threshold), "no_threshold_pct": 70.0, "no_rule": NO_RULE_TEXT},
        "estimation": {
            "minimum_team_venue_matches": minimum_team,
            "prior_matches": float(prior),
            "competition_reference_matches": 80,
            "team_venue_reference_matches": 4,
            "lambda_source": "interface_base_calculation",
            "minimum_competition_matches": 30,
        },
        "calibration_status": "not_calibrated",
        "matches": predictions,
        "quality": {
            "history_matches_loaded": len(history),
            "fixtures_loaded": len(fixtures),
            "fixtures_with_records": len(predictions),
            "fixtures_without_features": skipped,
            "fixtures_with_probability": available,
            "selected_oui": selected,
            "selected_non": selected_non,
            "selected_neutral": selected_neutral,
            "fixtures_insufficient_or_invalid_history": len(predictions) - available,
            "feature_builder": feature_payload["quality"],
            **source_quality,
        },
    }


def write_predictions(root: Path | str | None = None, now: datetime | None = None) -> dict[str, Any]:
    base = Path(root) if root is not None else ROOT
    payload = build_predictions(base, now=now)
    output = base / "data/processed/o15-v2-predictions.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return payload


def main() -> None:
    payload = write_predictions()
    quality = payload["quality"]
    print(
        f"O15 V2 : {quality['fixtures_with_probability']}/{quality['fixtures_with_records']} "
        f"probabilités calculées, {quality['selected_oui']} sélections OUI, "
        f"{quality['fixtures_insufficient_or_invalid_history']} sans historique suffisant."
    )


if __name__ == "__main__":
    main()
