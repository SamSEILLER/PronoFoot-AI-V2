"""Maintain the independent V3 adjusted specialized archive."""
from __future__ import annotations
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MARKETS = ("o15", "o25", "btts")
THRESHOLDS = {"o15": 70.0, "o25": 70.0, "btts": 65.0}

def read(path):
    try:
        value=json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value,dict) else {}
    except (OSError,ValueError):
        return {}

def write(path,payload):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")

def parse_dt(value):
    if not isinstance(value,str): return None
    try:
        result=datetime.fromisoformat(value.replace("Z","+00:00"))
        return result.astimezone(timezone.utc) if result.tzinfo else None
    except ValueError: return None

def update(root: Path = ROOT):
    source=read(root/"data/processed/v3-predictions.json")
    shared_path=root/"data/processed/specialized-engine-history.json"
    dedicated_path=root/"data/processed/specialized-engine-history-v3-adjusted.json"
    shared=read(shared_path)
    old=read(dedicated_path)
    indexed={}
    for row in (old.get("records",[])+shared.get("records",[])):
        if isinstance(row,dict) and row.get("engine")=="v3adj":
            indexed[(row.get("market"),str(row.get("match_id")))]=row
    now=datetime.now(timezone.utc)
    generated=parse_dt(source.get("generated_at_utc"))
    matches=source.get("matches",{})
    if not isinstance(matches,dict): raise SystemExit("V3 adjusted matches must be an object")
    for match_id,item in matches.items():
        if not isinstance(item,dict): continue
        kickoff=parse_dt(item.get("kickoff_utc"))
        snapshot=parse_dt(item.get("snapshot_at_utc")) or generated
        if kickoff is None or snapshot is None or snapshot >= kickoff: continue
        if snapshot < datetime(2026,12,6,tzinfo=timezone.utc): continue
        for market in MARKETS:
            md=item.get("markets",{}).get(market,{})
            if not isinstance(md,dict) or md.get("status")!="available": continue
            probability=md.get("probability_yes")
            if not isinstance(probability,(int,float)) or isinstance(probability,bool): continue
            selection=str(md.get("selection","")).lower()
            forecast={"oui":"yes","yes":"yes","non":"no","no":"no","neutre":"neutral","neutral":"neutral"}.get(selection)
            if forecast is None:
                p=float(probability)
                forecast="yes" if p>=THRESHOLDS[market] else "no" if p<40 else "neutral"
            key=(market,str(item.get("match_id") or match_id))
            if key in indexed: continue
            row={
                "market":market,"engine":"v3adj","match_id":key[1],
                "competition":item.get("competition_slug"),"season":item.get("season"),
                "kickoff_utc":item.get("kickoff_utc"),"snapshot_at_utc":item.get("snapshot_at_utc") or source.get("generated_at_utc"),
                "home_team":item.get("home_team"),"away_team":item.get("away_team"),
                "forecast":forecast,"probability_yes":float(probability),
                "snapshot_status":"available","actual":None,"correct":None,
                "selection_threshold_pct":md.get("threshold_pct",THRESHOLDS[market]),
                "no_threshold_pct":40.0,"selection_rule":"yes_at_threshold_no_below_40_else_neutral",
                "calibration_status":md.get("calibration_status",item.get("calibration_status")),
                "source_lambdas":item.get("source_lambdas"),
                "lambda_home":item.get("lambda_home"),"lambda_away":item.get("lambda_away"),"lambda_total":item.get("lambda_total"),
                "probability_yes_before_rest_adjustment":md.get("probability_yes_before_rest_adjustment"),
                "probability_yes_before_weather_adjustment":md.get("probability_yes_before_weather_adjustment"),
                "rest_adjustment":md.get("rest_adjustment",item.get("rest_adjustment")),
                "weather_adjustment":md.get("weather_adjustment",item.get("weather_adjustment")),
                "adjustment_order":item.get("adjustment_order"),
            }
            indexed[key]=row
    records=list(indexed.values())
    records.sort(key=lambda r:(r.get("kickoff_utc") or "",r.get("market") or "",r.get("match_id") or ""))
    counts={m:sum(1 for r in records if r.get("market")==m) for m in MARKETS}
    payload={"schema_version":1,"engine":"v3_adjusted","generated_at_utc":now.isoformat().replace("+00:00","Z"),"records":records,"counts":counts}
    write(dedicated_path,payload)
    # Strict separation: V3 adjusted rows are never retained in the V2 Conf archive.
    shared["records"]=[r for r in shared.get("records",[]) if not (isinstance(r,dict) and r.get("engine")=="v3adj")]
    write(shared_path,shared)
    print(f"V3 ajusté archive: {len(records)} records; {counts}")
    if len(records) and len(records)!=sum(counts.values()): raise SystemExit("V3 adjusted archive count mismatch")
    if any(r.get("engine")=="v3adj" for r in shared["records"]): raise SystemExit("V3 adjusted leaked into V2 Conf archive")
    return payload

if __name__=="__main__":
    update()
