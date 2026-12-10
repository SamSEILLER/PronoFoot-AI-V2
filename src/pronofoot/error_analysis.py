"""Retrospective, read-only analysis of immutable specialized-engine snapshots.

The module measures outcomes and calibration; it never changes forecasts or engine rules.
"""
from __future__ import annotations

import json
import math
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ARCHIVE = Path("data/processed/specialized-engine-history.json")
POISSON_ARCHIVE = Path("data/processed/prediction-history-v2-poisson.json")
CONFIG = Path("config/error-analysis.json")
V11_ARCHIVE = Path("data/processed/prediction-engine-v1-1.json")
HISTORY_OUTPUT = Path("data/processed/error-analysis-history.json")
RESULTS_OUTPUT = Path("data/processed/error-analysis-results.json")
MARKETS = ("o15", "o25", "btts")
MARKET_LABELS = {"o15": "O1.5", "o25": "O2.5", "btts": "BTTS"}
ENGINE_ORDER = ("v1", "v1_1", "v2", "v2_1", "v2_2", "v2_3")
BINS = ((0, 10), (10, 20), (20, 30), (30, 40), (40, 50),
        (50, 60), (60, 70), (70, 80), (80, 90), (90, 100.000001))


def _read(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        return default


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    return value if math.isfinite(value) else None


def _actual(row: dict) -> bool | None:
    actual = row.get("actual")
    if isinstance(actual, dict):
        if isinstance(actual.get("yes"), bool):
            return actual["yes"]
        home, away = actual.get("home_score"), actual.get("away_score")
        if (isinstance(home, int) and not isinstance(home, bool) and home >= 0
                and isinstance(away, int) and not isinstance(away, bool) and away >= 0):
            market = row.get("market")
            if market == "o15":
                return home + away >= 2
            if market == "o25":
                return home + away >= 3
            if market == "btts":
                return home > 0 and away > 0
    return None


def _forecast(value: Any) -> str | None:
    value = str(value or "").strip().lower()
    if value in {"yes", "oui"}:
        return "yes"
    if value in {"no", "non"}:
        return "no"
    if value in {"neutral", "neutre"}:
        return "neutral"
    return None


def _criterion_status(row: dict, key: str) -> str:
    if key == "fatigue":
        if "fatigue_adjustment_points" in row:
            return "applied" if _number(row.get("fatigue_adjustment_points")) not in (None, 0.0) else "available_zero_adjustment"
        if isinstance(row.get("fatigue"), dict):
            return "available"
        return "not_recorded"
    if key == "team_dynamics":
        item = row.get("team_dynamics")
        if isinstance(item, dict):
            status = str(item.get("status") or "").lower()
            return status or "recorded_status_unknown"
        if "team_dynamics_adjustment_points" in row:
            return "available_adjustment_only"
        return "not_recorded"
    if key == "weather":
        item = row.get("weather")
        if isinstance(item, dict):
            return str(item.get("status") or "recorded_status_unknown").lower()
        if "weather_adjustment_points" in row:
            return "available_adjustment_only"
        return "not_recorded"
    return "not_recorded"


def _snapshot_valid(row: dict) -> bool:
    try:
        kickoff = datetime.fromisoformat(str(row.get("kickoff_utc")).replace("Z", "+00:00"))
        snapshot = datetime.fromisoformat(str(row.get("snapshot_at_utc")).replace("Z", "+00:00"))
        return kickoff.tzinfo is not None and snapshot.tzinfo is not None and snapshot < kickoff
    except (TypeError, ValueError):
        return False


def _specialized_rows(payload: Any) -> list[dict]:
    records = payload.get("records", []) if isinstance(payload, dict) else []
    output = []
    for source in records if isinstance(records, list) else []:
        if (not isinstance(source, dict) or source.get("market") not in MARKETS
                or source.get("engine") not in ENGINE_ORDER):
            continue
        row = dict(source)
        row["forecast"] = _forecast(row.get("forecast"))
        row["actual_yes"] = _actual(row)
        row["source_archive"] = "specialized"
        row["snapshot_valid"] = _snapshot_valid(row)
        row["error_type"] = None
        if row["snapshot_valid"] and row["actual_yes"] is not None:
            if row["forecast"] == "yes" and not row["actual_yes"]:
                row["error_type"] = "FALSE_POSITIVE"
            elif row["forecast"] == "no" and row["actual_yes"]:
                row["error_type"] = "FALSE_NEGATIVE"
        row["correct_binary"] = (
            row["forecast"] in {"yes", "no"}
            and row["actual_yes"] is not None
            and row["forecast"] == ("yes" if row["actual_yes"] else "no")
            and row["snapshot_valid"]
        )
        row["criteria_status"] = {key: _criterion_status(row, key)
                                  for key in ("fatigue", "team_dynamics", "weather")}
        output.append(row)
    return output


def _v1_1_rows(payload: Any) -> list[dict]:
    """Adapt the separate V1.1 historical-frequency archive without inventing probabilities."""
    matches = payload.get("matches", []) if isinstance(payload, dict) else []
    output = []
    market_map = {"over_1_5": "o15", "over_2_5": "o25", "btts": "btts"}
    for source in matches if isinstance(matches, list) else []:
        if not isinstance(source, dict):
            continue
        engine = (source.get("engines") or {}).get("v1_1")
        if not isinstance(engine, dict) or not engine.get("snapshot_at_utc"):
            continue
        for source_market, market in market_map.items():
            prediction = (engine.get("prediction") or {}).get(source_market)
            if not isinstance(prediction, dict):
                continue
            row = {
                "market": market, "engine": "v1_1", "match_id": source.get("match_id"),
                "competition": source.get("competition"), "season": source.get("season"),
                "kickoff_utc": source.get("kickoff_utc"),
                "snapshot_at_utc": engine.get("snapshot_at_utc"),
                "home_team": source.get("home_team"), "away_team": source.get("away_team"),
                "forecast": _forecast(prediction.get("status")),
                "probability_yes": None, "actual": source.get("actual"),
                "source_archive": "v1_1", "snapshot_valid": False, "criteria_status": {},
            }
            row["snapshot_valid"] = _snapshot_valid(row)
            row["actual_yes"] = _actual(row)
            row["error_type"] = None
            if row["snapshot_valid"] and row["actual_yes"] is not None:
                if row["forecast"] == "yes" and not row["actual_yes"]:
                    row["error_type"] = "FALSE_POSITIVE"
                elif row["forecast"] == "no" and row["actual_yes"]:
                    row["error_type"] = "FALSE_NEGATIVE"
            row["correct_binary"] = (
                row["forecast"] in {"yes", "no"} and row["actual_yes"] is not None
                and row["forecast"] == ("yes" if row["actual_yes"] else "no")
                and row["snapshot_valid"]
            )
            output.append(row)
    return output


def _poisson_rows(payload: Any) -> list[dict]:
    """Include future Poisson snapshots only once an archived final score exists."""
    records = payload.get("records", []) if isinstance(payload, dict) else []
    output = []
    market_map = {"over_1_5": "o15", "over_2_5": "o25", "btts": "btts"}
    for source in records if isinstance(records, list) else []:
        if not isinstance(source, dict):
            continue
        for source_market, market in market_map.items():
            prediction = (source.get("prediction") or {}).get(source_market)
            if not isinstance(prediction, dict):
                continue
            row = {
                "market": market, "engine": "poisson_v2",
                "match_id": source.get("match_id"),
                "competition": source.get("competition_slug"),
                "season": source.get("season"),
                "kickoff_utc": source.get("kickoff_utc"),
                "snapshot_at_utc": source.get("snapshot_at_utc"),
                "home_team": source.get("home_team"), "away_team": source.get("away_team"),
                "forecast": _forecast(prediction.get("prediction")),
                "probability_yes": _number(prediction.get("probability_yes")),
                "actual": source.get("actual"), "snapshot_valid": _snapshot_valid(source),
                "source_archive": "poisson_v2", "criteria_status": {},
            }
            row["actual_yes"] = _actual(row)
            row["error_type"] = None
            if row["snapshot_valid"] and row["actual_yes"] is not None:
                if row["forecast"] == "yes" and not row["actual_yes"]:
                    row["error_type"] = "FALSE_POSITIVE"
                elif row["forecast"] == "no" and row["actual_yes"]:
                    row["error_type"] = "FALSE_NEGATIVE"
            row["correct_binary"] = (
                row["forecast"] in {"yes", "no"} and row["actual_yes"] is not None
                and row["forecast"] == ("yes" if row["actual_yes"] else "no")
                and row["snapshot_valid"]
            )
            output.append(row)
    return output


def _rate(numerator: int, denominator: int) -> float | None:
    return round(100 * numerator / denominator, 2) if denominator else None


def _calibration(rows: list[dict], minimum_bin_sample: int = 10) -> dict:
    eligible = [r for r in rows if r.get("snapshot_valid") and r.get("actual_yes") is not None
                and _number(r.get("probability_yes")) is not None]
    bins = []
    for low, high in BINS:
        subset = [r for r in eligible if low <= float(r["probability_yes"]) < high]
        if not subset:
            continue
        mean_probability = sum(float(r["probability_yes"]) for r in subset) / len(subset)
        observed = 100 * sum(bool(r["actual_yes"]) for r in subset) / len(subset)
        bins.append({"range": f"{int(low)}-{min(100, int(high))}%", "count": len(subset),
                     "mean_probability_yes": round(mean_probability, 2),
                     "observed_yes_pct": round(observed, 2),
                     "gap_points": round(mean_probability - observed, 2),
                     "sample_assessment": "sufficient_for_descriptive_bin" if len(subset) >= minimum_bin_sample else "small_sample"})
    if not eligible:
        return {"sample_size": 0, "brier_score": None, "log_loss": None, "bins": []}
    brier = []
    logloss = []
    for row in eligible:
        p = min(0.999999, max(0.000001, float(row["probability_yes"]) / 100))
        y = 1.0 if row["actual_yes"] else 0.0
        brier.append((p - y) ** 2)
        logloss.append(-(y * math.log(p) + (1 - y) * math.log(1 - p)))
    return {"sample_size": len(eligible), "brier_score": round(sum(brier) / len(brier), 5),
            "log_loss": round(sum(logloss) / len(logloss), 5), "bins": bins}


def _summarize(rows: list[dict], minimum_bin_sample: int = 10, minimum_interpretation_sample: int = 30) -> dict:
    evaluated = [r for r in rows if r.get("snapshot_valid") and r.get("actual_yes") is not None]
    decided = [r for r in evaluated if r.get("forecast") in {"yes", "no"}]
    neutral = sum(r.get("forecast") == "neutral" for r in evaluated)
    unavailable = sum(r.get("forecast") is None for r in evaluated)
    correct = sum(r.get("correct_binary") is True for r in decided)
    fp = sum(r.get("error_type") == "FALSE_POSITIVE" for r in evaluated)
    fn = sum(r.get("error_type") == "FALSE_NEGATIVE" for r in evaluated)
    return {
        "snapshots": len(rows), "valid_pre_kickoff_snapshots": sum(r.get("snapshot_valid") for r in rows),
        "evaluated": len(evaluated), "decided": len(decided), "neutral": neutral,
        "yes_predictions": sum(r.get("forecast") == "yes" for r in evaluated),
        "no_predictions": sum(r.get("forecast") == "no" for r in evaluated),
        "unavailable": unavailable, "correct": correct, "incorrect": len(decided) - correct,
        "accuracy_pct": _rate(correct, len(decided)),
        "false_positives": fp, "false_negatives": fn,
        "false_positive_rate_among_yes": _rate(fp, sum(r.get("forecast") == "yes" for r in evaluated)),
        "false_negative_rate_among_no": _rate(fn, sum(r.get("forecast") == "no" for r in evaluated)),
        "sample_assessment": "descriptive_sample" if len(decided) >= minimum_interpretation_sample else "exploratory_small_sample",
        "calibration": _calibration(rows, minimum_bin_sample),
    }


def _criteria(rows: list[dict]) -> dict:
    output = {}
    for criterion in ("fatigue", "team_dynamics", "weather"):
        groups: dict[str, list[dict]] = defaultdict(list)
        for row in rows:
            if row.get("snapshot_valid") and row.get("actual_yes") is not None:
                groups[row.get("criteria_status", {}).get(criterion, "not_recorded")].append(row)
        output[criterion] = {
            status: {"evaluated": len(group),
                     "decided": sum(r.get("forecast") in {"yes", "no"} for r in group),
                     "correct": sum(r.get("correct_binary") is True for r in group),
                     "accuracy_pct": _rate(sum(r.get("correct_binary") is True for r in group),
                                           sum(r.get("forecast") in {"yes", "no"} for r in group))}
            for status, group in sorted(groups.items())
        }
    return output


def _paired_comparisons(rows: list[dict]) -> dict:
    output = {}
    for market in MARKETS:
        by_match: dict[str, dict[str, dict]] = defaultdict(dict)
        for row in rows:
            if row.get("market") == market and row.get("snapshot_valid") and row.get("actual_yes") is not None:
                if row.get("forecast") in {"yes", "no"} and row.get("engine") and row.get("match_id"):
                    by_match[str(row["match_id"])][str(row["engine"])] = row
        comparisons = {}
        engines = sorted({engine for group in by_match.values() for engine in group})
        for i, first in enumerate(engines):
            for second in engines[i + 1:]:
                pairs = [(g[first], g[second]) for g in by_match.values() if first in g and second in g]
                changed = sum(a["forecast"] != b["forecast"] for a, b in pairs)
                first_correct = sum(a["forecast"] == ("yes" if a["actual_yes"] else "no") for a, _ in pairs)
                second_correct = sum(b["forecast"] == ("yes" if b["actual_yes"] else "no") for _, b in pairs)
                comparisons[f"{first}_vs_{second}"] = {
                    "paired_matches": len(pairs), "verdicts_changed": changed,
                    "first_correct": first_correct, "second_correct": second_correct,
                    "accuracy_delta_points": round(100 * (second_correct - first_correct) / len(pairs), 2) if pairs else None,
                }
        output[market] = comparisons
    return output


def build_analysis(root: Path | str = ".", now: datetime | None = None) -> tuple[dict, dict]:
    base = Path(root)
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    config = _read(base / CONFIG, {})
    minimum_interpretation_sample = max(1, int(config.get("minimum_sample_for_interpretation", 30))) if isinstance(config, dict) else 30
    minimum_bin_sample = max(1, int(config.get("minimum_calibration_bin_sample", 10))) if isinstance(config, dict) else 10
    include_poisson = config.get("include_poisson_archive", True) is not False if isinstance(config, dict) else True
    error_rate_alert_threshold = max(0.0, float(config.get("error_rate_alert_threshold_pct", 30))) if isinstance(config, dict) else 30.0
    calibration_gap_alert_points = max(0.0, float(config.get("calibration_gap_alert_points", 15))) if isinstance(config, dict) else 15.0
    archive = _read(base / ARCHIVE, {})
    poisson = _read(base / POISSON_ARCHIVE, {}) if include_poisson else {}
    v11 = _read(base / V11_ARCHIVE, {})
    rows = _specialized_rows(archive) + _v1_1_rows(v11) + (_poisson_rows(poisson) if include_poisson else [])
    by_market_engine: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        by_market_engine[f"{row.get('market')}:{row.get('engine')}"].append(row)

    summary = {}
    for market in MARKETS:
        summary[market] = {}
        for engine in ENGINE_ORDER + ("poisson_v2",):
            subset = by_market_engine.get(f"{market}:{engine}", [])
            if subset:
                summary[market][engine] = _summarize(subset, minimum_bin_sample, minimum_interpretation_sample)

    alerts = []
    for market, engines in summary.items():
        for engine, stat in engines.items():
            label = f"{MARKET_LABELS[market]} {engine}"
            if stat["decided"] < minimum_interpretation_sample:
                alerts.append({"severity": "info", "code": "SMALL_SAMPLE", "market": market,
                               "engine": engine, "message": f"{label} : {stat['decided']} décisions, échantillon inférieur au seuil descriptif de {minimum_interpretation_sample}."})
                continue
            if (stat["yes_predictions"] >= minimum_interpretation_sample
                    and stat["false_positive_rate_among_yes"] is not None
                    and stat["false_positive_rate_among_yes"] >= error_rate_alert_threshold):
                alerts.append({"severity": "warning", "code": "FALSE_POSITIVE_CONCENTRATION", "market": market,
                               "engine": engine, "message": f"{label} : {stat['false_positive_rate_among_yes']} % de faux positifs parmi les OUI."})
            if (stat["no_predictions"] >= minimum_interpretation_sample
                    and stat["false_negative_rate_among_no"] is not None
                    and stat["false_negative_rate_among_no"] >= error_rate_alert_threshold):
                alerts.append({"severity": "warning", "code": "FALSE_NEGATIVE_CONCENTRATION", "market": market,
                               "engine": engine, "message": f"{label} : {stat['false_negative_rate_among_no']} % de faux négatifs parmi les NON."})
            for bin_item in stat["calibration"].get("bins", []):
                if (bin_item["sample_assessment"] == "sufficient_for_descriptive_bin"
                        and abs(bin_item["gap_points"]) >= calibration_gap_alert_points):
                    alerts.append({"severity": "warning", "code": "CALIBRATION_GAP", "market": market,
                                   "engine": engine, "message": f"{label} : écart de {bin_item['gap_points']} points sur la tranche {bin_item['range']} (n={bin_item['count']})."})
    if legacy_without_criteria:
        alerts.append({"severity": "info", "code": "LEGACY_CRITERIA_MISSING", "market": None,
                       "engine": None, "message": f"{legacy_without_criteria} snapshots historiques ne conservent pas les critères détaillés."})
    alerts.sort(key=lambda item: (0 if item["severity"] == "warning" else 1, item["market"] or "", item["engine"] or "", item["code"]))

    errors = [r for r in rows if r.get("error_type")]
    errors.sort(key=lambda r: (str(r.get("kickoff_utc") or ""), str(r.get("market")), str(r.get("engine"))), reverse=True)
    records = []
    for row in rows:
        records.append({
            "market": row.get("market"), "engine": row.get("engine"), "match_id": row.get("match_id"),
            "competition": row.get("competition"), "season": row.get("season"),
            "kickoff_utc": row.get("kickoff_utc"), "snapshot_at_utc": row.get("snapshot_at_utc"),
            "home_team": row.get("home_team"), "away_team": row.get("away_team"),
            "forecast": row.get("forecast"), "probability_yes": row.get("probability_yes"),
            "actual_yes": row.get("actual_yes"), "actual": row.get("actual"),
            "correct": row.get("correct_binary"), "error_type": row.get("error_type"),
            "criteria_status": row.get("criteria_status", {}),
            "snapshot_valid": row.get("snapshot_valid"),
        })

    valid_snapshots = [r for r in rows if r.get("snapshot_valid")]
    evaluated = [r for r in valid_snapshots if r.get("actual_yes") is not None]
    legacy_without_criteria = sum(
        not any(k in r for k in ("fatigue_adjustment_points", "team_dynamics", "weather", "weather_adjustment_points"))
        for r in _specialized_rows(archive)
    )
    quality = {
        "specialized_archive_generated_at_utc": archive.get("generated_at_utc") if isinstance(archive, dict) else None,
        "poisson_archive_generated_at_utc": poisson.get("generated_at_utc") if isinstance(poisson, dict) else None,
        "snapshots_total": len(rows), "valid_pre_kickoff_snapshots": len(valid_snapshots),
        "evaluated": len(evaluated), "pending_or_without_result": len(valid_snapshots) - len(evaluated),
        "invalid_or_missing_snapshot_timestamp": len(rows) - len(valid_snapshots),
        "legacy_snapshots_without_criterion_payload": legacy_without_criteria,
        "minimum_sample_for_interpretation": minimum_interpretation_sample,
        "minimum_calibration_bin_sample": minimum_bin_sample,
        "error_rate_alert_threshold_pct": error_rate_alert_threshold,
        "calibration_gap_alert_points": calibration_gap_alert_points,
        "poisson_archive_included": include_poisson,
        "limitations": [
            "Les archives historiques ne sont pas réécrites : les critères absents restent non disponibles.",
            "Les regroupements par critère sont descriptifs et ne démontrent pas une causalité.",
            "Les NEUTRE et indisponibles sont exclus du taux de réussite des décisions binaires.",
            "Les probabilités V1 fondées sur des fréquences historiques ne sont pas assimilées à des probabilités calibrables.",
        ],
    }
    history = {"schema_version": 1, "generated_at_utc": current.isoformat().replace("+00:00", "Z"),
               "records": records, "errors": errors, "quality": quality}
    results = {
        "schema_version": 1, "generated_at_utc": history["generated_at_utc"],
        "summary_by_market_engine": summary,
        "alerts": alerts,
        "alert_thresholds": {"error_rate_alert_threshold_pct": error_rate_alert_threshold,
                             "calibration_gap_alert_points": calibration_gap_alert_points},
        "paired_version_comparisons": _paired_comparisons(rows),
        "criterion_diagnostics": {
            market: {engine: _criteria(by_market_engine.get(f"{market}:{engine}", []))
                     for engine in ENGINE_ORDER + ("poisson_v2",)
                     if by_market_engine.get(f"{market}:{engine}")}
            for market in MARKETS
        },
        "global": {"snapshots": len(rows), "evaluated": len(evaluated),
                   "false_positives": sum(r.get("error_type") == "FALSE_POSITIVE" for r in evaluated),
                   "false_negatives": sum(r.get("error_type") == "FALSE_NEGATIVE" for r in evaluated),
                   "neutral": sum(r.get("forecast") == "neutral" and r.get("actual_yes") is not None for r in valid_snapshots)},
        "quality": quality,
    }
    return history, results


def main() -> None:
    from pronofoot.status import ROOT
    history, results = build_analysis(ROOT)
    (ROOT / HISTORY_OUTPUT).parent.mkdir(parents=True, exist_ok=True)
    (ROOT / HISTORY_OUTPUT).write_text(json.dumps(history, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (ROOT / RESULTS_OUTPUT).write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Analyse des erreurs : {results['global']['snapshots']} snapshots, "
          f"{results['global']['evaluated']} évalués, "
          f"{results['global']['false_positives']} faux positifs, "
          f"{results['global']['false_negatives']} faux négatifs.")


if __name__ == "__main__":
    main()
