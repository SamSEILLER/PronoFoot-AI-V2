"""Reconstruction rétroactive de l'archive expérimentale V2, indépendante de V1."""
from __future__ import annotations

import json
import unicodedata
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .status import ROOT

SOURCE_ARCHIVE = Path("data/processed/prediction-history.json")
ARCHIVE_PATH = Path("data/processed/prediction-history-v2.json")
MIN_SAMPLE = 2
THRESHOLD_V2 = 80
MARKETS = {
    "over_1_5": lambda h, a: h + a >= 2,
    "over_2_5": lambda h, a: h + a >= 3,
    "btts": lambda h, a: h >= 1 and a >= 1,
}


def _dt(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        d = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return d if d.tzinfo else None
    except ValueError:
        return None


def _norm(value: Any) -> str:
    value = unicodedata.normalize("NFD", str(value or ""))
    value = "".join(ch for ch in value if unicodedata.category(ch) != "Mn")
    return " ".join("".join(ch.lower() if ch.isalnum() else " " for ch in value).split())


def _target_match(record: dict[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    kickoff = _dt(record.get("kickoff_utc"))
    if kickoff is None:
        return None
    home, away = _norm(record.get("home_team")), _norm(record.get("away_team"))
    candidates = [r for r in rows if _norm(r.get("home_team")) == home
                 and _norm(r.get("away_team")) == away
                 and _dt(r.get("kickoff_utc") or r.get("date")) is not None
                 and _dt(r.get("kickoff_utc") or r.get("date")).date() == kickoff.date()]
    return candidates[0] if len(candidates) == 1 else None


def _rate(rows: list[dict[str, Any]], team_id: str, kickoff: datetime,
           season: str, predicate: Any) -> dict[str, Any]:
    prior = []
    for row in rows:
        when = _dt(row.get("kickoff_utc") or row.get("date"))
        if when is None or when >= kickoff or str(row.get("season") or "") != season:
            continue
        if team_id not in (str(row.get("home_team_id") or ""), str(row.get("away_team_id") or "")):
            continue
        hs, aws = row.get("home_score"), row.get("away_score")
        if isinstance(hs, int) and not isinstance(hs, bool) and hs >= 0 and isinstance(aws, int) and not isinstance(aws, bool) and aws >= 0:
            prior.append((when, predicate(hs, aws)))
    prior.sort(key=lambda item: item[0], reverse=True)
    sample = prior[:10]
    n = len(sample)
    hits = sum(1 for _, hit in sample if hit)
    return {"matches": n, "count": hits, "percentage": round(hits * 100 / n) if n else None}


def _status(home: dict[str, Any], away: dict[str, Any]) -> str:
    if min(int(home.get("matches") or 0), int(away.get("matches") or 0)) < MIN_SAMPLE or home.get("percentage") is None or away.get("percentage") is None:
        return "unavailable"
    return "yes" if home["percentage"] >= THRESHOLD_V2 and away["percentage"] >= THRESHOLD_V2 else "no"


def build_prediction_history_v2(root: Path = ROOT, now: datetime | None = None,
                                source_archive: Path = SOURCE_ARCHIVE,
                                archive_path: Path = ARCHIVE_PATH) -> dict[str, Any]:
    base = Path(root)
    current = (now or datetime.now(UTC)).astimezone(UTC)
    source_path = base / source_archive
    source = json.loads(source_path.read_text(encoding="utf-8")) if source_path.exists() else {"records": []}
    rows_by_comp: dict[str, list[dict[str, Any]]] = {}
    for folder in ("matches", "matches_future"):
        for file in (base / "data/processed" / folder).glob("*.json"):
            try:
                data = json.loads(file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(data, list):
                rows_by_comp.setdefault(file.stem, []).extend(r for r in data if isinstance(r, dict))

    output_path = base / archive_path
    old = {}
    if output_path.exists():
        raw_archive = output_path.read_text(encoding="utf-8")
        try:
            old = json.loads(raw_archive)
        except json.JSONDecodeError:
            # Older versions appended a literal backslash+n after the JSON object.
            cleaned_archive = raw_archive.rstrip()
            legacy_suffix = chr(92) + "n"
            if cleaned_archive.endswith(legacy_suffix):
                cleaned_archive = cleaned_archive[:-len(legacy_suffix)].rstrip()
                old = json.loads(cleaned_archive)
            else:
                raise
    indexed = {str(r.get("match_id")): r for r in old.get("records", []) if isinstance(r, dict) and r.get("match_id")}
    created = 0
    for target in source.get("records", []):
        key = str(target.get("match_id") or "")
        if not key or key in indexed:
            continue
        comp, season = str(target.get("competition") or ""), str(target.get("season") or "")
        kickoff = _dt(target.get("kickoff_utc"))
        rows = rows_by_comp.get(comp, [])
        matched = _target_match(target, rows)
        prediction: dict[str, Any] = {}
        reason = None
        if not matched or not kickoff or not season or not matched.get("home_team_id") or not matched.get("away_team_id"):
            reason = "fixture_match_not_reliably_mapped"
            for name in MARKETS:
                prediction[name] = {"status": "unavailable", "threshold": THRESHOLD_V2,
                    "reason": reason, "home_frequency": {"matches": 0, "count": 0, "percentage": None},
                    "away_frequency": {"matches": 0, "count": 0, "percentage": None}}
        else:
            for name, predicate in MARKETS.items():
                home = _rate(rows, str(matched["home_team_id"]), kickoff, season, predicate)
                away = _rate(rows, str(matched["away_team_id"]), kickoff, season, predicate)
                prediction[name] = {"status": _status(home, away), "threshold": THRESHOLD_V2,
                    "home_frequency": home, "away_frequency": away}
        indexed[key] = {
            "match_id": key, "competition": comp, "season": season,
            "kickoff_utc": target.get("kickoff_utc"), "home_team": target.get("home_team"),
            "away_team": target.get("away_team"), "snapshot_at_utc": current.isoformat().replace("+00:00", "Z"),
            "snapshot_stage": "retroactive", "prediction": prediction,
            "actual": target.get("actual", {"home_score": None, "away_score": None}),
            "evaluation_status": target.get("evaluation_status", "pending"),
            "mapping_status": "matched" if matched else "unavailable",
        }
        created += 1

    ordered = sorted(indexed.values(), key=lambda r: str(r.get("kickoff_utc") or ""), reverse=True)
    result = {"schema_version": 1, "generated_at_utc": current.isoformat().replace("+00:00", "Z"),
        "description": "Reconstruction rétroactive V2 : fréquences des 10 derniers matchs de même compétition et saison, pré-match uniquement. OUI si les deux équipes atteignent 80 %, NON sinon; minimum 2 matchs valides par équipe. Correspondance fixture stricte équipes normalisées + date; ambigu ou absent = INDISPONIBLE. Archive indépendante de V1.",
        "records": ordered, "created_this_run": created}
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


def main() -> None:
    result = build_prediction_history_v2()
    matched = sum(r.get("mapping_status") == "matched" for r in result["records"])
    print(f"Historique V2 : {len(result['records'])} matchs, {matched} correspondances fiables, {len(result['records'])-matched} indisponibles; {result.get('created_this_run',0)} créés")


if __name__ == "__main__":
    main()
