"""Build a public, provider-neutral health summary for the frontend."""
from __future__ import annotations
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

def _project_root() -> Path:
    """Resolve the checkout root both from source and an installed package."""
    import os

    configured = os.environ.get("PRONOFOOT_PROJECT_ROOT")
    if configured:
        return Path(configured).expanduser().resolve()
    cwd = Path.cwd().resolve()
    # GitHub Actions and local CLI runs execute from the repository root.
    if (cwd / ".git").exists() or (cwd / "pyproject.toml").exists():
        return cwd
    # Source-tree fallback for tests and direct module execution.
    source_root = Path(__file__).resolve().parents[2]
    return source_root

ROOT = _project_root()
MAX_AGE_HOURS = 24

def _read(path: Path) -> dict[str, Any] | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else None
    except (OSError, ValueError):
        return None

def _date(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed.astimezone(UTC) if parsed.tzinfo else None
    except ValueError:
        return None

def _iso(value: datetime | None) -> str | None:
    return value.isoformat().replace("+00:00", "Z") if value else None

def _latest_pitch_success(root: Path) -> datetime | None:
    dates = []
    for folder in (root / "data/raw/pitchapi", root / "data/raw/pitchapi_future"):
        if folder.exists():
            for path in folder.glob("*/*.json"):
                payload = _read(path)
                stamp = _date(payload.get("collected_at")) if payload else None
                if stamp:
                    dates.append(stamp)
    return max(dates) if dates else None

def _latest_odds_reports(root: Path) -> list[dict[str, Any]]:
    reports = []
    base = root / "data/processed/odds/unibet"
    if base.exists():
        for path in base.glob("*/collection-report-*.json"):
            report = _read(path)
            if report and _date(report.get("generated_at_utc")):
                reports.append(report)
    return sorted(reports, key=lambda x: _date(x.get("generated_at_utc")) or datetime.min.replace(tzinfo=UTC))

def _source_status(last_success: datetime | None, now: datetime, failed: bool, warning: bool) -> dict[str, Any]:
    age = round(max(0.0, (now - last_success).total_seconds() / 3600), 2) if last_success else None
    fresh = age is not None and age <= MAX_AGE_HOURS
    state = "error" if failed and not fresh else "warning" if not fresh or warning or failed else "ok"
    return {"status": state, "last_success_at_utc": _iso(last_success), "age_hours": age,
            "fresh_within_24h": fresh, "threshold_hours": MAX_AGE_HOURS}

def build_site_status(root: Path = ROOT, now: datetime | None = None) -> dict[str, Any]:
    current = (now or datetime.now(UTC)).astimezone(UTC)
    pitch = _read(root / "data/processed/collection_report.json") or {}
    pstatus = str(pitch.get("status", "UNKNOWN")).upper()
    psuccess = _date(pitch.get("last_successful_collection_at_utc")) or _latest_pitch_success(root)
    history = _source_status(psuccess, current, pstatus in {"FAILED", "ERROR"},
        pstatus in {"PARTIAL", "RUNNING", "UNKNOWN"} or bool(pitch.get("competitions_failed")))
    history.update({"provider": "PitchAPI", "collection_status": pstatus,
        "competitions_total": pitch.get("competitions_total", len(pitch.get("competitions", []))),
        "competitions_collected": pitch.get("competitions_collected"),
        "competitions_failed": pitch.get("competitions_failed"),
        "records": pitch.get("past_matches", 0) + pitch.get("future_matches", 0),
        "failed_seasons": 0,
        "errors": len(pitch.get("errors", [])) if isinstance(pitch.get("errors"), list) else int(pitch.get("errors", 0) or 0),
        "last_attempt_at_utc": pitch.get("generated_at_utc") or pitch.get("started_at_utc")})

    reports = _latest_odds_reports(root)
    latest = reports[-1] if reports else {}
    # A PARTIAL run is a useful data success when it actually returned odds.
    # Keep complete-success and partial-contribution timestamps distinct so the
    # public status does not confuse a partial refresh with a fully clean run.
    good = [x for x in reports if str(x.get("status", "")).upper() in {"COMPLETE", "NO_FIXTURES"} and not x.get("errors")]
    partial_with_odds = [
        x for x in reports
        if str(x.get("status", "")).upper() in {"PARTIAL", "PARTIAL_RATE_LIMITED"}
        and isinstance(x.get("summary"), dict)
        and int(x["summary"].get("events_with_unibet_markets", 0) or 0) > 0
    ]
    successful = sorted(good + partial_with_odds,
        key=lambda x: _date(x.get("generated_at_utc")) or datetime.min.replace(tzinfo=UTC))
    osuccess = _date(successful[-1].get("generated_at_utc")) if successful else None
    last_complete_success = _date(good[-1].get("generated_at_utc")) if good else None
    last_partial_with_odds = _date(partial_with_odds[-1].get("generated_at_utc")) if partial_with_odds else None
    odds_contribution = [
        x for x in reports
        if isinstance(x.get("summary"), dict)
        and int(x["summary"].get("events_with_unibet_markets", 0) or 0) > 0
    ]
    last_odds_received = _date(odds_contribution[-1].get("generated_at_utc")) if odds_contribution else None
    ostatus = str(latest.get("status", "UNKNOWN")).upper()
    summary = dict(latest.get("summary")) if isinstance(latest.get("summary"), dict) else {}
    # Backfill the split for snapshots collected before the new counters existed.
    snapshot_path = latest.get("snapshot_file")
    snapshot = _read(root / snapshot_path) if isinstance(snapshot_path, str) else None
    exclusions = snapshot.get("unmatched_fixtures", []) if isinstance(snapshot, dict) else []
    if isinstance(exclusions, list):
        absent_reasons = {"competition_not_found", "event_not_found_in_provider_feed"}
        summary.setdefault("fixtures_not_matched", sum(
            isinstance(item, dict) and item.get("diagnostic_reason") not in absent_reasons
            for item in exclusions
        ))
        summary.setdefault("fixtures_absent_from_odds_api_feed", sum(
            isinstance(item, dict) and item.get("diagnostic_reason") in absent_reasons
            for item in exclusions
        ))
    anomalies = sum(int(summary.get(k, 0) or 0) for k in (
        "future_files_with_errors", "events_skipped_request_budget"))
    odds = _source_status(osuccess, current, ostatus in {"FAILED", "ERROR", "PARTIAL_RATE_LIMITED"},
        ostatus in {"PARTIAL", "PARTIAL_RATE_LIMITED", "UNKNOWN"} or anomalies > 0 or bool(latest.get("errors")))
    odds.update({"provider": "Odds-API.io / Unibet", "collection_status": ostatus,
        "last_attempt_at_utc": latest.get("generated_at_utc"),
        "last_complete_success_at_utc": _iso(last_complete_success),
        "last_partial_with_odds_at_utc": _iso(last_partial_with_odds),
        "last_odds_received_at_utc": _iso(last_odds_received),
        "anomalies": anomalies, "summary": summary, "errors": latest.get("errors", []),
        "matched_events": summary.get("uniquely_matched_events", 0),
        "events_with_odds": summary.get("events_with_unibet_markets", 0),
        "unmatched": summary.get("unmatched_or_ambiguous_fixtures", 0),
        "fixtures_not_matched": summary.get("fixtures_not_matched", 0),
        "fixtures_absent_from_odds_api_feed": summary.get("fixtures_absent_from_odds_api_feed", 0)})
    weather_report = _read(root / "data/processed/weather/collection-report.json") or {}
    weather_generated = _date(weather_report.get("generated_at_utc"))
    weather_collection = str(weather_report.get("status", "UNKNOWN")).upper()
    weather_errors = weather_report.get("errors", [])
    weather_error_count = len(weather_errors) if isinstance(weather_errors, list) else int(weather_errors or 0)
    forecasts_saved = int(weather_report.get("forecasts_saved", 0) or 0)
    weather_failed = weather_collection in {"FAILED", "ERROR"}
    weather_warning = weather_collection != "COMPLETE" or weather_error_count > 0

    # Preserve successful timestamps across status publications. A PARTIAL
    # collection with saved forecasts is a real data contribution, but remains
    # a warning and must never be labelled as a clean COMPLETE run.
    previous_status = _read(root / "data/processed/site-status.json") or {}
    previous_weather = previous_status.get("weather", {})
    if not isinstance(previous_weather, dict):
        previous_weather = {}
    previous_success = _date(previous_weather.get("last_success_at_utc"))
    previous_complete = _date(previous_weather.get("last_complete_success_at_utc"))
    if previous_complete is None and str(previous_weather.get("collection_status", "")).upper() == "COMPLETE":
        previous_complete = previous_success

    current_complete = weather_generated if weather_collection == "COMPLETE" and weather_error_count == 0 else None
    current_contribution = weather_generated if (
        current_complete is not None or (weather_collection == "PARTIAL" and forecasts_saved > 0)
    ) else None
    weather_success = max(
        (stamp for stamp in (previous_success, current_contribution) if stamp is not None),
        default=None,
    )
    last_complete_success = max(
        (stamp for stamp in (previous_complete, current_complete) if stamp is not None),
        default=None,
    )
    weather = _source_status(weather_success, current, weather_failed, weather_warning)
    weather.update({
        "provider": weather_report.get("provider", "Open-Meteo"),
        "collection_status": weather_collection,
        "last_attempt_at_utc": _iso(weather_generated),
        "last_complete_success_at_utc": _iso(last_complete_success),
        "forecasts_saved": forecasts_saved,
        "fixtures_considered": weather_report.get("fixtures_considered", 0),
        "errors": weather_error_count,
    })
    states = {history["status"], odds["status"]}
    overall = "error" if states == {"error"} else "warning" if states != {"ok"} else "ok"
    return {"schema_version": 1, "generated_at_utc": _iso(current), "status": overall,
        "label": {"ok": "Opérationnel", "warning": "Vigilance", "error": "Indisponible"}[overall],
        "threshold_hours": MAX_AGE_HOURS, "history": history, "odds": odds, "weather": weather}

def main() -> None:
    output = ROOT / "data/processed/site-status.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(build_site_status(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(output)

if __name__ == "__main__":
    main()
