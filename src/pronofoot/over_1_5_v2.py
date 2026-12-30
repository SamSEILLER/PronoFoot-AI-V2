"""O15 V2 — dedicated Poisson market engine.

Expected-goal lambdas are supplied by the shared, unsmoothed venue-specific
team averages and same-season competition venue baselines.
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
from pronofoot.lambda_reference import calculate_base_lambdas
from pronofoot.status import ROOT
from pronofoot.selection_rules import NO_RULE_TEXT, apply_frequency_selection
from pronofoot.rest_adjustment import apply_rest_adjustment

DEFAULT_CONFIG: dict[str, Any] = {
    "schema_version": 1,
    "engine": "O15 V2",
    "market": "over_1_5",
    "model": "shared_base_lambdas_independent_poisson_o15_v2",
    "selection": {"minimum_probability_pct": 70.0},
    "estimation": {
        "minimum_team_venue_matches": 1,
        "maximum_team_venue_matches": 5,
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
) -> dict[str, Any]:
    """Estimate lambdas directly from observed venue rates, without smoothing."""
    if not isinstance(features, dict):
        raise TypeError("features doit être un dictionnaire.")
    if (isinstance(minimum_team_venue_matches, bool)
            or not isinstance(minimum_team_venue_matches, int)
            or minimum_team_venue_matches < 1):
        raise ValueError("minimum_team_venue_matches doit être un entier positif.")

    home = features.get("home")
    away = features.get("away")
    competition = features.get("competition")
    if not all(isinstance(item, dict) for item in (home, away, competition)):
        return {"status": "unavailable", "reason": "invalid_features"}

    home_venue, away_venue = home.get("venue"), away.get("venue")
    league_home, league_away = competition.get("home"), competition.get("away")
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
    home_scored = home_venue.get("goals_for_per_match")
    home_conceded = home_venue.get("goals_against_per_match")
    away_scored = away_venue.get("goals_for_per_match")
    away_conceded = away_venue.get("goals_against_per_match")
    rates = (baseline_home, baseline_away, home_scored, home_conceded, away_scored, away_conceded)
    if any(not _valid_rate(value) for value in rates) or baseline_home <= 0 or baseline_away <= 0:
        return {"status": "unavailable", "reason": "invalid_team_or_competition_rates"}

    lambda_home = float(home_scored) * float(away_conceded) / float(baseline_home)
    lambda_away = float(away_scored) * float(home_conceded) / float(baseline_away)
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
        "competition_baselines": {
            "home_goals_per_match": round(float(baseline_home), 4),
            "away_goals_per_match": round(float(baseline_away), 4),
        },
        "method": "observed_team_venue_scoring_and_conceding_averages_divided_by_competition_venue_average",
        "calibration_status": "not_calibrated",
    }


def predict_o15(
    expected_goals: dict[str, Any],
    minimum_probability_pct: float = 70.0,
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
        "selection": "OUI" if percentage >= minimum_probability_pct else "NON" if percentage < 40.0 else "NEUTRE",
        "calibration_status": "not_calibrated",
    }


def _read_weather_payload(base: Path, match_id: str) -> dict[str, Any] | None:
    """Charge la prévision horaire archivée pour le match."""
    for folder in ("weather", "weather_archive"):
        path = base / "data/processed" / folder / (str(match_id) + ".json")
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(payload, dict):
            return payload
    return None


def apply_weather_adjustment(
    result: dict[str, Any], weather_payload: dict[str, Any] | None,
    fixture: dict[str, Any],
) -> dict[str, Any]:
    """Applique un barème météo initial, volontairement prudent et plafonné à -2 %."""
    if not isinstance(result, dict) or result.get("status") != "available":
        return result

    before = float(result["probability_yes"])
    weather = weather_payload if isinstance(weather_payload, dict) else {}
    forecast = weather.get("forecast_hour")
    kickoff = fixture.get("kickoff_utc")
    try:
        kickoff_dt = datetime.fromisoformat(str(kickoff).replace("Z", "+00:00"))
        forecast_dt = datetime.fromisoformat(str(forecast.get("time_utc")).replace("Z", "+00:00")) if isinstance(forecast, dict) else None
    except (TypeError, ValueError):
        kickoff_dt, forecast_dt = None, None

    stadium = weather.get("stadium") if isinstance(weather.get("stadium"), dict) else {}
    location_status = stadium.get("status")
    if (not isinstance(forecast, dict) or kickoff_dt is None or forecast_dt is None
            or kickoff_dt.tzinfo is None or forecast_dt.tzinfo is None
            or abs((forecast_dt - kickoff_dt).total_seconds()) > 5400
            or location_status != "verified"):
        updated = dict(result)
        updated["probability_yes_before_weather_adjustment"] = round(before, 2)
        updated["weather_adjustment"] = {
            "status": "unevaluated", "applied_adjustment_pct": 0.0,
            "raw_total_adjustment_pct": 0.0, "factors": [],
            "reason": "forecast_or_verified_stadium_location_unavailable",
            "collection_stage": weather.get("collection_stage"),
        }
        return updated

    def number(key: str) -> float | None:
        value = forecast.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        return float(value)

    rain = number("precipitation")
    rain_probability = number("precipitation_probability")
    wind = number("wind_speed_10m")
    gusts = number("wind_gusts_10m")
    temperature = number("temperature_2m")
    signals = {
        "precipitation_mm_h": rain,
        "precipitation_probability_pct": rain_probability,
        "wind_speed_kmh": wind,
        "wind_gusts_kmh": gusts,
        "temperature_c": temperature,
    }
    factors: list[dict[str, Any]] = []

    # Pluie : ne pénaliser que si l'intensité est notable ET le risque crédible.
    if rain is not None and rain_probability is not None and rain >= 2.0 and rain_probability >= 60.0:
        penalty = -1.0 if rain > 5.0 else -0.5
        factors.append({"criterion": "precipitation", "value": rain, "probability_pct": rain_probability,
                        "adjustment_pct": penalty, "reason": "rain_intensity_and_probability"})

    # Vent moyen et rafales décrivent le même phénomène : retenir le signal le plus fort.
    wind_penalties = []
    if wind is not None and wind >= 30.0:
        wind_penalties.append((-1.0 if wind >= 40.0 else -0.5, "wind_speed_10m", wind))
    if gusts is not None and gusts >= 50.0:
        wind_penalties.append((-1.0 if gusts >= 65.0 else -0.5, "wind_gusts_10m", gusts))
    if wind_penalties:
        penalty, source, value = min(wind_penalties, key=lambda item: item[0])
        factors.append({"criterion": "wind", "source": source, "value": value,
                        "adjustment_pct": penalty, "reason": "strongest_wind_signal_only"})

    if temperature is not None and (temperature < 0.0 or temperature > 32.0):
        factors.append({"criterion": "temperature", "value": temperature,
                        "adjustment_pct": -0.5, "reason": "temperature_extreme"})

    raw_total = sum(float(item["adjustment_pct"]) for item in factors)
    applied = max(-2.0, min(0.0, raw_total))
    after = round(max(0.0, min(100.0, before * (1.0 + applied / 100.0))), 2)
    updated = dict(result)
    updated["probability_yes_before_weather_adjustment"] = round(before, 2)
    updated["probability_yes"] = after
    updated["probability_no"] = round(100.0 - after, 2)
    threshold = float(updated.get("threshold_pct", 70.0))
    updated["selection"] = "OUI" if after >= threshold else "NON" if after < 40.0 else "NEUTRE"
    updated["weather_adjustment"] = {
        "status": "available" if all(value is not None for value in signals.values()) else "partial",
        "signals": signals, "factors": factors,
        "raw_total_adjustment_pct": round(raw_total, 2),
        "applied_adjustment_pct": round(applied, 2),
        "maximum_penalty_pct": -2.0,
        "method": "conservative_proportional_probability_penalty",
        "collection_stage": weather.get("collection_stage"),
        "retrieved_at_utc": weather.get("retrieved_at_utc") or weather.get("updated_at_utc"),
        "forecast_time_utc": forecast.get("time_utc"),
        "location_status": location_status,
        "provider": weather.get("provider", "Open-Meteo"),
        "calibration_status": "experimental_not_calibrated",
    }
    return updated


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


def build_predictions(root: Path | str | None = None, now: datetime | None = None) -> dict[str, Any]:
    base = Path(root) if root is not None else ROOT
    config = _read_json(base / "config/o15-v2.json", DEFAULT_CONFIG)
    if not isinstance(config, dict):
        config = DEFAULT_CONFIG
    selection = config.get("selection") if isinstance(config.get("selection"), dict) else {}
    estimation = config.get("estimation") if isinstance(config.get("estimation"), dict) else {}
    threshold = selection.get("minimum_probability_pct", 70.0)
    minimum_team = estimation.get("minimum_team_venue_matches", 2)
        # Validate settings before processing a potentially large fixture set.
    if not _valid_rate(threshold) or threshold > 100:
        raise ValueError("Configuration O15 V2: seuil invalide.")
    if isinstance(minimum_team, bool) or not isinstance(minimum_team, int) or minimum_team < 1:
        raise ValueError("Configuration O15 V2: minimum_team_venue_matches invalide.")

    competitions_config = _read_json(base / "config/competitions.json", {})
    if not isinstance(competitions_config, dict) or not isinstance(competitions_config.get("competitions"), list):
        raise ValueError("config/competitions.json absent ou invalide.")
    history, fixtures, source_quality = _load_competition_rows(
        base, competitions_config["competitions"]
    )
    current = (now or datetime.now(UTC)).astimezone(UTC)
    eligible_fixtures: list[dict[str, Any]] = []
    fixtures_past_or_started = 0
    fixtures_invalid_kickoff = 0
    fixtures_invalid_status = 0
    for fixture in fixtures:
        if str(fixture.get("status", "")).strip().lower() not in FIXTURE_STATUSES:
            fixtures_invalid_status += 1
            continue
        kickoff = _pre_match_kickoff(fixture.get("kickoff_utc"))
        if kickoff is None:
            fixtures_invalid_kickoff += 1
            continue
        if kickoff.astimezone(UTC) <= current:
            fixtures_past_or_started += 1
            continue
        eligible_fixtures.append(fixture)

    feature_payload = build_pre_match_features([*history, *eligible_fixtures])
    predictions: dict[str, Any] = {}
    skipped = 0
    for fixture in eligible_fixtures:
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
        expected = calculate_base_lambdas(history, fixture)
        frequencies = None
        market = predict_o15(expected, float(threshold))
        market = apply_rest_adjustment(market, history, fixture)
        weather_payload = _read_weather_payload(base, key)
        market = apply_weather_adjustment(market, weather_payload, fixture)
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
        "selection": {"minimum_probability_pct": float(threshold), "no_threshold_pct": 60.0, "no_rule": NO_RULE_TEXT},
        "estimation": {
            "team_venue_reference_matches": 5,
            "competition_reference_matches": 80,
            "lambda_source": "shared_base_lambdas_v1",
        },
        "calibration_status": "not_calibrated",
        "matches": predictions,
        "quality": {
            "history_matches_loaded": len(history),
            "fixtures_loaded": len(fixtures),
            "fixtures_with_records": len(predictions),
            "fixtures_without_features": skipped,
            "fixtures_past_or_started": fixtures_past_or_started,
            "fixtures_invalid_kickoff": fixtures_invalid_kickoff,
            "fixtures_invalid_status": fixtures_invalid_status,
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
