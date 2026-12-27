"""Archives immutable pre-match snapshots for active specialized engines."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pronofoot.status import ROOT
from pronofoot.lambda_reference import calculate_base_lambdas
from pronofoot.rest_adjustment import apply_rest_adjustment
from pronofoot.over_1_5_v2 import predict_o15
from pronofoot.over_2_5_v2 import predict_o25
from pronofoot.btts_v2 import predict_btts
from pronofoot.selection_rules import apply_frequency_selection

V2_MARKET_CONFIGS = {
    "o15": ("o15-v2.json", predict_o15),
    "o25": ("o25-v2.json", predict_o25),
    "btts": ("btts-v2.json", predict_btts),
}

# L'archive conserve V1, V2 et V3 Hist. Les variantes expérimentales V2.x
# et l'ancien V3.1 O2.5 sont exclues de l'archive commune.
SOURCES = {
    "o15": {"v1": "o15-v1-predictions.json", "v2": "o15-v2-predictions.json", "v3hist": "historical-v3-predictions.json"},
    "o25": {"v1": "o25-v1-predictions.json", "v2": "o25-v2-predictions.json", "v3hist": "historical-v3-predictions.json"},
    "btts": {"v1": "btts-v1-predictions.json", "v2": "btts-v2-predictions.json", "v3hist": "historical-v3-predictions.json"},
}
V2_HIST_THRESHOLDS = {"o15": 70.0, "o25": 70.0, "btts": 65.0}
V3_HIST_THRESHOLDS = {"o15": 70.0, "o25": 70.0, "btts": 65.0}
ARCHIVE = ROOT / "data/processed/specialized-engine-history.json"
PUBLIC_ARCHIVE = ROOT / "public-site/data/specialized-engine-history.json"
MATCH_DIR = ROOT / "data/processed/matches"
FINISHED = {"finished", "ft", "full_time", "full-time", "fulltime", "ended", "completed", "played", "after_extra_time", "after_penalties"}


def read_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        return default


def dt(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed.astimezone(timezone.utc) if parsed.tzinfo else None
    except ValueError:
        return None


def verdict(market: str, item: dict) -> tuple[str | None, float | None, str]:
    status = str(item.get("status") or "").lower()
    probability = item.get("probability_yes")
    if market == "v1":
        selection = item.get("selection_verdict")
        if selection in {"yes", "no", "neutral"}:
            return selection, None, "historical_frequency_filter"
        selection = item.get("selection_status")
        if selection == "candidate":
            return "yes", None, "legacy_historical_frequency_filter"
        if selection == "below_threshold":
            return "no", None, "legacy_historical_frequency_filter"
        return None, None, "unavailable_or_insufficient_history"
    if status != "available":
        return None, None, "unavailable"
    selection = str(item.get("selection") or "").strip().lower()
    forecast = "yes" if selection in {"oui", "yes"} else "no" if selection in {"non", "no"} else "neutral" if selection in {"neutre", "neutral"} else None
    if forecast is None:
        return None, None, "missing_verdict"
    prob = float(probability) if isinstance(probability, (int, float)) and not isinstance(probability, bool) else None
    return forecast, prob, "available"


def actual_outcome(market: str, home: int, away: int) -> bool:
    if market == "o15":
        return home + away >= 2
    if market == "o25":
        return home + away >= 3
    return home > 0 and away > 0


def load_final_scores(root: Path = ROOT) -> dict[str, dict]:
    found: dict[str, dict] = {}
    match_dir = root / "data/processed/matches"
    if not match_dir.exists():
        return found
    for path in sorted(match_dir.glob("*.json")):
        rows = read_json(path, [])
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            status = str(row.get("status") or "").strip().lower().replace(" ", "_")
            home, away = row.get("home_score"), row.get("away_score")
            if status not in FINISHED or not all(isinstance(x, int) and not isinstance(x, bool) and x >= 0 for x in (home, away)):
                continue
            ids = {str(row.get(k)) for k in ("match_id", "provider_match_id") if row.get(k) is not None}
            for mid in ids:
                found[mid] = {"home_score": home, "away_score": away, "status": status}
    return found



def _season_key(value: str) -> tuple[int, str]:
    digits = "".join(char for char in value if char.isdigit())
    return (int(digits[:4]) if len(digits) >= 4 else 0, value)


def backfill_current_season_v2(
    root: Path, indexed: dict[tuple[str, str, str], dict], now: datetime
) -> dict[str, int]:
    """Reconstruct V2 confidence decisions for finished matches in active seasons.

    This is explicitly retrospective, not a genuine archived forecast. Every
    lambda and rest feature is restricted to finished same-competition,
    same-season matches strictly before the target kickoff. No historical
    weather adjustment is fabricated when a verified pre-kickoff snapshot is
    unavailable.
    """
    match_dir = root / "data/processed/matches"
    if not match_dir.exists():
        return {"matches_considered": 0, "records_added": 0, "available": 0,
                "unavailable": 0, "competitions": 0}

    totals = {"matches_considered": 0, "records_added": 0, "available": 0,
              "unavailable": 0, "competitions": 0}
    now_text = now.isoformat().replace("+00:00", "Z")

    for path in sorted(match_dir.glob("*.json")):
        rows = read_json(path, [])
        if not isinstance(rows, list):
            continue
        competition_rows = []
        for raw in rows:
            if not isinstance(raw, dict):
                continue
            row = dict(raw)
            row.setdefault("competition_slug", path.stem)
            competition_rows.append(row)
        seasons = {
            str(row.get("season") or "").strip()
            for row in competition_rows if str(row.get("season") or "").strip()
        }
        if not seasons:
            continue
        current_season = max(seasons, key=_season_key)
        active_rows = [
            row for row in competition_rows
            if str(row.get("season") or "").strip() == current_season
        ]
        if not active_rows:
            continue
        totals["competitions"] += 1

        for fixture in active_rows:
            status = str(fixture.get("status") or "").strip().lower().replace("-", "_").replace(" ", "_")
            kickoff = dt(fixture.get("kickoff_utc"))
            match_id = str(fixture.get("match_id") or fixture.get("provider_match_id") or "").strip()
            home_score, away_score = fixture.get("home_score"), fixture.get("away_score")
            if (status not in FINISHED or kickoff is None or kickoff > now
                    or not match_id
                    or not all(isinstance(x, int) and not isinstance(x, bool) and x >= 0
                               for x in (home_score, away_score))):
                continue
            totals["matches_considered"] += 1
            expected = calculate_base_lambdas(active_rows, fixture)
            for market, (config_name, predictor) in V2_MARKET_CONFIGS.items():
                key = (market, "v2", match_id)
                if key in indexed:
                    # Preserve a genuine pre-kickoff snapshot if one already exists.
                    continue
                config = read_json(root / "config" / config_name, {})
                selection = config.get("selection", {}) if isinstance(config, dict) else {}
                threshold = selection.get("minimum_probability_pct", 65.0)
                if (isinstance(threshold, bool) or not isinstance(threshold, (int, float))
                        or not 0 <= float(threshold) <= 100):
                    raise ValueError(f"Seuil V2 invalide dans config/{config_name}")
                prediction = predictor(expected, float(threshold))
                prediction = apply_rest_adjustment(prediction, active_rows, fixture)
                prediction = apply_frequency_selection(prediction, None, float(threshold), market)
                forecast, probability, state = verdict("v2", prediction)
                row = {
                    "market": market,
                    "engine": "v2",
                    "match_id": match_id,
                    "competition": fixture.get("competition_slug") or path.stem,
                    "season": current_season,
                    "kickoff_utc": fixture.get("kickoff_utc"),
                    # This timestamp is a reconstruction cutoff, not a real
                    # contemporaneous snapshot; snapshot_stage makes that explicit.
                    "snapshot_at_utc": fixture.get("kickoff_utc"),
                    "snapshot_stage": "historical_backfill",
                    "historical_backfill": True,
                    "historical_recalculated": True,
                    "recalculated_at_utc": now_text,
                    "history_cutoff_exclusive_utc": fixture.get("kickoff_utc"),
                    "home_team": fixture.get("home_team"),
                    "away_team": fixture.get("away_team"),
                    "forecast": forecast,
                    "probability_yes": probability,
                    "snapshot_status": state,
                    "selection_status": forecast,
                    "selection_threshold_pct": float(threshold),
                    "no_threshold_pct": 40.0,
                    "selection_rule": "oui_at_or_above_configured_threshold_non_strictly_below_40_else_neutral",
                    "expected_goals": expected,
                    "rest_adjustment": prediction.get("rest_adjustment"),
                    "probability_yes_before_rest_adjustment": prediction.get("probability_yes_before_rest_adjustment"),
                    "weather_adjustment": {
                        "status": "unavailable",
                        "reason": "no_verified_pre_kickoff_weather_snapshot_for_historical_backfill",
                    },
                    "actual": None,
                    "correct": None,
                    "calibration_status": "not_calibrated",
                }
                indexed[key] = row
                totals["records_added"] += 1
                if state == "available":
                    totals["available"] += 1
                else:
                    totals["unavailable"] += 1
    return totals


def backfill_current_season_v3_hist(
    root: Path, indexed: dict[tuple[str, str, str], dict], now: datetime
) -> dict[str, int]:
    """Publish V3 Hist O1.5/O2.5/BTTS from corrected-lambda probabilities."""
    payload = read_json(root / "data/processed/historical-v3-predictions.json", {})
    matches = payload.get("matches", {}) if isinstance(payload, dict) else {}
    if not isinstance(matches, dict):
        matches = {}
    totals = {"matches_considered": 0, "records_added": 0, "available": 0, "unavailable": 0}
    generated = dt(payload.get("generated_at_utc")) if isinstance(payload, dict) else None
    generated_text = (generated or now).isoformat().replace("+00:00", "Z")
    for match_id, item in matches.items():
        if not isinstance(item, dict) or item.get("current_season") is not True:
            continue
        kickoff = dt(item.get("kickoff_utc"))
        if kickoff is None:
            continue
        totals["matches_considered"] += 1
        key_id = str(item.get("match_id") or match_id)
        actual_score = item.get("actual_score") if isinstance(item.get("actual_score"), dict) else {}
        home_score, away_score = actual_score.get("home"), actual_score.get("away")
        valid_score = (
            isinstance(home_score, int) and not isinstance(home_score, bool) and home_score >= 0
            and isinstance(away_score, int) and not isinstance(away_score, bool) and away_score >= 0
        )
        for market, threshold in V3_HIST_THRESHOLDS.items():
            market_data = item.get("markets", {}).get(market, {}) if isinstance(item.get("markets"), dict) else {}
            probability = market_data.get("probability_yes") if isinstance(market_data, dict) else None
            available = (
                item.get("status") == "available"
                and isinstance(probability, (int, float)) and not isinstance(probability, bool)
                and 0 <= float(probability) <= 100
            )
            probability = float(probability) if available else None
            forecast = None if not available else (
                "yes" if probability >= threshold else "no" if probability < 40.0 else "neutral"
            )
            outcome = actual_outcome(market, home_score, away_score) if valid_score else None
            correct = (
                forecast == ("yes" if outcome else "no")
                if forecast in {"yes", "no"} and outcome is not None else None
            )
            row = {
                "market": market, "engine": "v3hist", "match_id": key_id,
                "competition": item.get("competition_slug"), "season": item.get("season"),
                "kickoff_utc": item.get("kickoff_utc"),
                "snapshot_at_utc": item.get("snapshot_at_utc") or generated_text,
                "snapshot_stage": item.get("snapshot_stage") or ("historical_backfill" if kickoff <= now else "prospective_snapshot"),
                "historical_backfill": bool(item.get("historical_backfill", kickoff <= now)),
                "historical_recalculated": bool(item.get("historical_recalculated", kickoff <= now)),
                "home_team": item.get("home_team"), "away_team": item.get("away_team"),
                "forecast": forecast, "probability_yes": probability,
                "snapshot_status": "available" if available else "unavailable",
                "actual": ({"home_score": home_score, "away_score": away_score, "yes": outcome} if valid_score else None),
                "correct": correct, "selection_threshold_pct": threshold, "no_threshold_pct": 40.0,
                "selection_rule": "oui_si_seuil_configure_non_si_probability_yes_lt_40_sinon_neutre",
                "lambda_home": item.get("lambda_home"), "lambda_away": item.get("lambda_away"),
                "lambda_total": item.get("lambda_total"), "corrected_team_rates": item.get("corrected_team_rates", {}),
                "opponent_strength": item.get("opponent_strength", {}),
                "lambda_samples": item.get("lambda_samples", {}),
                "history_cutoff_exclusive_utc": item.get("history_cutoff_exclusive_utc") or item.get("kickoff_utc"),
                "calibration_status": item.get("calibration_status", "not_calibrated"),
                "metric_type": "independent_poisson_probability_opponent_strength_corrected",
            }
            indexed[(market, "v3hist", key_id)] = row
            totals["records_added"] += 1
            totals["available" if available else "unavailable"] += 1
    return totals


def update(root: Path = ROOT) -> dict:
    archive_path = root / "data/processed/specialized-engine-history.json"
    previous = read_json(archive_path, {})
    records = previous.get("records", []) if isinstance(previous, dict) else []
    if not isinstance(records, list):
        records = []
    indexed = {}
    for row in records:
        # Migration contrôlée : conserver intégralement V1 et V2, exclure les
        # archives des variantes V2.1/V2.2/V2.3 de la nouvelle archive commune.
        if (isinstance(row, dict) and row.get("engine") in {"v1", "v2", "v3hist"}
                and row.get("market") in SOURCES and row.get("match_id")):
            indexed[(row["market"], row["engine"], str(row["match_id"]))] = row

    # Flag legacy O15 V2.1 snapshots without changing their original forecast.
    for row in indexed.values():
        if row.get("market") == "o15" and row.get("engine") == "v2_1" and "team_dynamics" not in row:
            row.setdefault("adjustment_snapshot_version", "legacy_without_team_dynamics")

    now = datetime.now(timezone.utc)
    now_text = now.isoformat().replace("+00:00", "Z")
    historical_v2_backfill = backfill_current_season_v2(root, indexed, now)
    # Reclassify retrospective V2 Hist rows using the approved market thresholds.
    # Probabilities/lambdas remain unchanged; only the selection verdict changes.
    v2_hist_reclassified = 0
    for row in indexed.values():
        market = row.get("market")
        if (row.get("engine") != "v2" or market not in V2_HIST_THRESHOLDS
                or row.get("snapshot_stage") != "historical_backfill"
                or row.get("snapshot_status") != "available"):
            continue
        probability = row.get("probability_yes")
        if not isinstance(probability, (int, float)) or isinstance(probability, bool):
            continue
        threshold = V2_HIST_THRESHOLDS[market]
        forecast = "yes" if float(probability) >= threshold else "no" if float(probability) < 40.0 else "neutral"
        row.update({
            "forecast": forecast,
            "selection_status": forecast,
            "selection_threshold_pct": threshold,
            "no_threshold_pct": 40.0,
            "selection_rule": "oui_at_or_above_configured_threshold_non_strictly_below_40_else_neutral",
            "historical_recalculated": True,
            "recalculated_at_utc": now_text,
        })
        v2_hist_reclassified += 1
    historical_v2_backfill["records_reclassified"] = v2_hist_reclassified
    historical_v3_backfill = backfill_current_season_v3_hist(root, indexed, now)
    added = historical_v2_backfill["records_added"] + historical_v3_backfill["records_added"]
    diagnostics: dict[str, dict] = {}
    for market, engines in SOURCES.items():
        for engine, filename in engines.items():
            payload = read_json(root / "data/processed" / filename, {})
            matches = payload.get("matches", {}) if isinstance(payload, dict) else {}
            generated_raw = payload.get("generated_at_utc") if isinstance(payload, dict) else None
            generated = dt(generated_raw)
            diag = {"file": filename, "file_path": str(root / "data/processed" / filename),
                    "file_exists": (root / "data/processed" / filename).is_file(),
                    "payload_type": type(payload).__name__,
                    "payload_keys": sorted(payload.keys()) if isinstance(payload, dict) else [],
                    "matches_type": type(matches).__name__,
                    "matches_read": len(matches) if isinstance(matches, dict) else 0,
                    "generated_at_utc": generated_raw, "generated_at_parsed": generated is not None,
                    "kickoff_valid": 0, "kickoff_missing_or_invalid": 0,
                    "snapshot_before_kickoff": 0, "snapshot_not_before_kickoff": 0,
                    "snapshots_added": 0, "rejections": {}}
            diagnostics[f"{market}.{engine}"] = diag
            if engine == "v3hist":
                diag["snapshots_added"] = historical_v3_backfill["records_added"] // 3
                diag["matches_read"] = historical_v3_backfill["matches_considered"]
                continue
            if not isinstance(matches, dict):
                diag["rejections"]["matches_not_object"] = 1
                continue
            snapshot = generated or now
            for match_id, item in matches.items():
                if not isinstance(item, dict):
                    diag["rejections"]["match_item_not_object"] = diag["rejections"].get("match_item_not_object", 0) + 1
                    continue
                kickoff = dt(item.get("kickoff_utc"))
                key = (market, engine, str(item.get("match_id") or match_id))
                if kickoff is None:
                    diag["kickoff_missing_or_invalid"] += 1
                    diag["rejections"]["kickoff_missing_or_invalid"] = diag["rejections"].get("kickoff_missing_or_invalid", 0) + 1
                    continue
                diag["kickoff_valid"] += 1
                if snapshot >= kickoff:
                    diag["snapshot_not_before_kickoff"] += 1
                    reason = "generated_timestamp_missing_or_invalid" if generated is None else "snapshot_at_or_after_kickoff"
                    diag["rejections"][reason] = diag["rejections"].get(reason, 0) + 1
                    continue
                diag["snapshot_before_kickoff"] += 1
                forecast, probability, state = verdict(engine, item)
                key = (market, engine, str(item.get("match_id") or match_id))
                if key in indexed:
                    existing = indexed[key]
                    # Pour un match encore à jouer, la source V2 courante fait foi :
                    # remplacer un ancien snapshot pré-match afin que History et Index
                    # affichent exactement la même probabilité. Les matchs commencés
                    # ou terminés restent immuables.
                    if engine == "v2" and kickoff > now:
                        existing.update({
                            "competition": item.get("competition_slug"),
                            "season": item.get("season"),
                            "kickoff_utc": item.get("kickoff_utc"),
                            "home_team": item.get("home_team"),
                            "away_team": item.get("away_team"),
                            "snapshot_at_utc": snapshot.isoformat().replace("+00:00", "Z"),
                            "forecast": forecast,
                            "probability_yes": probability,
                            "snapshot_status": state,
                            "selection_threshold_pct": item.get("threshold_pct", item.get("selection_threshold_pct")),
                            "selection_status": forecast,
                        })
                        for field in (
                            "probability_yes_before_rest_adjustment", "rest_adjustment",
                            "no_threshold_pct", "no_rule", "selection_rule",
                            "expected_goals", "history_cutoff_exclusive_utc",
                            "calibration_status",
                        ):
                            if field in item:
                                existing[field] = item[field]
                        existing["snapshot_refreshed_pre_kickoff"] = True
                    # Backfill V1 details on legacy rows only when the current
                    # source file itself was generated before kickoff. The
                    # original snapshot timestamp/verdict remain untouched.
                    if engine == "v1":
                        frequency = item.get("historical_frequency")
                        if (not isinstance(existing.get("historical_frequency"), dict)
                                and isinstance(frequency, dict)):
                            home_frequency = frequency.get("home_team_home")
                            away_frequency = frequency.get("away_team_away")
                            existing["historical_frequency"] = {
                                "home_team_home": dict(home_frequency) if isinstance(home_frequency, dict) else None,
                                "away_team_away": dict(away_frequency) if isinstance(away_frequency, dict) else None,
                                "combined_mean_pct": frequency.get("combined_mean_pct"),
                            }
                            existing["selection_threshold_pct"] = item.get("selection_threshold_pct")
                            existing["minimum_matches_per_side"] = item.get("minimum_matches_per_side")
                            existing["selection_status"] = item.get("selection_status")
                            existing["selection_verdict"] = item.get("selection_verdict")
                            existing["selection_rule"] = item.get("selection_rule")
                            existing["selection_reason"] = item.get("selection_reason")
                            existing["metric_type"] = item.get("metric_type", "historical_frequency_not_prediction_probability")
                            existing["frequency_snapshot_at_utc"] = snapshot.isoformat().replace("+00:00", "Z")
                            existing["frequency_backfilled_pre_kickoff"] = True
                    continue
                row = {
                    "market": market, "engine": engine,
                    "match_id": str(item.get("match_id") or match_id),
                    "competition": item.get("competition_slug"), "season": item.get("season"),
                    "kickoff_utc": item.get("kickoff_utc"),
                    "snapshot_at_utc": snapshot.isoformat().replace("+00:00", "Z"),
                    "home_team": item.get("home_team"), "away_team": item.get("away_team"),
                    "forecast": forecast, "probability_yes": probability,
                    "snapshot_status": state, "actual": None, "correct": None,
                }
                # Preserve the exact base and criterion payload for every specialized variant.
                for field in ("base_probability_yes", "probability_yes_before_rest_adjustment",
                              "rest_adjustment", "fatigue_adjustment_points",
                              "team_dynamics_adjustment_points", "team_dynamics",
                              "weather_adjustment_points", "weather",
                              "historical_frequencies", "no_threshold_pct", "no_rule",
                              "selection_rule", "frequency_gate_status", "threshold_pct", "corrected_lambdas",
                              "base_lambdas", "opponent_strength", "calibration_status"):
                    if field in item:
                        row[field] = item[field]
                if engine == "v2_2":
                    row["adjustment_snapshot_version"] = "team_dynamics_only_v1"
                elif engine in {"v2_3"}:
                    row["adjustment_snapshot_version"] = "weather_diagnostic_only_v1"
                # V1 is a historical-frequency filter, not a probability model.
                # Preserve the exact two venue frequencies and the threshold
                # produced by the V1 JSON; never derive or invent a probability.
                if engine == "v1":
                    frequency = item.get("historical_frequency")
                    frequency = frequency if isinstance(frequency, dict) else {}
                    home_frequency = frequency.get("home_team_home")
                    away_frequency = frequency.get("away_team_away")
                    row["historical_frequency"] = {
                        "home_team_home": dict(home_frequency) if isinstance(home_frequency, dict) else None,
                        "away_team_away": dict(away_frequency) if isinstance(away_frequency, dict) else None,
                        "combined_mean_pct": frequency.get("combined_mean_pct"),
                    }
                    row["selection_threshold_pct"] = item.get("selection_threshold_pct")
                    row["minimum_matches_per_side"] = item.get("minimum_matches_per_side")
                    row["selection_status"] = item.get("selection_status")
                    row["selection_verdict"] = item.get("selection_verdict")
                    row["selection_rule"] = item.get("selection_rule")
                    row["selection_reason"] = item.get("selection_reason")
                    row["metric_type"] = item.get("metric_type", "historical_frequency_not_prediction_probability")
                indexed[key] = row
                added += 1
                diag["snapshots_added"] += 1
                if forecast is None:
                    diag["rejections"][state] = diag["rejections"].get(state, 0) + 1

    # Reclasser les verdicts V1 depuis les deux fréquences figées,
    # sans utiliser leur moyenne et sans créer d'exception pour le NON.
    reclassified_v1 = 0
    v1_rules = {
        "o15": {"threshold": 70, "simple_mean": True},
        "o25": {"threshold": 70, "simple_mean": True},
        "btts": {"threshold": 70, "exception": 90, "floor": 60, "inclusive": False},
    }
    for row in indexed.values():
        if row.get("engine") != "v1" or row.get("market") not in v1_rules:
            continue
        rule = v1_rules[row["market"]]
        frequency = row.get("historical_frequency") or {}
        home = frequency.get("home_team_home") or {}
        away = frequency.get("away_team_away") or {}
        home_pct, away_pct = home.get("frequency_pct"), away.get("frequency_pct")
        minimum = int(row.get("minimum_matches_per_side") or 2)
        enough = (
            isinstance(home_pct, (int, float)) and not isinstance(home_pct, bool)
            and isinstance(away_pct, (int, float)) and not isinstance(away_pct, bool)
            and int(home.get("matches_count") or 0) >= minimum
            and int(away.get("matches_count") or 0) >= minimum
        )
        previous_forecast = row.get("forecast")
        if enough:
            if rule.get("simple_mean"):
                combined_mean = (float(home_pct) + float(away_pct)) / 2
                if combined_mean >= rule["threshold"]:
                    v1_decision = "yes"
                    selection_rule = "combined_mean_gte_threshold"
                    selection_status = "candidate"
                elif combined_mean < 50:
                    v1_decision = "no"
                    selection_rule = "combined_mean_lt_50_strict"
                    selection_status = "below_threshold"
                else:
                    v1_decision = "neutral"
                    selection_rule = "combined_mean_between_50_and_70"
                    selection_status = "neutral"
            else:
                normal_yes = home_pct >= rule["threshold"] and away_pct >= rule["threshold"]
                home_trigger = home_pct > rule["exception"]
                away_trigger = away_pct > rule["exception"]
                exception_yes = (
                    (home_trigger and away_pct >= rule["floor"])
                    or (away_trigger and home_pct >= rule["floor"])
                )
                if normal_yes or exception_yes:
                    v1_decision = "yes"
                    selection_status = "candidate"
                    selection_rule = "both_sides_at_threshold" if normal_yes else "one_side_over_90_other_at_least_60"
                elif home_pct <= 100 - rule["threshold"] and away_pct <= 100 - rule["threshold"]:
                    v1_decision = "no"
                    selection_status = "below_threshold"
                    selection_rule = "both_sides_at_or_below_complement_no_exception"
                else:
                    v1_decision = "neutral"
                    selection_status = "neutral"
                    selection_rule = "intermediate_zone"
            row["forecast"] = v1_decision
            row["selection_status"] = selection_status
            row["selection_verdict"] = v1_decision
            row["selection_rule"] = selection_rule
            row["selection_threshold_pct"] = rule["threshold"]
        else:
            row["forecast"] = None
            row["selection_status"] = "insufficient_history"
            row["selection_verdict"] = None
            row["selection_threshold_pct"] = rule["threshold"]
        if row.get("forecast") != previous_forecast:
            reclassified_v1 += 1

    # Conserver le reclassement historique déjà en place pour O15 V2.
    reclassified_o15 = reclassified_v1
    for row in indexed.values():
        if (row.get("market") != "o15" or row.get("engine") != "v2"
                or row.get("snapshot_stage") == "historical_backfill"):
            continue
        previous_forecast = row.get("forecast")
        previous_threshold = row.get("selection_threshold_pct")
        probability = row.get("probability_yes")
        if (row.get("snapshot_status") == "available"
                and isinstance(probability, (int, float))
                and not isinstance(probability, bool)):
            row["selection_threshold_pct"] = 65
            # Reproduire exactement la règle O15 V2 source :
            # OUI >= 65 %, NON si P(NON) > 60 % (donc P(OUI) < 40 %),
            # NEUTRE dans la zone intermédiaire.
            row["forecast"] = "yes" if probability >= 65 else "no" if probability < 40 else "neutral"
            row["selection_status"] = row["forecast"]
        if row.get("forecast") != previous_forecast or row.get("selection_threshold_pct") != previous_threshold:
            reclassified_o15 += 1

    scores = load_final_scores(root)
    evaluated = 0
    for row in indexed.values():
        score = scores.get(str(row.get("match_id")))
        if score is None:
            continue
        outcome = actual_outcome(row["market"], score["home_score"], score["away_score"])
        actual = {"home_score": score["home_score"], "away_score": score["away_score"], "yes": outcome}
        correct = (row.get("forecast") == ("yes" if outcome else "no")) if row.get("forecast") in {"yes", "no"} else None
        # Recalculer aussi les scores déjà renseignés : le fournisseur peut
        # corriger un résultat après le coup de sifflet final.
        if row.get("actual") != actual or row.get("correct") != correct:
            evaluated += 1
        row["actual"] = actual
        row["correct"] = correct

    # Newest fixtures first using parsed UTC timestamps (not string ordering).
    ordered = sorted(
        indexed.values(),
        key=lambda x: (dt(x.get("kickoff_utc")) or datetime.min.replace(tzinfo=timezone.utc),
                       x.get("market", ""), x.get("engine", "")),
        reverse=True,
    )
    summary = {}
    for market in SOURCES:
        summary[market] = {}
        for engine in SOURCES[market]:
            subset = [r for r in ordered if r["market"] == market and r["engine"] == engine]
            eligible = [r for r in subset if r.get("correct") is not None]
            summary[market][engine] = {
                "snapshots": len(subset),
                "awaiting_result": sum(r.get("actual") is None and r.get("forecast") in {"yes", "no"} for r in subset),
                "neutral": sum(r.get("forecast") == "neutral" for r in subset),
                "unavailable": sum(r.get("forecast") is None for r in subset),
                "evaluated": len(eligible),
                "correct": sum(r["correct"] is True for r in eligible),
                "accuracy_pct": round(100 * sum(r["correct"] is True for r in eligible) / len(eligible), 2) if eligible else None,
            }
    output = {
        "schema_version": 1, "generated_at_utc": now_text,
        "method": "first_pre_kickoff_snapshot_per_engine_market_match; V1 decisions use both venue frequencies, preserve OUI exceptions, and apply a no-exception NON complement rule; new specialized variants retain their own engine decisions; final_scores_from_finished_match_archive",
        "records": ordered, "summary": summary, "diagnostics": diagnostics,
        "quality": {"snapshots_total": len(ordered), "snapshots_added": added,
                    "newly_evaluated": evaluated, "v1_reclassified": reclassified_v1, "o15_reclassified": reclassified_o15,
                    "v2_historical_backfill": historical_v2_backfill,
                    "v3_hist_historical_backfill": historical_v3_backfill,
                    "snapshots_with_missing_or_unavailable_forecast": sum(r.get("forecast") is None for r in ordered)},
    }
    archive_path.parent.mkdir(parents=True, exist_ok=True)
    archive_path.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return output


def main() -> None:
    result = update()
    print("Snapshots spécialisés :", result["quality"]["snapshots_total"],
          "| ajoutés :", result["quality"]["snapshots_added"],
          "| nouvellement évalués :", result["quality"]["newly_evaluated"])
    print("Diagnostic par moteur :")
    for key, diag in result.get("diagnostics", {}).items():
        print("- " + key + ": fichier=" + diag["file"]
              + " existe=" + str(diag["file_exists"])
              + " matchs=" + str(diag["matches_read"])
              + " kickoff_valides=" + str(diag["kickoff_valid"])
              + " kickoff_invalides=" + str(diag["kickoff_missing_or_invalid"])
              + " avant_coup_envoi=" + str(diag["snapshot_before_kickoff"])
              + " rejetés=" + str(diag["snapshot_not_before_kickoff"])
              + " ajoutés=" + str(diag["snapshots_added"])
              + " motifs=" + json.dumps(diag["rejections"], ensure_ascii=False))


if __name__ == "__main__":
    main()
