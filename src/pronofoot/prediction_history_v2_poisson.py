"""Maintain a V2 Poisson archive containing upcoming matches only."""
from __future__ import annotations
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ARCHIVE = Path("data/processed/prediction-history-v2-poisson.json")

def _read(path: Path, default: Any):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default

def build_archive(root: Path | str | None = None, now: datetime | None = None, archive_path: Path | None = None) -> dict:
    from pronofoot.status import ROOT
    base = Path(root) if root is not None else ROOT
    current = (now or datetime.now(UTC)).astimezone(UTC)
    predictions = _read(base / "data/processed/over-under-v2-predictions.json", {})
    old_path = base / (archive_path or ARCHIVE)
    old = _read(old_path, {})
    indexed = {}
    for record in old.get("records", []) if isinstance(old, dict) else []:
        if not isinstance(record, dict) or not record.get("match_id"):
            continue
        try:
            kickoff = datetime.fromisoformat(str(record.get("kickoff_utc")).replace("Z", "+00:00"))
        except (ValueError, TypeError):
            continue
        if kickoff.tzinfo is None or kickoff <= current:
            continue
        if record.get("evaluation_status") != "pending":
            continue
        indexed[str(record["match_id"])] = record

    source_matches = predictions.get("matches", {}) if isinstance(predictions, dict) else {}
    for mid, item in source_matches.items():
        if not isinstance(item, dict) or item.get("status") != "available":
            continue
        kickoff = item.get("kickoff_utc")
        try:
            parsed = datetime.fromisoformat(str(kickoff).replace("Z", "+00:00"))
        except (ValueError, TypeError):
            continue
        if parsed.tzinfo is None or parsed <= current:
            continue
        markets = item.get("markets")
        if not isinstance(markets, dict):
            continue
        # Preserve the first actual pre-match snapshot for a match; never overwrite it.
        indexed.setdefault(str(mid), {
            "match_id": str(mid),
            "competition_slug": item.get("competition_slug"),
            "season": item.get("season"),
            "kickoff_utc": kickoff,
            "home_team": item.get("home_team"),
            "away_team": item.get("away_team"),
            "snapshot_at_utc": current.isoformat().replace("+00:00", "Z"),
            "snapshot_stage": "first_available_before_kickoff",
            "model": item.get("model") or predictions.get("model"),
            "lambda_home": item.get("lambda_home"),
            "lambda_away": item.get("lambda_away"),
            "lambda_total": item.get("lambda_total"),
            "threshold": item.get("threshold", 70),
            "calibration_status": item.get("calibration_status", "not_calibrated"),
            "prediction": markets,
            "actual": {"home_score": None, "away_score": None},
            "evaluation_status": "pending",
        })

    records = sorted(indexed.values(), key=lambda r: str(r.get("kickoff_utc") or ""))
    payload = {
        "schema_version": 3,
        "engine": "V2",
        "model": "independent_poisson_total_goals_v1",
        "generated_at_utc": current.isoformat().replace("+00:00", "Z"),
        "description": "Archive des seuls matchs futurs disposant d'un snapshot V2 Poisson réellement enregistré avant le coup d'envoi. Aucun backfill ni rétroaction; les matchs passés sont retirés.",
        "markets": ["over_1_5", "over_2_5"],
        "threshold": 70,
        "calibration_status": "not_calibrated",
        "records": records,
    }
    out = base / (archive_path or ARCHIVE)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return payload

def main():
    payload = build_archive()
    print(f"Archive V2 Poisson: {len(payload['records'])} matchs futurs, tous en attente.")

if __name__ == "__main__":
    main()
