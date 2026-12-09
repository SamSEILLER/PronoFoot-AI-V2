"""Maintain a permanent V2 Poisson archive of pre-match snapshots and evaluations."""
from __future__ import annotations
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ARCHIVE = Path("data/processed/prediction-history-v2-poisson.json")
FINISHED_STATUSES = {"finished", "ft", "full_time", "fulltime", "ended", "completed", "after_extra_time", "after_penalties"}
MARKETS = {"over_1_5": lambda hs, a: hs + a >= 2, "over_2_5": lambda hs, a: hs + a >= 3, "btts": lambda hs, a: hs >= 1 and a >= 1}

def _read(path: Path, default: Any):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default

def _dt(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else None
    except ValueError:
        return None

def _valid_score(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0

def _backfill_btts(record: dict) -> bool:
    """Add BTTS to legacy records using preserved lambdas, never re-fit them."""
    prediction = record.setdefault("prediction", {})
    if "btts" in prediction:
        return False
    try:
        lh, la = float(record["lambda_home"]), float(record["lambda_away"])
    except (KeyError, TypeError, ValueError):
        return False
    if lh < 0 or la < 0:
        return False
    import math
    probability_yes = (1 - math.exp(-lh)) * (1 - math.exp(-la))
    yes, no = round(probability_yes * 100, 2), round((1 - probability_yes) * 100, 2)
    threshold = record.get("threshold", 70)
    choice = "OUI" if yes >= threshold else "NON" if no > 70.0 else "NEUTRE"
    prediction["btts"] = {"probability_yes": yes, "probability_no": no, "prediction": choice, "prediction_probability": max(yes, no), "threshold": threshold, "retrocalculated": True}
    record["btts_backfill_status"] = "retrocalculated_from_archived_lambdas"
    if record.get("evaluation_status") == "evaluated" and isinstance(record.get("actual"), dict):
        hs, away = record["actual"].get("home_score"), record["actual"].get("away_score")
        if _valid_score(hs) and _valid_score(away):
            actual = "OUI" if hs >= 1 and away >= 1 else "NON"
            record.setdefault("evaluation", {})["btts"] = {"actual": actual, "prediction": choice, "success": choice == actual}
    return True

def _evaluate(record: dict, rows: list[dict]) -> bool:
    if record.get("evaluation_status") == "evaluated":
        return False
    match_id = str(record.get("match_id") or "")
    for row in rows:
        if str(row.get("match_id") or row.get("provider_match_id") or "") != match_id:
            continue
        provider = row.get("provider_record") if isinstance(row.get("provider_record"), dict) else {}
        hs = row.get("home_score", provider.get("score_home"))
        away = row.get("away_score", provider.get("score_away"))
        status = str(row.get("status") or provider.get("status") or "").strip().lower().replace("-", "_").replace(" ", "_")
        if status not in FINISHED_STATUSES or not (_valid_score(hs) and _valid_score(away)):
            return False
        record["actual"] = {"home_score": hs, "away_score": away}
        record["evaluation_status"] = "evaluated"
        results = {}
        for market, predicate in MARKETS.items():
            pred = record.get("prediction", {}).get(market, {})
            choice = str(pred.get("prediction", "")).upper()
            actual = predicate(hs, away)
            results[market] = {"actual": "OUI" if actual else "NON", "prediction": choice,
                "success": choice in {"OUI", "NON"} and choice == ("OUI" if actual else "NON")}
        record["evaluation"] = results
        return True
    return False

def build_archive(root: Path | str | None = None, now: datetime | None = None, archive_path: Path | None = None) -> dict:
    from pronofoot.status import ROOT
    base = Path(root) if root is not None else ROOT
    current = (now or datetime.now(UTC)).astimezone(UTC)
    predictions = _read(base / "data/processed/over-under-v2-predictions.json", {})
    archive_file = base / archive_path if archive_path is not None else base / ARCHIVE
    old = _read(archive_file, {})
    indexed = {}
    old_records = old.get("records", []) if isinstance(old, dict) else []
    legacy_invalid_removed = 0
    for record in old_records:
        if not isinstance(record, dict) or not record.get("match_id"):
            continue
        # One-time cleanup: legacy snapshots captured earlier than J-1 are invalid
        # for the confirmed archive policy and must not inflate the counters.
        if record.get("snapshot_stage") == "first_available_before_kickoff":
            kickoff = _dt(record.get("kickoff_utc"))
            snapshot = _dt(record.get("snapshot_at_utc"))
            if kickoff is None or snapshot is None or (kickoff.date() - snapshot.date()).days != 1:
                legacy_invalid_removed += 1
                continue
        indexed[str(record["match_id"])] = record
    backfilled = 0
    for record in indexed.values():
        if _backfill_btts(record):
            backfilled += 1
    source_matches = predictions.get("matches", {}) if isinstance(predictions, dict) else {}
    created = 0
    for mid, item in source_matches.items():
        if not isinstance(item, dict) or item.get("status") != "available":
            continue
        kickoff = _dt(item.get("kickoff_utc"))
        if kickoff is None or kickoff <= current:
            continue
        # Match V1: create snapshots only on calendar J-1 (local date in UTC here).
        if (kickoff.date() - current.date()).days != 1:
            continue
        markets = item.get("markets")
        if not isinstance(markets, dict):
            continue
        key = str(mid)
        if key not in indexed:
            indexed[key] = {"match_id": key, "competition_slug": item.get("competition_slug"), "season": item.get("season"),
                "kickoff_utc": item.get("kickoff_utc"), "home_team": item.get("home_team"), "away_team": item.get("away_team"),
                "snapshot_at_utc": current.isoformat().replace("+00:00", "Z"), "snapshot_stage": "J-1",
                "model": item.get("model") or predictions.get("model"), "lambda_home": item.get("lambda_home"),
                "lambda_away": item.get("lambda_away"), "lambda_total": item.get("lambda_total"),
                "threshold": item.get("threshold", 70), "calibration_status": item.get("calibration_status", "not_calibrated"),
                "prediction": json.loads(json.dumps(markets)), "actual": {"home_score": None, "away_score": None},
                "evaluation_status": "pending"}
            created += 1
    # Reclasser les trois marchés avec leur seuil OUI propre et la règle NON commune.
    o15_reclassified = 0
    for record in indexed.values():
        prediction = record.get("prediction")
        if not isinstance(prediction, dict):
            continue
        thresholds = {"over_1_5": 65.0, "over_2_5": 70.0, "btts": 70.0}
        for market, yes_threshold in thresholds.items():
            item = prediction.get(market)
            if not isinstance(item, dict):
                continue
            probability_yes = item.get("probability_yes")
            if not isinstance(probability_yes, (int, float)) or isinstance(probability_yes, bool):
                continue
            probability_no = item.get("probability_no")
            if not isinstance(probability_no, (int, float)) or isinstance(probability_no, bool):
                probability_no = round(100.0 - float(probability_yes), 2)
            previous = (item.get("prediction"), item.get("threshold"))
            decision = ("OUI" if probability_yes >= yes_threshold else
                        "NON" if probability_no > 70.0 else "NEUTRE")
            item["probability_no"] = round(float(probability_no), 2)
            item["prediction"] = decision
            item["threshold"] = yes_threshold
            item["no_threshold_pct"] = 70.0
            item["no_rule"] = "probability_no_strictly_gt_70_else_neutral_if_yes_not_validated"
            item["prediction_probability"] = float(probability_yes) if decision == "OUI" else float(probability_no) if decision == "NON" else max(float(probability_yes), float(probability_no))
            if market == "over_1_5" and previous != (decision, yes_threshold):
                o15_reclassified += 1
        record["thresholds"] = thresholds
        actual = record.get("actual")
        if record.get("evaluation_status") == "evaluated" and isinstance(actual, dict):
            hs, away = actual.get("home_score"), actual.get("away_score")
            if _valid_score(hs) and _valid_score(away):
                evaluation = record.setdefault("evaluation", {})
                for market, predicate in MARKETS.items():
                    item = prediction.get(market)
                    if not isinstance(item, dict):
                        continue
                    decision = str(item.get("prediction", "")).upper()
                    outcome = "OUI" if predicate(hs, away) else "NON"
                    previous = evaluation.get(market) if isinstance(evaluation.get(market), dict) else {}
                    evaluation[market] = {
                        **previous, "actual": outcome, "prediction": decision,
                        "success": decision in {"OUI", "NON"} and decision == outcome,
                    }

    match_rows = {}
    for file in (base / "data/processed/matches").glob("*.json"):
        rows = _read(file, [])
        if isinstance(rows, list):
            match_rows[file.stem] = [r for r in rows if isinstance(r, dict)]
    evaluated_now = 0
    for record in indexed.values():
        slug = str(record.get("competition_slug") or record.get("competition") or "")
        if _evaluate(record, match_rows.get(slug, [])):
            evaluated_now += 1
    records = sorted(indexed.values(), key=lambda r: str(r.get("kickoff_utc") or ""), reverse=True)
    payload = {"schema_version": 4, "engine": "V2", "model": "independent_poisson_total_goals_btts_v1",
        "generated_at_utc": current.isoformat().replace("+00:00", "Z"),
        "description": "Archive permanente V2 Poisson : snapshots créés uniquement à J-1 comme V1. Scores finaux et évaluations ajoutés après disponibilité; aucun snapshot rétroactif créé.",
        "markets": ["over_1_5", "over_2_5", "btts"], "threshold": 70,
        "thresholds": {"over_1_5": 65, "over_2_5": 70, "btts": 70},
        "calibration_status": "not_calibrated",
        "records": records, "snapshots_created_this_run": created, "evaluated_this_run": evaluated_now, "o15_reclassified_this_run": o15_reclassified, "btts_backfilled_this_run": backfilled, "legacy_invalid_removed_this_run": legacy_invalid_removed}
    archive_file.parent.mkdir(parents=True, exist_ok=True)
    archive_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return payload

def main():
    payload = build_archive()
    pending = sum(r.get("evaluation_status") == "pending" for r in payload["records"])
    evaluated = sum(r.get("evaluation_status") == "evaluated" for r in payload["records"])
    print(f"Archive V2 Poisson permanente: {len(payload['records'])} matchs, {pending} en attente, {evaluated} évalués; {payload.get('evaluated_this_run', 0)} évalués ce run.")

if __name__ == "__main__":
    main()
