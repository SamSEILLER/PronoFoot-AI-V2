"""O25 V2.2 — O25 V2 baseline plus team dynamics only."""
from __future__ import annotations
import json
from datetime import UTC, datetime
from pathlib import Path
from pronofoot.status import ROOT
from pronofoot.selection_rules import NO_RULE_TEXT, apply_frequency_selection

DEFAULT_CONFIG = {"schema_version": 1, "engine": "O25 V2.2", "market": "over_2_5",
                  "selection": {"minimum_probability_pct": 70.0}}

def _read(path: Path) -> dict:
    try:
        value=json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value,dict) else {}
    except (OSError,ValueError):
        return {}

def _team_dynamics_adjustment(home: dict | None, away: dict | None) -> dict:
    points_by_label={"favorable":2.0,"neutre":0.0,"neutral":0.0,
                     "défavorable":-2.0,"defavorable":-2.0}
    teams={}; total=0.0
    for side, diagnostic in (("home",home),("away",away)):
        diagnostic=diagnostic if isinstance(diagnostic,dict) else {}
        usable=diagnostic.get("status")=="ok"
        signals={}
        for key in ("offense","defense"):
            label=diagnostic.get(key,"neutre")
            value=points_by_label.get(str(label).strip().lower(),0.0) if usable else 0.0
            signals[key]={"diagnostic":label,"points":value,"applied":usable}
            total+=value
        teams[side]={"status":diagnostic.get("status","unavailable"),**signals}
    return {"points":round(total,2),"teams":teams,
            "status":"available" if any(t["status"]=="ok" for t in teams.values()) else "insufficient"}

def adjust_probability(base: float, threshold: float=70.0,
                       home_diagnostic: dict | None=None, away_diagnostic: dict | None=None) -> dict:
    dynamics=_team_dynamics_adjustment(home_diagnostic,away_diagnostic)
    final=max(0.0,min(100.0,round(float(base)+dynamics["points"],2)))
    return {"status":"available","market":"over_2_5","base_probability_yes":round(float(base),2),
            "team_dynamics_adjustment_points":dynamics["points"],"team_dynamics":dynamics,
            "probability_yes":final,"probability_no":round(100-final,2),
            "threshold_pct":threshold,"selection":"OUI" if final >= threshold else "NON" if final <= 100 - threshold else "NEUTRE" if final <= 100 - threshold else "NEUTRE",
            "calibration_status":"not_calibrated"}

def build_predictions(root: Path|str|None=None) -> dict:
    base=Path(root) if root is not None else ROOT
    config=_read(base/"config/o25-v2-2.json") or DEFAULT_CONFIG
    threshold=float(config.get("selection",{}).get("minimum_probability_pct",70))
    source=_read(base/"data/processed/o25-v2-predictions.json")
    diagnostics=_read(base/"data/processed/team-diagnostics.json").get("matches",{})
    out={}
    for mid,item in source.get("matches",{}).items():
        if not isinstance(item,dict): continue
        if item.get("status")!="available" or not isinstance(item.get("probability_yes"),(int,float)):
            out[str(mid)]={"match_id":str(mid),"status":"unavailable","reason":"o25_v2_unavailable"}
            continue
        teams=(diagnostics.get(str(mid),{}) or {}).get("teams",[])
        home=teams[0] if len(teams)>0 else None
        away=teams[1] if len(teams)>1 else None
        result=adjust_probability(float(item["probability_yes"]),threshold,home,away)
        result=apply_frequency_selection(result,item.get("historical_frequencies"),threshold,"over_2_5")
        out[str(mid)]={"match_id":str(mid),"competition_slug":item.get("competition_slug"),
            "season":item.get("season"),"kickoff_utc":item.get("kickoff_utc"),
            "home_team":item.get("home_team"),"away_team":item.get("away_team"),
            "expected_goals":item.get("expected_goals",{}),**result,"base_engine":"O25 V2"}
    available=sum(x.get("status")=="available" for x in out.values())
    return {"schema_version":1,"engine":"O25 V2.2","model":"o25_v2_2_baseline_team_dynamics_only",
        "generated_at_utc":datetime.now(UTC).isoformat().replace("+00:00","Z"),
        "threshold":threshold,"base_engine":"O25 V2","adjustment_method":"additive_percentage_points",
        "team_dynamics_method":"shared_team_diagnostics_5_vs_previous_5_same_competition_season",
        "team_dynamics_points":{"favorable":2.0,"neutre":0.0,"défavorable":-2.0},
        "calibration_status":"not_calibrated","matches":out,
        "quality":{"matches_total":len(out),"matches_available":available,
          "matches_with_missing_team_diagnostics":sum(x.get("status")=="available" and x["team_dynamics"]["status"]!="available" for x in out.values())}}

def main():
    payload=build_predictions()
    output=ROOT/"data/processed/o25-v2-2-predictions.json"
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(f"O25 V2.2 : {payload['quality']['matches_available']}/{payload['quality']['matches_total']} prédictions.")
if __name__=="__main__": main()
