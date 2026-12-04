"""O15 V3 — O15 V2 baseline adjusted only for rest/fatigue context."""
from __future__ import annotations
import json, re, unicodedata
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from pronofoot.status import ROOT

DEFAULT_CONFIG = {
    "schema_version": 1, "engine": "O15 V3", "market": "over_1_5",
    "selection": {"minimum_probability_pct": 70.0},
    "fatigue": {"high_penalty_points": -1.5, "reduced_penalty_points": -0.75,
                "maximum_team_matches_per_competition": 5,
                "windows_days": [7, 14]},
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
def assess_team_rest(team_name: str, kickoff: datetime, team_index: dict[str,Any]) -> dict:
    team=team_index.get(_name(team_name))
    if not isinstance(team,dict) or not isinstance(team.get("matches"),list):
        return {"status":"unavailable","category":"indisponible","rest_days":None,"matches_7d":None,"matches_14d":None,"points":0.0,"coverage":"unavailable"}
    dates=[]
    for match in team["matches"]:
        if not isinstance(match,dict): continue
        dt=_date(match.get("date"))
        if dt and dt < kickoff: dates.append(dt)
    dates=sorted(set(dates))
    if not dates:
        return {"status":"unavailable","category":"indisponible","rest_days":None,"matches_7d":None,"matches_14d":None,"points":0.0,"coverage":"partial_5_per_competition"}
    rest=(kickoff-dates[-1]).total_seconds()/86400
    n7=sum((kickoff-d).total_seconds() <= 7*86400 for d in dates)
    n14=sum((kickoff-d).total_seconds() <= 14*86400 for d in dates)
    if rest <= 2 or n7 >= 3 or n14 >= 4:
        category,points="élevée",-1.5
    elif rest <= 4 or n7 >= 2 or n14 >= 3:
        category,points="réduite",-0.75
    else: category,points="normale",0.0
    return {"status":"available","category":category,"rest_days":round(rest,2),
            "matches_7d":n7,"matches_14d":n14,"points":points,
            "coverage":"partial_5_per_competition"}
def adjust_probability(base: float, home: dict, away: dict, threshold: float=70.0) -> dict:
    fatigue=round(float(home.get("points",0))+float(away.get("points",0)),2)
    fatigue=max(-3.0,min(0.0,fatigue))
    final=max(1.0,min(99.0,round(base+fatigue,2)))
    return {"status":"available","market":"over_1_5","base_probability_yes":round(base,2),
            "fatigue_adjustment_points":fatigue,"probability_yes":final,
            "probability_no":round(100-final,2),"threshold_pct":threshold,
            "selection":"OUI" if final>=threshold else "NON",
            "calibration_status":"not_calibrated"}
def build_predictions(root: Path|str|None=None) -> dict:
    base=Path(root) if root is not None else ROOT
    config=_read(base/"config/o15-v3.json") or DEFAULT_CONFIG
    threshold=float(config.get("selection",{}).get("minimum_probability_pct",70))
    v2=_read(base/"data/processed/o15-v2-predictions.json")
    recent=_read(base/"data/processed/recent-form.json")
    teams={_name(k):v for k,v in recent.get("teams",{}).items()} if isinstance(recent.get("teams"),dict) else {}
    out={}
    for mid,item in v2.get("matches",{}).items():
        if not isinstance(item,dict): continue
        kickoff=_date(item.get("kickoff_utc"))
        if kickoff is None: continue
        if item.get("status")!="available" or not isinstance(item.get("probability_yes"),(int,float)):
            out[str(mid)]={"match_id":str(mid),"status":"unavailable","reason":"o15_v2_unavailable"}
            continue
        home=assess_team_rest(item.get("home_team"),kickoff,teams)
        away=assess_team_rest(item.get("away_team"),kickoff,teams)
        result=adjust_probability(float(item["probability_yes"]),home,away,threshold)
        out[str(mid)]={"match_id":str(mid),"competition_slug":item.get("competition_slug"),
            "season":item.get("season"),"kickoff_utc":item.get("kickoff_utc"),
            "home_team":item.get("home_team"),"away_team":item.get("away_team"),
            **result,"base_engine":"O15 V2","fatigue":{"home":home,"away":away},
            "coverage_note":"Historique partiel : 5 matchs récents maximum par compétition; la charge réelle peut être sous-estimée."}
    current=datetime.now(UTC).isoformat().replace("+00:00","Z")
    available=sum(x.get("status")=="available" for x in out.values())
    return {"schema_version":1,"engine":"O15 V3","model":"o15_v2_baseline_rest_fatigue_adjustment_v1",
        "generated_at_utc":current,"threshold":threshold,"base_engine":"O15 V2",
        "adjustment_method":"additive_percentage_points","calibration_status":"not_calibrated",
        "matches":out,"quality":{"matches_total":len(out),"matches_available":available,
        "matches_with_missing_fatigue_data":sum(x.get("status")=="available" and (x["fatigue"]["home"]["status"]!="available" or x["fatigue"]["away"]["status"]!="available") for x in out.values())}}
def main():
    payload=build_predictions()
    output=ROOT/"data/processed/o15-v3-predictions.json"
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(f"O15 V3 : {payload['quality']['matches_available']}/{payload['quality']['matches_total']} prédictions.")
if __name__=="__main__": main()
