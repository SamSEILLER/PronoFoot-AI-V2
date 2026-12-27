"""Moteur spécialisé O15 V1 — fréquences historiques pré-match, sans Poisson."""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pronofoot.status import ROOT

FINISHED_STATUSES = {"finished", "ft", "full_time", "full-time", "fulltime", "ended", "completed"}
DEFAULT_CONFIG = {
    "schema_version": 2,
    "engine": "O15 V1",
    "market": "over_1_5",
    "model": "historical_same_competition_season_venue_frequency_v1",
    "selection": {"minimum_frequency_pct": 70.0, "no_threshold_pct": 50.0, "minimum_matches_per_team": 2},
}


def _parse_utc(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            return None
        return parsed.astimezone(UTC)
    except ValueError:
        return None


def _valid_score(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _read_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        return default


def _selection_config(config: dict[str, Any]) -> tuple[float, float, int]:
    selection = config.get("selection")
    if not isinstance(selection, dict):
        selection = {}
    threshold = selection.get("minimum_frequency_pct", 70)
    no_threshold = selection.get("no_threshold_pct", 50)
    minimum = selection.get("minimum_matches_per_team", 2)
    if isinstance(threshold, bool) or not isinstance(threshold, (int, float)) or not 0 <= threshold <= 100:
        raise ValueError("selection.minimum_frequency_pct doit être compris entre 0 et 100.")
    if isinstance(no_threshold, bool) or not isinstance(no_threshold, (int, float)) or not 0 <= no_threshold < threshold:
        raise ValueError("selection.no_threshold_pct doit être compris entre 0 et le seuil OUI (exclu).")
    if isinstance(minimum, bool) or not isinstance(minimum, int) or minimum < 1:
        raise ValueError("selection.minimum_matches_per_team doit être un entier positif.")
    return float(threshold), float(no_threshold), minimum


def _load_historical_matches(matches_root: Path) -> tuple[list[dict[str, Any]], dict[str, int]]:
    rows: list[dict[str, Any]] = []
    quality = {"files_read": 0, "records_scanned": 0, "finished_valid_matches": 0,
               "invalid_or_unfinished": 0, "duplicates": 0, "files_missing": 0}
    seen: set[str] = set()
    if not matches_root.exists():
        quality["files_missing"] = 1
        return rows, quality
    for path in sorted(matches_root.glob("*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, ValueError):
            quality["files_missing"] += 1
            continue
        quality["files_read"] += 1
        if not isinstance(payload, list):
            quality["invalid_or_unfinished"] += 1
            continue
        for match in payload:
            quality["records_scanned"] += 1
            if not isinstance(match, dict):
                quality["invalid_or_unfinished"] += 1
                continue
            kickoff = _parse_utc(match.get("kickoff_utc"))
            valid = (
                str(match.get("status", "")).strip().lower() in FINISHED_STATUSES
                and kickoff is not None
                and isinstance(match.get("competition_slug"), str)
                and isinstance(match.get("season"), str)
                and bool(match.get("home_team_id")) and bool(match.get("away_team_id"))
                and _valid_score(match.get("home_score")) and _valid_score(match.get("away_score"))
            )
            if not valid:
                quality["invalid_or_unfinished"] += 1
                continue
            identity = str(match.get("match_id") or match.get("provider_match_id") or "")
            if not identity:
                identity = "|".join((str(match.get("competition_slug")), str(match.get("season")),
                                     kickoff.isoformat(), str(match.get("home_team_id")),
                                     str(match.get("away_team_id"))))
            if identity in seen:
                quality["duplicates"] += 1
                continue
            seen.add(identity)
            rows.append(match)
            quality["finished_valid_matches"] += 1
    return rows, quality



def _load_future_fixtures(future_root: Path, now: datetime | None = None) -> tuple[dict[str, Any], dict[str, int]]:
    """Load upcoming fixtures from the independent PitchAPI matches_future partitions."""
    current = (now or datetime.now(UTC)).astimezone(UTC)
    matches: dict[str, Any] = {}
    quality = {"files_read": 0, "records_scanned": 0, "fixtures_loaded": 0,
               "invalid_fixtures": 0, "finished_or_past": 0, "duplicates": 0,
               "files_missing": 0}
    if not future_root.exists():
        quality["files_missing"] = 1
        return {"matches": matches}, quality
    for path in sorted(future_root.glob("*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, ValueError):
            quality["files_missing"] += 1
            continue
        quality["files_read"] += 1
        if not isinstance(payload, list):
            quality["invalid_fixtures"] += 1
            continue
        for fixture in payload:
            quality["records_scanned"] += 1
            if not isinstance(fixture, dict):
                quality["invalid_fixtures"] += 1
                continue
            kickoff = _parse_utc(fixture.get("kickoff_utc"))
            match_id = str(fixture.get("match_id") or fixture.get("provider_match_id") or "").strip()
            valid = (
                bool(match_id) and kickoff is not None and kickoff > current
                and isinstance(fixture.get("competition_slug"), str)
                and isinstance(fixture.get("season"), str)
                and bool(fixture.get("home_team_id")) and bool(fixture.get("away_team_id"))
                and bool(fixture.get("home_team")) and bool(fixture.get("away_team"))
            )
            if not valid:
                if kickoff is not None and kickoff <= current:
                    quality["finished_or_past"] += 1
                else:
                    quality["invalid_fixtures"] += 1
                continue
            if match_id in matches:
                quality["duplicates"] += 1
                continue
            matches[match_id] = fixture
            quality["fixtures_loaded"] += 1
    return {"matches": matches}, quality

def _side_frequency(
    history: list[dict[str, Any]], competition: str, season: str, team_id: str,
    venue: str, cutoff: datetime,
) -> dict[str, Any]:
    eligible: list[tuple[datetime, dict[str, Any]]] = []
    for row in history:
        if row.get("competition_slug") != competition or row.get("season") != season:
            continue
        kickoff = _parse_utc(row.get("kickoff_utc"))
        if kickoff is None or kickoff >= cutoff:
            continue
        relevant = (
            str(row.get("home_team_id")) == team_id if venue == "home"
            else str(row.get("away_team_id")) == team_id
        )
        if relevant:
            eligible.append((kickoff, row))
    # Les dix rencontres admissibles les plus récentes dans le bon contexte uniquement.
    eligible.sort(key=lambda item: item[0], reverse=True)
    selected = [row for _, row in eligible[:10]]
    played = len(selected)
    over = sum(
        1 for row in selected
        if int(row["home_score"]) + int(row["away_score"]) >= 2
    )
    return {
        "venue": venue, "over_1_5_count": over, "matches_count": played,
        "sample_limit": 10,
        "frequency_pct": round(over * 100 / played, 2) if played else None,
    }


def build_o15_predictions(
    goal_predictions: dict[str, Any], history_matches: list[dict[str, Any]],
    config: dict[str, Any] | None = None, now: datetime | None = None,
) -> dict[str, Any]:
    """Build frequency-based O15 candidates using only earlier matches in same competition/season."""
    settings = config if isinstance(config, dict) else DEFAULT_CONFIG
    threshold, no_threshold, minimum = _selection_config(settings)
    source_matches = goal_predictions.get("matches", {})
    if not isinstance(source_matches, dict):
        source_matches = {}
    output: dict[str, dict[str, Any]] = {}
    quality = {"fixtures_received": len(source_matches), "fixtures_evaluated": 0,
               "selection_candidates": 0, "below_threshold": 0,
               "selection_no_verdicts": 0, "selection_neutral_verdicts": 0,
               "insufficient_history": 0, "invalid_fixtures": 0}
    for match_id, fixture in source_matches.items():
        if not isinstance(fixture, dict):
            quality["invalid_fixtures"] += 1
            continue
        kickoff = _parse_utc(fixture.get("kickoff_utc"))
        competition, season = fixture.get("competition_slug"), fixture.get("season")
        home_id, away_id = fixture.get("home_team_id"), fixture.get("away_team_id")
        if not (kickoff and isinstance(competition, str) and isinstance(season, str)
                and home_id and away_id):
            quality["invalid_fixtures"] += 1
            continue
        home = _side_frequency(history_matches, competition, season, str(home_id), "home", kickoff)
        away = _side_frequency(history_matches, competition, season, str(away_id), "away", kickoff)
        if home["frequency_pct"] is None or away["frequency_pct"] is None:
            combined = None
        else:
            combined = round((home["frequency_pct"] + away["frequency_pct"]) / 2, 2)
        home_pct, away_pct = home["frequency_pct"], away["frequency_pct"]
        if min(home["matches_count"], away["matches_count"]) < minimum or combined is None:
            status = "insufficient_history"
            reason = "Historique domicile ou extérieur insuffisant dans cette compétition et cette saison."
            selection_rule = "insufficient_history"
            quality["insufficient_history"] += 1
        elif combined >= threshold:
            status = "candidate"
            reason = f"La moyenne des deux fréquences historiques atteint le seuil OUI de {threshold:g} %."
            selection_rule = "combined_mean_gte_threshold"
            quality["selection_candidates"] += 1
        elif combined < no_threshold:
            status = "below_threshold"
            reason = f"La moyenne des deux fréquences historiques est strictement inférieure au seuil NON de {no_threshold:g} %."
            selection_rule = "combined_mean_lt_no_threshold"
            quality["below_threshold"] += 1
            quality["selection_no_verdicts"] += 1
        else:
            status = "below_threshold"
            reason = f"La moyenne est comprise entre {no_threshold:g} % inclus et {threshold:g} % exclu : NEUTRE."
            selection_rule = "combined_mean_between_thresholds_neutral"
            quality["below_threshold"] += 1
            quality["selection_neutral_verdicts"] += 1
        selection_verdict = None
        if status != "insufficient_history":
            selection_verdict = "yes" if combined >= threshold else "no" if combined < no_threshold else "neutral"
        quality["fixtures_evaluated"] += 1
        output[str(match_id)] = {
            "match_id": str(fixture.get("match_id") or match_id),
            "competition_slug": competition, "season": season,
            "kickoff_utc": fixture.get("kickoff_utc"),
            "home_team": fixture.get("home_team"), "away_team": fixture.get("away_team"),
            "market": "over_1_5",
            "historical_frequency": {"home_team_home": home, "away_team_away": away,
                                     "combined_mean_pct": combined},
            "selection_threshold_pct": threshold, "selection_no_threshold_pct": no_threshold,
            "minimum_matches_per_side": minimum,
            "selection_status": status, "selection_verdict": selection_verdict, "selection_reason": reason,
            "selection_rule": selection_rule,
            "metric_type": "historical_frequency_not_prediction_probability",
            "calibration_status": "not_applicable_no_probability_model",
            "history_cutoff_exclusive_utc": fixture.get("kickoff_utc"),
            "history_scope": "same_competition_same_season_venue_last_10_strictly_before_kickoff",
        }
    current = (now or datetime.now(UTC)).astimezone(UTC)
    return {
        "schema_version": 2, "engine": "O15 V1",
        "model": "historical_same_competition_season_venue_frequency_v1",
        "market": "over_1_5",
        "generated_at_utc": current.isoformat().replace("+00:00", "Z"),
        "source": "data/processed/matches/*.json + data/processed/matches_future/*.json",
        "selection_parameters": {
            "minimum_frequency_pct": threshold,
            "no_threshold_pct": no_threshold,
            "minimum_matches_per_team": minimum,
            "maximum_matches_per_team": 10,
            "aggregation": "simple_mean_home_venue_and_away_venue_frequencies",
            "standard_rule": "combined_mean_gte_threshold",
            "no_rule": "combined_mean_strictly_lt_no_threshold",
            "neutral_rule": "combined_mean_gte_no_threshold_and_lt_threshold",
        },
        "metric_type": "historical_frequency_not_prediction_probability",
        "matches": output, "quality": quality,
    }


def write_o15_predictions(root: Path = ROOT, now: datetime | None = None) -> dict[str, Any]:
    base = Path(root)
    fixtures, fixture_quality = _load_future_fixtures(base / "data/processed/matches_future", now)
    config = _read_json(base / "config/o15-v1.json", DEFAULT_CONFIG)
    history, history_quality = _load_historical_matches(base / "data/processed/matches")
    payload = build_o15_predictions(fixtures, history, config, now)
    payload["history_quality"] = history_quality
    payload["fixture_quality"] = fixture_quality
    output = base / "data/processed/o15-v1-predictions.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return payload


def main() -> None:
    payload = write_o15_predictions()
    q = payload["quality"]
    print(f"O15 V1 : {q['selection_candidates']} candidats, {q['fixtures_evaluated']} matchs évalués, "
          f"{q['insufficient_history']} historiques insuffisants. Fréquences historiques, sans Poisson.")


if __name__ == "__main__":
    main()
