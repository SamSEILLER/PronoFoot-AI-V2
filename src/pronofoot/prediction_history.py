"""Pre-match snapshots and settlement for the experimental over-1.5 tier."""
from __future__ import annotations

import json
import math
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .status import ROOT

ARCHIVE_PATH = Path("data/processed/prediction-history.json")
MIN_SAMPLE = 5
TIER_LABELS = {
    1: "Très favorable",
    2: "Favorable",
    3: "Mitigé",
    4: "Défavorable",
}


def _dt(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else None
    except ValueError:
        return None


def _tier(home_pct: float | None, away_pct: float | None,
          home_n: int, away_n: int) -> int | None:
    if home_pct is None or away_pct is None or min(home_n, away_n) < MIN_SAMPLE:
        return None
    if home_pct >= 80 and away_pct >= 80:
        return 1
    if home_pct >= 70 and away_pct >= 70:
        return 2
    if home_pct >= 60 or away_pct >= 60:
        return 3
    return 4


def _over_rate(matches: list[dict[str, Any]], team_id: str, kickoff: datetime) -> dict[str, Any]:
    prior = []
    for row in matches:
        when = _dt(row.get("kickoff_utc") or row.get("date"))
        if when is None or when >= kickoff:
            continue
        if team_id not in (str(row.get("home_team_id") or ""), str(row.get("away_team_id") or "")):
            continue
        hs, aws = row.get("home_score"), row.get("away_score")
        if (isinstance(hs, int) and not isinstance(hs, bool) and hs >= 0
                and isinstance(aws, int) and not isinstance(aws, bool) and aws >= 0):
            prior.append((when, hs + aws >= 2))
    prior.sort(key=lambda item: item[0], reverse=True)
    sample = prior[:10]
    n = len(sample)
    hits = sum(1 for _, over in sample if over)
    return {"matches": n, "over_1_5_count": hits,
            "percentage": round(hits * 100 / n, 2) if n else None}


def _poisson_over15(expected_goals: dict[str, Any]) -> float | None:
    if expected_goals.get("status") != "estimated":
        return None
    lh, la = expected_goals.get("lambda_home"), expected_goals.get("lambda_away")
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0 for v in (lh, la)):
        return None
    # P(total goals >= 2) for independent Poisson variables.
    lam = float(lh) + float(la)
    return 1 - math.exp(-lam) * (1 + lam)


def build_prediction_history(root: Path = ROOT, now: datetime | None = None) -> dict[str, Any]:
    base = Path(root)
    current = (now or datetime.now(UTC)).astimezone(UTC)
    prediction_path = base / "data/processed/goal-predictions.json"
    payload = json.loads(prediction_path.read_text(encoding="utf-8")) if prediction_path.exists() else {}
    matches_by_comp: dict[str, list[dict[str, Any]]] = {}
    for file in (base / "data/processed/matches").glob("*.json"):
        try:
            rows = json.loads(file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(rows, list):
            matches_by_comp[file.stem] = [r for r in rows if isinstance(r, dict)]

    archive_path = base / ARCHIVE_PATH
    archive = json.loads(archive_path.read_text(encoding="utf-8")) if archive_path.exists() else {
        "schema_version": 1, "generated_at_utc": None, "records": []
    }
    records = archive.get("records") if isinstance(archive, dict) else []
    if not isinstance(records, list):
        records = []
    indexed = {str(r.get("match_id")): r for r in records if isinstance(r, dict) and r.get("match_id")}

    for match_id, item in (payload.get("matches") or {}).items():
        kickoff = _dt(item.get("kickoff_utc"))
        if kickoff is None or kickoff <= current:
            continue
        key = str(match_id)
        if key in indexed:
            continue
        home_id, away_id = item.get("home_team_id"), item.get("away_team_id")
        if not home_id or not away_id:
            continue
        rows = matches_by_comp.get(str(item.get("competition_slug") or ""), [])
        home = _over_rate(rows, str(home_id), kickoff)
        away = _over_rate(rows, str(away_id), kickoff)
        tier = _tier(home["percentage"], away["percentage"], home["matches"], away["matches"])
        eg = item.get("expected_goals") or {}
        probability = _poisson_over15(eg)
        indexed[key] = {
            "match_id": key, "competition": item.get("competition_slug"),
            "season": item.get("season"), "kickoff_utc": item.get("kickoff_utc"),
            "home_team": item.get("home_team"), "away_team": item.get("away_team"),
            "snapshot_at_utc": current.isoformat().replace("+00:00", "Z"),
            "prediction": {
                "over_1_5_tier": tier,
                "over_1_5_tier_label": TIER_LABELS.get(tier),
                "over_1_5_home_frequency": home,
                "over_1_5_away_frequency": away,
                "over_1_5_probability": round(probability, 6) if probability is not None else None,
                "over_1_5_pick": probability >= 0.70 if probability is not None else None,
                "probability_model": "independent_poisson_from_expected_goals_v1",
                "calibration_status": "not_calibrated",
            },
            "actual": {"home_score": None, "away_score": None, "over_1_5": None},
            "evaluation_status": "pending",
        }

    for record in indexed.values():
        if record.get("evaluation_status") != "pending":
            continue
        comp = str(record.get("competition") or "")
        match_id = str(record.get("match_id") or "")
        for row in matches_by_comp.get(comp, []):
            row_id = str(row.get("match_id") or row.get("provider_match_id") or "")
            if row_id != match_id:
                continue
            hs, aws = row.get("home_score"), row.get("away_score")
            status = str(row.get("status") or "").lower()
            if (status in {"finished", "ft", "full_time", "full-time"}
                    and isinstance(hs, int) and not isinstance(hs, bool) and hs >= 0
                    and isinstance(aws, int) and not isinstance(aws, bool) and aws >= 0):
                record["actual"] = {"home_score": hs, "away_score": aws, "over_1_5": hs + aws >= 2}
                record["evaluation_status"] = "evaluated"
            break

    ordered = sorted(indexed.values(), key=lambda r: str(r.get("kickoff_utc") or ""), reverse=True)
    result = {"schema_version": 1, "generated_at_utc": current.isoformat().replace("+00:00", "Z"),
              "description": "Snapshots pré-match immuables du pronostic expérimental +1,5 buts.",
              "records": ordered}
    archive_path.parent.mkdir(parents=True, exist_ok=True)
    archive_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


def main() -> None:
    result = build_prediction_history()
    pending = sum(r.get("evaluation_status") == "pending" for r in result["records"])
    evaluated = sum(r.get("evaluation_status") == "evaluated" for r in result["records"])
    print(f"Archive +1,5: {len(result['records'])} snapshots, {pending} en attente, {evaluated} évalués")


if __name__ == "__main__":
    main()
