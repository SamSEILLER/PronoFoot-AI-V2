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
from pronofoot.season_stats import build_pre_match_features
from pronofoot.status import ROOT

FINISHED = {"finished", "ft", "full_time", "full-time", "fulltime", "ended", "completed"}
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
        str(row.get("status", "")).strip().lower() in FINISHED
        and _valid_score(row.get("home_score")) and _valid_score(row.get("away_score"))
        for row in rows
    )
    return rows, quality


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
    rows, source_quality = _load_all_history(base)
    features = build_pre_match_features(rows)
    evaluated: list[dict[str, Any]] = []
    unavailable = 0
    skipped = 0
    for row in rows:
        status = str(row.get("status", "")).strip().lower()
        if status not in FINISHED or not (_valid_score(row.get("home_score")) and _valid_score(row.get("away_score"))):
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
                baseline_probability = over_1_5_probability(baseline_lambda / 1.0, 0.0) if False else (
                    1 - math.exp(-baseline_lambda) * (1 + baseline_lambda)
                )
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
    split = int(len(evaluated) * 0.7)
    holdout = evaluated[split:] if len(evaluated) - split >= 1 else []
    current = (now or datetime.now(UTC)).astimezone(UTC)
    return {
        "schema_version": 1,
        "engine": "O15 V2",
        "model": "venue_attack_defence_smoothed_independent_poisson_v1",
        "validation_method": "chronological_walk_forward_strictly_prior_same_competition_season",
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
        "chronological_holdout_last_30_pct": _evaluate(holdout),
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
    print(
        f"O15 V2 walk-forward: {full['sample_count']} matchs évalués; "
        f"Brier={full['brier_score']}; LogLoss={full['log_loss']}; "
        f"holdout n={holdout['sample_count']} Brier={holdout['brier_score']}."
    )


if __name__ == "__main__":
    main()
