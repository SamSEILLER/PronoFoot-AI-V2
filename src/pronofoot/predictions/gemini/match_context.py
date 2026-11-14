"""Orchestration J-7 / J-2 et persistance du contexte des matchs."""
from __future__ import annotations
import json, os
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo
from .client import GeminiContextClient

ROOT = Path(os.getenv("PRONOFOOT_PROJECT_ROOT") or Path.cwd()).resolve()
FIXTURES_DIR = ROOT / "data/processed/matches_future"
OUTPUT = ROOT / "data/processed/gemini/match-context.json"
STATE = ROOT / "data/processed/gemini/collection-state.json"

def _read(path: Path, default: Any) -> Any:
    try: return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError): return default

def _write(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

def _date(value: str) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed.astimezone(UTC) if parsed.tzinfo else None
    except (ValueError, AttributeError): return None

def load_fixtures() -> list[dict[str, Any]]:
    matches = []
    for path in sorted(FIXTURES_DIR.glob("*.json")):
        payload = _read(path, [])
        if not isinstance(payload, list): continue
        for row in payload:
            if not isinstance(row, dict) or row.get("match_category") != "future": continue
            match_id = row.get("provider_match_id") or row.get("match_id")
            if not match_id or not row.get("kickoff_utc") or not row.get("home_team") or not row.get("away_team"): continue
            matches.append({
                "match_id": str(match_id), "competition": row.get("competition") or row.get("competition_slug"),
                "home_team": str(row["home_team"]), "away_team": str(row["away_team"]),
                "kickoff_utc": row["kickoff_utc"],
            })
    return matches

def run_collection(now: datetime | None = None, client: GeminiContextClient | None = None) -> dict:
    current = (now or datetime.now(UTC)).astimezone(UTC)
    today = current.astimezone(ZoneInfo("Europe/Paris")).date().isoformat()
    fixtures = load_fixtures()
    target_ids = {x.strip() for x in os.getenv("GEMINI_MATCH_IDS", "").split(",") if x.strip()}
    force_ids = {x.strip() for x in os.getenv("GEMINI_FORCE_MATCH_IDS", "").split(",") if x.strip()}
    if target_ids:
        fixtures = [match for match in fixtures if match["match_id"] in target_ids]
    state = _read(STATE, {"processed": {}})
    output = _read(OUTPUT, {"provider": "Google Gemini", "schema_version": 1, "generated_at_utc": None, "matches": {}})
    processed = state.setdefault("processed", {})
    output.setdefault("matches", {})
    api = client or GeminiContextClient()
    attempted = succeeded = skipped = 0
    errors = []
    max_requests = max(1, int(os.getenv('GEMINI_MAX_REQUESTS_PER_RUN', '1')))
    phase_counts: Counter[str] = Counter()
    for match in fixtures:
        kickoff = _date(match["kickoff_utc"])
        if kickoff is None: continue
        match_day = kickoff.astimezone(ZoneInfo("Europe/Paris")).date()
        today_local = current.astimezone(ZoneInfo("Europe/Paris")).date()
        days = (match_day - today_local).days
        if days < 0 or days > 7 or (days == 0 and kickoff <= current): continue
        phase = "J-2" if days <= 2 else "J-7"
        phase_counts[phase] += 1
        key = f'{match["match_id"]}:{phase}'
        forced = match["match_id"] in force_ids
        if key in processed and not forced:
            skipped += 1
            continue
        if attempted >= max_requests:
            skipped += 1
            continue
        attempted += 1
        try:
            result = api.collect(match, phase, today)
            stamp = current.isoformat().replace("+00:00", "Z")
            record = {
                **match, "provider": "Google Gemini", "model": api.model, "phase": phase,
                "requested_at_utc": stamp, "facts": result["facts"],
                "grounded_sources": result["grounded_sources"],
                "search_queries": result["search_queries"], "usage": result["usage"], "status": "complete",
            }
            output["matches"][match["match_id"]] = record
            usable_facts = [
                fact for fact in record["facts"]
                if fact.get("status") != "not_available" and fact.get("source_url")
            ]
            processed[key] = {
                "status": "complete" if usable_facts else "no_usable_facts",
                "requested_at_utc": stamp,
                "usable_facts": len(usable_facts),
            }
            succeeded += 1
            print(f'Gemini OK {match["match_id"]} {phase}: {len(record["facts"])} fait(s)')
        except Exception as exc:
            errors.append({"match_id": match["match_id"], "phase": phase, "error": str(exc)})
            print(f'Gemini ERROR {match["match_id"]} {phase}: {exc}')
    output["generated_at_utc"] = current.isoformat().replace("+00:00", "Z")
    _write(OUTPUT, output)
    _write(STATE, state)
    report = {
        "provider": "Google Gemini", "model": getattr(api, "model", os.getenv("GEMINI_MODEL", "gemini-2.5-flash")),
        "generated_at_utc": output["generated_at_utc"], "fixtures_scanned": len(fixtures),
        "requests_attempted": attempted, "requests_succeeded": succeeded,
        "already_processed": skipped, "max_requests_per_run": max_requests, "phase_candidates": dict(phase_counts), "target_match_ids": sorted(target_ids), "force_match_ids": sorted(force_ids), "errors": errors,
        "grounded_searches": sum(len(record.get("search_queries", [])) for record in output["matches"].values()),
        "grounded_sources": sum(len(record.get("grounded_sources", [])) for record in output["matches"].values()),
        "usable_facts": sum(1 for record in output["matches"].values() for fact in record.get("facts", []) if fact.get("status") != "not_available" and fact.get("source_url")),
    }
    _write(ROOT / "data/processed/gemini/collection-report.json", report)
    return report
