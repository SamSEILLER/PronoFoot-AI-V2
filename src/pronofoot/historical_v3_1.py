"""Prospective, immutable O2.5 V3.1 snapshots using corrected opponent-strength lambdas."""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pronofoot.over_2_5_v3_1 import predict_o25
from pronofoot.lambda_reference import calculate_base_lambdas
from pronofoot.opponent_strength import calculate_opponent_strength
from pronofoot.corrected_lambdas import calculate_corrected_lambdas
from pronofoot.status import ROOT

FIXTURE_STATUSES = {"scheduled", "upcoming", "not_started", "not started", "not-started", "timed", "ns"}
FINISHED_STATUSES = {"finished", "ft", "full_time", "full-time", "fulltime", "ended", "completed", "played", "after_extra_time", "after_penalties"}


def _read(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        return default


def _dt(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed.astimezone(UTC) if parsed.tzinfo else None
    except ValueError:
        return None


def build_historical_predictions(root: Path = ROOT, generated_at: datetime | None = None) -> dict[str, Any]:
    now = (generated_at or datetime.now(UTC)).astimezone(UTC)
    output_path = root / "data/processed/historical-v3-1-predictions.json"
    previous = _read(output_path, {})
    previous_matches = previous.get("matches", {}) if isinstance(previous, dict) else {}
    previous_matches = previous_matches if isinstance(previous_matches, dict) else {}
    history_dir, future_dir = root / "data/processed/matches", root / "data/processed/matches_future"
    history_by_comp: dict[str, list[dict[str, Any]]] = {}
    finished: dict[str, dict[str, Any]] = {}
    for path in sorted(history_dir.glob("*.json")) if history_dir.exists() else []:
        for row in _read(path, []):
            if not isinstance(row, dict):
                continue
            comp = str(row.get("competition_slug") or path.stem)
            item = dict(row); item["competition_slug"] = comp
            history_by_comp.setdefault(comp, []).append(item)
            mid = row.get("match_id") or row.get("provider_match_id")
            if (str(row.get("status") or "").strip().lower() in FINISHED_STATUSES
                    and mid is not None and isinstance(row.get("home_score"), int)
                    and not isinstance(row.get("home_score"), bool) and row["home_score"] >= 0
                    and isinstance(row.get("away_score"), int) and not isinstance(row.get("away_score"), bool)
                    and row["away_score"] >= 0):
                finished[str(mid)] = row
    fixture_by_id: dict[str, dict[str, Any]] = {}
    for rows in history_by_comp.values():
        for row in rows:
            mid = row.get("match_id") or row.get("provider_match_id")
            if mid is not None:
                fixture_by_id[str(mid)] = row
    config = _read(root / "config/competitions.json", {})
    competitions = config.get("competitions", []) if isinstance(config, dict) else []
    for comp in competitions:
        if not isinstance(comp, dict) or not comp.get("slug"):
            continue
        slug = str(comp["slug"])
        for row in _read(future_dir / f"{slug}.json", []):
            if isinstance(row, dict):
                mid = row.get("match_id") or row.get("provider_match_id")
                if mid is not None:
                    fixture_by_id[str(mid)] = {**row, "competition_slug": str(row.get("competition_slug") or slug)}

    results = {}
    retained = 0
    recalculated_existing = 0
    recalculation_unavailable = 0
    for mid, old in previous_matches.items():
        if not isinstance(old, dict) or old.get("match_category") != "future":
            continue
        key = str(old.get("match_id") or mid)
        fixture = fixture_by_id.get(key)
        snap = dict(old)
        if fixture is not None:
            slug = str(fixture.get("competition_slug") or old.get("competition_slug") or "")
            history = history_by_comp.get(slug, [])
            base = calculate_base_lambdas(history, fixture)
            strength = calculate_opponent_strength(history, fixture)
            corrected = calculate_corrected_lambdas(base, strength)
            market = predict_o25(corrected)
            snap.update({
                "competition_slug": slug, "season": fixture.get("season"),
                "kickoff_utc": fixture.get("kickoff_utc"),
                "home_team": fixture.get("home_team"), "away_team": fixture.get("away_team"),
                "base_lambdas": base, "opponent_strength": strength,
                "corrected_lambdas": corrected,
                "lambda_status": corrected.get("status"),
                "status": market.get("status"), "market": market,
                "threshold_pct": 70.0, "selection": market.get("selection"),
                "probability_yes": market.get("probability_yes"),
                "probability_no": market.get("probability_no"),
                "selection_rule": market.get("selection_rule"),
                "calibration_status": "not_calibrated",
            })
            recalculated_existing += 1
            if market.get("status") != "available":
                recalculation_unavailable += 1
        else:
            recalculation_unavailable += 1
        if key in finished:
            snap["actual_score"] = {"home": finished[key]["home_score"], "away": finished[key]["away_score"]}
        results[key] = snap
        retained += 1
    new_count = 0
    for comp in config.get("competitions", []) if isinstance(config, dict) else []:
        if not isinstance(comp, dict) or not comp.get("slug"):
            continue
        slug = str(comp["slug"])
        path = future_dir / f"{slug}.json"
        for fixture in _read(path, []):
            if not isinstance(fixture, dict) or str(fixture.get("status") or "").strip().lower() not in FIXTURE_STATUSES:
                continue
            mid = fixture.get("match_id") or fixture.get("provider_match_id")
            kickoff = _dt(fixture.get("kickoff_utc"))
            if mid is None or kickoff is None or kickoff <= now or str(mid) in results:
                continue
            key = str(mid)
            history = history_by_comp.get(slug, [])
            base = calculate_base_lambdas(history, fixture)
            strength = calculate_opponent_strength(history, fixture)
            corrected = calculate_corrected_lambdas(base, strength)
            market = predict_o25(corrected)
            record = {
                "match_id": key, "match_category": "future", "competition_slug": slug,
                "season": fixture.get("season"), "kickoff_utc": fixture.get("kickoff_utc"),
                "home_team": fixture.get("home_team"), "away_team": fixture.get("away_team"),
                "lambda_status": corrected.get("status"), "base_lambdas": base,
                "opponent_strength": strength, "corrected_lambdas": corrected,
                "status": market.get("status"), "market": market,
                "threshold_pct": 70.0, "selection": market.get("selection"),
                "probability_yes": market.get("probability_yes"),
                "probability_no": market.get("probability_no"),
                "selection_rule": market.get("selection_rule"),
                "calibration_status": "not_calibrated",
            }
            results[key] = record; new_count += 1
    available = sum(x.get("status") == "available" for x in results.values())
    return {
        "schema_version": 1, "engine": "historical_v3_1",
        "model": "opponent_strength_corrected_lambdas_independent_poisson_o25_v3_1",
        "generated_at_utc": now.isoformat().replace("+00:00", "Z"),
        "method": "first_seen_pre_kickoff_opponent_strength_corrected_lambdas_then_o25_poisson_probability",
        "market": "o25", "threshold_pct": 70.0,
        "selection_rule": "OUI si P(O2.5) >= 70 % ; NEUTRE sinon ; aucun seuil NON",
        "adjustments": "opponent_strength_ppm_corrected_goal_rates_only",
        "opponent_strength_grid": "v2_moderate",
        "calibration_status": "not_calibrated", "matches": results,
        "quality": {"fixtures_loaded": len(results), "fixtures_with_probabilities": available,
                    "fixtures_unavailable": len(results) - available,
                    "new_future_snapshots": new_count, "previous_snapshots_retained": retained,
                    "retroactive_historical_calculations": 0,
                    "existing_snapshots_recalculated": recalculated_existing,
                    "existing_snapshots_unavailable_after_recalculation": recalculation_unavailable},
    }


def main() -> None:
    payload = build_historical_predictions()
    path = ROOT / "data/processed/historical-v3-1-predictions.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("V3.1 Hist O2.5 :", payload["quality"]["fixtures_with_probabilities"], "snapshots disponibles sur", payload["quality"]["fixtures_loaded"])


if __name__ == "__main__":
    main()
