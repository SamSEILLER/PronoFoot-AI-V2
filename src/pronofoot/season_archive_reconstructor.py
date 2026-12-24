"""Reconstruction deterministe des predictions sur la saison courante.

Les snapshots existants ne sont pas utilises comme entrees. Chaque moteur est
recalcule a partir des seuls resultats termines strictement anterieurs au coup
d'envoi, dans la meme competition et la meme saison.
"""
from __future__ import annotations

import json
import math
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pronofoot.btts_v2 import btts_probability
from pronofoot.corrected_lambdas import calculate_corrected_lambdas
from pronofoot.lambda_reference import FINISHED_STATUSES, calculate_base_lambdas
from pronofoot.one_x_two_v1 import calculate_probabilities, pair_key
from pronofoot.opponent_strength import calculate_opponent_strength
from pronofoot.over_1_5_v1 import _side_frequency as o15_frequency
from pronofoot.over_1_5_v2 import over_1_5_probability
from pronofoot.over_2_5_v1 import _side_frequency as o25_frequency
from pronofoot.over_2_5_v2 import over_2_5_probability
from pronofoot.rest_adjustment import apply_rest_adjustment
from pronofoot.status import ROOT

OUTPUT = Path("data/processed/season-reconstructed-archive.json")
MANIFEST = Path("data/processed/season-reconstructed-archive-manifest.json")
REPORT = Path("data/processed/season-reconstructed-archive-report.json")
FINISHED = set(FINISHED_STATUSES) | {"played", "after_extra_time", "after_penalties"}
MARKETS = ("o15", "o25", "btts")
SEASON_OVERRIDES = {"us-mls": "2026", "jp-j1-league": "2026"}


def _dt(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return result.astimezone(UTC) if result.tzinfo else None
    except ValueError:
        return None


def _valid_score(row: dict[str, Any]) -> bool:
    return all(isinstance(row.get(k), int) and not isinstance(row.get(k), bool)
               and row[k] >= 0 for k in ("home_score", "away_score"))


def _identity(row: dict[str, Any]) -> str:
    return str(row.get("match_id") or row.get("provider_match_id") or "").strip()


def _load_rows(root: Path, slug: str) -> list[dict[str, Any]]:
    path = root / "data/processed/matches" / f"{slug}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    result = []
    for source in data:
        if not isinstance(source, dict):
            continue
        row = dict(source)
        row["competition_slug"] = str(row.get("competition_slug") or slug)
        result.append(row)
    return result


def _history_before(rows: list[dict[str, Any]], fixture: dict[str, Any]) -> list[dict[str, Any]]:
    cutoff = _dt(fixture.get("kickoff_utc"))
    if cutoff is None:
        return []
    season, comp = str(fixture.get("season") or ""), fixture.get("competition_slug")
    return [r for r in rows if r.get("competition_slug") == comp
            and str(r.get("season") or "") == season
            and str(r.get("status") or "").strip().lower() in FINISHED
            and _valid_score(r) and _dt(r.get("kickoff_utc")) is not None
            and _dt(r.get("kickoff_utc")) < cutoff]


def _v1_market(history: list[dict[str, Any]], fixture: dict[str, Any], market: str,
               config: dict[str, Any]) -> dict[str, Any]:
    cutoff = _dt(fixture.get("kickoff_utc"))
    if cutoff is None:
        return {"status": "unavailable", "reason": "invalid_kickoff"}
    function = o15_frequency if market == "o15" else o25_frequency
    if market == "btts":
        def frequency(team_id: str, venue: str) -> dict[str, Any]:
            eligible = [r for r in history
                        if r.get("competition_slug") == fixture["competition_slug"]
                        and str(r.get("season") or "") == str(fixture["season"])
                        and _dt(r.get("kickoff_utc")) is not None
                        and _dt(r.get("kickoff_utc")) < cutoff
                        and (str(r.get("home_team_id")) == team_id if venue == "home"
                             else str(r.get("away_team_id")) == team_id)]
            eligible.sort(key=lambda r: _dt(r["kickoff_utc"]), reverse=True)
            selected = eligible[:10]
            score_key = "home_score" if venue == "home" else "away_score"
            yes = sum(1 for r in selected if int(r[score_key]) > 0)
            n = len(selected)
            return {"matches_count": n, "frequency_pct": round(100 * yes / n, 2) if n else None,
                    "btts_count": yes, "venue": venue, "sample_limit": 10}
        home = frequency(str(fixture["home_team_id"]), "home")
        away = frequency(str(fixture["away_team_id"]), "away")
    else:
        home = function(history, fixture["competition_slug"], str(fixture["season"]),
                        str(fixture["home_team_id"]), "home", cutoff)
        away = function(history, fixture["competition_slug"], str(fixture["season"]),
                        str(fixture["away_team_id"]), "away", cutoff)
    selection = config.get("selection", {}) if isinstance(config, dict) else {}
    threshold = float(selection.get("minimum_frequency_pct", 75))
    no_threshold = float(selection.get("no_threshold_pct", 50))
    minimum = int(selection.get("minimum_matches_per_team", 2))
    if home["matches_count"] < minimum or away["matches_count"] < minimum:
        return {"status": "unavailable", "reason": "insufficient_team_venue_history",
                "samples": {"home": home["matches_count"], "away": away["matches_count"]}}
    probability = (float(home["frequency_pct"]) + float(away["frequency_pct"])) / 2
    return {"status": "available", "probability_yes": round(probability, 2),
            "probability_no": round(100-probability, 2),
            "selection": "OUI" if probability >= threshold else "NON" if probability < no_threshold else "NEUTRE",
            "threshold_pct": threshold, "samples": {"home": home, "away": away},
            "metric_type": "historical_frequency_not_calibrated_probability"}


def _poisson_markets(lambdas: dict[str, Any]) -> dict[str, dict[str, Any]]:
    if lambdas.get("status") != "estimated":
        return {m: {"status": "unavailable", "reason": lambdas.get("reason", "lambda_unavailable")} for m in MARKETS}
    lh, la = float(lambdas["lambda_home"]), float(lambdas["lambda_away"])
    functions = {"o15": over_1_5_probability, "o25": over_2_5_probability, "btts": btts_probability}
    result = {}
    for market, function in functions.items():
        p = round(function(lh, la) * 100, 2)
        threshold = 70.0 if market == "o25" else 65.0
        result[market] = {"status": "available", "probability_yes": p,
                          "probability_no": round(100-p, 2), "threshold_pct": threshold,
                          "selection": "OUI" if p >= threshold else "NON" if p < 40 else "NEUTRE",
                          "calibration_status": "not_calibrated"}
    return result


def _h2h(history: list[dict[str, Any]], fixture: dict[str, Any]) -> dict[str, Any]:
    home_id, away_id = str(fixture.get("home_team_id")), str(fixture.get("away_team_id"))
    home_name, away_name = str(fixture.get("home_team") or home_id), str(fixture.get("away_team") or away_id)
    pair = []
    for row in history:
        same = (str(row.get("home_team_id")) == home_id and str(row.get("away_team_id")) == away_id)
        reverse = (str(row.get("home_team_id")) == away_id and str(row.get("away_team_id")) == home_id)
        if same or reverse:
            pair.append({"date": row["kickoff_utc"], "home": row.get("home_team") or row.get("home_team_id"),
                         "away": row.get("away_team") or row.get("away_team_id"),
                         "score_home": row["home_score"], "score_away": row["away_score"]})
    pair.sort(key=lambda x: _dt(x["date"]), reverse=True)
    return calculate_probabilities(pair[:5], home_name, away_name)


def _season_for(slug: str, rows: list[dict[str, Any]]) -> str | None:
    if slug in SEASON_OVERRIDES:
        return SEASON_OVERRIDES[slug]
    seasons = {str(r.get("season") or "").strip() for r in rows if str(r.get("season") or "").strip()}
    if not seasons:
        return None
    def key(value: str) -> tuple[int, str]:
        digits = "".join(c for c in value if c.isdigit())
        return (int(digits[:4]) if len(digits) >= 4 else 0, value)
    return max(seasons, key=key)


def reconstruct(root: Path = ROOT, generated_at: datetime | None = None,
                competitions: list[dict[str, Any]] | None = None) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    root = Path(root)
    now = (generated_at or datetime.now(UTC)).astimezone(UTC)
    if competitions is None:
        config = json.loads((root / "config/competitions.json").read_text(encoding="utf-8"))
        competitions = config.get("competitions", [])
    matches: dict[str, Any] = {}
    report_competitions = []
    duplicates = 0
    seen: set[str] = set()
    v1_configs = {}
    for market, filename in (("o15", "o15-v1.json"), ("o25", "o25-v1.json"), ("btts", "btts-v1.json")):
        try:
            v1_configs[market] = json.loads((root / "config" / filename).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            v1_configs[market] = {"selection": {"minimum_frequency_pct": 75, "no_threshold_pct": 50, "minimum_matches_per_team": 2}}
    for item in competitions:
        slug = str(item.get("slug") or "")
        if not slug:
            continue
        all_rows = _load_rows(root, slug)
        season = _season_for(slug, all_rows)
        if not season:
            report_competitions.append({"slug": slug, "status": "no_season_data", "matches": 0})
            continue
        selected = [r for r in all_rows if str(r.get("season") or "") == season
                    and str(r.get("status") or "").strip().lower() in FINISHED
                    and _valid_score(r) and _dt(r.get("kickoff_utc")) is not None
                    and _dt(r.get("kickoff_utc")) <= now and _identity(r)]
        selected.sort(key=lambda r: (_dt(r["kickoff_utc"]), _identity(r)))
        season_count = 0
        for fixture in selected:
            match_id = _identity(fixture)
            if match_id in seen:
                duplicates += 1
                continue
            seen.add(match_id)
            history = _history_before(all_rows, fixture)
            h2h_history = []
            cutoff = _dt(fixture.get("kickoff_utc"))
            for other_item in competitions:
                other_slug = str(other_item.get("slug") or "")
                other_rows = _load_rows(root, other_slug) if other_slug != slug else all_rows
                h2h_history.extend(r for r in other_rows
                                   if str(r.get("season") or "") == season
                                   and str(r.get("status") or "").strip().lower() in FINISHED
                                   and _valid_score(r) and _dt(r.get("kickoff_utc")) is not None
                                   and _dt(r.get("kickoff_utc")) < cutoff)
            base = calculate_base_lambdas(history, fixture)
            strength = calculate_opponent_strength(history, fixture)
            corrected = calculate_corrected_lambdas(base, strength)
            base_markets = _poisson_markets(base)
            conf_markets = {}
            for market, result in base_markets.items():
                if result.get("status") == "available":
                    # Repos uniquement : aucune lecture du dossier météo.
                    conf_markets[market] = apply_rest_adjustment(result, history, fixture)
                else:
                    conf_markets[market] = result
            corrected_markets = _poisson_markets(corrected)
            v1 = {m: _v1_market(history, fixture, m, v1_configs[m]) for m in ("o15", "o25", "btts")}
            # V3.1 is the dedicated O2.5 output using corrected lambdas and 70% OUI threshold.
            v31 = corrected_markets["o25"]
            v31 = dict(v31, engine="v3_1", threshold_pct=70.0,
                       selection="OUI" if v31.get("status") == "available" and v31["probability_yes"] >= 70 else "NEUTRE")
            record = {
                "match_id": match_id, "competition_slug": slug, "season": season,
                "kickoff_utc": fixture["kickoff_utc"], "home_team_id": fixture["home_team_id"],
                "away_team_id": fixture["away_team_id"], "home_team": fixture.get("home_team"),
                "away_team": fixture.get("away_team"), "actual_score": {
                    "home": fixture["home_score"], "away": fixture["away_score"]},
                "reconstruction": {"status": "reconstructed", "generated_at_utc": now.isoformat(),
                                   "source": "processed_match_history", "strict_pre_kickoff": True},
                "engines": {
                    "v1_frequency": v1,
                    "v2_hist": {"lambdas": base, "markets": base_markets},
                    "v2_conf_rest_only": {"markets": conf_markets},
                    "v3_hist": {"lambdas": corrected, "opponent_strength": strength,
                                "markets": corrected_markets},
                    "v3_1_o25": {"lambdas": corrected, "market": v31},
                    "one_x_two_v1_h2h": _h2h(h2h_history, fixture),
                },
            }
            matches[match_id] = record
            season_count += 1
        report_competitions.append({"slug": slug, "season": season, "status": "complete",
                                    "finished_matches": season_count})
    # Audit every prediction cutoff and global identity.
    unavailable = {}
    for engine in ("v1_frequency", "v2_hist", "v2_conf_rest_only", "v3_hist", "v3_1_o25", "one_x_two_v1_h2h"):
        unavailable[engine] = sum(
            1 for row in matches.values()
            if (row["engines"][engine].get("status") == "unavailable"
                or row["engines"][engine].get("lambdas", {}).get("status") == "unavailable"
                or row["engines"][engine].get("markets", {}).get("o15", {}).get("status") == "unavailable")
        )
    payload = {"schema_version": 1, "archive_type": "single_season_reconstruction",
               "generated_at_utc": now.isoformat(), "season_scope": "latest_season_per_competition",
               "records": matches}
    manifest = {"schema_version": 1, "archive": str(OUTPUT), "generated_at_utc": now.isoformat(),
                "reconstruction": "all_predictions_recomputed_from_strictly_pre_kickoff_same_season_data",
                "engines": ["v1_frequency", "v2_hist", "v2_conf_rest_only", "v3_hist", "v3_1_o25", "one_x_two_v1_h2h"],
                "weather_used": False, "original_archives_modified": False,
                "record_count": len(matches), "duplicates_skipped": duplicates}
    report = {"status": "complete", "generated_at_utc": now.isoformat(),
              "competitions": report_competitions, "matches": len(matches),
              "duplicates_skipped": duplicates, "unavailable_by_engine": unavailable,
              "limitations": ["V1 BTTS suit la définition configurée : fréquence de buts marqués par chaque équipe selon son lieu, et non les deux équipes marquent.",
                              "1X2 H2H exige deux confrontations antérieures dans la même saison, toutes compétitions configurées confondues.",
                              "V2 Conf. utilise le repos uniquement; aucune donnée météo n'est lue."]}
    return payload, manifest, report


def write_archive(root: Path = ROOT, generated_at: datetime | None = None) -> dict[str, Any]:
    root = Path(root)
    payload, manifest, report = reconstruct(root, generated_at)
    # Backups are byte-for-byte copies, created once and never overwritten.
    backup_root = root / "data/processed/archive-backups"
    backup_root.mkdir(parents=True, exist_ok=True)
    for name in (
        "specialized-engine-history.json", "historical-v2-predictions.json",
        "historical-v3-predictions.json", "historical-v3-1-predictions.json",
        "o15-v1-predictions.json", "o25-v1-predictions.json",
        "btts-v1-predictions.json", "1x2-v1-predictions.json",
        "head-to-head.json",
    ):
        source = root / "data/processed" / name
        target = backup_root / name
        if source.exists() and not target.exists():
            target.write_bytes(source.read_bytes())
    for relative, data in ((OUTPUT, payload), (MANIFEST, manifest), (REPORT, report)):
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temporary.replace(path)
    return report


def main() -> None:
    print(json.dumps(write_archive(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
