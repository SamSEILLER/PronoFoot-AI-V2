"""Archives immutable pre-match snapshots for the nine specialized engines."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
SOURCES = {
    "o15": {"v1": "o15-v1-predictions.json", "v2": "o15-v2-predictions.json", "v2_1": "o15-v2-1-predictions.json"},
    "o25": {"v1": "o25-v1-predictions.json", "v2": "o25-v2-predictions.json", "v2_1": "o25-v2-1-predictions.json"},
    "btts": {"v1": "btts-v1-predictions.json", "v2": "btts-v2-predictions.json", "v2_1": "btts-v2-1-predictions.json"},
}
ARCHIVE = ROOT / "data/processed/specialized-engine-history.json"
PUBLIC_ARCHIVE = ROOT / "public-site/data/specialized-engine-history.json"
MATCH_DIR = ROOT / "data/processed/matches"
FINISHED = {"finished", "ft", "full_time", "full-time", "fulltime", "ended", "completed", "played"}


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
        selection = item.get("selection_status")
        if selection == "candidate":
            return "yes", None, "historical_frequency_filter"
        if selection == "below_threshold":
            return "no", None, "historical_frequency_filter"
        return None, None, "unavailable_or_insufficient_history"
    if status != "available":
        return None, None, "unavailable"
    selection = str(item.get("selection") or "").strip().lower()
    forecast = "yes" if selection in {"oui", "yes"} else "no" if selection in {"non", "no"} else None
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


def load_final_scores() -> dict[str, dict]:
    found: dict[str, dict] = {}
    if not MATCH_DIR.exists():
        return found
    for path in sorted(MATCH_DIR.glob("*.json")):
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


def update(root: Path = ROOT) -> dict:
    archive_path = root / "data/processed/specialized-engine-history.json"
    previous = read_json(archive_path, {})
    records = previous.get("records", []) if isinstance(previous, dict) else []
    if not isinstance(records, list):
        records = []
    indexed = {}
    for row in records:
        if isinstance(row, dict) and row.get("engine") and row.get("market") and row.get("match_id"):
            indexed[(row["market"], row["engine"], str(row["match_id"]))] = row

    now = datetime.now(timezone.utc)
    now_text = now.isoformat().replace("+00:00", "Z")
    added = 0
    for market, engines in SOURCES.items():
        for engine, filename in engines.items():
            payload = read_json(root / "data/processed" / filename, {})
            matches = payload.get("matches", {}) if isinstance(payload, dict) else {}
            generated = dt(payload.get("generated_at_utc")) if isinstance(payload, dict) else None
            if not isinstance(matches, dict):
                continue
            snapshot = generated or now
            for match_id, item in matches.items():
                if not isinstance(item, dict):
                    continue
                kickoff = dt(item.get("kickoff_utc"))
                if kickoff is None or snapshot >= kickoff:
                    continue
                forecast, probability, state = verdict(engine, item)
                key = (market, engine, str(item.get("match_id") or match_id))
                if key in indexed:
                    continue
                indexed[key] = {
                    "market": market, "engine": engine,
                    "match_id": str(item.get("match_id") or match_id),
                    "competition": item.get("competition_slug"), "season": item.get("season"),
                    "kickoff_utc": item.get("kickoff_utc"),
                    "snapshot_at_utc": snapshot.isoformat().replace("+00:00", "Z"),
                    "home_team": item.get("home_team"), "away_team": item.get("away_team"),
                    "forecast": forecast, "probability_yes": probability,
                    "snapshot_status": state, "actual": None, "correct": None,
                }
                added += 1

    scores = load_final_scores()
    evaluated = 0
    for row in indexed.values():
        if row.get("actual") is not None:
            continue
        score = scores.get(str(row.get("match_id")))
        if score is None:
            continue
        outcome = actual_outcome(row["market"], score["home_score"], score["away_score"])
        row["actual"] = {"home_score": score["home_score"], "away_score": score["away_score"], "yes": outcome}
        if row.get("forecast") in {"yes", "no"}:
            row["correct"] = (row["forecast"] == ("yes" if outcome else "no"))
        evaluated += 1

    ordered = sorted(indexed.values(), key=lambda x: (x["kickoff_utc"], x["market"], x["engine"]))
    summary = {}
    for market in SOURCES:
        summary[market] = {}
        for engine in ("v1", "v2", "v2_1"):
            subset = [r for r in ordered if r["market"] == market and r["engine"] == engine]
            eligible = [r for r in subset if r.get("correct") is not None]
            summary[market][engine] = {
                "snapshots": len(subset),
                "awaiting_result": sum(r.get("actual") is None and r.get("forecast") in {"yes", "no"} for r in subset),
                "unavailable": sum(r.get("forecast") is None for r in subset),
                "evaluated": len(eligible),
                "correct": sum(r["correct"] is True for r in eligible),
                "accuracy_pct": round(100 * sum(r["correct"] is True for r in eligible) / len(eligible), 2) if eligible else None,
            }
    output = {
        "schema_version": 1, "generated_at_utc": now_text,
        "method": "first_pre_kickoff_snapshot_per_engine_market_match; final_scores_from_finished_match_archive",
        "records": ordered, "summary": summary,
        "quality": {"snapshots_total": len(ordered), "snapshots_added": added,
                    "newly_evaluated": evaluated,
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


if __name__ == "__main__":
    main()
