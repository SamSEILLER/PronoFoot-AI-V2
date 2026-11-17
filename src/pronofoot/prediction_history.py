"""Immutable pre-match prediction archive and post-match evaluation."""
from __future__ import annotations

import argparse
import json
import math
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


FINISHED_STATUSES = {"finished", "ft", "full_time", "full-time", "ended"}
OVER_1_5_SELECTION_THRESHOLD = 0.70


def _parse_utc(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(UTC)


def _read_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def _load_match_files(folder: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if not folder.exists():
        return rows
    for path in sorted(folder.glob("*.json")):
        payload = _read_json(path, [])
        if isinstance(payload, list):
            rows.extend(row for row in payload if isinstance(row, dict))
    return rows


def _over_1_5_probability(lambda_home: Any, lambda_away: Any) -> float | None:
    values = (lambda_home, lambda_away)
    if any(not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v) or v < 0 for v in values):
        return None
    total = float(lambda_home) + float(lambda_away)
    return round(1.0 - math.exp(-total) * (1.0 + total), 6)


def update_prediction_archive(
    archive_path: Path,
    predictions_path: Path,
    matches_root: Path,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Append first pre-kickoff snapshots and attach verified final scores once."""
    current = (now or datetime.now(UTC)).astimezone(UTC)
    prediction_payload = _read_json(predictions_path, {})
    if not isinstance(prediction_payload, dict):
        raise ValueError("goal-predictions.json doit contenir un objet JSON.")
    archive = _read_json(archive_path, {"schema_version": 1, "generated_at_utc": None, "records": []})
    if not isinstance(archive, dict) or not isinstance(archive.get("records"), list):
        raise ValueError("Archive de pronostics invalide.")
    records = archive["records"]
    existing = {str(row.get("match_id")) for row in records if isinstance(row, dict) and row.get("match_id") is not None}

    added = 0
    matches = prediction_payload.get("matches", {})
    if isinstance(matches, dict):
        for match_id, fixture in matches.items():
            if not isinstance(fixture, dict) or str(match_id) in existing:
                continue
            kickoff = _parse_utc(fixture.get("kickoff_utc"))
            expected = fixture.get("expected_goals", {})
            if kickoff is None or kickoff <= current or not isinstance(expected, dict) or expected.get("status") != "estimated":
                continue
            probability = _over_1_5_probability(expected.get("lambda_home"), expected.get("lambda_away"))
            if probability is None:
                continue
            records.append({
                "match_id": str(match_id),
                "snapshot_at_utc": current.isoformat().replace("+00:00", "Z"),
                "kickoff_utc": fixture.get("kickoff_utc"),
                "competition": fixture.get("competition_slug") or "Compétition inconnue",
                "season": fixture.get("season"),
                "home_team": fixture.get("home_team"),
                "away_team": fixture.get("away_team"),
                "prediction": {
                    "market": "over_1_5",
                    "over_1_5_probability": probability,
                    "over_1_5_pick": probability >= OVER_1_5_SELECTION_THRESHOLD,
                    "decision_threshold": OVER_1_5_SELECTION_THRESHOLD,
                    "lambda_home": expected.get("lambda_home"),
                    "lambda_away": expected.get("lambda_away"),
                    "model": expected.get("model"),
                    "calibration_status": "not_calibrated",
                    "probability_method": "independent_poisson_sum",
                },
                "actual": None,
            })
            existing.add(str(match_id))
            added += 1

    by_id: dict[str, dict[str, Any]] = {}
    for match in _load_match_files(matches_root):
        match_id = match.get("match_id") or match.get("provider_match_id")
        if match_id is not None:
            by_id[str(match_id)] = match

    evaluated = 0
    for record in records:
        if not isinstance(record, dict) or record.get("actual") is not None:
            continue
        match = by_id.get(str(record.get("match_id")))
        if not isinstance(match, dict) or str(match.get("status", "")).strip().lower() not in FINISHED_STATUSES:
            continue
        home_score, away_score = match.get("home_score"), match.get("away_score")
        if any(not isinstance(score, int) or isinstance(score, bool) or score < 0 for score in (home_score, away_score)):
            continue
        record["actual"] = {
            "home_score": home_score,
            "away_score": away_score,
            "over_1_5": home_score + away_score >= 2,
            "result_source": "pitchapi_processed_matches",
        }
        evaluated += 1

    archive["schema_version"] = 1
    archive["generated_at_utc"] = current.isoformat().replace("+00:00", "Z")
    archive["description"] = "Snapshots pré-match immuables; résultats finaux ajoutés après confirmation."
    archive["records"] = sorted(records, key=lambda row: (str(row.get("kickoff_utc") or ""), str(row.get("match_id") or "")), reverse=True)
    archive_path.parent.mkdir(parents=True, exist_ok=True)
    archive_path.write_text(json.dumps(archive, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"snapshots_added": added, "results_attached": evaluated, "records_total": len(records)}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--predictions", type=Path, default=Path("data/processed/goal-predictions.json"))
    parser.add_argument("--matches", type=Path, default=Path("data/processed/matches"))
    args = parser.parse_args()
    print(json.dumps(update_prediction_archive(args.archive, args.predictions, args.matches), ensure_ascii=False))


if __name__ == "__main__":
    main()
