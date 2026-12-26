"""Calcul indépendant et export des diagnostics équipes consommés par V3 et l'interface."""
from __future__ import annotations

import json
import math
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

OUTPUT = Path("data/processed/team-diagnostics.json")


def _read(path: Path, default: Any):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _dt(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else None
    except ValueError:
        return None


def _finite(value: Any) -> bool:
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError, OverflowError):
        return False


def _mean(values: list[Any]) -> dict[str, Any]:
    nums = [float(v) for v in values if v is not None and _finite(v)]
    return {"value": sum(nums) / len(nums) if nums else None, "count": len(nums)}


def _team_stats(match: dict, side: str) -> tuple[float | None, float | None]:
    periods = (match.get("team_stats") or {}).get("periods") or []
    all_period = next((p for p in periods if p.get("period") == "All"), periods[0] if periods else {})
    xg = None
    for group in all_period.get("groups", []):
        for item in group.get("items", []):
            key = str(item.get("key") or item.get("title") or "").lower()
            if "expected_goals" in key or "expected goals" in key or key == "xg":
                if _finite(item.get(side)):
                    xg = float(item[side])
                    break
        if xg is not None:
            break
    opponent = "away" if side == "home" else "home"
    opponent_id = str(match.get(opponent + "_team_id") or "")
    shots = (match.get("shots") or {}).get("periods") or []
    opp_shots = [shot for period in shots for shot in (period.get("shots") or [])
                 if opponent_id and str(shot.get("team_id") or "") == opponent_id]
    known = [float(shot["expected_goals"]) for shot in opp_shots
             if _finite(shot.get("expected_goals"))]
    xga = sum(known) if opp_shots and known else None
    return xg, xga



def _team_box_shot_metrics(match: dict, side: str) -> dict[str, Any]:
    """Calcule les quatre indicateurs de tirs dans la surface pour une équipe."""
    team_id = str(match.get(side + "_team_id") or "")
    periods = (match.get("shots") or {}).get("periods") or []
    shots = [
        shot
        for period in periods if isinstance(period, dict)
        for shot in (period.get("shots") or [])
        if isinstance(shot, dict) and team_id
        and str(shot.get("team_id") or "") == team_id
    ]
    box_shots = [shot for shot in shots if shot.get("is_inside_box") is True]
    box_on_target = [shot for shot in box_shots if shot.get("is_on_target") is True]
    xg_values = [
        float(shot["expected_goals"])
        for shot in box_shots if _finite(shot.get("expected_goals"))
    ]
    xgot_values = [
        float(shot["expected_goals_on_target"])
        for shot in box_on_target if _finite(shot.get("expected_goals_on_target"))
    ]
    return {
        "box_shots": len(box_shots) if isinstance(periods, list) else None,
        "box_shots_on_target": len(box_on_target) if isinstance(periods, list) else None,
        "box_xg_per_shot": sum(xg_values) / len(xg_values) if xg_values else None,
        "box_xg_per_shot_count": len(xg_values),
        "box_xgot": (sum(xgot_values) if xgot_values else 0.0)
                    if not box_on_target or xgot_values else None,
        "box_xgot_count": len(xgot_values),
        "shots_available": isinstance(periods, list),
    }


def _aggregate_box_shot_metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Agrège les volumes par match et les xG par tentative sur la période récente."""
    available = [row for row in rows if row.get("shots_available")]
    box_shots = [row["box_shots"] for row in available if row.get("box_shots") is not None]
    box_on_target = [
        row["box_shots_on_target"] for row in available
        if row.get("box_shots_on_target") is not None
    ]
    xg_weighted_sum = 0.0
    xg_shot_count = 0
    for row in available:
        value = row.get("box_xg_per_shot")
        count = int(row.get("box_xg_per_shot_count") or 0)
        if value is not None and count > 0:
            xg_weighted_sum += float(value) * count
            xg_shot_count += count
    xgot_per_match = [row["box_xgot"] for row in available if row.get("box_xgot") is not None]
    xgot_shot_count = sum(int(row.get("box_xgot_count") or 0) for row in available)
    return {
        "box_shots": {
            "value": sum(box_shots) / len(box_shots) if box_shots else None,
            "matches_count": len(box_shots),
        },
        "box_shots_on_target": {
            "value": sum(box_on_target) / len(box_on_target) if box_on_target else None,
            "matches_count": len(box_on_target),
        },
        "box_xg_per_shot": {
            "value": xg_weighted_sum / xg_shot_count if xg_shot_count else None,
            "shots_count": xg_shot_count,
        },
        "box_xgot": {
            "value": sum(xgot_per_match) / len(xgot_per_match) if xgot_per_match else None,
            "matches_count": len(xgot_per_match),
            "shots_count": xgot_shot_count,
        },
        "matches_available": len(available),
        "matches_total": len(rows),
    }

def _load_analytics(base: Path) -> dict[str, dict]:
    manifest = _read(base / "data/processed/match-analytics-manifest.json", {})
    teams_by_comp: dict[str, dict[str, dict]] = {}
    matches_by_comp: dict[str, dict[str, dict]] = {}
    for partition in manifest.get("partitions", []) if isinstance(manifest, dict) else []:
        comp = str(partition.get("competition_id") or partition.get("competition") or "")
        if not comp:
            comp = str(partition.get("id") or "")
        teams_by_comp.setdefault(comp, {})
        matches_by_comp.setdefault(comp, {})
        for file in partition.get("files", []):
            path = base / "data/processed/match-analytics" / str(file.get("path") or "")
            chunk = _read(path, {})
            competition = chunk.get("competition") or {}
            comp_id = str(competition.get("id") or comp)
            season = str(chunk.get("season") or "")
            teams = teams_by_comp.setdefault(comp_id, {})
            matches = matches_by_comp.setdefault(comp_id, {})
            for team in chunk.get("teams", []):
                tid = str(team.get("team_id") or "")
                if tid:
                    existing = teams.get(tid) or {"name": team.get("team_name") or team.get("name"), "recent_match_ids": []}
                    existing["recent_match_ids"] = list(dict.fromkeys([*(existing.get("recent_match_ids") or []), *(team.get("recent_match_ids") or [])]))
                    teams[tid] = existing
            for match in chunk.get("matches", []):
                mid = str(match.get("match_id") or "")
                if mid:
                    matches[mid] = match
    result = {}
    for comp, teams in teams_by_comp.items():
        result[comp] = {"teams": teams, "matches": matches_by_comp.get(comp, {})}
    return result


def classify_state(delta: float | None, threshold: float, inverse: bool = False) -> str:
    """État de la variation numérique : hausse, neutre ou baisse."""
    if delta is None:
        return "indisponible"
    if delta >= threshold:
        return "baisse" if inverse else "hausse"
    if delta <= -threshold:
        return "hausse" if inverse else "baisse"
    return "neutre"


def shared_signal(primary_delta, secondary_delta, primary_threshold, secondary_threshold, inverse=False):
    """Diagnostic global : favorable/défavorable seulement si les deux signaux convergent."""
    if primary_delta is None or secondary_delta is None:
        return "neutre"
    first = classify_state(primary_delta, primary_threshold, inverse)
    second = classify_state(secondary_delta, secondary_threshold, inverse)
    if first == second == "hausse":
        return "favorable"
    if first == second == "baisse":
        return "défavorable"
    return "neutre"


def calculate_team_diagnostic(team_id: str, team_name: str, competition: str, season: str,
                              kickoff: datetime, analytics: dict[str, dict]) -> dict:
    comp = analytics.get(competition) or {}
    teams, matches = comp.get("teams") or {}, comp.get("matches") or {}
    team = teams.get(team_id) if team_id else None
    if not team:
        team = next((t for t in teams.values()
                     if str(t.get("name") or "").strip().lower() == team_name.strip().lower()), None)
    if not team:
        return {"status": "insufficient", "offense": "neutral", "defense": "neutral",
                "label": "Données insuffisantes"}
    recent = []
    for mid in team.get("recent_match_ids", []):
        item = matches.get(str(mid))
        date = _dt(item.get("kickoff_utc")) if item else None
        if item and date and date < kickoff and str(item.get("season") or "") == season:
            recent.append(item)
    recent.sort(key=lambda m: str(m.get("kickoff_utc") or ""))
    recent = recent[-10:]
    if not recent:
        return {"status": "insufficient", "offense": "neutral", "defense": "neutral",
                "label": "Données insuffisantes"}
    side_values = []
    for item in recent:
        side = "home" if (str(item.get("home_team_id") or "") == str(team_id or "")
                          or item.get("home_team") == team_name) else "away"
        opp = "away" if side == "home" else "home"
        gf, ga = item.get(side + "_score"), item.get(opp + "_score")
        if not _finite(gf) or not _finite(ga):
            gf = ga = None
        xg, xga = _team_stats(item, side)
        box_shots = _team_box_shot_metrics(item, side)
        points = 3 if gf is not None and gf > ga else 1 if gf is not None and gf == ga else 0 if gf is not None else None
        side_values.append({"goals": gf, "conceded": ga, "points": points, "xg": xg, "xga": xga,
                            "box_shots_metrics": box_shots})
    previous, latest = side_values[:-5], side_values[-5:]

    def period_metrics(rows):
        return {key: _mean([r.get(key) for r in rows])
                for key in ("goals", "conceded", "points", "xg", "xga")}

    before, after = period_metrics(previous), period_metrics(latest)

    def delta(key):
        return None if before[key]["value"] is None or after[key]["value"] is None else after[key]["value"] - before[key]["value"]

    result_delta, goal_delta, conceded_delta, xg_delta, xga_delta = [
        delta(k) for k in ("points", "goals", "conceded", "xg", "xga")
    ]
    enough = (len(previous) >= 3 and len(latest) >= 3
              and after["points"]["count"] >= 3 and before["points"]["count"] >= 3)
    individual_states = {
        "points": classify_state(result_delta, 0.45),
        "xg": classify_state(xg_delta, 0.20),
        "goals": classify_state(goal_delta, 0.25),
        "conceded": classify_state(conceded_delta, 0.15),
        "xga": classify_state(xga_delta, 0.15),
    }
    offense = shared_signal(goal_delta, xg_delta, 0.25, 0.20)
    # En défense, une baisse des buts encaissés et du xGA est favorable.
    defense = shared_signal(conceded_delta, xga_delta, 0.15, 0.15, inverse=True)
    shot_indicators = _aggregate_box_shot_metrics(
        [row["box_shots_metrics"] for row in side_values]
    )
    return {"status": "ok" if enough else "insufficient", "offense": offense,
            "defense": defense, "individual_states": individual_states,
            "shot_indicators": shot_indicators,
            "label": "Diagnostic indépendant calculé"}


def build_team_diagnostics(root: Path | str | None = None, now: datetime | None = None) -> dict:
    """Produit une seule fois les diagnostics par match, consommés sans recalcul par V3 et l'interface."""
    from pronofoot.status import ROOT
    base = Path(root) if root is not None else ROOT
    current = (now or datetime.now(UTC)).astimezone(UTC)
    analytics = _load_analytics(base)
    # O15 V1 est la source canonique des fixtures futures du pipeline actuel.
    # goal-predictions.json n'est plus produit par le workflow centralisé.
    fixture_payload = _read(base / "data/processed/o15-v1-predictions.json", {})
    fixture_matches = fixture_payload.get("matches", {}) if isinstance(fixture_payload, dict) else {}
    if not isinstance(fixture_matches, dict) or not fixture_matches:
        # Compatibilité avec les anciens environnements qui produisent encore ce fichier.
        legacy_payload = _read(base / "data/processed/goal-predictions.json", {})
        fixture_matches = legacy_payload.get("matches", {}) if isinstance(legacy_payload, dict) else {}
    archive = _read(base / "data/processed/prediction-history-v3-poisson.json", {})
    matches: dict[str, dict] = {}

    # Les diagnostics archivés sont conservés pour les matchs historiques.
    for record in archive.get("records", []) if isinstance(archive, dict) else []:
        if not isinstance(record, dict) or not record.get("match_id"):
            continue
        diagnostics = record.get("team_diagnostics")
        if not isinstance(diagnostics, list):
            context = record.get("context_adjustments")
            diagnostics = context.get("over_1_5", {}).get("team_diagnostics") if isinstance(context, dict) else None
        if isinstance(diagnostics, list) and len(diagnostics) == 2:
            mid = str(record["match_id"])
            matches[mid] = {
                "match_id": mid, "home_team": record.get("home_team"), "away_team": record.get("away_team"),
                "teams": diagnostics, "source": "v3_archive",
                "kickoff_utc": record.get("kickoff_utc"),
            }

    for raw_mid, match in fixture_matches.items():
        if not isinstance(match, dict):
            continue
        mid = str(raw_mid)
        kickoff = _dt(match.get("kickoff_utc"))
        if not kickoff or kickoff <= current:
            continue
        if mid in matches:
            continue
        competition = str(match.get("competition_slug") or "")
        season = str(match.get("season") or "")
        teams = []
        for side in ("home", "away"):
            teams.append(calculate_team_diagnostic(
                str(match.get(side + "_team_id") or ""),
                str(match.get(side + "_team") or ""),
                competition, season, kickoff, analytics,
            ))
        matches[mid] = {
            "match_id": mid, "home_team": match.get("home_team"), "away_team": match.get("away_team"),
            "kickoff_utc": match.get("kickoff_utc"), "teams": teams,
            "source": "independent_calculation",
        }

    ordered = dict(sorted(matches.items(), key=lambda item: str(item[1].get("kickoff_utc") or "")))
    payload = {
        "schema_version": 1, "generated_at_utc": current.isoformat().replace("+00:00", "Z"),
        "source": "pronofoot.team_diagnostics", "diagnostics_per_match": 2,
        "description": "Source unique des diagnostics attaque/défense. Aucun recalcul dans V3 ni dans l'interface.",
        "matches": ordered,
        "counts": {"total_matches": len(ordered),
                   "available_teams": sum(1 for item in ordered.values()
                                          for diag in item["teams"] if diag.get("status") == "ok")},
    }
    output = base / OUTPUT
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return payload


def main():
    payload = build_team_diagnostics()
    print("Diagnostics équipes indépendants : {} matchs, {} équipes avec données suffisantes.".format(
        payload["counts"]["total_matches"], payload["counts"]["available_teams"]))


if __name__ == "__main__":
    main()
