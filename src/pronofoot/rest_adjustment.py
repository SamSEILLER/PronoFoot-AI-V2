"""Ajustement des probabilités V2 selon le repos des deux équipes."""
from __future__ import annotations

from datetime import datetime
from typing import Any

MIN_TOTAL_ADJUSTMENT_PCT = -12.0
MAX_TOTAL_ADJUSTMENT_PCT = 5.0
FINISHED_STATUSES = {"finished", "ft", "full_time", "full-time", "fulltime", "ended", "completed"}


def _parse_kickoff(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            return None
        return parsed
    except ValueError:
        return None


def _team_rest_hours(history: list[dict[str, Any]], fixture: dict[str, Any],
                     team_side: str, fixture_kickoff: datetime) -> float | None:
    team_name = fixture.get(f"{team_side}_team")
    team_id = fixture.get(f"{team_side}_team_id")
    if not team_name and not team_id:
        return None
    candidates: list[datetime] = []
    for row in history:
        if not isinstance(row, dict):
            continue
        if str(row.get("status", "")).strip().lower() not in FINISHED_STATUSES:
            continue
        kickoff = _parse_kickoff(row.get("kickoff_utc"))
        if kickoff is None or kickoff >= fixture_kickoff:
            continue
        # Compare both home and away slots; team IDs take precedence when available.
        matched = False
        for side in ("home", "away"):
            row_id = row.get(f"{side}_team_id")
            row_name = row.get(f"{side}_team")
            if team_id and row_id:
                matched = str(team_id) == str(row_id)
            elif team_name and row_name:
                matched = str(team_name).strip().casefold() == str(row_name).strip().casefold()
            if matched:
                break
        if matched:
            candidates.append(kickoff)
    if not candidates:
        return None
    return max(0.0, (fixture_kickoff - max(candidates)).total_seconds() / 3600.0)


def _adjustment_for_rest(hours: float) -> float:
    if hours < 24.0:
        return -8.0
    if hours < 48.0:
        return -5.0
    if hours < 72.0:
        return -2.0
    if hours < 96.0:
        return 0.0
    if hours < 120.0:
        return 1.0
    if hours <= 144.0:
        return 2.0
    return 3.0


def apply_rest_adjustment(result: dict[str, Any], history: list[dict[str, Any]],
                          fixture: dict[str, Any]) -> dict[str, Any]:
    """Ajuste la probabilité OUI, puis recalcule NON et la sélection."""
    if not isinstance(result, dict) or result.get("status") != "available":
        return result
    kickoff = _parse_kickoff(fixture.get("kickoff_utc"))
    if kickoff is None:
        updated = dict(result)
        updated["probability_yes_before_rest_adjustment"] = round(float(result["probability_yes"]), 2)
        updated["rest_adjustment"] = {
            "status": "unavailable",
            "reason": "missing_or_invalid_fixture_kickoff",
            "applied_adjustment_pct": 0.0,
        }
        return updated

    teams: dict[str, Any] = {}
    total = 0.0
    for side in ("home", "away"):
        hours = _team_rest_hours(history, fixture, side, kickoff)
        adjustment = _adjustment_for_rest(hours) if hours is not None else 0.0
        teams[side] = {
            "rest_hours": round(hours, 2) if hours is not None else None,
            "adjustment_pct": adjustment,
            "status": "available" if hours is not None else "unavailable",
        }
        total += adjustment

    bounded = max(MIN_TOTAL_ADJUSTMENT_PCT, min(MAX_TOTAL_ADJUSTMENT_PCT, total))
    initial = float(result["probability_yes"])
    adjusted = max(0.0, min(100.0, initial * (1.0 + bounded / 100.0)))
    updated = dict(result)
    updated["probability_yes_before_rest_adjustment"] = round(initial, 2)
    # Round OUI first, then derive NON from that displayed value so the
    # published pair always sums to exactly 100.00 percentage points.
    probability_yes = round(adjusted, 2)
    updated["probability_yes"] = probability_yes
    updated["probability_no"] = round(100.0 - probability_yes, 2)
    threshold = float(updated.get("threshold_pct", 65.0))
    updated["selection"] = "OUI" if adjusted >= threshold else "NON" if adjusted < 40.0 else "NEUTRE"
    updated["rest_adjustment"] = {
        "status": "available" if all(item["status"] == "available" for item in teams.values()) else "partial",
        "teams": teams,
        "raw_total_adjustment_pct": round(total, 2),
        "applied_adjustment_pct": round(bounded, 2),
        "limits_pct": {"minimum": MIN_TOTAL_ADJUSTMENT_PCT, "maximum": MAX_TOTAL_ADJUSTMENT_PCT},
        "method": "proportional_probability_adjustment_before_selection",
        "measurement_basis": "hours_between_previous_and_target_kickoffs",
    }
    return updated
