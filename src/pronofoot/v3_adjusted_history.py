"""Maintain an independent archive for V3 adjusted snapshots and results."""
from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pronofoot.corrected_lambdas import calculate_corrected_lambdas
from pronofoot.lambda_reference import calculate_base_lambdas
from pronofoot.opponent_strength import calculate_opponent_strength
from pronofoot.over_1_5_v2 import _read_weather_payload, apply_weather_adjustment
from pronofoot.rest_adjustment import apply_rest_adjustment
from pronofoot.v3_adjusted import _market_result

# The workflow installs the package before running it with python -m.
# In that case __file__ points into site-packages, not the checked-out
# repository. Resolve data paths from the workflow working directory first.
_CWD = Path.cwd().resolve()
ROOT = _CWD if (_CWD / "data/processed").is_dir() else Path(__file__).resolve().parents[2]
MARKETS = ("o15", "o25", "btts")
THRESHOLDS = {"o15": 70.0, "o25": 70.0, "btts": 65.0}
COLLECTION_START = datetime(2026, 12, 6, tzinfo=timezone.utc)
RECONSTRUCTION_START = datetime(2026, 12, 27, 12, 30, tzinfo=timezone.utc)
FINISHED = {"finished", "ft", "full_time", "full-time", "fulltime", "ended",
            "completed", "played", "after_extra_time", "after_penalties"}


def read(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        return {} if default is None else default


def write(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def parse_dt(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed.astimezone(timezone.utc) if parsed.tzinfo else None
    except ValueError:
        return None


def actual_outcome(market: str, home: int, away: int) -> bool:
    if market == "o15":
        return home + away >= 2
    if market == "o25":
        return home + away >= 3
    return home > 0 and away > 0


def load_final_scores(root: Path) -> dict[str, dict]:
    scores: dict[str, dict] = {}
    match_dir = root / "data/processed/matches"
    if not match_dir.exists():
        return scores
    for path in sorted(match_dir.glob("*.json")):
        rows = read(path, [])
        if not isinstance(rows, list):
            continue
        for match in rows:
            if not isinstance(match, dict):
                continue
            status = str(match.get("status") or "").strip().lower().replace(" ", "_")
            home, away = match.get("home_score"), match.get("away_score")
            if status not in FINISHED or not all(
                isinstance(x, int) and not isinstance(x, bool) and x >= 0 for x in (home, away)
            ):
                continue
            value = {"home_score": home, "away_score": away, "status": status}
            for field in ("match_id", "provider_match_id"):
                if match.get(field) is not None:
                    scores[str(match[field])] = value
    return scores


def _record_key(row: dict) -> tuple[str, str] | None:
    market, match_id = row.get("market"), row.get("match_id")
    if market not in MARKETS or match_id is None:
        return None
    return market, str(match_id)


def _migrate_shared(root: Path, indexed: dict) -> int:
    shared_path = root / "data/processed/specialized-engine-history.json"
    shared = read(shared_path)
    rows = shared.get("records", []) if isinstance(shared, dict) else []
    migrated = 0
    kept = []
    for row in rows if isinstance(rows, list) else []:
        if isinstance(row, dict) and row.get("engine") == "v3adj":
            key = _record_key(row)
            if key:
                indexed.setdefault(key, dict(row))
                migrated += 1
        else:
            kept.append(row)
    if isinstance(shared, dict):
        shared["records"] = kept
        write(shared_path, shared)
    return migrated


def migrate(root: Path = ROOT) -> dict:
    dedicated_path = root / "data/processed/specialized-engine-history-v3-adjusted.json"
    old = read(dedicated_path)
    indexed: dict[tuple[str, str], dict] = {}
    for row in old.get("records", []) if isinstance(old.get("records"), list) else []:
        if isinstance(row, dict) and (key := _record_key(row)):
            indexed[key] = dict(row)
    migrated = _migrate_shared(root, indexed)
    records = sorted(indexed.values(), key=lambda r: (r.get("kickoff_utc") or "", r.get("market") or "", str(r.get("match_id") or "")))
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    counts = {market: sum(1 for row in records if row.get("market") == market) for market in MARKETS}
    write(dedicated_path, {
        "schema_version": 1, "engine": "v3_adjusted", "generated_at_utc": now,
        "records": records, "counts": counts,
    })
    print(f"V3 ajusté migration: {migrated} lignes transférées; archive dédiée={len(records)}; {counts}")
    return {"migrated": migrated, "records": len(records), "counts": counts}


def reconstruct_finished_matches(root: Path, indexed: dict) -> dict:
    """Backfill V3 adjusted using archived V3 Hist pre-match lambdas.

    This deliberately reuses the V3 Hist corrected lambdas already captured
    before kickoff. It never recalculates those lambdas with post-match data.
    Rest is recomputed from strictly pre-kickoff match history. Weather is
    applied only if a historical forecast cache exists.
    """
    match_dir = root / "data/processed/matches"
    histories: dict[str, list[dict]] = {}
    for path in sorted(match_dir.glob("*.json")) if match_dir.exists() else []:
        rows = read(path, [])
        if isinstance(rows, list):
            histories[path.stem] = [
                {**row, "competition_slug": row.get("competition_slug") or path.stem}
                for row in rows if isinstance(row, dict)
            ]

    # Use the immutable list of pre-kickoff snapshots as the reconstruction
    # index, then attach final scores by exact match ID. This avoids depending
    # on a separate status-string filter to discover the very same fixtures.
    source_payload = read(root / "data/processed/v3-adjusted-historical-source.json")
    source_matches = source_payload.get("matches", {}) if isinstance(source_payload, dict) else {}
    source_snapshot = parse_dt(source_payload.get("generated_at_utc")) if isinstance(source_payload, dict) else None
    final_scores = load_final_scores(root)
    finished: dict[str, dict] = {}
    v3hist: dict[str, dict] = {}
    rejected = {"invalid_snapshot_time": 0, "snapshot_after_kickoff": 0,
                "invalid_lambdas": 0, "missing_final_score": 0}
    for match_id, row in source_matches.items() if isinstance(source_matches, dict) else []:
        if not isinstance(row, dict):
            continue
        fixture_kickoff = parse_dt(row.get("kickoff_utc"))
        if source_snapshot is None or fixture_kickoff is None:
            rejected["invalid_snapshot_time"] += 1
            continue
        if source_snapshot >= fixture_kickoff:
            rejected["snapshot_after_kickoff"] += 1
            continue
        if fixture_kickoff < RECONSTRUCTION_START:
            continue
        if not all(isinstance(row.get(k), (int, float)) and not isinstance(row.get(k), bool)
                   and math.isfinite(float(row[k])) and float(row[k]) >= 0
                   for k in ("lambda_home", "lambda_away")):
            rejected["invalid_lambdas"] += 1
            continue
        score = final_scores.get(str(match_id))
        if score is None:
            rejected["missing_final_score"] += 1
            continue
        finished[str(match_id)] = {
            **row, "match_id": str(match_id),
            "home_score": score["home_score"], "away_score": score["away_score"],
            "status": score.get("status", "finished"),
        }
        v3hist[str(match_id)] = {**row, "snapshot_at_utc": source_payload.get("generated_at_utc")}

    reconstructed_matches = 0
    reconstructed_records = 0
    unavailable_matches = 0
    weather_unavailable = 0
    now_text = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    for match_id, fixture in sorted(finished.items(), key=lambda item: (item[1].get("kickoff_utc") or "", item[0])):
        source = v3hist.get(match_id)
        if source is None:
            unavailable_matches += 1
            continue
        competition = str(fixture.get("competition_slug") or "")
        history = histories.get(competition, [])
        weather = _read_weather_payload(root, match_id)
        if weather is None:
            weather_unavailable += 1
        for market in MARKETS:
            key = (market, match_id)
            if key in indexed:
                continue
            result = _market_result(market, float(source["lambda_home"]),
                                    float(source["lambda_away"]), THRESHOLDS[market])
            result = apply_rest_adjustment(result, history, fixture)
            result = apply_weather_adjustment(result, weather, fixture)
            probability = float(result["probability_yes"])
            selection = str(result.get("selection") or "").upper()
            forecast = {"OUI": "yes", "NON": "no", "NEUTRE": "neutral"}.get(selection)
            if forecast is None:
                continue
            home, away = fixture["home_score"], fixture["away_score"]
            outcome = actual_outcome(market, home, away)
            correct = forecast == ("yes" if outcome else "no") if forecast in {"yes", "no"} else None
            indexed[key] = {
                "market": market, "engine": "v3adj", "match_id": match_id,
                "competition": competition, "season": fixture.get("season"),
                "kickoff_utc": fixture.get("kickoff_utc"),
                "snapshot_at_utc": source.get("snapshot_at_utc"),
                "home_team": fixture.get("home_team"), "away_team": fixture.get("away_team"),
                "forecast": forecast, "probability_yes": probability,
                "snapshot_status": "available", "actual": {
                    "home_score": home, "away_score": away, "yes": outcome
                }, "correct": correct,
                "selection_threshold_pct": THRESHOLDS[market], "no_threshold_pct": 40.0,
                "selection_rule": "yes_at_threshold_no_below_40_else_neutral",
                "calibration_status": "experimental_not_calibrated",
                "source_lambdas": {"lambda_home": source["lambda_home"],
                                   "lambda_away": source["lambda_away"],
                                   "lambda_total": source.get("lambda_total")},
                "lambda_home": source["lambda_home"], "lambda_away": source["lambda_away"],
                "lambda_total": source.get("lambda_total"),
                "probability_yes_before_rest_adjustment": result.get("probability_yes_before_rest_adjustment"),
                "probability_yes_before_weather_adjustment": result.get("probability_yes_before_weather_adjustment"),
                "rest_adjustment": result.get("rest_adjustment"),
                "weather_adjustment": result.get("weather_adjustment"),
                "adjustment_order": ["rest", "weather"],
                "historical_reconstructed": True, "historical_backfill": True,
                "snapshot_stage": "historical_backfill",
                "forecast_origin": "v3hist_pre_kickoff_corrected_lambdas_plus_v3_adjustments",
                "reconstructed_at_utc": now_text,
                "weather_historical_status": "available" if weather is not None else "unavailable",
            }
            reconstructed_records += 1
        reconstructed_matches += 1

    return {
        "source_matches_considered": len(source_matches) if isinstance(source_matches, dict) else 0,
        "matches_considered": len(finished),
        "matches_with_v3hist_snapshot": len(set(finished).intersection(v3hist)),
        "matches_reconstructed": reconstructed_matches,
        "records_reconstructed": reconstructed_records,
        "matches_without_v3hist_snapshot": unavailable_matches,
        "matches_without_historical_weather": weather_unavailable,
        "reconstruction_rejections": rejected,
    }


def update(root: Path = ROOT) -> dict:
    # First migrate any legacy V3 adjusted rows from the shared archive.
    migration = migrate(root)
    dedicated_path = root / "data/processed/specialized-engine-history-v3-adjusted.json"
    previous = read(dedicated_path)
    indexed: dict[tuple[str, str], dict] = {}
    for row in previous.get("records", []) if isinstance(previous.get("records"), list) else []:
        if isinstance(row, dict) and (key := _record_key(row)):
            indexed[key] = dict(row)

    source = read(root / "data/processed/v3-predictions.json")
    matches = source.get("matches", {}) if isinstance(source, dict) else {}
    if not isinstance(matches, dict):
        raise SystemExit("V3 ajusté: matches absent ou invalide.")
    generated = parse_dt(source.get("generated_at_utc"))
    now = datetime.now(timezone.utc)
    imported = 0
    expected_pre_match: set[tuple[str, str]] = set()
    for match_id, item in matches.items():
        if not isinstance(item, dict):
            continue
        kickoff = parse_dt(item.get("kickoff_utc"))
        snapshot = parse_dt(item.get("snapshot_at_utc")) or generated
        if kickoff is None or snapshot is None or snapshot < COLLECTION_START or snapshot >= kickoff:
            continue
        key_id = str(item.get("match_id") or match_id)
        market_payloads = item.get("markets", {})
        if not isinstance(market_payloads, dict):
            continue
        for market in MARKETS:
            md = market_payloads.get(market)
            if not isinstance(md, dict) or md.get("status") != "available":
                continue
            probability = md.get("probability_yes")
            if not isinstance(probability, (int, float)) or isinstance(probability, bool) or not 0 <= float(probability) <= 100:
                continue
            expected_pre_match.add((market, key_id))
            selection = str(md.get("selection") or "").strip().lower()
            forecast = {"oui": "yes", "yes": "yes", "non": "no", "no": "no",
                        "neutre": "neutral", "neutral": "neutral"}.get(selection)
            if forecast is None:
                p = float(probability)
                forecast = "yes" if p >= THRESHOLDS[market] else "no" if p < 40.0 else "neutral"
            key = (market, key_id)
            existing = indexed.get(key)
            if existing is not None and (kickoff <= now or existing.get("actual") is not None):
                # After kickoff the last pre-kickoff snapshot is immutable.
                continue
            indexed[key] = {
                "market": market, "engine": "v3adj", "match_id": key_id,
                "competition": item.get("competition_slug"), "season": item.get("season"),
                "kickoff_utc": item.get("kickoff_utc"),
                "snapshot_at_utc": item.get("snapshot_at_utc") or source.get("generated_at_utc"),
                "home_team": item.get("home_team"), "away_team": item.get("away_team"),
                "forecast": forecast, "probability_yes": float(probability),
                "snapshot_status": "available", "actual": None, "correct": None,
                "selection_threshold_pct": md.get("threshold_pct", THRESHOLDS[market]),
                "no_threshold_pct": 40.0,
                "selection_rule": "yes_at_threshold_no_below_40_else_neutral",
                "calibration_status": md.get("calibration_status", item.get("calibration_status")),
                "source_lambdas": item.get("source_lambdas"),
                "lambda_home": item.get("lambda_home"), "lambda_away": item.get("lambda_away"),
                "lambda_total": item.get("lambda_total"),
                "probability_yes_before_rest_adjustment": md.get("probability_yes_before_rest_adjustment"),
                "probability_yes_before_weather_adjustment": md.get("probability_yes_before_weather_adjustment"),
                "rest_adjustment": md.get("rest_adjustment", item.get("rest_adjustment")),
                "weather_adjustment": md.get("weather_adjustment", item.get("weather_adjustment")),
                "adjustment_order": item.get("adjustment_order"),
            }
            imported += 1

    missing_pre_match = expected_pre_match - set(indexed)
    if missing_pre_match:
        sample = sorted(missing_pre_match)[:10]
        raise SystemExit(f"Archive V3 ajusté incomplète: {len(missing_pre_match)} snapshots manquants; exemples={sample}")

    reconstruction = reconstruct_finished_matches(root, indexed)
    source_payload = read(root / "data/processed/v3-adjusted-historical-source.json")
    source_matches = source_payload.get("matches", {}) if isinstance(source_payload, dict) else {}
    # Minimal unit fixtures may not include the backfill source. Enforce the
    # immutable-source contract only when the production source file exists.
    source_path = root / "data/processed/v3-adjusted-historical-source.json"
    # The publication workflow validates the production source strictly (11
    # snapshots). Unit fixtures may intentionally provide an empty source to
    # test migration/evaluation without requesting a historical backfill.
    if source_path.is_file() and isinstance(source_matches, dict) and source_matches:
        expected = len(source_matches)
        reconstructed = reconstruction.get("matches_reconstructed", 0)
        if reconstructed != expected:
            raise SystemExit(
                "Reconstruction V3 ajusté incomplète: "
                f"{reconstructed}/{expected} matchs; "
                f"diagnostic={reconstruction.get('reconstruction_rejections', {})}"
            )
        expected_keys = {(market, str(match_id)) for match_id in source_matches for market in MARKETS}
        present_keys = expected_keys.intersection(indexed)
        if len(present_keys) != len(expected_keys):
            raise SystemExit(
                "Reconstruction V3 ajusté incomplète: "
                f"{len(present_keys)}/{len(expected_keys)} lignes présentes."
            )

    scores = load_final_scores(root)
    evaluated = 0
    for row in indexed.values():
        score = scores.get(str(row.get("match_id")))
        if score is None:
            continue
        market = row["market"]
        outcome = actual_outcome(market, score["home_score"], score["away_score"])
        actual = {"home_score": score["home_score"], "away_score": score["away_score"], "yes": outcome}
        correct = row.get("forecast") == ("yes" if outcome else "no") if row.get("forecast") in {"yes", "no"} else None
        if row.get("actual") != actual or row.get("correct") != correct:
            evaluated += 1
        row["actual"] = actual
        row["correct"] = correct

    records = sorted(indexed.values(), key=lambda r: (r.get("kickoff_utc") or "", r.get("market") or "", str(r.get("match_id") or "")))
    counts = {market: sum(1 for row in records if row.get("market") == market) for market in MARKETS}
    payload = {
        "schema_version": 1, "engine": "v3_adjusted",
        "generated_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "records": records, "counts": counts,
        "quality": {"migrated_from_shared": migration["migrated"], "snapshots_imported": imported,
                    "scores_newly_attached_or_updated": evaluated, **reconstruction},
    }
    write(dedicated_path, payload)
    shared_path = root / "data/processed/specialized-engine-history.json"
    shared = read(shared_path)
    shared_rows = shared.get("records", []) if isinstance(shared, dict) else []
    if any(isinstance(row, dict) and row.get("engine") == "v3adj" for row in shared_rows):
        raise SystemExit("Séparation invalide: V3 ajusté présent dans l'archive commune.")
    total = sum(counts.values())
    if total != len(records):
        raise SystemExit("Comptage incohérent dans l'archive V3 ajusté.")
    print(f"V3 ajusté archive dédiée: {total} lignes; {counts}; importés={imported}; évalués={evaluated}")
    return payload


if __name__ == "__main__":
    import sys
    action = sys.argv[1] if len(sys.argv) > 1 else "update"
    if action == "migrate":
        migrate()
    elif action == "update":
        update()
    else:
        raise SystemExit("usage: python -m pronofoot.v3_adjusted_history [migrate|update]")
