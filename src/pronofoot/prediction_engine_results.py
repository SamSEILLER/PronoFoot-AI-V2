"""Build the single precomputed V1/V2 result feed used by the web interface.

Historical and future snapshots share one normalized engine-status contract.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import prediction_history as v1

OUTPUT = Path("data/processed/prediction-engine-results.json")
MARKETS = ("over_1_5", "over_2_5", "btts")


def _read(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _dt(value: Any) -> datetime | None:
    return v1._dt(value)


def _rows_by_comp(base: Path) -> dict[str, list[dict]]:
    result: dict[str, list[dict]] = {}
    for file in (base / "data/processed/matches").glob("*.json"):
        rows = _read(file, [])
        if isinstance(rows, list):
            result[file.stem] = [row for row in rows if isinstance(row, dict)]
    return result


def _enrich_v1(markets: Any) -> Any:
    if not isinstance(markets, dict):
        return markets
    for market_name, market in markets.items():
        if not isinstance(market, dict):
            continue
        home, away = market.get("home_frequency"), market.get("away_frequency")
        if not isinstance(home, dict) or not isinstance(away, dict):
            continue
        home_n, away_n = int(home.get("matches") or 0), int(away.get("matches") or 0)
        home_pct, away_pct = home.get("percentage"), away.get("percentage")
        for frequency, count, percentage in ((home, home_n, home_pct), (away, away_n, away_pct)):
            frequency["status"] = (
                "available" if count >= v1.MIN_SAMPLE and percentage is not None else "unavailable"
            )
        market["combined_mean_pct"] = (
            round((float(home_pct) + float(away_pct)) / 2, 2)
            if home_pct is not None and away_pct is not None else None
        )
        threshold = v1.MARKET_THRESHOLDS_V1.get(market_name, v1.THRESHOLD_V1)
        previous_threshold = market.get("threshold")
        if (previous_threshold is not None and previous_threshold != threshold
                and "original_threshold_pct" not in market):
            market["original_threshold_pct"] = previous_threshold
        market["threshold"] = threshold
        market["no_threshold"] = v1.NO_THRESHOLD_V1
        market["status"] = v1._status(home_pct, away_pct, home_n, away_n, threshold)
    return markets
def _backfill_archived_v1(records: dict[str, dict], rows_by_comp: dict[str, list[dict]],
                            current: datetime) -> int:
    """Ensure finished match metadata and final scores remain in the feed.

    Only genuine archived pre-kickoff snapshots may populate the V1 engine.
    This function never synthesizes a forecast for a finished match.
    """
    created = 0

    def season_key(value: str) -> tuple[int, str]:
        digits = "".join(char for char in value if char.isdigit())
        return (int(digits[:4]) if len(digits) >= 4 else 0, value)

    for competition, rows in rows_by_comp.items():
        seasons = {
            str(item.get("season") or "").strip()
            for item in rows if str(item.get("season") or "").strip()
        }
        if not seasons:
            continue
        current_season = max(seasons, key=season_key)
        for row in rows:
            kickoff = _dt(row.get("kickoff_utc") or row.get("date"))
            status = str(row.get("status") or "").strip().lower().replace("-", "_").replace(" ", "_")
            home_score, away_score = row.get("home_score"), row.get("away_score")
            if (kickoff is None or kickoff > current or status not in v1.FINISHED_STATUSES
                    or str(row.get("season") or "").strip() != current_season
                    or not isinstance(home_score, int) or isinstance(home_score, bool) or home_score < 0
                    or not isinstance(away_score, int) or isinstance(away_score, bool) or away_score < 0):
                continue
            match_id = str(row.get("match_id") or row.get("provider_match_id") or "").strip()
            season = str(row.get("season") or "")
            home_id, away_id = row.get("home_team_id"), row.get("away_team_id")
            if not match_id or not home_id or not away_id:
                continue

            record = records.get(match_id)
            if not isinstance(record, dict):
                record = {
                    "match_id": match_id,
                    "competition": competition,
                    "season": season,
                    "kickoff_utc": row.get("kickoff_utc") or row.get("date"),
                    "home_team": row.get("home_team"),
                    "away_team": row.get("away_team"),
                    "historical": True,
                    "engines": {},
                    "actual": None,
                }
                records[match_id] = record
            record["historical"] = True
            record["current_season"] = True
            if not isinstance(record.get("actual"), dict) or not record.get("actual"):
                record["actual"] = {"home_score": home_score, "away_score": away_score}
            engines = record.setdefault("engines", {})
            existing_v1 = engines.get("v1")
            if isinstance(existing_v1, dict) and isinstance(existing_v1.get("prediction"), dict):
                existing_v1["prediction"] = _enrich_v1(existing_v1["prediction"])
                existing_v1["calculation_status"] = _prediction_status(existing_v1["prediction"], "v1")
                existing_v1["threshold"] = v1.THRESHOLD_V1
                existing_v1["thresholds"] = dict(v1.MARKET_THRESHOLDS_V1)
                existing_v1["no_threshold"] = v1.NO_THRESHOLD_V1
                continue
            if "v1" in engines:
                continue
            # Keep the match and its real score, but do not synthesize a V1
            # forecast for a finished fixture. Only archived pre-kickoff
            # snapshots loaded above may populate engines.v1.
    return created

def _prediction_status(markets: Any, engine: str) -> str:
    """Return one normalized engine status for both live and archived snapshots."""
    if not isinstance(markets, dict):
        return "unavailable"
    valid = []
    for market_name in MARKETS:
        market = markets.get(market_name)
        if not isinstance(market, dict):
            valid.append(False)
            continue
        if engine == "v1":
            home, away = market.get("home_frequency"), market.get("away_frequency")
            valid.append(isinstance(home, dict) and isinstance(away, dict)
                and home.get("percentage") is not None and away.get("percentage") is not None
                and int(home.get("matches") or 0) >= v1.MIN_SAMPLE
                and int(away.get("matches") or 0) >= v1.MIN_SAMPLE)
        else:
            try:
                yes, no = float(market.get("probability_yes")), float(market.get("probability_no"))
                valid.append(0 <= yes <= 100 and 0 <= no <= 100 and round(yes + no, 2) == 100)
            except (TypeError, ValueError, OverflowError):
                valid.append(False)
    if all(valid):
        return "available"
    return "partial" if any(valid) else "unavailable"


def _historical_records(base: Path) -> dict[str, dict]:
    """Load V1 history and V2 snapshots from the single specialized archive."""
    v1_archive = _read(base / "data/processed/prediction-history.json", {})
    combined: dict[str, dict] = {}
    for record in v1_archive.get("records", []) if isinstance(v1_archive, dict) else []:
        if (not isinstance(record, dict) or not record.get("match_id")
                or record.get("historical_backfill") is True
                or record.get("historical_recalculated") is True
                or record.get("snapshot_stage") == "historical_backfill"):
            continue
        mid = str(record["match_id"])
        target = combined.setdefault(mid, {"match_id": mid, "competition": record.get("competition_slug") or record.get("competition"), "season": record.get("season"), "kickoff_utc": record.get("kickoff_utc"), "home_team": record.get("home_team"), "away_team": record.get("away_team"), "historical": True, "engines": {}, "actual": record.get("actual")})
        prediction = _enrich_v1(record.get("prediction"))
        target["engines"]["v1"] = {"prediction": prediction, "calculation_status": _prediction_status(prediction, "v1"), "evaluation_status": record.get("evaluation_status"), "evaluation": record.get("evaluation"), "snapshot_at_utc": record.get("snapshot_at_utc"), "snapshot_stage": record.get("snapshot_stage"), "model": record.get("model"), "threshold": v1.THRESHOLD_V1, "no_threshold": v1.NO_THRESHOLD_V1, "thresholds": dict(v1.MARKET_THRESHOLDS_V1), "calibration_status": record.get("calibration_status", "descriptive_not_probability")}
        if record.get("actual"): target["actual"] = record["actual"]
    market_names = {"o15": "over_1_5", "o25": "over_2_5", "btts": "btts"}
    archive = _read(base / "data/processed/specialized-engine-history.json", {})
    v2_predictions: dict[str, dict] = {}
    for row in archive.get("records", []) if isinstance(archive, dict) else []:
        if (not isinstance(row, dict) or row.get("engine") != "v2"
                or row.get("market") not in market_names
                or row.get("historical_backfill") is True
                or row.get("historical_recalculated") is True
                or row.get("snapshot_stage") == "historical_backfill"):
            continue
        mid = str(row.get("match_id") or "")
        if not mid: continue
        target = combined.setdefault(mid, {"match_id": mid, "competition": row.get("competition"), "season": row.get("season"), "kickoff_utc": row.get("kickoff_utc"), "home_team": row.get("home_team"), "away_team": row.get("away_team"), "historical": True, "engines": {}, "actual": row.get("actual")})
        market = market_names[row["market"]]
        prediction = v2_predictions.setdefault(mid, {})
        yes = row.get("probability_yes")
        no = round(100.0 - float(yes), 2) if isinstance(yes, (int, float)) and not isinstance(yes, bool) else None
        decision = {"yes": "OUI", "no": "NON", "neutral": "NEUTRE"}.get(row.get("forecast"))
        prediction[market] = {"probability_yes": yes, "probability_no": no, "prediction": decision, "threshold": row.get("selection_threshold_pct")}
        target["engines"]["v2"] = {"prediction": prediction, "calculation_status": _prediction_status(prediction, "v2"), "snapshot_at_utc": row.get("snapshot_at_utc"), "model": "shared_base_lambdas_v1", "thresholds": {}, "calibration_status": "not_calibrated"}
        if row.get("actual"): target["actual"] = {"home_score": row["actual"].get("home_score"), "away_score": row["actual"].get("away_score")}
    return combined

def build_results(root: Path | str | None = None, now: datetime | None = None) -> dict:
    from pronofoot.status import ROOT

    base = Path(root) if root is not None else ROOT
    current = (now or datetime.now(UTC)).astimezone(UTC)
    rows_by_comp = _rows_by_comp(base)
    goal_payload = _read(base / "data/processed/goal-predictions.json", {})
    v2_files = {"over_1_5": "o15-v2-predictions.json", "over_2_5": "o25-v2-predictions.json", "btts": "btts-v2-predictions.json"}
    v2_payloads = {market: _read(base / "data/processed" / filename, {}) for market, filename in v2_files.items()}
    goal_matches = goal_payload.get("matches", {}) if isinstance(goal_payload, dict) else {}
    v2_matches_by_market = {market: payload.get("matches", {}) if isinstance(payload, dict) else {} for market, payload in v2_payloads.items()}
    records = _historical_records(base)
    archived_v1_backfilled = _backfill_archived_v1(records, rows_by_comp, current)
    for record in records.values():
        kickoff = _dt(record.get("kickoff_utc"))
        record["historical"] = bool(kickoff and kickoff <= current)
    future_ids: set[str] = set()
    for mid, item in goal_matches.items():
        kickoff = _dt(item.get("kickoff_utc")) if isinstance(item, dict) else None
        if kickoff and kickoff > current: future_ids.add(str(mid))
    for market_matches in v2_matches_by_market.values():
        for mid, item in market_matches.items():
            kickoff = _dt(item.get("kickoff_utc")) if isinstance(item, dict) else None
            if kickoff and kickoff > current: future_ids.add(str(mid))
    created_future = 0
    for mid in sorted(future_ids):
        goal = goal_matches.get(mid) if isinstance(goal_matches.get(mid), dict) else {}
        market_items = {market: matches.get(mid) for market, matches in v2_matches_by_market.items()}
        available_items = [item for item in market_items.values() if isinstance(item, dict)]
        source = goal or next((item for item in available_items if item), {})
        kickoff = _dt(source.get("kickoff_utc"))
        if kickoff is None: continue
        record = records.setdefault(mid, {"match_id": mid, "competition": source.get("competition_slug"), "season": source.get("season"), "kickoff_utc": source.get("kickoff_utc"), "home_team": source.get("home_team"), "away_team": source.get("away_team"), "historical": False, "engines": {}, "actual": None})
        comp = str(source.get("competition_slug") or "")
        season = str(source.get("season") or "")
        home_id = source.get("home_team_id") or goal.get("home_team_id")
        away_id = source.get("away_team_id") or goal.get("away_team_id")
        if "v1" not in record["engines"]:
            rows = rows_by_comp.get(comp, [])
            if home_id and away_id and season:
                markets = {market: v1._market_snapshot(rows, str(home_id), str(away_id), kickoff, season, predicate, v1.MARKET_THRESHOLDS_V1.get(market, v1.THRESHOLD_V1)) for market, predicate in v1.MARKETS.items()}
                record["engines"]["v1"] = {"prediction": _enrich_v1(markets), "calculation_status": "available" if all(item["status"] != "unavailable" for item in markets.values()) else "partial", "source": "same_competition_season_last_10_finished_matches"}
            else:
                record["engines"]["v1"] = {"prediction": None, "calculation_status": "unavailable", "reason": "missing_team_ids_or_season"}
        # Les fichiers spécialisés courants font foi pour tout match futur.
        # Ne jamais conserver une probabilité V2 historique périmée dans le flux Index.
        prediction = {}
        for market, item in market_items.items():
            if not isinstance(item, dict) or item.get("status") != "available":
                continue
            yes = item.get("probability_yes")
            no = item.get("probability_no")
            if no is None and isinstance(yes, (int, float)):
                no = round(100.0 - float(yes), 2)
            choice = item.get("selection")
            decision = "OUI" if str(choice).lower() in {"oui", "yes"} else "NON" if str(choice).lower() in {"non", "no"} else "NEUTRE" if str(choice).lower() in {"neutre", "neutral"} else None
            prediction[market] = {"probability_yes": yes, "probability_no": no, "prediction": decision, "threshold": item.get("threshold_pct")}
        status = _prediction_status(prediction, "v2")
        record["engines"]["v2"] = {
            "prediction": prediction or None,
            "calculation_status": status,
            "model": "shared_base_lambdas_v1",
            "thresholds": {market: item.get("threshold_pct") for market, item in market_items.items() if isinstance(item, dict)},
            "calibration_status": "not_calibrated",
            "snapshot_at_utc": max(
                (str(v2_payloads[m].get("generated_at_utc") or "") for m in v2_payloads if isinstance(v2_payloads[m], dict)),
                default=None,
            ),
        }
        created_future += 1

    for record in records.values():
        for engine in ("v1", "v2"):
            record["engines"].setdefault(engine, {
                "prediction": None,
                "calculation_status": "unavailable",
                "reason": "no_historical_snapshot_or_future_source",
            })

    ordered = sorted(records.values(), key=lambda item: str(item.get("kickoff_utc") or ""), reverse=False)
    payload = {
        "schema_version": 1,
        "generated_at_utc": current.isoformat().replace("+00:00", "Z"),
        "description": "Source unique pré-calculée V1/V2 pour matchs futurs et archives historiques. Les pages web affichent ces résultats sans recalcul métier.",
        "engines": {
            "v1": {"name": "Fréquences historiques", "threshold": 70, "thresholds": dict(v1.MARKET_THRESHOLDS_V1), "no_threshold": 50, "minimum_sample_per_team": 2,
                   "calibration_status": "descriptive_not_probability"},
            "v2": {"name": "Base commune des buts attendus avec ajustement repos", "calibration_status": "not_calibrated"},
        },
        "markets": list(MARKETS),
        "archive_v1_backfilled": archived_v1_backfilled,
        "counts": {
            "total_matches": len(ordered),
            "future_matches": sum(1 for item in ordered if (_dt(item.get("kickoff_utc")) or datetime.min.replace(tzinfo=UTC)) > current),
            "historical_matches": sum(1 for item in ordered if item.get("historical")),
        },
        "matches": ordered,
    }
    output = base / OUTPUT
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return payload


def main() -> None:
    payload = build_results()
    print("Résultats moteurs centralisés : {} matchs ({} futurs, {} historiques).".format(
        payload["counts"]["total_matches"], payload["counts"]["future_matches"],
        payload["counts"]["historical_matches"],
    ))


if __name__ == "__main__":
    main()
