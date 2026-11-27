"""Experimental V2 archive using recent-10 Poisson expected-goals estimates."""
from __future__ import annotations

import json
import math
import unicodedata
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .goal_model import predict_expected_goals
from .season_stats import build_pre_match_features
from .status import ROOT

SOURCE_ARCHIVE = Path("data/processed/prediction-history.json")
ARCHIVE_PATH = Path("data/processed/prediction-history-v2.json")
RECENT_WINDOW = 10
MIN_SAMPLE = 2
PRIOR_MATCHES = 5.0


def _dt(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else None
    except ValueError:
        return None


def _norm(value: Any) -> str:
    value = unicodedata.normalize("NFD", str(value or ""))
    value = "".join(ch for ch in value if unicodedata.category(ch) != "Mn")
    return " ".join("".join(ch.lower() if ch.isalnum() else " " for ch in value).split())


def _fixture_match(target: dict[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    kickoff = _dt(target.get("kickoff_utc"))
    if kickoff is None:
        return None
    home, away = _norm(target.get("home_team")), _norm(target.get("away_team"))
    candidates = [row for row in rows
        if _norm(row.get("home_team")) == home and _norm(row.get("away_team")) == away
        and _dt(row.get("kickoff_utc") or row.get("date")) is not None
        and _dt(row.get("kickoff_utc") or row.get("date")).date() == kickoff.date()]
    return candidates[0] if len(candidates) == 1 else None


def _valid_score(row: dict[str, Any]) -> bool:
    h, a = row.get("home_score"), row.get("away_score")
    return (isinstance(h, int) and not isinstance(h, bool) and h >= 0
            and isinstance(a, int) and not isinstance(a, bool) and a >= 0)


def _team_history(rows: list[dict[str, Any]], team_id: str, kickoff: datetime, season: str) -> list[dict[str, Any]]:
    prior = []
    for row in rows:
        when = _dt(row.get("kickoff_utc") or row.get("date"))
        if when is None or when >= kickoff or str(row.get("season") or "") != season or not _valid_score(row):
            continue
        if team_id not in (str(row.get("home_team_id") or ""), str(row.get("away_team_id") or "")):
            continue
        is_home = str(row.get("home_team_id") or "") == team_id
        gf = row["home_score"] if is_home else row["away_score"]
        ga = row["away_score"] if is_home else row["home_score"]
        prior.append({"kickoff": when, "gf": gf, "ga": ga,
                     "over_1_5": row["home_score"] + row["away_score"] >= 2})
    prior.sort(key=lambda item: item["kickoff"], reverse=True)
    return prior[:RECENT_WINDOW]


def _team_metrics(history: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(history)
    over = sum(row["over_1_5"] for row in history)
    return {
        "matches_recent": n,
        "over_1_5_count": over,
        "over_1_5_percentage": round(100 * over / n, 2) if n else None,
        "goals_for_per_match": round(sum(row["gf"] for row in history) / n, 4) if n else None,
        "goals_against_per_match": round(sum(row["ga"] for row in history) / n, 4) if n else None,
        "recent_window": RECENT_WINDOW,
    }



TREND_WINDOW = 5
TREND_THRESHOLD = 0.20  # expected-goal trend proxy, goals/match

def _trend_metrics(history: list[dict[str, Any]]) -> dict[str, Any]:
    """Compare the latest 5 completed matches with the preceding 5, strictly pre-match."""
    if len(history) < RECENT_WINDOW:
        return {"status": "unavailable", "label": "indeterminate", "reason": "less_than_10_prior_matches",
                "matches_recent": min(len(history), TREND_WINDOW), "matches_previous": max(0, len(history) - TREND_WINDOW),
                "delta_goals_for": None, "delta_goals_against": None}
    recent = history[:TREND_WINDOW]
    previous = history[TREND_WINDOW:RECENT_WINDOW]
    recent_gf = sum(r["gf"] for r in recent) / len(recent)
    previous_gf = sum(r["gf"] for r in previous) / len(previous)
    recent_ga = sum(r["ga"] for r in recent) / len(recent)
    previous_ga = sum(r["ga"] for r in previous) / len(previous)
    delta_gf, delta_ga = recent_gf - previous_gf, recent_ga - previous_ga
    proxy = (delta_gf + delta_ga) / 2
    label = "up" if proxy >= TREND_THRESHOLD else "down" if proxy <= -TREND_THRESHOLD else "stable"
    return {"status": "estimated", "label": label, "matches_recent": len(recent), "matches_previous": len(previous),
            "recent_goals_for_per_match": round(recent_gf, 4), "previous_goals_for_per_match": round(previous_gf, 4),
            "recent_goals_against_per_match": round(recent_ga, 4), "previous_goals_against_per_match": round(previous_ga, 4),
            "delta_goals_for": round(delta_gf, 4), "delta_goals_against": round(delta_ga, 4),
            "trend_proxy_goals_per_match": round(proxy, 4), "threshold": TREND_THRESHOLD}


def _match_trend(home_trend: dict[str, Any], away_trend: dict[str, Any]) -> dict[str, Any]:
    if home_trend.get("status") != "estimated" or away_trend.get("status") != "estimated":
        return {"status": "unavailable", "label": "indeterminate", "reason": "team_trend_samples_insufficient"}
    # Aggregate both teams' recent scoring and conceding changes into a match-level trend proxy.
    value = (float(home_trend["trend_proxy_goals_per_match"]) + float(away_trend["trend_proxy_goals_per_match"])) / 2
    label = "up" if value >= TREND_THRESHOLD else "down" if value <= -TREND_THRESHOLD else "stable"
    return {"status": "estimated", "label": label, "trend_proxy_goals_per_match": round(value, 4),
            "threshold": TREND_THRESHOLD, "method": "average_team_recent5_vs_previous5_goal_rates"}


def _competition_baseline(rows: list[dict[str, Any]], kickoff: datetime, season: str) -> dict[str, Any]:
    prior = [row for row in rows if str(row.get("season") or "") == season
        and _dt(row.get("kickoff_utc") or row.get("date")) is not None
        and _dt(row.get("kickoff_utc") or row.get("date")) < kickoff and _valid_score(row)]
    prior.sort(key=lambda row: _dt(row.get("kickoff_utc") or row.get("date")), reverse=True)
    prior = prior[:RECENT_WINDOW]
    if not prior:
        return {"home": {"goals_for_per_match": None}, "away": {"goals_for_per_match": None}, "sample": 0}
    return {
        "home": {"goals_for_per_match": round(sum(r["home_score"] for r in prior) / len(prior), 4)},
        "away": {"goals_for_per_match": round(sum(r["away_score"] for r in prior) / len(prior), 4)},
        "sample": len(prior),
    }


def _poisson_over15(lambda_total: float) -> float:
    return max(0.0, min(1.0, 1 - math.exp(-lambda_total) * (1 + lambda_total)))


def _evaluate(expected_goals: dict[str, Any]) -> dict[str, Any]:
    if expected_goals.get("status") != "estimated":
        return {"status": "unavailable", "reason": expected_goals.get("reason", "poisson_estimate_unavailable")}
    total = float(expected_goals["lambda_home"]) + float(expected_goals["lambda_away"])
    probability = _poisson_over15(total)
    return {
        "status": "estimated",
        "probability_over_1_5": round(probability, 6),
        "probability_over_1_5_pct": round(probability * 100, 2),
        "lambda_total": round(total, 4),
    }


def _model_features(home: dict[str, Any], away: dict[str, Any], baseline: dict[str, Any]) -> dict[str, Any]:
    def team(metrics: dict[str, Any]) -> dict[str, Any]:
        n = metrics["matches_recent"]
        return {"selected_source": "recent_10" if n else "unavailable",
                "selected": {"played": n, "goals_for_per_match": metrics["goals_for_per_match"],
                             "goals_against_per_match": metrics["goals_against_per_match"]}}
    return {"home": team(home), "away": team(away),
            "competition": {"home": baseline["home"], "away": baseline["away"]}}


def _method_c_expected_goals(features: dict[str, Any]) -> dict[str, Any]:
    home_selected = features.get("home", {}).get("selected", {})
    away_selected = features.get("away", {}).get("selected", {})
    if min(int(home_selected.get("played") or 0), int(away_selected.get("played") or 0)) < MIN_SAMPLE:
        return {"status": "unavailable", "reason": "insufficient_venue_samples"}
    return predict_expected_goals(features, prior_matches=PRIOR_MATCHES)


def build_prediction_history_v2(root: Path = ROOT, now: datetime | None = None,
                                source_archive: Path = SOURCE_ARCHIVE,
                                archive_path: Path = ARCHIVE_PATH) -> dict[str, Any]:
    base = Path(root)
    current = (now or datetime.now(UTC)).astimezone(UTC)
    source_file = base / source_archive
    source = json.loads(source_file.read_text(encoding="utf-8")) if source_file.exists() else {"records": []}
    rows_by_comp: dict[str, list[dict[str, Any]]] = {}
    for folder in ("matches", "matches_future"):
        for file in (base / "data/processed" / folder).glob("*.json"):
            try:
                data = json.loads(file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(data, list):
                rows_by_comp.setdefault(file.stem, []).extend(row for row in data if isinstance(row, dict))

    output = base / archive_path
    old = json.loads(output.read_text(encoding="utf-8")) if output.exists() else {}
    indexed = {str(r.get("match_id")): r for r in old.get("records", [])
               if isinstance(r, dict) and r.get("match_id")}
    created = 0
    for target in source.get("records", []):
        key = str(target.get("match_id") or "")
        kickoff = _dt(target.get("kickoff_utc"))
        if not key or not kickoff:
            continue
        # Existing snapshots are immutable: only refresh actual result/evaluation metadata.
        if key in indexed:
            existing = indexed[key]
            existing["actual"] = target.get("actual", existing.get("actual", {"home_score": None, "away_score": None}))
            existing["evaluation_status"] = target.get("evaluation_status", existing.get("evaluation_status", "pending"))
            indexed[key] = existing
            continue
        # Never create retroactive predictions for matches whose kickoff has passed.
        if kickoff <= current:
            continue
        comp, season = str(target.get("competition") or ""), str(target.get("season") or "")
        rows = rows_by_comp.get(comp, [])
        fixture = _fixture_match(target, rows)
        unavailable = not fixture or not season or not fixture.get("home_team_id") or not fixture.get("away_team_id")
        if unavailable:
            empty = {"matches_recent": 0, "over_1_5_count": 0, "over_1_5_percentage": None,
                "goals_for_per_match": None, "goals_against_per_match": None, "recent_window": RECENT_WINDOW}
            home = away = empty.copy()
            home_trend = away_trend = {"status": "unavailable", "label": "indeterminate", "reason": "fixture_mapping_or_team_ids_unavailable"}
            match_trend = {"status": "unavailable", "label": "indeterminate", "reason": "fixture_mapping_or_team_ids_unavailable"}
            expected = {"status": "unavailable", "reason": "fixture_mapping_or_team_ids_unavailable"}
            prediction = {"status": "unavailable", "reason": expected["reason"]}
            baseline = {"home": {}, "away": {}, "sample": 0}
        else:
            home_hist = _team_history(rows, str(fixture["home_team_id"]), kickoff, season)
            away_hist = _team_history(rows, str(fixture["away_team_id"]), kickoff, season)
            home, away = _team_metrics(home_hist), _team_metrics(away_hist)
            home_trend, away_trend = _trend_metrics(home_hist), _trend_metrics(away_hist)
            match_trend = _match_trend(home_trend, away_trend)
            baseline = _competition_baseline(rows, kickoff, season)
            prematch_features = build_pre_match_features(rows)
            fixture_key = str(fixture.get("match_id") or fixture.get("provider_match_id") or "")
            fixture_features = prematch_features.get("matches", {}).get(fixture_key)
            if not isinstance(fixture_features, dict):
                expected = {"status": "unavailable", "reason": "prematch_features_unavailable"}
            else:
                expected = _method_c_expected_goals(fixture_features)
            prediction = _evaluate(expected)
        indexed[key] = {
            "match_id": key, "competition": comp, "season": season,
            "kickoff_utc": target.get("kickoff_utc"), "home_team": target.get("home_team"),
            "away_team": target.get("away_team"), "snapshot_at_utc": current.isoformat().replace("+00:00", "Z"),
            "snapshot_stage": "pre_match",
            "prediction": {"over_1_5": prediction["status"], **{k: v for k, v in prediction.items() if k != "status"}},
            "model": {"id": "method_c_venue_attack_defence_arithmetic_mean_v2", "calibration_status": "not_calibrated",
                "prior_matches": PRIOR_MATCHES, "recent_window": RECENT_WINDOW,
                "lambda_home": expected.get("lambda_home"), "lambda_away": expected.get("lambda_away"),
                "lambda_total": expected.get("total_expected_goals"),
                "probability_over_1_5_pct": prediction.get("probability_over_1_5_pct"),
                "competition_baseline_sample": baseline.get("sample", 0)},
            "trend": {"match": match_trend, "home": home_trend, "away": away_trend},
            "criteria": {"home": home, "away": away, "minimum_sample_per_team": MIN_SAMPLE,
                "recent_window": RECENT_WINDOW, "all_conditions_met": None,
                "reasons_not_selected": [prediction.get("reason")] if prediction["status"] == "unavailable" else []},
            "actual": target.get("actual", {"home_score": None, "away_score": None}),
            "evaluation_status": target.get("evaluation_status", "pending"),
            "mapping_status": "matched" if fixture else "unavailable",
        }
        created += 1
    ordered = sorted(indexed.values(), key=lambda row: str(row.get("kickoff_utc") or ""), reverse=True)
    result = {"schema_version": 2, "generated_at_utc": current.isoformat().replace("+00:00", "Z"),
        "method_id": "OVER15-METHOD-C-V2-POISSON",
        "created_this_run": created,
        "description": "V2 expérimental : lambdas Method C (moyenne arithmétique des taux attaque/défense selon le lieu), mêmes compétition/saison et données strictement pré-match. Probabilité Over 1.5 calculée par Poisson sur lambda total, sans seuil; modèle non calibré. Tendance 5 derniers vs 5 précédents conservée à titre indicatif.",
        "records": ordered}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


def main() -> None:
    result = build_prediction_history_v2()
    estimated = sum(r.get("prediction", {}).get("over_1_5") == "estimated" for r in result["records"])
    print(f"Archive V2 : {len(result['records'])} matchs, {estimated} estimations Poisson, {result.get('created_this_run', 0)} créés")


if __name__ == "__main__":
    main()
