"""Experimental V3 archive for Over 1.5 with strict frequency and team-goal filters."""
from __future__ import annotations

import json
import unicodedata
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .status import ROOT

SOURCE_ARCHIVE = Path("data/processed/prediction-history-v2.json")
ARCHIVE_PATH = Path("data/processed/prediction-history-v3.json")
THRESHOLD = 85
MIN_SAMPLE = 2
FREQUENCY_WINDOW = 10
TEAM_STATS_WINDOW = 5
GOALS_FOR_MIN = 1.5
GOALS_AGAINST_MIN = 1.0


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
        prior.append((when, gf, ga, row["home_score"] + row["away_score"] >= 2))
    prior.sort(key=lambda item: item[0], reverse=True)
    return prior


def _team_metrics(history: list[tuple[Any, int, int, bool]]) -> dict[str, Any]:
    freq_sample = history[:FREQUENCY_WINDOW]
    stats_sample = history[:TEAM_STATS_WINDOW]
    n_freq, n_stats = len(freq_sample), len(stats_sample)
    over_count = sum(1 for item in freq_sample if item[3])
    return {
        "matches_frequency": n_freq,
        "over_1_5_count": over_count,
        "over_1_5_percentage": round(100 * over_count / n_freq, 2) if n_freq else None,
        "matches_team_stats": n_stats,
        "goals_for_per_match": round(sum(item[1] for item in stats_sample) / n_stats, 2) if n_stats else None,
        "goals_against_per_match": round(sum(item[2] for item in stats_sample) / n_stats, 2) if n_stats else None,
        "frequency_window": FREQUENCY_WINDOW,
        "team_stats_window": TEAM_STATS_WINDOW,
    }


def _evaluate(home: dict[str, Any], away: dict[str, Any]) -> tuple[str, list[str]]:
    reasons = []
    for side, metrics in (("home", home), ("away", away)):
        if metrics["matches_frequency"] < MIN_SAMPLE or metrics["matches_team_stats"] < MIN_SAMPLE:
            reasons.append(f"{side}_insufficient_sample")
        if metrics["over_1_5_percentage"] is None or metrics["over_1_5_percentage"] < THRESHOLD:
            reasons.append(f"{side}_over_1_5_below_85")
        if metrics["goals_for_per_match"] is None or metrics["goals_for_per_match"] <= GOALS_FOR_MIN:
            reasons.append(f"{side}_goals_for_not_above_1_5")
        if metrics["goals_against_per_match"] is None or metrics["goals_against_per_match"] <= GOALS_AGAINST_MIN:
            reasons.append(f"{side}_goals_against_not_above_1")
    return ("yes" if not reasons else "no"), reasons


def build_prediction_history_v3(root: Path = ROOT, now: datetime | None = None,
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
        if not key or key in indexed or not kickoff or kickoff <= current:
            continue
        comp, season = str(target.get("competition") or ""), str(target.get("season") or "")
        rows = rows_by_comp.get(comp, [])
        fixture = _fixture_match(target, rows)
        unavailable = not fixture or not season or not fixture.get("home_team_id") or not fixture.get("away_team_id")
        if unavailable:
            empty = {"matches_frequency": 0, "over_1_5_count": 0, "over_1_5_percentage": None,
                "matches_team_stats": 0, "goals_for_per_match": None, "goals_against_per_match": None,
                "frequency_window": FREQUENCY_WINDOW, "team_stats_window": TEAM_STATS_WINDOW}
            home = away = empty.copy()
            status, reasons = "unavailable", ["fixture_mapping_or_team_ids_unavailable"]
        else:
            home = _team_metrics(_team_history(rows, str(fixture["home_team_id"]), kickoff, season))
            away = _team_metrics(_team_history(rows, str(fixture["away_team_id"]), kickoff, season))
            status, reasons = _evaluate(home, away)
        indexed[key] = {
            "match_id": key, "competition": comp, "season": season,
            "kickoff_utc": target.get("kickoff_utc"), "home_team": target.get("home_team"),
            "away_team": target.get("away_team"), "snapshot_at_utc": current.isoformat().replace("+00:00", "Z"),
            "snapshot_stage": "pre_match", "prediction": {"over_1_5": status},
            "criteria": {"threshold_frequency_pct": THRESHOLD, "frequency_window": FREQUENCY_WINDOW,
                "team_stats_window": TEAM_STATS_WINDOW, "minimum_sample_per_team": MIN_SAMPLE,
                "home": home, "away": away, "all_conditions_met": status == "yes",
                "reasons_not_selected": reasons},
            "actual": target.get("actual", {"home_score": None, "away_score": None}),
            "evaluation_status": target.get("evaluation_status", "pending"),
            "mapping_status": "matched" if fixture else "unavailable",
        }
        created += 1
    ordered = sorted(indexed.values(), key=lambda row: str(row.get("kickoff_utc") or ""), reverse=True)
    result = {"schema_version": 1, "generated_at_utc": current.isoformat().replace("+00:00", "Z"),
        "method_id": "OVER15-EXPERIMENT-V3", "created_this_run": created,
        "description": "V3 pré-match : fréquence Over 1.5 >= 85 % pour chaque équipe sur les 10 derniers matchs (minimum 2), buts marqués/match > 1.5 et buts encaissés/match > 1.0 pour chaque équipe sur les 5 derniers matchs de même compétition et saison. Toutes les conditions sont obligatoires. Données pré-match uniquement.",
        "records": ordered}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


def main() -> None:
    result = build_prediction_history_v3()
    selected = sum(r.get("prediction", {}).get("over_1_5") == "yes" for r in result["records"])
    print(f"Archive V3 : {len(result['records'])} matchs, {selected} sélections +1.5, {result.get('created_this_run', 0)} créés")


if __name__ == "__main__":
    main()
