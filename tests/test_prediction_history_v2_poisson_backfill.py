from datetime import UTC, datetime
import json
from pronofoot.prediction_history_v2_poisson_backfill import build_backfill

def _m(mid,date,home,away,hs,aws):
 return {"match_id":mid,"competition_slug":"comp","season":"2026","kickoff_utc":date,"home_team":home,"away_team":away,"home_team_id":home,"away_team_id":away,"status":"finished","home_score":hs,"away_score":aws}

def test_backfill_only_uses_strictly_prior_same_season_matches(tmp_path):
 p=tmp_path/"data/processed/matches";p.mkdir(parents=True)
 rows=[
  _m("1","2026-01-01T10:00:00Z","A","B",2,0),
  _m("2","2026-01-02T10:00:00Z","B","C",1,1),
  _m("3","2026-01-03T10:00:00Z","A","C",3,0),
 ]
 (p/"comp.json").write_text(json.dumps(rows))
 result=build_backfill(tmp_path,datetime(2026,1,4,tzinfo=UTC))
 records={r["match_id"]:r for r in result["records"]}
 assert len(records)==3
 # Match 1 has no prior samples and is excluded; later matches have enough fallback information.
 assert "1" not in records
 assert "2" in records and "3" in records
 assert all(r["source_type"]=="historical_backfill" for r in records.values())
 assert all(r["evaluation_status"]=="evaluated" for r in records.values())

def test_backfill_preserves_existing_snapshot(tmp_path):
 p=tmp_path/"data/processed/matches";p.mkdir(parents=True)
 rows=[_m("x","2026-01-01T10:00:00Z","A","B",2,1),_m("y","2026-01-02T10:00:00Z","A","B",1,0)]
 (p/"comp.json").write_text(json.dumps(rows))
 archive=p.parent/"prediction-history-v2-poisson.json"
 archive.write_text(json.dumps({"records":[{"match_id":"y","source_type":"live_snapshot","prediction":{"over_1_5":{"prediction":"NON"}}}]}))
 result=build_backfill(tmp_path,datetime(2026,1,3,tzinfo=UTC))
 y=next(r for r in result["records"] if r["match_id"]=="y")
 assert y["source_type"]=="live_snapshot"
 assert y["prediction"]["over_1_5"]["prediction"]=="NON"
