"""Leakage-safe expected-goals model based on pre-match season features."""
from __future__ import annotations

from typing import Any


DEFAULT_PRIOR_MATCHES = 5.0


def _valid_rate(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0


def _smoothed_rate(stats: dict[str, Any], field: str, baseline: float,
                   prior_matches: float) -> float | None:
    played = stats.get("played")
    rate = stats.get(field)
    if not isinstance(played, int) or isinstance(played, bool) or played < 0:
        return None
    if played == 0:
        return baseline
    if not _valid_rate(rate):
        return None
    return (float(rate) * played + baseline * prior_matches) / (played + prior_matches)


def _attack_defence_ratio(stats: dict[str, Any], field: str, baseline: float,
                          prior_matches: float) -> float | None:
    if baseline <= 0:
        return None
    smoothed = _smoothed_rate(stats, field, baseline, prior_matches)
    return smoothed / baseline if smoothed is not None else None


def _sample_level(home_n: int, away_n: int) -> str:
    smallest = min(home_n, away_n)
    if smallest >= 10:
        return "high"
    if smallest >= 5:
        return "medium"
    return "low"


def predict_expected_goals(
    features: dict[str, Any],
    prior_matches: float = DEFAULT_PRIOR_MATCHES,
) -> dict[str, Any]:
    """Estimate home/away lambdas with competition-venue shrinkage.

    Formula:
      lambda_home = league_home_goals * home_attack_ratio * away_defence_ratio
      lambda_away = league_away_goals * away_attack_ratio * home_defence_ratio

    Team rates are shrunk toward the matching competition venue average using
    a five-match prior by default. This is a transparent baseline model, not a
    calibrated forecast; probabilities/value require later validation.
    """
    if not isinstance(features, dict):
        raise TypeError("features doit être un dictionnaire.")
    if not isinstance(prior_matches, (int, float)) or isinstance(prior_matches, bool) or prior_matches <= 0:
        raise ValueError("prior_matches doit être strictement positif.")

    home = features.get("home", {})
    away = features.get("away", {})
    competition = features.get("competition", {})
    if not all(isinstance(item, dict) for item in (home, away, competition)):
        return {"status": "unavailable", "reason": "invalid_features"}

    league_home = competition.get("home", {})
    league_away = competition.get("away", {})
    home_baseline = league_home.get("goals_for_per_match")
    away_baseline = league_away.get("goals_for_per_match")
    if not _valid_rate(home_baseline) or not _valid_rate(away_baseline):
        return {"status": "unavailable", "reason": "missing_competition_baseline"}
    home_baseline, away_baseline = float(home_baseline), float(away_baseline)
    if home_baseline <= 0 or away_baseline <= 0:
        return {"status": "unavailable", "reason": "zero_competition_baseline"}

    home_selected = home.get("selected", {})
    away_selected = away.get("selected", {})
    if not isinstance(home_selected, dict) or not isinstance(away_selected, dict):
        return {"status": "unavailable", "reason": "missing_team_features"}
    if home.get("selected_source") == "unavailable" or away.get("selected_source") == "unavailable":
        return {"status": "unavailable", "reason": "insufficient_history"}

    home_attack = _attack_defence_ratio(
        home_selected, "goals_for_per_match", home_baseline, float(prior_matches)
    )
    away_defence = _attack_defence_ratio(
        away_selected, "goals_against_per_match", home_baseline, float(prior_matches)
    )
    away_attack = _attack_defence_ratio(
        away_selected, "goals_for_per_match", away_baseline, float(prior_matches)
    )
    home_defence = _attack_defence_ratio(
        home_selected, "goals_against_per_match", away_baseline, float(prior_matches)
    )
    ratios = (home_attack, away_defence, away_attack, home_defence)
    if any(value is None for value in ratios):
        return {"status": "unavailable", "reason": "invalid_team_rates"}

    lambda_home = round(home_baseline * home_attack * away_defence, 4)
    lambda_away = round(away_baseline * away_attack * home_defence, 4)
    home_n = int(home_selected.get("played", 0))
    away_n = int(away_selected.get("played", 0))
    return {
        "status": "estimated",
        "model": "venue_attack_defence_poisson_baseline_v1",
        "lambda_home": lambda_home,
        "lambda_away": lambda_away,
        "total_expected_goals": round(lambda_home + lambda_away, 4),
        "prior_matches": float(prior_matches),
        "samples": {"home": home_n, "away": away_n},
        "sample_level": _sample_level(home_n, away_n),
        "sources": {
            "home": home.get("selected_source"),
            "away": away.get("selected_source"),
        },
        "formula": "competition_venue_average × shrunk_attack_ratio × shrunk_opponent_defence_ratio",
        "calibration_status": "not_calibrated",
    }


def build_goal_predictions(root=None, now=None) -> dict[str, Any]:
    """Build expected-goals estimates for upcoming fixtures from processed JSON sources."""
    import json
    from datetime import UTC, datetime
    from pathlib import Path

    from pronofoot.season_stats import _read_json, _season_key, build_pre_match_features
    from pronofoot.status import ROOT

    base = Path(root) if root is not None else ROOT
    config = _read_json(base / "config/competitions.json", {})
    if not isinstance(config, dict) or not isinstance(config.get("competitions"), list):
        raise ValueError("config/competitions.json invalide ou absent.")

    history = []
    fixtures = []
    source_quality = {"source_files_missing": [], "source_files_invalid": []}
    for item in config["competitions"]:
        if not isinstance(item, dict) or not isinstance(item.get("slug"), str):
            continue
        slug = item["slug"]
        competition_history = []
        competition_fixtures = []
        for folder, target in (
            ("matches", competition_history),
            ("matches_future", competition_fixtures),
        ):
            path = base / "data/processed" / folder / f"{slug}.json"
            label = f"data/processed/{folder}/{slug}.json"
            if not path.exists():
                source_quality["source_files_missing"].append(label)
                continue
            rows = _read_json(path, [], source_quality, label)
            if label in source_quality["source_files_invalid"] or not isinstance(rows, list):
                if label not in source_quality["source_files_invalid"]:
                    source_quality["source_files_invalid"].append(label)
                continue
            target.extend(row for row in rows if isinstance(row, dict))

        seasons = {
            str(row.get("season")).strip()
            for row in [*competition_history, *competition_fixtures]
            if isinstance(row.get("season"), str) and row.get("season").strip()
        }
        if not seasons:
            continue
        selected_season = max(seasons, key=_season_key)
        history.extend(
            row for row in competition_history
            if str(row.get("season", "")).strip() == selected_season
        )
        fixtures.extend(
            row for row in competition_fixtures
            if str(row.get("season", "")).strip() == selected_season
        )

    feature_payload = build_pre_match_features([*history, *fixtures])
    predictions = {}
    missing_features = 0
    for fixture in fixtures:
        match_id = fixture.get("match_id") or fixture.get("provider_match_id")
        if match_id is None:
            missing_features += 1
            continue
        key = str(match_id)
        feature = feature_payload["matches"].get(key)
        if feature is None:
            missing_features += 1
            continue
        prediction = predict_expected_goals(feature)
        predictions[key] = {
            "match_id": key,
            "competition_slug": fixture.get("competition_slug"),
            "season": fixture.get("season"),
            "kickoff_utc": fixture.get("kickoff_utc"),
            "home_team": fixture.get("home_team"),
            "home_team_id": fixture.get("home_team_id"),
            "away_team": fixture.get("away_team"),
            "away_team_id": fixture.get("away_team_id"),
            "history_cutoff_exclusive_utc": feature["history_cutoff_exclusive_utc"],
            "features": feature,
            "expected_goals": prediction,
        }

    current = (now or datetime.now(UTC)).astimezone(UTC)
    return {
        "schema_version": 1,
        "generated_at_utc": current.isoformat().replace("+00:00", "Z"),
        "provider": "pitchapi_processed_history",
        "scope": "same_competition_same_season_strictly_prior_matches",
        "model": "venue_attack_defence_poisson_baseline_v1",
        "matches": predictions,
        "quality": {
            "history_matches_loaded": len(history),
            "fixtures_loaded": len(fixtures),
            "fixtures_with_predictions": len(predictions),
            "fixtures_without_features": missing_features,
            "feature_builder": feature_payload["quality"],
            "source_files_missing": source_quality["source_files_missing"],
            "source_files_invalid": source_quality["source_files_invalid"],
        },
    }


def write_goal_predictions(root=None, now=None) -> dict[str, Any]:
    import json
    from pathlib import Path

    from pronofoot.status import ROOT

    base = Path(root) if root is not None else ROOT
    payload = build_goal_predictions(root=base, now=now)
    output = base / "data/processed/goal-predictions.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return payload


def main() -> None:
    payload = write_goal_predictions()
    quality = payload["quality"]
    print(
        "Prévisions buts attendus : "
        f"{quality['fixtures_with_predictions']}/{quality['fixtures_loaded']} matchs couverts "
        f"({quality['fixtures_without_features']} sans données suffisantes)."
    )


if __name__ == "__main__":
    main()
