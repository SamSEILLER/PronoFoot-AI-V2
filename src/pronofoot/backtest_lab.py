"""Read-only archive audit and normalized match/market evaluations."""
from __future__ import annotations

import json
import math
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ARCHIVES = {
    "v1": "data/processed/prediction-history.json",
    "v1_1": "data/processed/prediction-engine-v1-1.json",
    "v2": "data/processed/prediction-history-v2-poisson.json",
    "v3": "data/processed/prediction-history-v3-poisson.json",
}
MARKETS = ("over_1_5", "over_2_5", "btts")
FINISHED = {"evaluated", "finished", "ft", "full_time", "fulltime", "ended", "completed", "after_extra_time", "after_penalties"}
THRESHOLDS = {"over_1_5": 85, "over_2_5": 75, "btts": 65}


def _read(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _dt(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else None
    except ValueError:
        return None


def _records(payload: Any) -> list[dict]:
    if not isinstance(payload, dict):
        return []
    rows = payload.get("records")
    if rows is None:
        rows = payload.get("matches")
    if isinstance(rows, dict):
        rows = list(rows.values())
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def _engine_record(record: dict, engine: str) -> dict:
    if engine in {"v1", "v2", "v3"}:
        return record
    engines = record.get("engines") if isinstance(record.get("engines"), dict) else {}
    return engines.get("v1_1") or record


def _prediction(record: dict, engine: str) -> dict:
    prediction = _engine_record(record, engine).get("prediction")
    return prediction if isinstance(prediction, dict) else {}


def _status(value: Any) -> str:
    """Canonicalise provider/evaluation status before eligibility checks."""
    return str(value or "").strip().lower().replace("-", "_").replace(" ", "_")


def _score(record: dict) -> tuple[Any, Any]:
    actual = record.get("actual")
    if isinstance(actual, dict):
        return actual.get("home_score"), actual.get("away_score")
    # Accept the flat score shape used by some older exports, without coercion.
    return record.get("home_score"), record.get("away_score")


def _valid_score(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _outcomes(home: int, away: int) -> dict[str, bool]:
    return {
        "over_1_5": home + away >= 2,
        "over_2_5": home + away >= 3,
        "btts": home > 0 and away > 0,
    }


def _yes_no(value: Any) -> str | None:
    if isinstance(value, bool):
        return "yes" if value else "no"
    if not isinstance(value, str):
        return None
    value = value.strip().lower()
    if value in {"yes", "oui", "true", "1"}:
        return "yes"
    if value in {"no", "non", "false", "0"}:
        return "no"
    return None


def _probability(market: dict) -> float | None:
    raw = market.get("probability_yes")
    # JSON booleans and numeric strings are not probability observations.
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return None
    value = float(raw)
    return value if math.isfinite(value) and 0 <= value <= 100 else None


def _normalise_record(record: dict, engine: str, duplicate_match_id: bool = False) -> tuple[dict, list[dict]]:
    item = _engine_record(record, engine)
    kickoff = _dt(record.get("kickoff_utc"))
    snapshot = _dt(item.get("snapshot_at_utc") or record.get("snapshot_at_utc"))
    home_score, away_score = _score(record)
    valid_score = _valid_score(home_score) and _valid_score(away_score)
    status = _status(item.get("evaluation_status") or record.get("evaluation_status"))
    historical = record.get("historical") is True or status in FINISHED or valid_score

    if not str(record.get("match_id") or "").strip():
        exclusion = "missing_match_id"
    elif duplicate_match_id:
        exclusion = "duplicate_match_id"
    elif kickoff is None:
        exclusion = "invalid_or_missing_kickoff"
    elif snapshot is None:
        exclusion = "missing_or_invalid_snapshot"
    elif snapshot >= kickoff:
        exclusion = "snapshot_not_before_kickoff"
    elif not historical:
        exclusion = "not_historical_snapshot"
    elif status not in FINISHED:
        exclusion = "evaluation_status_not_finished"
    elif not valid_score:
        exclusion = "missing_or_invalid_final_score"
    else:
        exclusion = None

    match = {
        "match_id": str(record.get("match_id") or ""),
        "engine": engine,
        "competition": record.get("competition") or record.get("competition_slug"),
        "season": record.get("season"),
        "kickoff_utc": record.get("kickoff_utc"),
        "snapshot_at_utc": item.get("snapshot_at_utc") or record.get("snapshot_at_utc"),
        "snapshot_stage": item.get("snapshot_stage") or record.get("snapshot_stage"),
        "home_team": record.get("home_team"),
        "away_team": record.get("away_team"),
        "source_type": record.get("source_type"),
        "evaluation_status": status or None,
        "actual": {"home_score": home_score, "away_score": away_score} if valid_score else None,
        "historical": historical,
        "eligible_for_backtest": exclusion is None,
        "exclusion_reason": exclusion,
    }
    outcomes = _outcomes(home_score, away_score) if valid_score else {}
    rows = []
    predictions = _prediction(record, engine)
    for market in MARKETS:
        raw = predictions.get(market)
        raw = raw if isinstance(raw, dict) else {}
        verdict = _yes_no(raw.get("status") or raw.get("prediction"))
        probability = _probability(raw) if engine in {"v2", "v3"} else None
        # The selection verdict and the probability are kept separate.
        # For V2/V3 the binary forecast is derived from the explicit prediction field,
        # not from prediction_probability (which can refer to the selected side).
        if verdict is None and probability is not None:
            verdict = _yes_no(raw.get("prediction"))
        rows.append({
            **{k: match[k] for k in ("match_id", "engine", "competition", "season",
                "kickoff_utc", "snapshot_at_utc", "eligible_for_backtest", "exclusion_reason")},
            "market": market,
            "forecast_yes_probability_pct": probability,
            "forecast_verdict": verdict,
            "actual_yes": outcomes.get(market),
            "correct": (verdict == ("yes" if outcomes[market] else "no"))
                if exclusion is None and verdict is not None else None,
            "threshold": raw.get("threshold"),
            "source_calibration_status": item.get("calibration_status") or record.get("calibration_status"),
            "source_type": record.get("source_type"),
        })
    return match, rows


def _wilson(successes: int, total: int, z: float = 1.959963984540054) -> list[float] | None:
    if total == 0:
        return None
    p = successes / total
    den = 1 + z * z / total
    center = (p + z * z / (2 * total)) / den
    margin = z * math.sqrt((p * (1 - p) / total) + z * z / (4 * total * total)) / den
    return [round(max(0.0, center - margin), 4), round(min(1.0, center + margin), 4)]


def _metrics(rows: list[dict]) -> dict:
    eligible_outcomes = [
        r for r in rows if r["eligible_for_backtest"] and isinstance(r["actual_yes"], bool)
    ]
    eligible = [r for r in eligible_outcomes if r["forecast_verdict"] is not None]
    tp = sum(r["forecast_verdict"] == "yes" and r["actual_yes"] for r in eligible)
    tn = sum(r["forecast_verdict"] == "no" and not r["actual_yes"] for r in eligible)
    fp = sum(r["forecast_verdict"] == "yes" and not r["actual_yes"] for r in eligible)
    fn = sum(r["forecast_verdict"] == "no" and r["actual_yes"] for r in eligible)
    n = len(eligible)
    # Probability scoring is independent of the categorical pick: a valid
    # probability remains evaluable even when the engine omitted its verdict.
    prob_rows = [r for r in eligible_outcomes if r["forecast_yes_probability_pct"] is not None]
    brier = None
    log_loss = None
    if prob_rows:
        ps = [min(1 - 1e-15, max(1e-15, r["forecast_yes_probability_pct"] / 100)) for r in prob_rows]
        ys = [1.0 if r["actual_yes"] else 0.0 for r in prob_rows]
        brier = round(sum((p-y)**2 for p, y in zip(ps, ys)) / len(ps), 6)
        log_loss = round(-sum(y*math.log(p)+(1-y)*math.log(1-p) for p, y in zip(ps, ys)) / len(ps), 6)
    return {
        "eligible_predictions": n,
        "eligible_match_outcomes": len(eligible_outcomes),
        "excluded_predictions": len(rows) - n,
        "accuracy": round((tp + tn) / n, 4) if n else None,
        "accuracy_wilson_95": _wilson(tp + tn, n),
        "confusion": {"tp": tp, "tn": tn, "fp": fp, "fn": fn},
        "precision": round(tp / (tp + fp), 4) if tp + fp else None,
        "recall": round(tp / (tp + fn), 4) if tp + fn else None,
        "specificity": round(tn / (tn + fp), 4) if tn + fp else None,
        "probability_sample": len(prob_rows),
        "brier_score": brier,
        "log_loss": log_loss,
    }


def audit_archive(path: Path, engine: str) -> dict:
    payload = _read(path)
    if payload is None:
        return {"engine": engine, "path": str(path), "exists": path.exists(),
                "readable": False, "error": "missing_or_invalid_json", "records": 0}
    records = _records(payload)
    ids = [str(r.get("match_id") or "").strip() for r in records]
    id_counts = Counter(value for value in ids if value)
    duplicates = sorted(key for key, count in id_counts.items() if count > 1)
    counters = Counter()
    market_counts = {market: Counter() for market in MARKETS}
    lag = []
    provenance = Counter()
    engine_metadata = {
        key: payload.get(key) for key in
        ("engine", "model", "description", "threshold", "thresholds",
         "calibration_status", "initial_history_bootstrap_completed",
         "initial_history_bootstrap_source")
        if payload.get(key) is not None
    }
    if engine == "v1_1":
        v1_1_meta = (payload.get("engines") or {}).get("v1_1", {})
        if isinstance(v1_1_meta, dict):
            engine_metadata.update({key: v1_1_meta[key] for key in
                ("name", "thresholds", "minimum_sample_per_team", "source_engine",
                 "calibration_status") if key in v1_1_meta})
    for record in records:
        item = _engine_record(record, engine)
        kickoff = _dt(record.get("kickoff_utc"))
        snapshot = _dt(item.get("snapshot_at_utc") or record.get("snapshot_at_utc"))
        hs, aws = _score(record)
        status = _status(item.get("evaluation_status") or record.get("evaluation_status"))
        historical = record.get("historical") is True or status in FINISHED or (_valid_score(hs) and _valid_score(aws))
        if not str(record.get("match_id") or "").strip():
            counters["missing_match_id"] += 1
        if kickoff is None:
            counters["invalid_or_missing_kickoff"] += 1
        if snapshot is None:
            if historical:
                counters["missing_snapshot_time_historical"] += 1
            else:
                counters["missing_snapshot_time_non_historical"] += 1
        elif kickoff is not None and snapshot >= kickoff:
            counters["snapshot_not_before_kickoff"] += 1
        elif kickoff is not None:
            lag.append((kickoff - snapshot).total_seconds() / 3600)
        if not historical:
            counters["non_historical_or_future_record"] += 1
        if _valid_score(hs) and _valid_score(aws):
            counters["valid_final_score"] += 1
        else:
            counters["missing_or_invalid_final_score"] += 1
        if status in FINISHED:
            counters["evaluation_status_finished"] += 1
        elif status == "pending":
            counters["evaluation_status_pending"] += 1
        else:
            counters["evaluation_status_other_or_missing"] += 1
        if engine == "v3":
            provenance[str(record.get("source_type") or "unspecified")] += 1
        for market in MARKETS:
            raw = _prediction(record, engine).get(market)
            if not isinstance(raw, dict):
                market_counts[market]["missing"] += 1
                continue
            market_counts[market]["present"] += 1
            if engine in {"v1", "v1_1"}:
                market_counts[market]["verdict_available"] += int(_yes_no(raw.get("status")) is not None)
                market_counts[market]["descriptive_frequency"] += int(
                    isinstance(raw.get("home_frequency"), dict) and isinstance(raw.get("away_frequency"), dict))
            else:
                market_counts[market]["valid_probability"] += int(_probability(raw) is not None)
                market_counts[market]["verdict_available"] += int(_yes_no(raw.get("prediction")) is not None)
    eligible = sum(
        1 for r in records
        if _normalise_record(r, engine, duplicate_match_id=bool(
            str(r.get("match_id") or "").strip()
            and id_counts[str(r.get("match_id")).strip()] > 1
        ))[0]["eligible_for_backtest"]
    )
    return {
        "engine": engine, "path": str(path), "exists": True, "readable": True,
        "schema_version": payload.get("schema_version"),
        "generated_at_utc": payload.get("generated_at_utc"),
        "engine_metadata": engine_metadata,
        "records": len(records), "unique_match_ids": len(id_counts),
        "missing_match_ids": counters.get("missing_match_id", 0),
        "duplicate_match_ids": duplicates,
        "duplicate_record_count": sum(id_counts.values()) - len(id_counts),
        "counters": dict(counters),
        "historical_records": counters.get("valid_final_score", 0) + counters.get("missing_or_invalid_final_score", 0) - counters.get("non_historical_or_future_record", 0),
        "eligible_match_records": eligible,
        "markets": {key: dict(value) for key, value in market_counts.items()},
        "snapshot_lag_hours": {
            "count": len(lag),
            "mean": round(sum(lag) / len(lag), 2) if lag else None,
            "min": round(min(lag), 2) if lag else None,
            "max": round(max(lag), 2) if lag else None,
        },
        "source_provenance": dict(provenance),
    }




def _segmented_metrics(rows: list[dict], dimension: str) -> dict:
    """Descriptive metrics by competition, season or kickoff month."""
    grouped: dict[tuple[str, str, str], list[dict]] = defaultdict(list)
    for row in rows:
        if not row["eligible_for_backtest"] or row["forecast_verdict"] not in {"yes", "no"}:
            continue
        if not isinstance(row["actual_yes"], bool):
            continue
        if dimension == "month":
            segment = str(row.get("kickoff_utc") or "")[:7]
        else:
            segment = str(row.get(dimension) or "").strip()
        if not segment:
            segment = "unknown"
        grouped[(segment, row["engine"], row["market"])].append(row)
    result: dict[str, dict] = {}
    for (segment, engine, market), values in sorted(grouped.items()):
        result.setdefault(segment, {}).setdefault(engine, {})[market] = _metrics(values)
    return result


def _paired_segment_metrics(rows: list[dict], dimension: str) -> dict:
    """Paired categorical metrics on identical match IDs within each segment."""
    segments = sorted({
        (str(row.get("kickoff_utc") or "")[:7] if dimension == "month"
         else str(row.get(dimension) or "").strip() or "unknown")
        for row in rows if row["eligible_for_backtest"] and isinstance(row["actual_yes"], bool)
    })
    output = {}
    for segment in segments:
        output[segment] = {}
        for market in MARKETS:
            by_engine = {
                engine: {
                    row["match_id"]: row for row in rows
                    if row["engine"] == engine and row["market"] == market
                    and row["eligible_for_backtest"] and isinstance(row["actual_yes"], bool)
                    and (str(row.get("kickoff_utc") or "")[:7] if dimension == "month"
                         else str(row.get(dimension) or "").strip() or "unknown") == segment
                }
                for engine in ARCHIVES
            }
            common_ids = sorted(set.intersection(*(set(items) for items in by_engine.values())))
            verdict_ids = [
                match_id for match_id in common_ids
                if all(by_engine[engine][match_id]["forecast_verdict"] in {"yes", "no"}
                       for engine in ARCHIVES)
            ]
            if not verdict_ids:
                continue
            output[segment][market] = {
                "common_match_count": len(verdict_ids),
                "metrics_by_engine": {
                    engine: _metrics([by_engine[engine][match_id] for match_id in verdict_ids])
                    for engine in ARCHIVES
                },
            }
    return output


def _confidence_metrics(rows: list[dict]) -> dict:
    """Reliability buckets derived only from explicit numeric probabilities."""
    bands = (
        ("00-49", 0.0, 50.0),
        ("50-59", 50.0, 60.0),
        ("60-69", 60.0, 70.0),
        ("70-79", 70.0, 80.0),
        ("80-89", 80.0, 90.0),
        ("90-100", 90.0, 100.0000001),
    )
    output: dict[str, dict] = {}
    for engine in ("v2", "v3"):
        output[engine] = {}
        for market in MARKETS:
            market_rows = [
                row for row in rows if row["engine"] == engine and row["market"] == market
                and row["eligible_for_backtest"] and isinstance(row["actual_yes"], bool)
                and isinstance(row["forecast_yes_probability_pct"], (int, float))
            ]
            output[engine][market] = {}
            for label, lower, upper in bands:
                selected = [row for row in market_rows
                            if lower <= row["forecast_yes_probability_pct"] < upper]
                if not selected:
                    continue
                mean_probability = sum(r["forecast_yes_probability_pct"] for r in selected) / len(selected)
                observed_rate = sum(r["actual_yes"] for r in selected) / len(selected)
                output[engine][market][label] = {
                    "sample_count": len(selected),
                    "mean_predicted_probability_pct": round(mean_probability, 2),
                    "observed_yes_rate_pct": round(observed_rate * 100, 2),
                    "calibration_gap_percentage_points": round(mean_probability - observed_rate * 100, 2),
                    "brier_score": _metrics(selected)["brier_score"],
                    "log_loss": _metrics(selected)["log_loss"],
                }
    return output

def build_outputs(root: Path | str, generated_at_utc: str | None = None) -> tuple[dict, dict, dict]:
    base = Path(root)
    audit = {}
    normalized_matches = []
    normalized_markets = []
    for engine, relative in ARCHIVES.items():
        path = base / relative
        payload = _read(path)
        if payload is None:
            audit[engine] = audit_archive(path, engine)
            continue
        records = _records(payload)
        audit[engine] = audit_archive(path, engine)
        id_counts = Counter(
            str(record.get("match_id") or "").strip()
            for record in records if str(record.get("match_id") or "").strip()
        )
        for record in records:
            match_id = str(record.get("match_id") or "").strip()
            is_duplicate = bool(match_id and id_counts[match_id] > 1)
            match, rows = _normalise_record(record, engine, duplicate_match_id=is_duplicate)
            normalized_matches.append(match)
            normalized_markets.extend(rows)

    # Always expose a stable "all" metric for every engine/market pair,
    # including empty samples. V3 additionally gets provenance-split metrics.
    grouped: dict[tuple[str, str, str], list[dict]] = defaultdict(list)
    for engine in ARCHIVES:
        for market in MARKETS:
            grouped[(engine, market, "all")] = []
    for row in normalized_markets:
        grouped[(row["engine"], row["market"], "all")].append(row)
        if row["engine"] == "v3" and row["source_type"]:
            grouped[(row["engine"], row["market"], row["source_type"])].append(row)
    summaries = {
        f"{engine}:{market}:{source}": _metrics(rows)
        for (engine, market, source), rows in grouped.items()
    }
    # Matched comparison set: only match IDs present and eligible in every engine.
    eligible_ids = {
        engine: {r["match_id"] for r in normalized_matches
                 if r["engine"] == engine and r["eligible_for_backtest"]}
        for engine in ARCHIVES
    }
    common_ids = sorted(set.intersection(*(ids for ids in eligible_ids.values()))) if eligible_ids else []
    # Per-market paired comparison: every engine is scored on exactly the same
    # match IDs. Outcome availability and categorical-verdict availability are
    # reported separately so missing predictions cannot silently change samples.
    matched_by_market = {}
    for market in MARKETS:
        market_rows = {
            engine: {r["match_id"]: r for r in normalized_markets
                     if r["engine"] == engine and r["market"] == market
                     and r["eligible_for_backtest"] and isinstance(r["actual_yes"], bool)}
            for engine in ARCHIVES
        }
        common_outcome_ids = sorted(set.intersection(*(set(rows) for rows in market_rows.values())))
        common_verdict_ids = sorted(
            match_id for match_id in common_outcome_ids
            if all(market_rows[engine][match_id]["forecast_verdict"] in {"yes", "no"}
                   for engine in ARCHIVES)
        )
        per_engine = {}
        for engine in ARCHIVES:
            paired_rows = [market_rows[engine][match_id] for match_id in common_verdict_ids]
            per_engine[engine] = _metrics(paired_rows)
        probability_ids = sorted(
            match_id for match_id in common_outcome_ids
            if all(market_rows[engine][match_id]["forecast_yes_probability_pct"] is not None
                   for engine in ("v2", "v3"))
        )
        per_probability_engine = {}
        for engine in ("v2", "v3"):
            paired_rows = [market_rows[engine][match_id] for match_id in probability_ids]
            per_probability_engine[engine] = _metrics(paired_rows)
        matched_by_market[market] = {
            "common_outcome_match_count": len(common_outcome_ids),
            "common_verdict_match_count": len(common_verdict_ids),
            "common_probability_match_count_v2_v3": len(probability_ids),
            "common_verdict_match_ids": common_verdict_ids,
            "common_probability_match_ids_v2_v3": probability_ids,
            "metrics_by_engine_on_common_verdict_sample": per_engine,
            "probability_metrics_v2_v3_on_common_probability_sample": per_probability_engine,
        }
    # Segment analysis: all-segment metrics are descriptive; paired metrics
    # require every engine to have an eligible categorical prediction.
    segmented = {
        "by_competition": _segmented_metrics(normalized_markets, "competition"),
        "by_season": _segmented_metrics(normalized_markets, "season"),
        "by_month": _segmented_metrics(normalized_markets, "month"),
        "paired_by_competition": _paired_segment_metrics(normalized_markets, "competition"),
        "paired_by_season": _paired_segment_metrics(normalized_markets, "season"),
        "paired_by_month": _paired_segment_metrics(normalized_markets, "month"),
    }
    confidence = _confidence_metrics(normalized_markets)
    engine_versions = {
        engine: {
            "archive_schema_version": audit[engine].get("schema_version"),
            "archive_generated_at_utc": audit[engine].get("generated_at_utc"),
            "engine_metadata": audit[engine].get("engine_metadata", {}),
            "version_tracking": "archive_metadata_only",
        }
        for engine in ARCHIVES
    }
    report = {
        "schema_version": 4,
        "report_type": "prediction_archive_audit_and_backtest",
        "generated_at_utc": generated_at_utc or datetime.now(timezone.utc).isoformat(),
        "read_only": True,
        "archives": audit,
        "metrics_by_engine_market": summaries,
        "common_eligible_match_ids_all_engines": common_ids,
        "common_match_count_all_engines": len(common_ids),
        "matched_metrics_by_market": matched_by_market,
        "segmented_metrics": segmented,
        "confidence_reliability_by_band": confidence,
        "engine_versions": engine_versions,
        "notes": [
            "Structural audit and preliminary retrospective evaluation; not a betting-value analysis.",
            "V1 and V1.1 are categorical frequency/threshold systems, not calibrated probability forecasts.",
            "V1.1 future records without a stored pre-match snapshot are counted but excluded from historical backtest rows.",
            "Only records with a verified pre-kickoff snapshot, valid final score, and finished evaluation status enter accuracy metrics.",
            "V2/V3 Brier and Log Loss use probability_yes only; prediction_probability is intentionally ignored.",
            "V3 bootstrap and live contextual records are separated by source_type.",
            "Competition, season and month metrics are descriptive; paired metrics use identical match IDs within each segment.",
            "Confidence bands are calculated only from explicit numeric V2/V3 probabilities; V1/V1.1 do not expose calibrated probabilities.",
            "Engine version metadata reflects the archive schema/model metadata; it is not proof of calibration or causal performance improvement.",
        ],
    }
    matches_output = {
        "schema_version": 1,
        "generated_at_utc": report["generated_at_utc"],
        "description": "One row per archived match and engine, with explicit eligibility and exclusion reason.",
        "matches": normalized_matches,
    }
    markets_output = {
        "schema_version": 1,
        "generated_at_utc": report["generated_at_utc"],
        "description": "One row per match, engine and market; no probabilities are fabricated for V1/V1.1.",
        "predictions": normalized_markets,
    }
    return report, matches_output, markets_output


def main() -> None:
    from pronofoot.status import ROOT
    output_dir = ROOT / "data/processed/backtest"
    output_dir.mkdir(parents=True, exist_ok=True)
    report, matches, markets = build_outputs(ROOT)
    (output_dir / "archive-quality-audit.json").write_text(
        json.dumps({"schema_version": report["schema_version"], "archives": report["archives"],
                    "generated_at_utc": report["generated_at_utc"], "read_only": True}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8")
    (output_dir / "backtest-report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (output_dir / "backtest-matches.json").write_text(
        json.dumps(matches, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (output_dir / "backtest-predictions-by-market.json").write_text(
        json.dumps(markets, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("Audit archives : " + ", ".join(
        f"{name}={item.get('records', 0)} (éligibles={item.get('eligible_match_records', 0)})"
        for name, item in report["archives"].items()))
    print(f"Rapports : {output_dir}")


if __name__ == "__main__":
    main()
