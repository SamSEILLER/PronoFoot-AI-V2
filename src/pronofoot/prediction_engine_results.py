"""Build the single precomputed V1/V2/V3 result feed used by the web interface.

Historical and future snapshots share one normalized engine-status contract.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import prediction_history as v1
from . import prediction_history_v3_poisson as v3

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
    for market in markets.values():
        if not isinstance(market, dict):
            continue
        for side in ("home_frequency", "away_frequency"):
            frequency = market.get(side)
            if not isinstance(frequency, dict):
                continue
            matches = int(frequency.get("matches") or 0)
            percentage = frequency.get("percentage")
            frequency["status"] = (
                "unavailable" if matches < v1.MIN_SAMPLE or percentage is None
                else "yes" if float(percentage) >= v1.THRESHOLD_V1 else "no"
            )
    return markets
def _backfill_archived_v1(records: dict[str, dict], rows_by_comp: dict[str, list[dict]],
                            current: datetime) -> int:
    """Calculate V1 for every finished archived match missing a V1 snapshot."""
    created = 0
    for competition, rows in rows_by_comp.items():
        for row in rows:
            kickoff = _dt(row.get("kickoff_utc") or row.get("date"))
            status = str(row.get("status") or "").strip().lower().replace("-", "_").replace(" ", "_")
            home_score, away_score = row.get("home_score"), row.get("away_score")
            if (kickoff is None or kickoff > current or status not in v1.FINISHED_STATUSES
                    or not isinstance(home_score, int) or isinstance(home_score, bool) or home_score < 0
                    or not isinstance(away_score, int) or isinstance(away_score, bool) or away_score < 0):
                continue
            match_id = str(row.get("match_id") or row.get("provider_match_id") or "").strip()
            season = str(row.get("season") or "")
            home_id, away_id = row.get("home_team_id"), row.get("away_team_id")
            if not match_id or not season or not home_id or not away_id:
                continue
            # Enrich only matches already present in the prediction archives.
            # Fixture files are calculation context, not a source for creating
            # thousands of new archive entries.
            record = records.get(match_id)
            if not isinstance(record, dict):
                continue
            record["historical"] = True
            if not isinstance(record.get("actual"), dict) or not record.get("actual"):
                record["actual"] = {"home_score": home_score, "away_score": away_score}
            engines = record.setdefault("engines", {})
            if "v1" in engines:
                continue
            markets = {
                market: v1._market_snapshot(rows, str(home_id), str(away_id), kickoff, season, predicate)
                for market, predicate in v1.MARKETS.items()
            }
            prediction = _enrich_v1(markets)
            engines["v1"] = {
                "prediction": prediction,
                "calculation_status": _prediction_status(prediction, "v1"),
                "source": "same_competition_season_last_10_finished_matches_reconstructed_at_kickoff",
                "snapshot_stage": "historical_backfill",
            }
            created += 1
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


def _historical_records(base: Path, diagnostics_by_match: dict | None = None) -> dict[str, dict]:
    sources = {
        "v1": _read(base / "data/processed/prediction-history.json", {}),
        "v2": _read(base / "data/processed/prediction-history-v2-poisson.json", {}),
        "v3": _read(base / "data/processed/prediction-history-v3-poisson.json", {}),
    }
    diagnostics_by_match = diagnostics_by_match if isinstance(diagnostics_by_match, dict) else {}
    combined: dict[str, dict] = {}
    for engine, payload in sources.items():
        for record in payload.get("records", []) if isinstance(payload, dict) else []:
            if not isinstance(record, dict) or not record.get("match_id"):
                continue
            mid = str(record["match_id"])
            target = combined.setdefault(mid, {
                "match_id": mid,
                "competition": record.get("competition_slug") or record.get("competition"),
                "season": record.get("season"),
                "kickoff_utc": record.get("kickoff_utc"),
                "home_team": record.get("home_team"),
                "away_team": record.get("away_team"),
                "historical": True,
                "engines": {},
                "actual": record.get("actual"),
            })
            prediction = _enrich_v1(record.get("prediction")) if engine == "v1" else record.get("prediction")
            target["engines"][engine] = {
                "prediction": prediction,
                "calculation_status": _prediction_status(prediction, engine),
                "evaluation_status": record.get("evaluation_status"),
                "evaluation": record.get("evaluation"),
                "snapshot_at_utc": record.get("snapshot_at_utc"),
                "snapshot_stage": record.get("snapshot_stage"),
                "model": record.get("model"),
                "threshold": record.get("threshold", v1.THRESHOLD_V1),
                "thresholds": record.get("thresholds", {}),
                "calibration_status": record.get("calibration_status", "descriptive_not_probability" if engine == "v1" else "not_calibrated"),
                "context_adjustments": record.get("context_adjustments") if engine == "v3" else None,
                "team_diagnostics": (
                    (diagnostics_by_match.get(mid) or {}).get("teams")
                    if engine == "v3" and isinstance(diagnostics_by_match.get(mid), dict) else None
                ),
                "probability_stage": record.get("probability_stage") if engine == "v3" else None,
                "context_adjustments_archived": record.get("context_adjustments_archived") if engine == "v3" else None,
            }
            if record.get("actual"):
                target["actual"] = record["actual"]
    return combined


def build_results(root: Path | str | None = None, now: datetime | None = None) -> dict:
    from pronofoot.status import ROOT

    base = Path(root) if root is not None else ROOT
    current = (now or datetime.now(UTC)).astimezone(UTC)
    rows_by_comp = _rows_by_comp(base)
    goal_payload = _read(base / "data/processed/goal-predictions.json", {})
    v2_payload = _read(base / "data/processed/over-under-v2-predictions.json", {})
    goal_matches = goal_payload.get("matches", {}) if isinstance(goal_payload, dict) else {}
    v2_matches = v2_payload.get("matches", {}) if isinstance(v2_payload, dict) else {}
    recent_form = _read(base / "data/processed/recent-form.json", {})
    diagnostics_payload = _read(base / "data/processed/team-diagnostics.json", {})
    diagnostics_by_match = diagnostics_payload.get("matches", {}) if isinstance(diagnostics_payload, dict) else {}

    records = _historical_records(base, diagnostics_by_match)
    archived_v1_backfilled = _backfill_archived_v1(records, rows_by_comp, current)
    # "historical" describes the match date, not which archive supplied it.
    # A pending J-1 V3 snapshot remains a future match until kickoff.
    for record in records.values():
        kickoff = _dt(record.get("kickoff_utc"))
        record["historical"] = bool(kickoff and kickoff <= current)
    future_ids: set[str] = set()
    for mid, item in goal_matches.items():
        kickoff = _dt(item.get("kickoff_utc")) if isinstance(item, dict) else None
        if kickoff and kickoff > current:
            future_ids.add(str(mid))
    for mid, item in v2_matches.items():
        kickoff = _dt(item.get("kickoff_utc")) if isinstance(item, dict) else None
        if kickoff and kickoff > current and isinstance(item, dict) and item.get("status") == "available":
            future_ids.add(str(mid))

    created_future = 0
    for mid in sorted(future_ids):
        goal = goal_matches.get(mid) if isinstance(goal_matches.get(mid), dict) else {}
        poisson = v2_matches.get(mid) if isinstance(v2_matches.get(mid), dict) else {}
        source = goal or poisson
        kickoff = _dt(source.get("kickoff_utc") or poisson.get("kickoff_utc"))
        if kickoff is None:
            continue
        record = records.setdefault(mid, {
            "match_id": mid,
            "competition": source.get("competition_slug") or poisson.get("competition_slug"),
            "season": source.get("season") or poisson.get("season"),
            "kickoff_utc": source.get("kickoff_utc") or poisson.get("kickoff_utc"),
            "home_team": source.get("home_team") or poisson.get("home_team"),
            "away_team": source.get("away_team") or poisson.get("away_team"),
            "historical": False,
            "engines": {},
            "actual": None,
        })
        comp = str(source.get("competition_slug") or poisson.get("competition_slug") or "")
        season = str(source.get("season") or poisson.get("season") or "")
        home_id = source.get("home_team_id") or goal.get("home_team_id")
        away_id = source.get("away_team_id") or goal.get("away_team_id")

        if "v1" not in record["engines"]:
            rows = rows_by_comp.get(comp, [])
            if home_id and away_id and season:
                markets = {
                    market: v1._market_snapshot(rows, str(home_id), str(away_id), kickoff, season, predicate)
                    for market, predicate in v1.MARKETS.items()
                }
                record["engines"]["v1"] = {
                    "prediction": _enrich_v1(markets),
                    "calculation_status": "available" if all(
                        item["status"] != "unavailable" for item in markets.values()
                    ) else "partial",
                    "source": "same_competition_season_last_10_finished_matches",
                }
            else:
                record["engines"]["v1"] = {"prediction": None, "calculation_status": "unavailable",
                                           "reason": "missing_team_ids_or_season"}

        if "v2" not in record["engines"]:
            if poisson.get("status") == "available":
                record["engines"]["v2"] = {
                    "prediction": poisson.get("markets"),
                    "calculation_status": "available",
                    "model": poisson.get("model"),
                    "lambda_home": poisson.get("lambda_home"),
                    "lambda_away": poisson.get("lambda_away"),
                    "lambda_total": poisson.get("lambda_total"),
                    "threshold": poisson.get("threshold", 70),
                    "thresholds": poisson.get("thresholds", {}),
                    "calibration_status": poisson.get("calibration_status", "not_calibrated"),
                }
            else:
                record["engines"]["v2"] = {"prediction": None, "calculation_status": "unavailable",
                                           "reason": poisson.get("reason", "prediction_not_available")}

        if "v3" not in record["engines"]:
            # V3 consumes the independent diagnostic feed; it never classifies teams.
            diagnostic_record = diagnostics_by_match.get(str(mid))
            team_diagnostics = diagnostic_record.get("teams") if isinstance(diagnostic_record, dict) else None
            if not isinstance(team_diagnostics, list) or len(team_diagnostics) != 2:
                team_diagnostics = [
                    {"status": "insufficient", "offense": "neutral", "defense": "neutral",
                     "label": "Diagnostics indépendants indisponibles"},
                    {"status": "insufficient", "offense": "neutral", "defense": "neutral",
                     "label": "Diagnostics indépendants indisponibles"},
                ]
            if poisson.get("status") == "available" and isinstance(poisson.get("markets"), dict):
                match_context = {
                    **source, **poisson,
                    "match_id": mid,
                    "competition_slug": comp,
                    "season": season,
                    "home_team_id": home_id or "",
                    "away_team_id": away_id or "",
                }
                try:
                    final, breakdown = v3._contextual_predictions(
                        poisson["markets"], match_context, poisson, kickoff, base, current,
                        recent_form, {}, team_diagnostics,
                    )
                    record["engines"]["v3"] = {
                        "prediction": final,
                        "team_diagnostics": team_diagnostics,
                        "calculation_status": "available",
                        "probability_stage": "final_after_context_adjustments",
                        "context_adjustments": breakdown,
                        "threshold": 70,
                        "calibration_status": "not_calibrated",
                    }
                except (TypeError, ValueError, KeyError, OverflowError) as exc:
                    record["engines"]["v3"] = {"prediction": None, "calculation_status": "unavailable",
                                               "reason": type(exc).__name__,
                                               "team_diagnostics": team_diagnostics}
            else:
                record["engines"]["v3"] = {"prediction": None, "calculation_status": "unavailable",
                                           "reason": "v2_base_probabilities_unavailable",
                                           "team_diagnostics": team_diagnostics}

        created_future += 1

    for record in records.values():
        for engine in ("v1", "v2", "v3"):
            record["engines"].setdefault(engine, {
                "prediction": None,
                "calculation_status": "unavailable",
                "reason": "no_historical_snapshot_or_future_source",
            })

    ordered = sorted(records.values(), key=lambda item: str(item.get("kickoff_utc") or ""), reverse=False)
    payload = {
        "schema_version": 1,
        "generated_at_utc": current.isoformat().replace("+00:00", "Z"),
        "description": "Source unique pré-calculée V1/V2/V3 pour matchs futurs et archives historiques. Les pages web affichent ces résultats sans recalcul métier.",
        "engines": {
            "v1": {"name": "Fréquences historiques", "threshold": 70, "minimum_sample_per_team": 2,
                   "calibration_status": "descriptive_not_probability"},
            "v2": {"name": "Poisson indépendant", "threshold": 70, "calibration_status": "not_calibrated"},
            "v3": {"name": "Poisson + contexte", "threshold": 70, "calibration_status": "not_calibrated"},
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
