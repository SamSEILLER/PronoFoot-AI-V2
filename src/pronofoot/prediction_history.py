"""Snapshots immuables créés la veille des matchs pour trois expérimentations de buts."""
from __future__ import annotations

import json
import math
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from .status import ROOT

ARCHIVE_PATH = Path("data/processed/prediction-history.json")
MIN_SAMPLE = 5
TIER_LABELS = {1: "Très favorable", 2: "Favorable", 3: "Mitigé", 4: "Défavorable"}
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


def _tier(home_pct: float | None, away_pct: float | None, home_n: int, away_n: int) -> int | None:
    if home_pct is None or away_pct is None or min(home_n, away_n) < MIN_SAMPLE:
        return None
    if home_pct >= 80 and away_pct >= 80:
        return 1
    if home_pct >= 70 and away_pct >= 70:
        return 2
    if home_pct >= 60 or away_pct >= 60:
        return 3
    return 4


def _rate(rows: list[dict[str, Any]], team_id: str, kickoff: datetime,
          season: str, predicate: Any) -> dict[str, Any]:
    prior = []
    for row in rows:
        when = _dt(row.get("kickoff_utc") or row.get("date"))
        if when is None or when >= kickoff or str(row.get("season") or "") != season:
            continue
        if team_id not in (str(row.get("home_team_id") or ""), str(row.get("away_team_id") or "")):
            continue
        hs, aws = row.get("home_score"), row.get("away_score")
        if (isinstance(hs, int) and not isinstance(hs, bool) and hs >= 0
                and isinstance(aws, int) and not isinstance(aws, bool) and aws >= 0):
            prior.append((when, predicate(hs, aws)))
    prior.sort(key=lambda item: item[0], reverse=True)
    sample = prior[:10]
    n = len(sample)
    hits = sum(1 for _, hit in sample if hit)
    return {"matches": n, "count": hits, "percentage": round(hits * 100 / n, 2) if n else None}


def _market_snapshot(rows: list[dict[str, Any]], home_id: str, away_id: str,
                     kickoff: datetime, season: str, predicate: Any) -> dict[str, Any]:
    home = _rate(rows, home_id, kickoff, season, predicate)
    away = _rate(rows, away_id, kickoff, season, predicate)
    tier = _tier(home["percentage"], away["percentage"], home["matches"], away["matches"])
    return {"tier": tier, "tier_label": TIER_LABELS.get(tier),
            "home_frequency": home, "away_frequency": away}


PICK_THRESHOLD = 0.70


def _poisson_market_probabilities(expected_goals: dict[str, Any]) -> dict[str, float] | None:
    """Probabilités marginales des marchés buts sous hypothèse Poisson indépendante."""
    if not isinstance(expected_goals, dict) or expected_goals.get("status") != "estimated":
        return None
    lh, la = expected_goals.get("lambda_home"), expected_goals.get("lambda_away")
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool)
               and math.isfinite(float(v)) and v >= 0 for v in (lh, la)):
        return None

    lambda_home, lambda_away = float(lh), float(la)
    total = lambda_home + lambda_away
    p_over_1_5 = 1 - math.exp(-total) * (1 + total)
    p_over_2_5 = 1 - math.exp(-total) * (1 + total + (total * total / 2))
    p_btts = (1 - math.exp(-lambda_home)) * (1 - math.exp(-lambda_away))
    return {
        "over_1_5": min(1.0, max(0.0, p_over_1_5)),
        "over_2_5": min(1.0, max(0.0, p_over_2_5)),
        "btts": min(1.0, max(0.0, p_btts)),
    }


def _poisson_over15(expected_goals: dict[str, Any]) -> float | None:
    """Compatibilité avec les appels historiques : probabilité du +1,5."""
    probabilities = _poisson_market_probabilities(expected_goals)
    return probabilities["over_1_5"] if probabilities is not None else None


def _model_market_snapshot(market: dict[str, Any], probability: float | None) -> dict[str, Any]:
    return {
        **market,
        "pick": probability >= PICK_THRESHOLD if probability is not None else None,
        "probability": round(probability, 6) if probability is not None else None,
        "pick_threshold": PICK_THRESHOLD,
    }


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
        markets = {name: _market_snapshot(rows, str(home_id), str(away_id), kickoff, season, predicate)
                   for name, predicate in MARKETS.items()}
        probabilities = _poisson_market_probabilities(item.get("expected_goals") or {})

        if key in indexed:
            # V1 complète ses propres picks sur les snapshots futurs existants.
            # Aucun snapshot d'un match commencé/terminé n'est recalculé.
            existing = indexed[key]
            if existing.get("evaluation_status") == "pending" and probabilities is not None:
                prediction = existing.setdefault("prediction", {})
                for market_name in MARKETS:
                    current_market = prediction.get(market_name)
                    has_pick = isinstance(current_market, dict) and isinstance(current_market.get("pick"), bool)
                    if not has_pick:
                        prediction[market_name] = _model_market_snapshot(
                            markets[market_name], probabilities[market_name]
                        )
                prediction["probability_model"] = "independent_poisson_from_expected_goals_v1"
                prediction["pick_threshold"] = PICK_THRESHOLD
                prediction["calibration_status"] = "not_calibrated"
            continue
        indexed[key] = {
            "match_id": key, "competition": item.get("competition_slug"), "season": season,
            "kickoff_utc": item.get("kickoff_utc"), "home_team": item.get("home_team"),
            "away_team": item.get("away_team"), "snapshot_at_utc": current.isoformat().replace("+00:00", "Z"),
            "snapshot_stage": snapshot_stage, "prediction": {
                "over_1_5": _model_market_snapshot(markets["over_1_5"], probabilities["over_1_5"] if probabilities else None),
                "over_2_5": _model_market_snapshot(markets["over_2_5"], probabilities["over_2_5"] if probabilities else None),
                "btts": _model_market_snapshot(markets["btts"], probabilities["btts"] if probabilities else None),
                "probability_model": "independent_poisson_from_expected_goals_v1",
                "pick_threshold": PICK_THRESHOLD,
                "calibration_status": "not_calibrated"},
            "actual": {"home_score": None, "away_score": None},
            "evaluation_status": "pending"}
        created += 1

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
              "description": "Snapshots immuables créés à J-1 (la veille du coup d'envoi) pour les expérimentations +1,5, +2,5 et BTTS. Les matchs terminés sont évalués puis archivés.",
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
