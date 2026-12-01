"""Maintain a permanent V3 Poisson archive using existing pre-match V3 snapshots."""
from __future__ import annotations

import json
import math
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ARCHIVE = Path("data/processed/prediction-history-v3-poisson.json")
SOURCE = Path("data/processed/prediction-history-v3.json")
THRESHOLD = 70
FINISHED_STATUSES = {"finished", "ft", "full_time", "fulltime", "ended", "completed", "after_extra_time", "after_penalties"}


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


def _probabilities(lambda_home: Any, lambda_away: Any) -> dict[str, dict[str, float | str]]:
    lh, la = float(lambda_home), float(lambda_away)
    if not math.isfinite(lh) or not math.isfinite(la) or lh < 0 or la < 0:
        raise ValueError("Invalid V3 lambdas")
    total = lh + la
    p15 = 1 - math.exp(-total) * (1 + total)
    p25 = 1 - math.exp(-total) * (1 + total + total * total / 2)
    pbtts = (1 - math.exp(-lh)) * (1 - math.exp(-la))
    values = {"over_1_5": p15, "over_2_5": p25, "btts": pbtts}
    result = {}
    for market, probability in values.items():
        yes = round(probability * 100, 2)
        no = round((1 - probability) * 100, 2)
        choice = "OUI" if yes >= THRESHOLD else "NON"
        result[market] = {
            "probability_yes": yes, "probability_no": no,
            "prediction": choice, "prediction_probability": max(yes, no),
            "threshold": THRESHOLD,
        }
    return result


def _evaluate(record: dict, rows: list[dict]) -> bool:
    actual = record.get("actual") if isinstance(record.get("actual"), dict) else {}
    hs, away = actual.get("home_score"), actual.get("away_score")
    # Imported V3 snapshots may already contain final scores; calculate market
    # evaluations from those scores without changing the original snapshot.
    if _valid_score(hs) and _valid_score(away):
        results = {
            "over_1_5": "OUI" if hs + away >= 2 else "NON",
            "over_2_5": "OUI" if hs + away >= 3 else "NON",
            "btts": "OUI" if hs >= 1 and away >= 1 else "NON",
        }
        record["evaluation"] = {
            market: {"actual": outcome, "prediction": record["prediction"][market]["prediction"],
                     "success": record["prediction"][market]["prediction"] == outcome}
            for market, outcome in results.items()
        }
        record["evaluation_status"] = "evaluated"
        return True

    if record.get("evaluation_status") == "evaluated":
        return False
    mid = str(record.get("match_id") or "")
    for row in rows:
        if str(row.get("match_id") or row.get("provider_match_id") or "") != mid:
            continue
        provider = row.get("provider_record") if isinstance(row.get("provider_record"), dict) else {}
        hs = row.get("home_score", provider.get("score_home"))
        away = row.get("away_score", provider.get("score_away"))
        status = str(row.get("status") or provider.get("status") or "").strip().lower().replace("-", "_").replace(" ", "_")
        if status not in FINISHED_STATUSES or not (_valid_score(hs) and _valid_score(away)):
            return False
        record["actual"] = {"home_score": hs, "away_score": away}
        return _evaluate(record, [])
    return False

def build_archive(root: Path | str | None = None, now: datetime | None = None,
                 archive_path: Path | None = None, source_path: Path | None = None) -> dict:
    from pronofoot.status import ROOT
    base = Path(root) if root is not None else ROOT
    current = (now or datetime.now(UTC)).astimezone(UTC)
    source_file = base / (source_path or SOURCE)
    source = _read(source_file, {})
    archive_file = base / (archive_path or ARCHIVE)
    old = _read(archive_file, {})
    indexed = {}
    for rec in old.get("records", []) if isinstance(old, dict) else []:
        if isinstance(rec, dict) and rec.get("match_id"):
            indexed[str(rec["match_id"])] = rec

    imported = 0
    source_records = source.get("records", []) if isinstance(source, dict) else []
    for src in source_records:
        if not isinstance(src, dict) or not src.get("match_id"):
            continue
        mid = str(src["match_id"])
        if mid in indexed:
            continue
        model = src.get("model") if isinstance(src.get("model"), dict) else {}
        lh, la = model.get("lambda_home"), model.get("lambda_away")
        if lh is None or la is None:
            continue
        try:
            prediction = _probabilities(lh, la)
        except (TypeError, ValueError, OverflowError):
            continue
        indexed[mid] = {
            "match_id": mid, "competition_slug": src.get("competition"),
            "season": src.get("season"), "kickoff_utc": src.get("kickoff_utc"),
            "home_team": src.get("home_team"), "away_team": src.get("away_team"),
            "snapshot_at_utc": src.get("snapshot_at_utc"),
            "snapshot_stage": src.get("snapshot_stage") or "pre_match",
            "source_type": "v3_snapshot_import",
            "model": model.get("id"), "lambda_home": lh, "lambda_away": la,
            "lambda_total": model.get("lambda_total", float(lh) + float(la)),
            "threshold": THRESHOLD, "calibration_status": model.get("calibration_status", "not_calibrated"),
            "prediction": prediction,
            "actual": src.get("actual") or {"home_score": None, "away_score": None},
            "evaluation_status": src.get("evaluation_status") or "pending",
        }
        imported += 1

    match_rows = {}
    for file in (base / "data/processed/matches").glob("*.json"):
        rows = _read(file, [])
        if isinstance(rows, list):
            match_rows[file.stem] = [r for r in rows if isinstance(r, dict)]
    evaluated_now = 0
    for rec in indexed.values():
        slug = str(rec.get("competition_slug") or rec.get("competition") or "")
        if _evaluate(rec, match_rows.get(slug, [])):
            evaluated_now += 1

    records = sorted(indexed.values(), key=lambda r: str(r.get("kickoff_utc") or ""), reverse=True)
    payload = {
        "schema_version": 1, "engine": "V3", "model": "v3_snapshot_lambdas_poisson_markets_v1",
        "generated_at_utc": current.isoformat().replace("+00:00", "Z"),
        "description": "Archive V3 : import des snapshots V3 existants, calcul Poisson des marchés +1,5, +2,5 et BTTS avec seuil binaire 70 %. Snapshots pré-match préservés; modèle non calibré.",
        "markets": ["over_1_5", "over_2_5", "btts"], "threshold": THRESHOLD,
        "calibration_status": "not_calibrated", "records": records,
        "snapshots_imported_this_run": imported, "evaluated_this_run": evaluated_now,
    }
    archive_file.parent.mkdir(parents=True, exist_ok=True)
    archive_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return payload


def main():
    payload = build_archive()
    pending = sum(r.get("evaluation_status") == "pending" for r in payload["records"])
    evaluated = sum(r.get("evaluation_status") == "evaluated" for r in payload["records"])
    print(f"Archive V3 Poisson : {len(payload['records'])} matchs, {pending} pending, {evaluated} évalués; {payload.get('snapshots_imported_this_run', 0)} importés.")


if __name__ == "__main__":
    main()
