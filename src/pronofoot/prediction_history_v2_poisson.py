"""Immutable snapshots and score evaluation for the Poisson V2 archive."""
from __future__ import annotations
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ARCHIVE = Path("data/processed/prediction-history-v2-poisson.json")
FINISHED = {"finished", "ft", "full_time", "fulltime", "ended", "completed", "after_extra_time", "after_penalties"}

def _read(path: Path, default: Any):
    try: return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError): return default

def _final_scores(root: Path) -> dict[str, dict]:
    found={}
    for path in sorted((root/"data/processed/matches").glob("*.json")):
        rows=_read(path, [])
        if not isinstance(rows,list): continue
        for row in rows:
            if not isinstance(row,dict): continue
            mid=str(row.get("match_id") or row.get("provider_match_id") or "")
            status=str(row.get("status") or "").strip().lower().replace("-","_").replace(" ","_")
            hs,aws=row.get("home_score"),row.get("away_score")
            if mid and status in FINISHED and isinstance(hs,int) and not isinstance(hs,bool) and isinstance(aws,int) and not isinstance(aws,bool) and hs>=0 and aws>=0:
                found[mid]={"home_score":hs,"away_score":aws}
    return found

def _market_result(key: str, hs: int, aws: int) -> bool:
    total=hs+aws
    if key=="over_1_5": return total>=2
    if key=="over_2_5": return total>=3
    raise ValueError(f"Marché V2 inconnu: {key}")

def build_archive(root: Path|str|None=None, now: datetime|None=None, archive_path: Path|None=None) -> dict:
    from pronofoot.status import ROOT
    base=Path(root) if root is not None else ROOT
    current=(now or datetime.now(UTC)).astimezone(UTC)
    predictions=_read(base/"data/processed/over-under-v2-predictions.json", {})
    old_path=base/(archive_path or ARCHIVE)
    old=_read(old_path,{})
    indexed={str(r.get("match_id")):r for r in old.get("records",[]) if isinstance(r,dict) and r.get("match_id")}
    source_matches=predictions.get("matches",{}) if isinstance(predictions,dict) else {}
    for mid,item in source_matches.items():
        if not isinstance(item,dict) or item.get("status")!="available": continue
        kickoff=item.get("kickoff_utc")
        try: parsed=datetime.fromisoformat(str(kickoff).replace("Z","+00:00"))
        except ValueError: continue
        if parsed.tzinfo is None or parsed<=current: continue
        markets=item.get("markets")
        if not isinstance(markets,dict): continue
        record={"match_id":str(mid),"competition_slug":item.get("competition_slug"),"season":item.get("season"),"kickoff_utc":kickoff,"home_team":item.get("home_team"),"away_team":item.get("away_team"),"snapshot_at_utc":current.isoformat().replace("+00:00","Z"),"snapshot_stage":"first_available_before_kickoff","model":item.get("model") or predictions.get("model"),"lambda_home":item.get("lambda_home"),"lambda_away":item.get("lambda_away"),"lambda_total":item.get("lambda_total"),"threshold":item.get("threshold",70),"calibration_status":item.get("calibration_status","not_calibrated"),"prediction":markets,"actual":{"home_score":None,"away_score":None},"evaluation_status":"pending","evaluation":{}}
        indexed.setdefault(str(mid),record)
    scores=_final_scores(base)
    for mid,record in indexed.items():
        score=scores.get(mid)
        if not score: continue
        record["actual"]=score
        record["evaluation_status"]="evaluated"
        record["evaluation"]={key:{"predicted":market.get("prediction"),"correct":(market.get("prediction")=="OUI")==_market_result(key,score["home_score"],score["away_score"])} for key,market in (record.get("prediction") or {}).items() if key in ("over_1_5","over_2_5") and isinstance(market,dict) and market.get("prediction") in ("OUI","NON")}
    records=sorted(indexed.values(),key=lambda r:str(r.get("kickoff_utc") or ""),reverse=True)
    payload={"schema_version":1,"engine":"V2","model":"independent_poisson_total_goals_v1","generated_at_utc":current.isoformat().replace("+00:00","Z"),"description":"Snapshots V2 Poisson enregistrés avant le coup d'envoi; aucune reconstruction rétroactive des probabilités.","markets":["over_1_5","over_2_5"],"threshold":70,"calibration_status":"not_calibrated","records":records}
    out=base/(archive_path or ARCHIVE);out.parent.mkdir(parents=True,exist_ok=True);out.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    return payload

def main():
    payload=build_archive();evaluated=sum(r.get("evaluation_status")=="evaluated" for r in payload["records"]);print(f"Archive V2 Poisson: {len(payload['records'])} snapshots, {evaluated} évalués.")
if __name__=="__main__": main()
