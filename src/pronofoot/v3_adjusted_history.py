"""Split V3 adjusted records into an independent specialized archive."""
from __future__ import annotations
import json
from pathlib import Path
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[2]
SHARED = ROOT / "data/processed/specialized-engine-history.json"
DEDICATED = ROOT / "data/processed/specialized-engine-history-v3-adjusted.json"

def read(path):
    try:
        value=json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value,dict) else {}
    except (OSError,ValueError):
        return {}

def write(path,payload):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")

def merge(root: Path = ROOT):
    shared=read(root/"data/processed/specialized-engine-history.json")
    dedicated=read(root/"data/processed/specialized-engine-history-v3-adjusted.json")
    rows={}
    for row in (shared.get("records",[])+dedicated.get("records",[])):
        if isinstance(row,dict) and row.get("engine")=="v3adj":
            rows[(row.get("market"),str(row.get("match_id")))]=row
    shared["records"]=[r for r in shared.get("records",[]) if not (isinstance(r,dict) and r.get("engine")=="v3adj")]
    shared["records"].extend(rows.values())
    write(root/"data/processed/specialized-engine-history.json",shared)

def split(root: Path = ROOT):
    shared_path=root/"data/processed/specialized-engine-history.json"
    dedicated_path=root/"data/processed/specialized-engine-history-v3-adjusted.json"
    shared=read(shared_path)
    old=read(dedicated_path)
    rows={}
    for row in (old.get("records",[])+shared.get("records",[])):
        if isinstance(row,dict) and row.get("engine")=="v3adj":
            rows[(row.get("market"),str(row.get("match_id")))]=row
    shared["records"]=[r for r in shared.get("records",[]) if not (isinstance(r,dict) and r.get("engine")=="v3adj")]
    now=datetime.now(timezone.utc).isoformat().replace("+00:00","Z")
    dedicated={"schema_version":1,"engine":"v3_adjusted","generated_at_utc":now,
               "records":list(rows.values()),"counts":{}}
    dedicated["counts"]={m:sum(1 for r in rows.values() if r.get("market")==m) for m in ("o15","o25","btts")}
    write(shared_path,shared)
    write(dedicated_path,dedicated)
    if any(r.get("engine")=="v3adj" for r in shared["records"]):
        raise SystemExit("V3 adjusted rows leaked into V2 Conf shared archive")
    if len(rows) and sum(dedicated["counts"].values())!=len(rows):
        raise SystemExit("V3 adjusted archive count mismatch")
    print(f"V3 ajusté archive: {len(rows)} records; {dedicated['counts']}")

if __name__=="__main__":
    import sys
    if len(sys.argv)!=2 or sys.argv[1] not in {"merge","split"}:
        raise SystemExit("usage: v3_adjusted_history merge|split")
    (merge if sys.argv[1]=="merge" else split)()
