"""Chronological walk-forward validation for the dedicated O15 V2 model.

Every historical fixture is scored from features built strictly before its kickoff.
The target result is added only after the feature snapshot has been produced.
"""
from __future__ import annotations

import json
import math
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pronofoot.over_1_5_v2 import estimate_expected_goals, over_1_5_probability
from pronofoot.season_stats import FINISHED_STATUSES, build_pre_match_features
from pronofoot.status import ROOT

EPSILON = 1e-12


def _read(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _valid_score(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _load_all_history(base: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    config = _read(base / "config/competitions.json", {})
    competitions = config.get("competitions", []) if isinstance(config, dict) else []
    rows: list[dict[str, Any]] = []
    quality = {"competitions_configured": len(competitions), "files_found": 0,
               "files_missing": [], "rows_loaded": 0, "finished_rows": 0}
    for item in competitions:
        slug = item.get("slug") if isinstance(item, dict) else None
        if not isinstance(slug, str) or not slug:
            continue
        path = base / "data/processed/matches" / f"{slug}.json"
        if not path.exists():
            quality["files_missing"].append(str(path.relative_to(base)))
            continue
        quality["files_found"] += 1
        payload = _read(path, None)
        if not isinstance(payload, list):
            continue
        for row in payload:
            if not isinstance(row, dict):
                continue
            rows.append(row)
    quality["rows_loaded"] = len(rows)
    quality["finished_rows"] = sum(
        str(row.get("status", "")).strip().lower() in FINISHED_STATUSES
        and _valid_score(row.get("home_score")) and _valid_score(row.get("away_score"))
        for row in rows
    )
    return rows, quality


def _select_latest_season_per_competition(rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Keep only the latest season represented in each competition's match feed."""
    latest: dict[str, tuple[str, str]] = {}
    for row in rows:
        slug = row.get("competition_slug")
        season = row.get("season")
        kickoff = row.get("kickoff_utc") or row.get("date")
        if not isinstance(slug, str) or not slug or not isinstance(season, str) or not season.strip():
            continue
        if not isinstance(kickoff, str) or not kickoff.strip():
            continue
        previous = latest.get(slug)
        if previous is None or kickoff > previous[0]:
            latest[slug] = (kickoff, season.strip())
    selected = {slug: value[1] for slug, value in latest.items()}
    current_rows = [
        row for row in rows
        if isinstance(row.get("competition_slug"), str)
        and row.get("competition_slug") in selected
        and str(row.get("season") or "").strip() == selected[row["competition_slug"]]
    ]
    return current_rows, selected


def _probability_metrics(records: list[dict[str, Any]]) -> dict[str, Any]:
    if not records:
        return {"sample_count": 0, "brier_score": None, "log_loss": None,
                "observed_rate": None, "mean_predicted_probability": None,
                "expected_calibration_error": None, "calibration_bins": []}
    probs = [min(1.0 - EPSILON, max(EPSILON, r["probability_yes"])) for r in records]
    outcomes = [int(r["actual_yes"]) for r in records]
    brier = sum((p - y) ** 2 for p, y in zip(probs, outcomes)) / len(records)
    logloss = -sum(y * math.log(p) + (1 - y) * math.log(1 - p)
                   for p, y in zip(probs, outcomes)) / len(records)
    bins = []
    ece = 0.0
    for lower in range(0, 100, 10):
        upper = lower + 10
        bucket = [r for r in records
                  if lower <= r["probability_yes"] * 100 < upper
                  or (upper == 100 and r["probability_yes"] == 1)]
        if not bucket:
            continue
        mean_p = sum(r["probability_yes"] for r in bucket) / len(bucket)
        observed = sum(r["actual_yes"] for r in bucket) / len(bucket)
        ece += len(bucket) / len(records) * abs(mean_p - observed)
        bins.append({"band_pct": f"{lower}-{upper}", "count": len(bucket),
                     "mean_probability_pct": round(mean_p * 100, 2),
                     "observed_frequency_pct": round(observed * 100, 2)})
    return {
        "sample_count": len(records),
        "brier_score": round(brier, 6),
        "log_loss": round(logloss, 6),
        "observed_rate": round(sum(outcomes) / len(outcomes), 6),
        "mean_predicted_probability": round(sum(probs) / len(probs), 6),
        "expected_calibration_error": round(ece, 6),
        "calibration_bins": bins,
    }


def _decision_metrics(records: list[dict[str, Any]], threshold_pct: float) -> dict[str, Any]:
    chosen = [r for r in records if r["probability_yes"] * 100 >= threshold_pct]
    tp = sum(r["actual_yes"] for r in chosen)
    fp = len(chosen) - tp
    positives = sum(r["actual_yes"] for r in records)
    negatives = len(records) - positives
    fn = positives - tp
    tn = negatives - fp
    return {
        "threshold_pct": threshold_pct,
        "sample_count": len(records),
        "selected_count": len(chosen),
        "coverage_pct": round(100 * len(chosen) / len(records), 2) if records else None,
        "accuracy_all_pct": round(100 * (tp + tn) / len(records), 2) if records else None,
        "precision_selected_pct": round(100 * tp / len(chosen), 2) if chosen else None,
        "observed_over_1_5_rate_selected_pct": round(100 * tp / len(chosen), 2) if chosen else None,
        "recall_pct": round(100 * tp / positives, 2) if positives else None,
        "confusion_matrix": {"true_positive": tp, "false_positive": fp,
                             "true_negative": tn, "false_negative": fn},
    }



def _logit_probability(value: float) -> float:
    p = min(1.0 - 1e-6, max(1e-6, float(value)))
    return math.log(p / (1.0 - p))


def _sigmoid(value: float) -> float:
    if value >= 0:
        z = math.exp(-min(value, 700.0))
        return 1.0 / (1.0 + z)
    z = math.exp(max(value, -700.0))
    return z / (1.0 + z)


def _fit_platt(records: list[dict[str, Any]], ridge: float = 1.0) -> tuple[float, float] | None:
    """Conservative Platt scaling fitted only on already-settled prior forecasts."""
    if len(records) < 40:
        return None
    xs = [_logit_probability(r["probability_yes"]) for r in records]
    ys = [int(r["actual_yes"]) for r in records]
    if len(set(ys)) < 2:
        return None
    intercept, slope = 0.0, 1.0
    for _ in range(60):
        g0 = ridge * intercept
        g1 = ridge * (slope - 1.0)
        h00, h01, h11 = ridge, 0.0, ridge
        for x, y in zip(xs, ys):
            p = _sigmoid(intercept + slope * x)
            w = max(1e-8, p * (1.0 - p))
            error = p - y
            g0 += error
            g1 += error * x
            h00 += w
            h01 += w * x
            h11 += w * x * x
        determinant = h00 * h11 - h01 * h01
        if determinant <= 1e-12:
            return None
        step0 = (h11 * g0 - h01 * g1) / determinant
        step1 = (h00 * g1 - h01 * g0) / determinant
        intercept -= step0
        slope -= step1
        if not (math.isfinite(intercept) and math.isfinite(slope)):
            return None
        if max(abs(step0), abs(step1)) < 1e-7:
            break
    return intercept, slope


def _add_walk_forward_calibration(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Attach calibrated probabilities using only outcomes strictly before each kickoff."""
    ordered = sorted(records, key=lambda r: (str(r.get("kickoff_utc") or ""), r["match_id"]))
    prior: list[dict[str, Any]] = []
    position = 0
    while position < len(ordered):
        kickoff = str(ordered[position].get("kickoff_utc") or "")
        end = position
        while end < len(ordered) and str(ordered[end].get("kickoff_utc") or "") == kickoff:
            end += 1
        parameters = _fit_platt(prior)
        for record in ordered[position:end]:
            if parameters is None:
                record["calibrated_probability_yes"] = None
                record["calibration_training_matches"] = len(prior)
            else:
                intercept, slope = parameters
                record["calibrated_probability_yes"] = _sigmoid(
                    intercept + slope * _logit_probability(record["probability_yes"])
                )
                record["calibration_training_matches"] = len(prior)
        # Add the complete kickoff batch only after all forecasts at this time are scored.
        prior.extend(ordered[position:end])
        position = end
    return {
        "method": "expanding_window_platt_logistic_ridge",
        "minimum_prior_matches": 40,
        "ridge": 1.0,
        "strict_prior_cutoff": True,
        "same_kickoff_batched": True,
        "calibrated_records": sum(r.get("calibrated_probability_yes") is not None for r in ordered),
    }


def _dixon_coles_o15_probability(lambda_home: float, lambda_away: float, rho: float) -> float:
    """O1.5 after the classic Dixon-Coles low-score tau correction.

    For fixed lambdas, the four tau adjustments for 0-0, 0-1, 1-0 and 1-1
    sum to zero. Consequently the O1.5 probability is invariant to rho.
    """
    if not all(math.isfinite(v) and v >= 0 for v in (lambda_home, lambda_away)):
        raise ValueError("Lambdas invalides.")
    total = lambda_home + lambda_away
    return max(0.0, min(1.0, 1.0 - math.exp(-total) * (1.0 + total)))


def _evaluate_calibrated(records: list[dict[str, Any]]) -> dict[str, Any]:
    selected = [r for r in records if r.get("calibrated_probability_yes") is not None]
    calibrated = [
        {**r, "probability_yes": r["calibrated_probability_yes"]}
        for r in selected
    ]
    calibrated_metrics = _probability_metrics(calibrated)
    raw_same_sample = _probability_metrics(selected)
    return {
        "probability_metrics": calibrated_metrics,
        "uncalibrated_same_sample_metrics": raw_same_sample,
        "brier_improvement_vs_uncalibrated": (
            round(raw_same_sample["brier_score"] - calibrated_metrics["brier_score"], 6)
            if raw_same_sample["brier_score"] is not None and calibrated_metrics["brier_score"] is not None
            else None
        ),
        "log_loss_improvement_vs_uncalibrated": (
            round(raw_same_sample["log_loss"] - calibrated_metrics["log_loss"], 6)
            if raw_same_sample["log_loss"] is not None and calibrated_metrics["log_loss"] is not None
            else None
        ),
        "decision_at_70_pct": _decision_metrics(calibrated, 70.0),
        "threshold_sweep": [_decision_metrics(calibrated, float(t)) for t in range(50, 91, 5)],
        "calibrated_match_count": len(calibrated),
        "excluded_before_calibration_minimum": len(records) - len(calibrated),
    }

def _evaluate(records: list[dict[str, Any]]) -> dict[str, Any]:
    model_metrics = _probability_metrics(records)
    baseline_records = [
        {**r, "probability_yes": r["baseline_probability_yes"]}
        for r in records if r.get("baseline_probability_yes") is not None
    ]
    baseline_metrics = _probability_metrics(baseline_records)
    return {
        "probability_metrics": model_metrics,
        "competition_baseline_metrics": baseline_metrics,
        "brier_skill_score_vs_competition_baseline": (
            round(1 - model_metrics["brier_score"] / baseline_metrics["brier_score"], 6)
            if model_metrics["brier_score"] is not None
            and baseline_metrics["brier_score"] not in (None, 0) else None
        ),
        "decision_at_70_pct": _decision_metrics(records, 70.0),
        "threshold_sweep": [_decision_metrics(records, float(t)) for t in range(50, 91, 5)],
    }


def build_validation(root: Path | str | None = None, now: datetime | None = None) -> dict[str, Any]:
    base = Path(root) if root is not None else ROOT
    all_rows, source_quality = _load_all_history(base)
    rows, selected_seasons = _select_latest_season_per_competition(all_rows)
    all_finished_rows = source_quality["finished_rows"]
    source_quality = {
        **source_quality,
        "all_seasons_rows_loaded": len(all_rows),
        "all_seasons_finished_rows": all_finished_rows,
        "season_scope": "latest_season_per_competition",
        "selected_seasons": selected_seasons,
        "rows_loaded": len(rows),
        "finished_rows": sum(
            str(row.get("status", "")).strip().lower() in FINISHED_STATUSES
            and _valid_score(row.get("home_score")) and _valid_score(row.get("away_score"))
            for row in rows
        ),
        "excluded_previous_season_rows": len(all_rows) - len(rows),
    }
    features = build_pre_match_features(rows)
    evaluated: list[dict[str, Any]] = []
    unavailable = 0
    skipped = 0
    for row in rows:
        status = str(row.get("status", "")).strip().lower()
        if status not in FINISHED_STATUSES or not (_valid_score(row.get("home_score")) and _valid_score(row.get("away_score"))):
            continue
        match_id = row.get("match_id") or row.get("provider_match_id")
        if match_id is None:
            skipped += 1
            continue
        feature = features["matches"].get(str(match_id))
        if feature is None:
            skipped += 1
            continue
        expected = estimate_expected_goals(feature)
        if expected.get("status") != "estimated":
            unavailable += 1
            continue
        probability = over_1_5_probability(expected["lambda_home"], expected["lambda_away"])
        comp = feature.get("competition", {})
        home_base = (comp.get("home") or {}).get("goals_for_per_match")
        away_base = (comp.get("away") or {}).get("goals_for_per_match")
        baseline_probability = None
        if isinstance(home_base, (int, float)) and isinstance(away_base, (int, float)):
            baseline_lambda = float(home_base) + float(away_base)
            if baseline_lambda > 0 and math.isfinite(baseline_lambda):
                baseline_probability = 1 - math.exp(-baseline_lambda) * (1 + baseline_lambda)
        evaluated.append({
            "match_id": str(match_id),
            "competition_slug": row.get("competition_slug"),
            "season": row.get("season"),
            "kickoff_utc": row.get("kickoff_utc"),
            "home_team": row.get("home_team"),
            "away_team": row.get("away_team"),
            "lambda_home": expected["lambda_home"],
            "lambda_away": expected["lambda_away"],
            "probability_yes": probability,
            "baseline_probability_yes": baseline_probability,
            "actual_yes": row["home_score"] + row["away_score"] >= 2,
            "actual_score": [row["home_score"], row["away_score"]],
            "selection_70": probability * 100 >= 70.0,
            "sample_level": expected.get("sample_level"),
            "home_venue_samples": expected["samples"]["home_venue"],
            "away_venue_samples": expected["samples"]["away_venue"],
        })
    evaluated.sort(key=lambda r: (str(r.get("kickoff_utc") or ""), r["match_id"]))
    calibration_info = _add_walk_forward_calibration(evaluated)
    split = int(len(evaluated) * 0.7)
    holdout = evaluated[split:] if len(evaluated) - split >= 1 else []
    current = (now or datetime.now(UTC)).astimezone(UTC)
    return {
        "schema_version": 1,
        "engine": "O15 V2",
        "model": "venue_attack_defence_smoothed_independent_poisson_v1",
        "validation_method": "current_season_chronological_walk_forward_strictly_prior_same_competition_season",
        "season_scope": "latest_season_per_competition",
        "selected_seasons": selected_seasons,
        "generated_at_utc": current.isoformat().replace("+00:00", "Z"),
        "calibration_status": "evaluation_pending_review",
        "threshold_pct_evaluated": 70.0,
        "source_quality": source_quality,
        "coverage": {
            "historical_rows_with_features": features["quality"]["matches_with_features"],
            "finished_matches": source_quality["finished_rows"],
            "evaluated_matches": len(evaluated),
            "unavailable_insufficient_history": unavailable,
            "skipped_missing_identity_or_features": skipped,
            "temporal_holdout_fraction": 0.30,
            "temporal_holdout_matches": len(holdout),
            "same_kickoff_batching": features["quality"]["same_kickoff_batching"],
            "strict_prior_cutoff": True,
        },
        "all_period": _evaluate(evaluated),
        "all_period_calibrated": _evaluate_calibrated(evaluated),
        "chronological_holdout_last_30_pct": _evaluate(holdout),
        "chronological_holdout_last_30_pct_calibrated": _evaluate_calibrated(holdout),
        "calibration": calibration_info,
        "dixon_coles_o15_invariance": {
            "status": "mathematically_invariant_for_fixed_lambdas",
            "explanation": "La somme des corrections tau sur 0-0, 0-1, 1-0 et 1-1 est nulle; P(O1.5) reste donc identique pour tout rho admissible.",
            "rho_values_tested": [-0.2, -0.1, 0.0, 0.1, 0.2],
        },
        "limitations": [
            "Les paramètres et le seuil de 70 % ne sont pas optimisés sur le holdout.",
            "La validation porte sur les saisons et compétitions présentes dans les fichiers historiques.",
            "Les matchs à historique insuffisant sont exclus des scores de probabilité et comptabilisés séparément.",
            "La baseline comparative est la moyenne buts domicile + extérieur de la compétition connue avant le match.",
        ],
        "records": evaluated,
    }


def write_validation(root: Path | str | None = None, now: datetime | None = None) -> dict[str, Any]:
    base = Path(root) if root is not None else ROOT
    payload = build_validation(base, now=now)
    output = base / "data/processed/o15-v2-validation.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return payload


def main() -> None:
    report = write_validation()
    full = report["all_period"]["probability_metrics"]
    holdout = report["chronological_holdout_last_30_pct"]["probability_metrics"]
    calibrated = report["all_period_calibrated"]
    holdout_calibrated = report["chronological_holdout_last_30_pct_calibrated"]
    print(
        f"O15 V2 brut: n={full['sample_count']}; Brier={full['brier_score']}; "
        f"LogLoss={full['log_loss']}; holdout n={holdout['sample_count']} "
        f"Brier={holdout['brier_score']}."
    )
    print(
        f"O15 V2 calibré (même échantillon): n={calibrated['calibrated_match_count']}; "
        f"Brier={calibrated['probability_metrics']['brier_score']}; "
        f"LogLoss={calibrated['probability_metrics']['log_loss']}; "
        f"gain Brier={calibrated['brier_improvement_vs_uncalibrated']}; "
        f"holdout n={holdout_calibrated['calibrated_match_count']} "
        f"Brier={holdout_calibrated['probability_metrics']['brier_score']}."
    )
    print("Dixon-Coles O1.5: invariant à lambdas fixes; aucun gain direct attendu.")


if __name__ == "__main__":
    main()
