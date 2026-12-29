"""V3 Joueur: fail-closed player availability adjustment over V3 Hist lambdas.

Coefficients are deliberately external and mandatory: they must be calibrated by
backtests before this engine can change a V3 Hist forecast.
"""
from __future__ import annotations

import json
import math
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pronofoot.btts_v2 import btts_probability
from pronofoot.over_1_5_v2 import over_1_5_probability
from pronofoot.over_2_5_v2 import over_2_5_probability

COLLECTION_START = datetime(2026, 12, 29, tzinfo=UTC)
MARKETS = ("o15", "o25", "btts")
CONFIDENCE = {"confirmed", "probable", "uncertain"}
CATEGORIES = {"injury", "suspension", "coach_decision", "doubtful", "return"}
POSITIONS = {"goalkeeper", "defender", "midfielder", "attacker"}
IMPORTANCE = {"key", "secondary"}
STAGES = {"J-2", "J-1"}


def _utc(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.astimezone(UTC) if parsed.tzinfo else None


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def probabilities(lambda_home: float, lambda_away: float) -> dict[str, dict[str, float]]:
    values = {
        "o15": over_1_5_probability(lambda_home, lambda_away),
        "o25": over_2_5_probability(lambda_home, lambda_away),
        "btts": btts_probability(lambda_home, lambda_away),
    }
    return {
        market: {
            "probability_yes": round(p * 100, 2),
            "probability_no": round((1 - p) * 100, 2),
            "selection": "OUI" if p * 100 >= 70.0 else "NON" if p * 100 < 40.0 else "NEUTRE",
            "threshold_pct": 70.0,
        }
        for market, p in values.items()
    }


def _valid_calibration(config: Any) -> bool:
    if not isinstance(config, dict) or config.get("schema_version") != 1:
        return False
    if config.get("calibration_status") != "backtested":
        return False
    if not isinstance(config.get("confidence_weights"), dict):
        return False
    if not isinstance(config.get("position_effects"), dict):
        return False
    if not isinstance(config.get("importance_weights"), dict):
        return False
    if not isinstance(config.get("max_abs_lambda_delta_pct"), dict):
        return False
    for confidence in CONFIDENCE:
        if not _number(config["confidence_weights"].get(confidence)):
            return False
    for position in POSITIONS:
        effects = config["position_effects"].get(position)
        if not isinstance(effects, dict) or not all(
            _number(effects.get(key)) for key in ("attack", "defence")
        ):
            return False
    for level in IMPORTANCE:
        if not _number(config["importance_weights"].get(level)):
            return False
    for side in ("home", "away"):
        cap = config["max_abs_lambda_delta_pct"].get(side)
        if not _number(cap) or not 0 <= cap <= 100:
            return False
    return True


def apply_player_adjustment(
    base: dict[str, Any],
    availability: dict[str, Any] | None,
    calibration: dict[str, Any] | None,
    calculated_at: datetime | None = None,
) -> dict[str, Any]:
    """Adjust V3 Hist lambdas only when the J-1 player data and calibration are valid.

    Fact contract: position, importance, minutes_share (0..1), category,
    status, confidence and source_url. Each team is evaluated independently.
    """
    now = (calculated_at or datetime.now(UTC)).astimezone(UTC)
    unchanged = {
        "status": "unadjusted",
        "reason": "player_data_or_backtested_calibration_unavailable",
        "lambda_home": base.get("lambda_home") if isinstance(base, dict) else None,
        "lambda_away": base.get("lambda_away") if isinstance(base, dict) else None,
        "markets": base.get("markets", {}) if isinstance(base, dict) else {},
        "applied": False,
        "calculated_at_utc": now.isoformat().replace("+00:00", "Z"),
    }
    if not isinstance(base, dict) or base.get("status") != "available":
        unchanged["reason"] = "historical_v3_unavailable"
        return unchanged
    lh, la = base.get("lambda_home"), base.get("lambda_away")
    if not all(_number(x) and x >= 0 for x in (lh, la)):
        unchanged["reason"] = "invalid_historical_v3_lambdas"
        return unchanged
    if not _valid_calibration(calibration):
        unchanged["reason"] = "backtested_calibration_missing_or_invalid"
        return unchanged
    if not isinstance(availability, dict):
        unchanged["reason"] = "player_observation_missing"
        return unchanged
    kickoff = _utc(base.get("kickoff_utc"))
    checked = _utc(availability.get("checked_at_utc"))
    if kickoff is None or checked is None or checked >= kickoff:
        unchanged["reason"] = "invalid_or_post_kickoff_observation"
        return unchanged
    if availability.get("collection_stage") != "J-1":
        unchanged["reason"] = "latest_J-1_snapshot_required"
        return unchanged
    if checked < COLLECTION_START:
        unchanged["reason"] = "before_collection_start"
        return unchanged
    if checked > now:
        unchanged["reason"] = "observation_after_calculation_time"
        return unchanged
    facts = availability.get("facts")
    if not isinstance(facts, list) or not facts:
        unchanged["reason"] = "no_usable_player_facts"
        return unchanged

    delta = {"home": 0.0, "away": 0.0}
    used = []
    for fact in facts:
        if not isinstance(fact, dict):
            continue
        side = fact.get("team_side")
        category = fact.get("category")
        status = fact.get("status")
        confidence = fact.get("confidence")
        position = fact.get("position")
        importance = fact.get("importance")
        minutes = fact.get("minutes_share")
        source = fact.get("source_url")
        if (side not in delta or category not in CATEGORIES or confidence not in CONFIDENCE
                or position not in POSITIONS or importance not in IMPORTANCE
                or not _number(minutes) or not 0 <= minutes <= 1
                or not isinstance(source, str) or not source.startswith(("https://", "http://"))):
            continue
        if status not in {"unavailable", "doubtful", "available"}:
            continue
        if status == "doubtful" and confidence == "uncertain":
            continue
        if category == "return" and status != "available":
            continue
        if category != "return" and status == "available":
            continue
        reliability = float(calibration["confidence_weights"][confidence])
        role = float(calibration["importance_weights"][importance])
        effects = calibration["position_effects"][position]
        sign = 1.0 if category == "return" else -1.0
        if status == "doubtful":
            sign *= float(calibration.get("doubtful_multiplier", 0.0))
        own_attack = float(effects["attack"]) * minutes * role * reliability * sign
        own_defence = float(effects["defence"]) * minutes * role * reliability * sign
        # A missing player affects their team's attack and the opponent's scoring
        # through the defensive component. A return reverses both effects.
        delta[side] += own_attack
        opponent = "away" if side == "home" else "home"
        delta[opponent] -= own_defence
        used.append({
            "player_name": fact.get("player_name"),
            "team_side": side, "category": category, "confidence": confidence,
            "position": position, "importance": importance, "minutes_share": minutes,
            "source_url": source,
        })

    if not used:
        unchanged["reason"] = "no_facts_with_required_impact_fields"
        return unchanged
    cap = calibration["max_abs_lambda_delta_pct"]
    home_delta = max(-float(cap["home"]), min(float(cap["home"]), delta["home"])) / 100
    away_delta = max(-float(cap["away"]), min(float(cap["away"]), delta["away"])) / 100
    new_home = max(0.0, float(lh) * (1.0 + home_delta))
    new_away = max(0.0, float(la) * (1.0 + away_delta))
    return {
        "status": "available", "applied": True, "reason": None,
        "lambda_home": round(new_home, 6), "lambda_away": round(new_away, 6),
        "markets": probabilities(new_home, new_away),
        "base_lambda_home": float(lh), "base_lambda_away": float(la),
        "lambda_delta_pct": {"home": round(home_delta * 100, 4), "away": round(away_delta * 100, 4)},
        "facts_used": used, "calibration_id": calibration.get("calibration_id"),
        "calculated_at_utc": now.isoformat().replace("+00:00", "Z"),
        "source_checked_at_utc": checked.isoformat().replace("+00:00", "Z"),
        "collection_stage": "J-1",
    }


def build_archive(
    historical: dict[str, Any],
    latest_availability: dict[str, Any] | None,
    calibration: dict[str, Any] | None,
    calculated_at: datetime | None = None,
) -> dict[str, Any]:
    """Build a separate V3 Joueur archive from current V3 Hist future snapshots."""
    now = (calculated_at or datetime.now(UTC)).astimezone(UTC)
    observations = {}
    if isinstance(latest_availability, dict):
        rows = latest_availability.get("records", [])
        if isinstance(rows, list):
            observations = {str(row.get("match_id")): row for row in rows if isinstance(row, dict)}
    matches = historical.get("matches", {}) if isinstance(historical, dict) else {}
    records = {}
    if isinstance(matches, dict):
        for match_id, base in matches.items():
            kickoff = _utc(base.get("kickoff_utc")) if isinstance(base, dict) else None
            if (not isinstance(base, dict) or base.get("match_category") != "future"
                    or kickoff is None or kickoff <= now or kickoff < COLLECTION_START):
                continue
            adjusted = apply_player_adjustment(base, observations.get(str(match_id)), calibration, now)
            records[str(match_id)] = {
                "match_id": str(match_id), "engine": "v3_joueur",
                "kickoff_utc": base.get("kickoff_utc"),
                "home_team": base.get("home_team"), "away_team": base.get("away_team"),
                "v3_hist": {
                    "lambda_home": base.get("lambda_home"), "lambda_away": base.get("lambda_away"),
                    "markets": base.get("markets", {}),
                },
                "v3_joueur": adjusted,
                "status": adjusted["status"],
            }
    return {
        "schema_version": 1, "engine": "v3_joueur",
        "generated_at_utc": now.isoformat().replace("+00:00", "Z"),
        "collection_start_utc": COLLECTION_START.isoformat().replace("+00:00", "Z"),
        "markets": list(MARKETS), "calibration_status": (
            calibration.get("calibration_status") if isinstance(calibration, dict) else "missing"
        ),
        "matches": records,
        "quality": {
            "matches_archived": len(records),
            "adjusted": sum(row["v3_joueur"]["applied"] for row in records.values()),
            "unchanged": sum(not row["v3_joueur"]["applied"] for row in records.values()),
        },
    }


def update(root: Path, calculated_at: datetime | None = None) -> dict[str, Any]:
    """Read inputs and write a dedicated archive; never modifies V3 Hist or V3 ajusté."""
    base = root / "data/processed/historical-v3-predictions.json"
    availability = root / "data/processed/player-availability/chatgpt-latest.json"
    calibration_path = root / "config/v3-joueur-calibration.json"
    output = root / "data/processed/historical-v3-joueur-predictions.json"
    try:
        historical = json.loads(base.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        historical = {}
    try:
        latest = json.loads(availability.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        latest = None
    try:
        calibration = json.loads(calibration_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        calibration = None
    payload = build_archive(historical, latest, calibration, calculated_at)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return payload


if __name__ == "__main__":
    from pronofoot.status import ROOT
    result = update(ROOT)
    print(
        "V3 Joueur:", result["quality"]["matches_archived"], "matchs;",
        result["quality"]["adjusted"], "ajustés;",
        result["quality"]["unchanged"], "inchangés (fail-closed).",
    )
