"""Snapshots J-1 à fréquences figées ; verdicts V1 recalculés selon les seuils en vigueur."""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from .status import ROOT

ARCHIVE_PATH = Path("data/processed/prediction-history.json")
MIN_SAMPLE = 2
THRESHOLD_V1 = 65
MARKET_THRESHOLDS_V1 = {"over_1_5": 70, "over_2_5": 70, "btts": THRESHOLD_V1}
NO_THRESHOLD_V1 = 50
FINISHED_STATUSES = {"finished", "ft", "full_time", "fulltime", "ended", "completed", "after_extra_time", "after_penalties"}
MARKETS = {
    "over_1_5": lambda hs, aws: hs + aws >= 2,
    "over_2_5": lambda hs, aws: hs + aws >= 3,
    "btts": lambda hs, aws: hs >= 1 and aws >= 1,
}


def _dt(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else None
    except ValueError:
        return None


def _status(home_pct: float | None, away_pct: float | None, home_n: int, away_n: int,
            threshold: int = THRESHOLD_V1, no_threshold: int = NO_THRESHOLD_V1) -> str:
    if home_pct is None or away_pct is None or min(home_n, away_n) < MIN_SAMPLE:
        return "unavailable"
    mean = (float(home_pct) + float(away_pct)) / 2
    return "yes" if mean >= threshold else "no" if mean < no_threshold else "neutral"

def _rate(rows: list[dict[str, Any]], team_id: str, kickoff: datetime,
          season: str, predicate: Any) -> dict[str, Any]:
    prior = []
    seen_match_ids: set[str] = set()
    for row in rows:
        when = _dt(row.get("kickoff_utc") or row.get("date"))
        if when is None or when >= kickoff or str(row.get("season") or "") != season:
            continue
        if team_id not in (str(row.get("home_team_id") or ""), str(row.get("away_team_id") or "")):
            continue
        status = str(row.get("status") or "").strip().lower().replace("-", "_").replace(" ", "_")
        if status not in FINISHED_STATUSES:
            continue
        hs, aws = row.get("home_score"), row.get("away_score")
        if (isinstance(hs, int) and not isinstance(hs, bool) and hs >= 0
                and isinstance(aws, int) and not isinstance(aws, bool) and aws >= 0):
            # Deduplicate valid historical matches by match_id (provider ID fallback).
            # Rows without an identifier cannot be safely deduplicated.
            match_id = str(row.get("match_id") or row.get("provider_match_id") or "").strip()
            if match_id and match_id in seen_match_ids:
                continue
            if match_id:
                seen_match_ids.add(match_id)
            prior.append((when, predicate(hs, aws)))
    prior.sort(key=lambda item: item[0], reverse=True)
    sample = prior[:10]
    n = len(sample)
    hits = sum(1 for _, hit in sample if hit)
    return {"matches": n, "count": hits, "percentage": round(hits * 100 / n) if n else None}


def _market_snapshot(rows: list[dict[str, Any]], home_id: str, away_id: str,
                     kickoff: datetime, season: str, predicate: Any,
                     threshold: int = THRESHOLD_V1) -> dict[str, Any]:
    home = _rate(rows, home_id, kickoff, season, predicate)
    away = _rate(rows, away_id, kickoff, season, predicate)
    status = _status(home["percentage"], away["percentage"], home["matches"], away["matches"], threshold)
    return {"status": status, "threshold": threshold, "no_threshold": NO_THRESHOLD_V1,
            "combined_mean_pct": round((home["percentage"] + away["percentage"]) / 2, 2)
                if home["percentage"] is not None and away["percentage"] is not None else None,
            "home_frequency": home, "away_frequency": away}


def build_prediction_history(root: Path = ROOT, now: datetime | None = None, archive_path: Path | None = None) -> dict[str, Any]:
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

    archive_path = base / (archive_path or ARCHIVE_PATH)
    archive = json.loads(archive_path.read_text(encoding="utf-8")) if archive_path.exists() else {}
    # Conserver tous les snapshots déjà publiés : ils ne doivent jamais être écrasés.
    indexed = {str(r.get("match_id")): r for r in archive.get("records", [])
               if isinstance(r, dict) and r.get("match_id")}

    created = 0
    for match_id, item in (payload.get("matches") or {}).items():
        kickoff = _dt(item.get("kickoff_utc"))
        if kickoff is None or kickoff <= current:
            continue
        days_before = (kickoff.date() - current.date()).days
        if days_before != 1:
            continue
        snapshot_stage = "J-1"
        key = str(match_id)
        home_id, away_id = item.get("home_team_id"), item.get("away_team_id")
        season = str(item.get("season") or "")
        if not home_id or not away_id or not season:
            continue
        rows = matches_by_comp.get(str(item.get("competition_slug") or ""), [])
        markets = {name: _market_snapshot(rows, str(home_id), str(away_id), kickoff, season, predicate,
                                          MARKET_THRESHOLDS_V1.get(name, THRESHOLD_V1))
                   for name, predicate in MARKETS.items()}
        if key in indexed:
            # Les snapshots existants restent figés : on ne recalcule pas leurs fréquences.
            continue
        indexed[key] = {
            "match_id": key, "competition": item.get("competition_slug"), "season": season,
            "kickoff_utc": item.get("kickoff_utc"), "home_team": item.get("home_team"),
            "away_team": item.get("away_team"), "snapshot_at_utc": current.isoformat().replace("+00:00", "Z"),
            "snapshot_stage": snapshot_stage, "prediction": markets,
            "actual": {"home_score": None, "away_score": None},
            "evaluation_status": "pending"}
        created += 1

    for record in indexed.values():
        prediction = record.get("prediction")
        if not isinstance(prediction, dict):
            continue
        # Migration des archives : conserver les fréquences originales, supprimer les niveaux.
        for market_name in MARKETS:
            market = prediction.get(market_name)
            if not isinstance(market, dict):
                continue
            home = market.get("home_frequency") or {}
            away = market.get("away_frequency") or {}
            threshold = MARKET_THRESHOLDS_V1.get(market_name, THRESHOLD_V1)
            previous_threshold = market.get("threshold")
            if (previous_threshold is not None and previous_threshold != threshold
                    and "original_threshold_pct" not in market):
                market["original_threshold_pct"] = previous_threshold
            market["status"] = _status(home.get("percentage"), away.get("percentage"),
                                       int(home.get("matches") or 0), int(away.get("matches") or 0), threshold)
            market["threshold"] = threshold
            market["no_threshold"] = NO_THRESHOLD_V1
            market["combined_mean_pct"] = (
                round((float(home["percentage"]) + float(away["percentage"])) / 2, 2)
                if home.get("percentage") is not None and away.get("percentage") is not None else None
            )
            market.pop("tier", None)
            market.pop("tier_label", None)
            for obsolete in ("pick", "probability", "pick_threshold"):
                market.pop(obsolete, None)
        for obsolete in ("probability_model", "pick_threshold", "calibration_status"):
            prediction.pop(obsolete, None)

    for record in indexed.values():
        if record.get("evaluation_status") != "pending":
            continue
        for row in matches_by_comp.get(str(record.get("competition") or ""), []):
            if str(row.get("match_id") or row.get("provider_match_id") or "") != str(record["match_id"]):
                continue
            provider = row.get("provider_record") if isinstance(row.get("provider_record"), dict) else {}
            hs = row.get("home_score", provider.get("score_home"))
            aws = row.get("away_score", provider.get("score_away"))
            status = str(row.get("status") or provider.get("status") or "").strip().lower().replace("-", "_").replace(" ", "_")
            finished = status in {"finished", "ft", "full_time", "fulltime", "ended", "completed", "after_extra_time", "after_penalties"}
            if (finished and isinstance(hs, int) and not isinstance(hs, bool) and hs >= 0
                    and isinstance(aws, int) and not isinstance(aws, bool) and aws >= 0):
                record["actual"] = {"home_score": hs, "away_score": aws}
                record["evaluation_status"] = "evaluated"
            break

    ordered = sorted(indexed.values(), key=lambda r: str(r.get("kickoff_utc") or ""), reverse=True)
    result = {"schema_version": 2, "generated_at_utc": current.isoformat().replace("+00:00", "Z"),
              "description": "Snapshots J-1 basés sur les fréquences des 10 derniers matchs de même compétition et saison. V1 : OUI si la moyenne atteint 65 %, NON si elle est strictement inférieure à 50 %, sinon NEUTRE ; minimum 2 matchs valides par équipe. Les scores finaux sont complétés à mesure de leur disponibilité.",
              "records": ordered, "created_this_run": created}
    archive_path.parent.mkdir(parents=True, exist_ok=True)
    archive_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


def main() -> None:
    result = build_prediction_history()
    pending = sum(r.get("evaluation_status") == "pending" for r in result["records"])
    evaluated = sum(r.get("evaluation_status") == "evaluated" for r in result["records"])
    print(f"Historique des pronostics : {len(result['records'])} matchs, {pending} en attente, {evaluated} évalués; "
          f"{result.get('created_this_run', 0)} nouveaux snapshots")


if __name__ == "__main__":
    main()
