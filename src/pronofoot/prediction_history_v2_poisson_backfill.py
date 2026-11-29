"""Leakage-safe retroactive backfill for Poisson V2 history."""
from __future__ import annotations
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pronofoot.season_stats import build_pre_match_features
from pronofoot.goal_model import predict_expected_goals
from pronofoot.over_under_model_v2 import predict_markets

FINISHED={"finished","ft","full_time","fulltime","ended","completed","after_extra_time","after_penalties"}

def _load(root:Path)->list[dict]:
    rows=[]
    for path in sorted((root/"data/processed/matches").glob("*.json")):
        try: data=json.loads(path.read_text(encoding="utf-8"))
        except (OSError,ValueError): continue
        if isinstance(data,list): rows.extend(x for x in data if isinstance(x,dict))
    return rows

def build_backfill(root:Path|str|None=None,now:datetime|None=None,archive_path:Path|None=None)->dict:
    from pronofoot.status import ROOT
    base=Path(root) if root is not None else ROOT
    current=(now or datetime.now(UTC)).astimezone(UTC)
    rows=_load(base)
    features=build_pre_match_features(rows)
    existing_path=base/(archive_path or Path("data/processed/prediction-history-v2-poisson.json"))
    try: old=json.loads(existing_path.read_text(encoding="utf-8"))
    except (OSError,ValueError): old={}
    indexed={str(r.get("match_id")):r for r in old.get("records",[]) if isinstance(r,dict) and r.get("match_id")}
    made=0; skipped=0
    for row in rows:
        status=str(row.get("status") or "").strip().lower().replace("-","_").replace(" ","_")
        if status not in FINISHED: continue
        hs,aws=row.get("home_score"),row.get("away_score")
        if not isinstance(hs,int) or isinstance(hs,bool) or hs<0 or not isinstance(aws,int) or isinstance(aws,bool) or aws<0: continue
        mid=str(row.get("match_id") or row.get("provider_match_id") or "").strip()
        if not mid or mid in indexed: continue
        feat=features.get("matches",{}).get(mid)
        if not feat: skipped+=1;continue
        eg=predict_expected_goals(feat)
        if eg.get("status")!="estimated": skipped+=1;continue
        pred=predict_markets(eg.get("lambda_home"),eg.get("lambda_away"))
        if pred.get("status")!="available":skipped+=1;continue
        markets=pred["markets"]
        evals={key:{"predicted":m["prediction"],"correct":(m["prediction"]=="OUI")==((hs+aws)>=2 if key=="over_1_5" else (hs+aws)>=3)} for key,m in markets.items()}
        indexed[mid]={"match_id":mid,"competition_slug":row.get("competition_slug"),"season":row.get("season"),"kickoff_utc":row.get("kickoff_utc") or row.get("date"),"home_team":row.get("home_team"),"away_team":row.get("away_team"),"source_type":"historical_backfill","snapshot_stage":"retroactive_pre_match_reconstruction","model":pred["model"],"lambda_home":pred["lambda_home"],"lambda_away":pred["lambda_away"],"lambda_total":pred["lambda_total"],"threshold":pred["threshold"],"calibration_status":pred["calibration_status"],"prediction":markets,"actual":{"home_score":hs,"away_score":aws},"evaluation_status":"evaluated","evaluation":evals,"history_cutoff_exclusive_utc":feat.get("history_cutoff_exclusive_utc"),"backfill_generated_at_utc":current.isoformat().replace("+00:00","Z")}
        made+=1
    records=sorted(indexed.values(),key=lambda r:str(r.get("kickoff_utc") or ""),reverse=True)
    payload={"schema_version":2,"engine":"V2","model":"independent_poisson_total_goals_v1","generated_at_utc":current.isoformat().replace("+00:00","Z"),"description":"Archive mêlant snapshots pré-match réels et backfill rétroactif. Backfill calculé uniquement avec résultats strictement antérieurs, même compétition/saison, et matchs à kickoff identique traités en lot. Les probabilités rétroactives ne sont pas des snapshots réellement enregistrés avant match.","markets":["over_1_5","over_2_5"],"threshold":70,"calibration_status":"not_calibrated","backfill":{"created_this_run":made,"skipped_insufficient_features":skipped},"records":records}
    existing_path.parent.mkdir(parents=True,exist_ok=True);existing_path.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    return payload

def main():
    result=build_backfill();backfill=sum(r.get("source_type")=="historical_backfill" for r in result["records"]);live=sum(r.get("source_type")!="historical_backfill" for r in result["records"]);print(f"V2 Poisson archive: {len(result['records'])} total, {backfill} backfill, {live} live snapshots.")
if __name__=="__main__":main()
