"""V3 adjusted predictions based on V3 Hist corrected lambdas."""
from __future__ import annotations

import json
import math
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pronofoot.btts_v2 import btts_probability
from pronofoot.over_1_5_v2 import (
    _read_weather_payload,
    _season_key,
    apply_weather_adjustment,
    over_1_5_probability,
)
from pronofoot.over_2_5_v2 import over_2_5_probability
from pronofoot.rest_adjustment import apply_rest_adjustment
from pronofoot.status import ROOT

MARKETS = {
    "o15": ("over_1_5", "config/o15-v2.json", 70.0, over_1_5_probability),
    "o25": ("over_2_5", "config/o25-v2.json", 70.0, over_2_5_probability),
    "btts": ("btts", "config/btts-v2.json", 65.0, btts_probability),
}


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        return None


def _load_rest_history(root: Path) -> list[dict[str, Any]]:
    """Historique du repos, comme en V2 : toutes les compétitions, saison en cours.

    La saison retenue est la plus récente de chaque compétition (matchs joués
    et à venir), afin qu'un match de la saison passée ne compte pas.
    """
    names = {
        path.name
        for folder in ("matches", "matches_future")
        for path in (root / "data/processed" / folder).glob("*.json")
    }
    history: list[dict[str, Any]] = []
    for name in sorted(names):
        loaded: dict[str, list[dict[str, Any]]] = {}
        for folder in ("matches", "matches_future"):
            rows = _read_json(root / "data/processed" / folder / name)
            loaded[folder] = [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
        seasons = {
            str(r.get("season")).strip()
            for r in loaded["matches"] + loaded["matches_future"]
            if isinstance(r.get("season"), str) and r["season"].strip()
        }
        if not seasons:
            history.extend(loaded["matches"])
            continue
        selected = max(seasons, key=_season_key)
        history.extend(r for r in loaded["matches"] if str(r.get("season", "")).strip() == selected)
    return history


def _threshold(root: Path, config_path: str, default: float) -> float:
    payload = _read_json(root / config_path)
    selection = payload.get("selection") if isinstance(payload, dict) else None
    value = selection.get("minimum_probability_pct") if isinstance(selection, dict) else default
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= 100:
        raise ValueError(f"Seuil invalide dans {config_path}")
    return float(value)


def _parse_kickoff(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        return parsed.astimezone(UTC) if parsed.tzinfo is not None else None
    except ValueError:
        return None


def _market_result(market: str, lambda_home: float, lambda_away: float,
                   threshold: float) -> dict[str, Any]:
    probability = MARKETS[market][3](lambda_home, lambda_away)
    yes = round(probability * 100.0, 2)
    return {
        "status": "available",
        "market": MARKETS[market][0],
        "probability_yes": yes,
        "probability_no": round(100.0 - yes, 2),
        "threshold_pct": threshold,
        "selection": "OUI" if yes >= threshold else "NON" if yes < 40.0 else "NEUTRE",
        "calibration_status": "experimental_not_calibrated",
    }


def build_predictions(root: Path | str | None = None,
                      generated_at: datetime | None = None) -> dict[str, Any]:
    base = Path(root) if root is not None else ROOT
    now = (generated_at or datetime.now(UTC)).astimezone(UTC)
    source_path = base / "data/processed/historical-v3-predictions.json"
    source = _read_json(source_path)
    if not isinstance(source, dict) or source.get("engine") != "historical_v3":
        raise ValueError("Source V3 Hist absente ou invalide.")
    source_matches = source.get("matches")
    if not isinstance(source_matches, dict):
        raise ValueError("Source V3 Hist: matches absent ou invalide.")

    # Upcoming fixtures are recalculated on every run. After kickoff the last
    # pre-kickoff forecast is frozen and never replaced.
    previous_payload = _read_json(base / "data/processed/v3-predictions.json")
    previous_matches = previous_payload.get("matches", {}) if isinstance(previous_payload, dict) else {}
    previous_generated = previous_payload.get("generated_at_utc") if isinstance(previous_payload, dict) else None
    if not isinstance(previous_matches, dict):
        previous_matches = {}

    rest_history = _load_rest_history(base)
    thresholds = {
        market: _threshold(base, config, default)
        for market, (_, config, default, _) in MARKETS.items()
    }
    output: dict[str, Any] = {}
    counts = {"available": 0, "unavailable": 0, "future": 0, "historical": 0}

    for match_id, snapshot in source_matches.items():
        if not isinstance(snapshot, dict):
            continue
        competition = str(snapshot.get("competition_slug") or "")
        fixture = {
            "match_id": str(snapshot.get("match_id") or match_id),
            "competition_slug": competition,
            "season": snapshot.get("season"),
            "kickoff_utc": snapshot.get("kickoff_utc"),
            "home_team": snapshot.get("home_team"),
            "away_team": snapshot.get("away_team"),
        }
        record = {
            key: snapshot.get(key)
            for key in ("match_id", "match_category", "current_season", "competition_slug",
                        "season", "kickoff_utc", "home_team", "away_team", "actual_score")
            if key in snapshot
        }
        previous_record = previous_matches.get(str(match_id))
        kickoff = _parse_kickoff(snapshot.get("kickoff_utc"))
        upcoming = (
            kickoff is not None and kickoff > now
            and snapshot.get("match_category") == "future"
            and snapshot.get("actual_score") is None
        )
        source_is_canonical = snapshot.get("corrected_lambda_source") == "corrected-lambdas-predictions.json"
        # Do not erase an available canonical forecast if the source is now unavailable.
        keep_on_missing = (
            isinstance(previous_record, dict)
            and previous_record.get("status") == "available"
            and previous_record.get("corrected_lambda_source") == "corrected-lambdas-predictions.json"
            and (snapshot.get("status") != "available" or not source_is_canonical)
        )
        if isinstance(previous_record, dict) and (not upcoming or keep_on_missing):
            preserved = dict(previous_record)
            if not preserved.get("snapshot_at_utc") and isinstance(previous_generated, str):
                preserved["snapshot_at_utc"] = previous_generated
            if snapshot.get("actual_score") is not None:
                preserved["actual_score"] = snapshot["actual_score"]
                preserved["match_category"] = "historical"
            preserved["current_season"] = snapshot.get("current_season", True)
            output[str(match_id)] = preserved
            counts["available" if preserved.get("status") == "available" else "unavailable"] += 1
            if preserved.get("match_category") == "future":
                counts["future"] += 1
            elif preserved.get("match_category") == "historical":
                counts["historical"] += 1
            continue

        record["source_engine"] = "historical_v3"
        record["corrected_lambda_source"] = snapshot.get("corrected_lambda_source")
        record["snapshot_at_utc"] = now.isoformat().replace("+00:00", "Z")
        record["source_lambdas"] = {
            "lambda_home": snapshot.get("lambda_home"),
            "lambda_away": snapshot.get("lambda_away"),
            "lambda_total": snapshot.get("lambda_total"),
        }

        valid = (
            source_is_canonical
            and snapshot.get("status") == "available"
            and isinstance(snapshot.get("lambda_home"), (int, float))
            and not isinstance(snapshot.get("lambda_home"), bool)
            and isinstance(snapshot.get("lambda_away"), (int, float))
            and not isinstance(snapshot.get("lambda_away"), bool)
            and math.isfinite(snapshot["lambda_home"]) and snapshot["lambda_home"] >= 0
            and math.isfinite(snapshot["lambda_away"]) and snapshot["lambda_away"] >= 0
        )
        if not valid:
            record.update({"status": "unavailable", "reason": snapshot.get("reason", "canonical_corrected_lambdas_missing_or_unmarked"), "markets": {}})
            output[str(match_id)] = record
            counts["unavailable"] += 1
            continue

        markets: dict[str, Any] = {}
        weather = _read_weather_payload(base, str(match_id))
        for market in MARKETS:
            result = _market_result(
                market, float(snapshot["lambda_home"]), float(snapshot["lambda_away"]),
                thresholds[market],
            )
            result = apply_rest_adjustment(result, rest_history, fixture)
            result = apply_weather_adjustment(result, weather, fixture)
            markets[market] = result

        record.update({
            "status": "available",
            "lambda_home": float(snapshot["lambda_home"]),
            "lambda_away": float(snapshot["lambda_away"]),
            "lambda_total": float(snapshot.get("lambda_total", snapshot["lambda_home"] + snapshot["lambda_away"])),
            "markets": markets,
            "adjustment_order": ["rest", "weather"],
            "calibration_status": "experimental_not_calibrated",
        })
        output[str(match_id)] = record
        counts["available"] += 1
        category = snapshot.get("match_category")
        if category == "future":
            counts["future"] += 1
        elif category == "historical":
            counts["historical"] += 1

    return {
        "schema_version": 1,
        "engine": "v3_adjusted",
        "model": "v3_hist_corrected_lambdas_plus_v2_rest_and_experimental_weather_adjustments",
        "generated_at_utc": now.isoformat().replace("+00:00", "Z"),
        "source": "historical-v3-predictions.json",
        "selection": {
            market: {"minimum_probability_pct": thresholds[market], "no_threshold_pct": 40.0}
            for market in MARKETS
        },
        "adjustments": {
            "order": ["rest", "weather"],
            "rest": "existing_v2_rest_adjustment",
            "weather": "existing_v2_experimental_weather_adjustment",
        },
        "matches": output,
        "quality": counts,
    }


def main() -> None:
    payload = build_predictions()
    target = ROOT / "data/processed/v3-predictions.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("V3 ajusté :", payload["quality"]["available"], "matchs disponibles sur", len(payload["matches"]))


if __name__ == "__main__":
    main()
