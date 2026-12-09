"""O15 V2.2 — O15 V2 baseline with rest-time fatigue and team dynamics.
Recalculation trigger: independent V2.2 output feed for Pronostics.
"""
from __future__ import annotations
import json, re, unicodedata
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from pronofoot.status import ROOT

DEFAULT_CONFIG = {
    "schema_version": 2, "engine": "O15 V2.2", "market": "over_1_5",
    "selection": {"minimum_probability_pct": 65.0},
    "fatigue": {"penalties_points": {"very_high": -4.0, "high": -3.0, "moderate": -2.0, "low": -1.0, "very_low": 0.0},
                "rest_bands_days": [1, 2, 3, 4, 7],
                "maximum_team_matches_per_competition": 5},
}
def _read(path: Path) -> dict:
    try:
        value=json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value,dict) else {}
    except (OSError,ValueError): return {}
def _name(value: Any) -> str:
    value=unicodedata.normalize("NFKD", str(value or "").casefold())
    value="".join(c for c in value if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+"," ",value).strip()
def _date(value: Any) -> datetime | None:
    if not isinstance(value,str): return None
    try:
        d=datetime.fromisoformat(value.replace("Z","+00:00"))
        return d.astimezone(UTC) if d.tzinfo else None
    except ValueError: return None
def assess_team_rest(team_name: str, kickoff: datetime, team_index: dict[str,Any], penalties: dict|None=None) -> dict:
    penalties=penalties or DEFAULT_CONFIG["fatigue"]["penalties_points"]
    team=team_index.get(_name(team_name))
    if not isinstance(team,dict) or not isinstance(team.get("matches"),list):
        return {"status":"unavailable","category":"indisponible","rest_days":None,"rest_hours":None,"points":0.0,"coverage":"unavailable"}
    dates=[]
    for match in team["matches"]:
        if not isinstance(match,dict): continue
        dt=_date(match.get("date"))
        if dt and dt < kickoff: dates.append(dt)
    dates=sorted(set(dates))
    if not dates:
        return {"status":"unavailable","category":"indisponible","rest_days":None,"rest_hours":None,"points":0.0,"coverage":"partial_5_per_competition"}
    hours=(kickoff-dates[-1]).total_seconds()/3600
    days=hours/24
    if days <= 1:
        category,key="très élevé","very_high"
    elif days <= 2:
        category,key="élevé","high"
    elif days <= 3:
        category,key="modéré","moderate"
    elif days <= 4:
        category,key="faible","low"
    else:
        category,key="très faible","very_low"
    return {"status":"available","category":category,"rest_days":round(days,2),
            "rest_hours":round(hours,1),"points":float(penalties.get(key,0)),
            "penalty_level":key,"coverage":"partial_5_per_competition"}
def _team_dynamics_adjustment(home: dict | None, away: dict | None) -> dict:
    """Apply the shared team-diagnostics labels without recalculating their thresholds."""
    points_by_label = {"favorable": 2.0, "neutre": 0.0,
                       "neutral": 0.0, "défavorable": -2.0, "defavorable": -2.0}
    teams = {}
    total = 0.0
    for side, diagnostic in (("home", home), ("away", away)):
        diagnostic = diagnostic if isinstance(diagnostic, dict) else {}
        usable = diagnostic.get("status") == "ok"
        signals = {}
        for key in ("offense", "defense"):
            label = diagnostic.get(key, "neutre")
            value = points_by_label.get(str(label).strip().lower(), 0.0) if usable else 0.0
            signals[key] = {"diagnostic": label, "points": value, "applied": usable}
            total += value
        teams[side] = {"status": diagnostic.get("status", "unavailable"), **signals}
    return {"points": round(total, 2), "teams": teams,
            "status": "available" if any(t["status"] == "ok" for t in teams.values()) else "insufficient"}


def adjust_probability(base: float, home: dict, away: dict, threshold: float=65.0,
                       home_diagnostic: dict | None = None,
                       away_diagnostic: dict | None = None) -> dict:
    fatigue=round(float(home.get("points",0))+float(away.get("points",0)),2)
    dynamics=_team_dynamics_adjustment(home_diagnostic, away_diagnostic)
    final=max(0.0,min(100.0,round(base+fatigue+dynamics["points"],2)))
    return {"status":"available","market":"over_1_5","base_probability_yes":round(base,2),
            "fatigue_adjustment_points":fatigue,
            "team_dynamics_adjustment_points":dynamics["points"],
            "team_dynamics":dynamics,
            "probability_yes":final,
            "probability_no":round(100-final,2),"threshold_pct":threshold,
            "selection":"OUI" if final>=threshold else "NON",
            "calibration_status":"not_calibrated"}
def build_predictions(root: Path|str|None=None) -> dict:
    base=Path(root) if root is not None else ROOT
    config=_read(base/"config/o15-v2-2.json") or DEFAULT_CONFIG
    threshold=float(config.get("selection",{}).get("minimum_probability_pct",65))
    penalties=config.get("fatigue",{}).get("penalties_points",DEFAULT_CONFIG["fatigue"]["penalties_points"])
    v2=_read(base/"data/processed/o15-v2-predictions.json")
    recent=_read(base/"data/processed/recent-form.json")
    diagnostics_payload=_read(base/"data/processed/team-diagnostics.json")
    diagnostics_matches=diagnostics_payload.get("matches", {}) if isinstance(diagnostics_payload.get("matches"), dict) else {}
    teams={_name(k):v for k,v in recent.get("teams",{}).items()} if isinstance(recent.get("teams"),dict) else {}
    out={}
    for mid,item in v2.get("matches",{}).items():
        if not isinstance(item,dict): continue
        kickoff=_date(item.get("kickoff_utc"))
        if kickoff is None: continue
        if item.get("status")!="available" or not isinstance(item.get("probability_yes"),(int,float)):
            out[str(mid)]={"match_id":str(mid),"status":"unavailable","reason":"o15_v2_unavailable"}
            continue
        home=assess_team_rest(item.get("home_team"),kickoff,teams,penalties)
        away=assess_team_rest(item.get("away_team"),kickoff,teams,penalties)
        match_diagnostics=diagnostics_matches.get(str(mid), {})
        diagnostic_teams=match_diagnostics.get("teams", []) if isinstance(match_diagnostics, dict) else []
        home_diagnostic=diagnostic_teams[0] if len(diagnostic_teams) > 0 else None
        away_diagnostic=diagnostic_teams[1] if len(diagnostic_teams) > 1 else None
        result=adjust_probability(float(item["probability_yes"]),home,away,threshold,
                                  home_diagnostic,away_diagnostic)
        out[str(mid)]={"match_id":str(mid),"competition_slug":item.get("competition_slug"),
            "season":item.get("season"),"kickoff_utc":item.get("kickoff_utc"),
            "home_team":item.get("home_team"),"away_team":item.get("away_team"),
            **result,"base_engine":"O15 V2","fatigue":{"home":home,"away":away},
            "coverage_note":"Historique partiel : 5 matchs récents maximum par compétition; repos potentiellement sous-estimé si d'autres compétitions ne sont pas couvertes."}
    current=datetime.now(UTC).isoformat().replace("+00:00","Z")
    available=sum(x.get("status")=="available" for x in out.values())
    return {"schema_version":2,"engine":"O15 V2.2","model":"o15_v2_2_baseline_rest_time_fatigue_team_dynamics",
        "generated_at_utc":current,"threshold":threshold,"base_engine":"O15 V2",
        "adjustment_method":"additive_percentage_points_per_team",
        "team_dynamics_method":"shared_team_diagnostics_5_vs_previous_5_same_competition_season",
        "team_dynamics_points":{"favorable":2.0,"neutre":0.0,"défavorable":-2.0},
        "calibration_status":"not_calibrated",
        "matches":out,"quality":{"matches_total":len(out),"matches_available":available,
        "matches_with_missing_fatigue_data":sum(x.get("status")=="available" and (x["fatigue"]["home"]["status"]!="available" or x["fatigue"]["away"]["status"]!="available") for x in out.values())}}
def main():
    payload=build_predictions()
    output=ROOT/"data/processed/o15-v2-2-predictions.json"
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(f"O15 V2.2 : {payload['quality']['matches_available']}/{payload['quality']['matches_total']} prédictions.")
if __name__=="__main__": main()
