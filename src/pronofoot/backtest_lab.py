"""Read-only quality audit for PronoFoot prediction archives."""
from __future__ import annotations

import json
import math
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

ARCHIVES = {
    "v1": "data/processed/prediction-history.json",
    "v1_1": "data/processed/prediction-engine-v1-1.json",
    "v2": "data/processed/prediction-history-v2-poisson.json",
    "v3": "data/processed/prediction-history-v3-poisson.json",
}
MARKETS = ("over_1_5", "over_2_5", "btts")
FINISHED = {"finished", "ft", "full_time", "fulltime", "ended", "completed",
            "after_extra_time", "after_penalties"}


def _read(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _dt(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else None
    except ValueError:
        return None


def _records(payload: Any) -> list[dict]:
    if not isinstance(payload, dict):
        return []
    # V1.1 engine feed wraps records under matches; native archives use records.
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
    item = _engine_record(record, engine)
    prediction = item.get("prediction")
    return prediction if isinstance(prediction, dict) else {}


def _score(record: dict) -> tuple[Any, Any]:
    actual = record.get("actual") if isinstance(record.get("actual"), dict) else {}
    return actual.get("home_score"), actual.get("away_score")


def _valid_score(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _probability_markets(prediction: dict) -> int:
    count = 0
    for key in MARKETS:
        market = prediction.get(key)
        if not isinstance(market, dict):
            continue
        try:
            yes = float(market["probability_yes"])
            no = float(market["probability_no"])
            if math.isfinite(yes) and math.isfinite(no) and 0 <= yes <= 100 and 0 <= no <= 100:
                count += 1
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
    return count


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
    snapshot_lag = []
    v3_provenance = Counter()
    for record in records:
        kickoff = _dt(record.get("kickoff_utc"))
        item = _engine_record(record, engine)
        snapshot = _dt(item.get("snapshot_at_utc") or record.get("snapshot_at_utc"))
        if not str(record.get("match_id") or "").strip():
            counters["missing_match_id"] += 1
        if kickoff is None:
            counters["invalid_or_missing_kickoff"] += 1
        if snapshot is None:
            counters["invalid_or_missing_snapshot_time"] += 1
        elif kickoff is not None:
            if snapshot >= kickoff:
                counters["snapshot_not_before_kickoff"] += 1
            else:
                snapshot_lag.append((kickoff - snapshot).total_seconds() / 3600)
        hs, aws = _score(record)
        if _valid_score(hs) and _valid_score(aws):
            counters["valid_final_score"] += 1
        else:
            counters["missing_or_invalid_final_score"] += 1
        status = str(record.get("evaluation_status") or "").strip().lower()
        if status == "evaluated":
            counters["evaluation_status_evaluated"] += 1
        elif status == "pending":
            counters["evaluation_status_pending"] += 1
        else:
            counters["evaluation_status_other_or_missing"] += 1
        if engine == "v3":
            v3_provenance[str(record.get("source_type") or "unspecified")] += 1
        prediction = _prediction(record, engine)
        for market in MARKETS:
            item_market = prediction.get(market)
            if not isinstance(item_market, dict):
                market_counts[market]["missing"] += 1
                continue
            market_counts[market]["present"] += 1
            if engine in {"v2", "v3"} and (
                "probability_yes" in item_market or "probability_no" in item_market
            ):
                try:
                    yes, no = float(item_market["probability_yes"]), float(item_market["probability_no"])
                    if math.isfinite(yes) and math.isfinite(no) and 0 <= yes <= 100 and 0 <= no <= 100:
                        market_counts[market]["valid_probability"] += 1
                    else:
                        market_counts[market]["invalid_probability"] += 1
                except (KeyError, TypeError, ValueError, OverflowError):
                    market_counts[market]["invalid_probability"] += 1
            elif engine in {"v1", "v1_1"}:
                market_counts[market]["frequency_based"] += 1
    return {
        "engine": engine, "path": str(path), "exists": True, "readable": True,
        "schema_version": payload.get("schema_version"),
        "generated_at_utc": payload.get("generated_at_utc"),
        "records": len(records), "unique_match_ids": len(id_counts),
        "duplicate_match_ids": duplicates, "duplicate_record_count": sum(id_counts.values()) - len(id_counts),
        "counters": dict(counters),
        "markets": {key: dict(value) for key, value in market_counts.items()},
        "snapshot_lag_hours": {
            "count": len(snapshot_lag),
            "mean": round(sum(snapshot_lag) / len(snapshot_lag), 2) if snapshot_lag else None,
            "min": round(min(snapshot_lag), 2) if snapshot_lag else None,
            "max": round(max(snapshot_lag), 2) if snapshot_lag else None,
        },
        "v3_source_provenance": dict(v3_provenance),
        "probability_market_count": _probability_markets(
            _prediction(records[0], engine)) if records else 0,
    }


def build_audit(root: Path | str, generated_at_utc: str | None = None) -> dict:
    base = Path(root)
    results = {}
    for engine, relative in ARCHIVES.items():
        results[engine] = audit_archive(base / relative, engine)
    return {
        "schema_version": 1,
        "report_type": "prediction_archive_quality_audit",
        "generated_at_utc": generated_at_utc or datetime.now().astimezone().isoformat(),
        "read_only": True,
        "archives": results,
        "notes": [
            "This is a structural and data-quality audit, not a performance backtest.",
            "V1 and V1.1 are frequency/threshold systems, not calibrated probability forecasts.",
            "V1.1 records are expected in the V1.1 engine feed with matches[].engines.v1_1.",
            "V3 provenance must be reviewed before pooling bootstrap V2 records with contextual V3 snapshots.",
        ],
    }


def main() -> None:
    from pronofoot.status import ROOT
    output = ROOT / "data/processed/backtest/archive-quality-audit.json"
    report = build_audit(ROOT)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("Audit archives : " + ", ".join(
        f"{name}={item.get('records', 0)}" for name, item in report["archives"].items()
    ))
    print(f"Rapport : {output}")


if __name__ == "__main__":
    main()
