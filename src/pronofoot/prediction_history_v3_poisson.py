"""Maintain a permanent V3 Poisson archive with final contextual probabilities."""
from __future__ import annotations

import json
import math
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ARCHIVE = Path("data/processed/prediction-history-v3-poisson.json")
SOURCE = Path("data/processed/prediction-history-v3.json")
THRESHOLD = 70
FINISHED_STATUSES = {"finished", "ft", "full_time", "fulltime", "ended", "completed", "after_extra_time", "after_penalties"}
MARKETS = ("over_1_5", "over_2_5", "btts")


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


def _valid_score(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _probabilities(lambda_home: Any, lambda_away: Any) -> dict[str, dict[str, float | str]]:
    lh, la = float(lambda_home), float(lambda_away)
    if not math.isfinite(lh) or not math.isfinite(la) or lh < 0 or la < 0:
        raise ValueError("Invalid V3 lambdas")
    total = lh + la
    p15 = 1 - math.exp(-total) * (1 + total)
    p25 = 1 - math.exp(-total) * (1 + total + total * total / 2)
    pbtts = (1 - math.exp(-lh)) * (1 - math.exp(-la))
    values = {"over_1_5": p15, "over_2_5": p25, "btts": pbtts}
    result = {}
    for market, probability in values.items():
        yes = round(probability * 100, 2)
        no = round((1 - probability) * 100, 2)
        choice = "OUI" if yes >= THRESHOLD else "NON"
        result[market] = {
            "probability_yes": yes, "probability_no": no,
            "prediction": choice, "prediction_probability": max(yes, no),
            "threshold": THRESHOLD,
        }
    return result


def _mean(values: list[Any]) -> dict[str, Any]:
    nums = [float(v) for v in values if v is not None and _finite(v)]
    return {"value": sum(nums) / len(nums) if nums else None, "count": len(nums)}


def _finite(value: Any) -> bool:
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError, OverflowError):
        return False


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
    opponent_id = str(match.get(opponent+"_team_id") or "")
    shots = (match.get("shots") or {}).get("periods") or []
    opp_shots = [shot for period in shots for shot in (period.get("shots") or [])
                 if opponent_id and str(shot.get("team_id") or "") == opponent_id]
    known = [float(shot["expected_goals"]) for shot in opp_shots
             if _finite(shot.get("expected_goals"))]
    xga = sum(known) if opp_shots and known else None
    return xg, xga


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


def _team_context(team_id: str, team_name: str, competition: str, season: str, kickoff: datetime,
                  analytics: dict[str, dict]) -> dict:
    comp = analytics.get(competition) or {}
    teams, matches = comp.get("teams") or {}, comp.get("matches") or {}
    team = teams.get(team_id) if team_id else None
    if not team:
        team = next((t for t in teams.values() if str(t.get("name") or "").strip().lower() == team_name.strip().lower()), None)
    if not team:
        return {"status": "insufficient", "offense": "neutral", "defense": "neutral", "label": "Données insuffisantes"}
    recent = []
    for mid in team.get("recent_match_ids", []):
        item = matches.get(str(mid))
        date = _dt(item.get("kickoff_utc")) if item else None
        if item and date and date < kickoff and str(item.get("season") or "") == season:
            recent.append(item)
    recent.sort(key=lambda m: str(m.get("kickoff_utc") or ""))
    recent = recent[-10:]
    if not recent:
        return {"status": "insufficient", "offense": "neutral", "defense": "neutral", "label": "Données insuffisantes"}
    side_values = []
    for item in recent:
        side = "home" if str(item.get("home_team_id") or "") == str(team_id or "") or item.get("home_team") == team_name else "away"
        opp = "away" if side == "home" else "home"
        gf, ga = item.get(side+"_score"), item.get(opp+"_score")
        if not _finite(gf) or not _finite(ga):
            gf = ga = None
        xg, xga = _team_stats(item, side)
        points = 3 if gf is not None and gf > ga else 1 if gf is not None and gf == ga else 0 if gf is not None else None
        side_values.append({"goals": gf, "conceded": ga, "points": points, "xg": xg, "xga": xga})
    previous, latest = side_values[:-5], side_values[-5:]
    def period_metrics(rows):
        return {key: _mean([r.get(key) for r in rows]) for key in ("goals","conceded","points","xg","xga")}
    before, after = period_metrics(previous), period_metrics(latest)
    delta = lambda key: None if before[key]["value"] is None or after[key]["value"] is None else after[key]["value"]-before[key]["value"]
    result_delta, goal_delta, conceded_delta, xg_delta, xga_delta = [delta(k) for k in ("points","goals","conceded","xg","xga")]
    enough = len(previous)>=3 and len(latest)>=3 and after["points"]["count"]>=3 and before["points"]["count"]>=3
    underlying_available = after["xg"]["count"]>=3 and before["xg"]["count"]>=3
    underlying_better = underlying_available and xg_delta is not None and xg_delta>=0.2 and (xga_delta is None or xga_delta<=0.15)
    underlying_worse = underlying_available and xg_delta is not None and xg_delta<=-0.2
    results_better = result_delta is not None and result_delta>=0.45 and (goal_delta is None or goal_delta>=0.25) and (conceded_delta is None or conceded_delta<=0.15)
    results_worse = result_delta is not None and result_delta<=-0.45 and (goal_delta is None or goal_delta<=-0.25 or (conceded_delta is not None and conceded_delta>=0.25))
    def shared_signal(primary_delta, secondary_delta, primary_threshold, secondary_threshold, inverse=False):
        """Classifie une tendance seulement si les signaux disponibles convergent."""
        signals = []
        for value, threshold in ((primary_delta, primary_threshold), (secondary_delta, secondary_threshold)):
            if value is None:
                continue
            if value >= threshold:
                signals.append("positive")
            elif value <= -threshold:
                signals.append("negative")
            else:
                signals.append("neutral")
        if not signals:
            return "neutre"
        if "positive" in signals and "negative" in signals:
            return "neutre"
        if "neutral" in signals:
            return "neutre"
        direction = signals[0]
        if inverse:
            direction = "negative" if direction == "positive" else "positive"
        return "favorable" if direction == "positive" else "défavorable"

    # Même règle pour l'interface et les trois marchés : buts et xG doivent
    # converger ; en cas de contradiction, le diagnostic reste neutre.
    offense = shared_signal(goal_delta, xg_delta, 0.25, 0.2)
    # Défense intrinsèque : une hausse des buts encaissés/xGA est défavorable.
    defense = shared_signal(conceded_delta, xga_delta, 0.15, 0.15, inverse=True)
    return {"status":"ok" if enough else "insufficient","offense":offense,"defense":defense,"label":"Diagnostic V3 calculé"}


def _dynamic_points(diag: dict, market: str = "btts") -> int:
    if not diag or diag.get("status") == "insufficient":
        return 0
    offense = diag.get("offense")
    defense = diag.get("defense")
    # Diagnostic commun aux trois marchés : attaque favorable = dynamique
    # offensive positive ; défense favorable au potentiel de buts = défense
    # perméable. Le diagnostic stocké décrit la qualité défensive réelle,
    # donc on inverse son signe pour tous les marchés avant le barème commun.
    defense = "défavorable" if defense == "favorable" else "favorable" if defense == "défavorable" else defense
    common_scale = {
        ("favorable", "favorable"): 4,
        ("favorable", "neutre"): 2,
        ("neutre", "favorable"): 2,
        ("défavorable", "défavorable"): -4,
        ("défavorable", "neutre"): -2,
        ("neutre", "défavorable"): -2,
        ("favorable", "défavorable"): -1,
        ("défavorable", "favorable"): -1,
        ("neutre", "neutre"): 0,
    }
    return common_scale.get((offense, defense), 0)


def _fatigue(team_name: str, kickoff: datetime, recent_form: dict) -> dict:
    rows = (recent_form.get("teams") or {}).get(team_name.lower(), {}).get("matches") or []
    dates = [d for row in rows if (d:=_dt(row.get("date"))) and d<kickoff]
    last = max(dates) if dates else None
    rest = (kickoff-last).days if last else None
    n7 = sum(1 for d in dates if (kickoff-d).total_seconds()<=7*86400)
    n14 = sum(1 for d in dates if (kickoff-d).total_seconds()<=14*86400)
    category = "indisponible" if rest is None else "élevée" if rest<=2 or n7>=3 or n14>=4 else "réduite" if rest<=4 or n7>=2 or n14>=3 else "repos favorable" if 5<=rest<=7 and n7<=1 and n14<=2 else "normal"
    points = -3 if category=="élevée" else -2 if category=="réduite" else 1.5 if category=="repos favorable" and rest>=6 else 1 if category=="repos favorable" else 0
    return {"category":category,"rest_days":rest,"matches_7d":n7,"matches_14d":n14,"points":points}


def _weather_adjustment(match_id: str, kickoff: datetime, market: str, base: Path, now: datetime) -> dict:
    record = _read(base / "data/processed/weather" / f"{match_id}.json", {})
    hour = record.get("forecast_hour") or {}
    forecast_time = _dt(hour.get("time_utc") or hour.get("time_local"))
    retrieved = _dt(record.get("retrieved_at_utc") or record.get("updated_at_utc"))
    valid = bool(record and (record.get("stadium") or {}).get("status")=="verified" and forecast_time and abs((forecast_time-kickoff).total_seconds())<=7200 and retrieved and (now-retrieved).total_seconds()<=48*3600)
    if not valid:
        return {"valid":False,"points":0,"reasons":[]}
    points,reasons=0.0,[]
    def add(reason, amount):
        nonlocal points
        points+=amount; reasons.append({"reason":reason,"points":amount})
    precip=hour.get("precipitation",hour.get("rain",0))
    if _finite(precip): add("Pluie forte",-2) if float(precip)>=5 else add("Pluie significative",-1) if float(precip)>=2 else None
    wind,gust=hour.get("wind_speed_10m"),hour.get("wind_gusts_10m")
    if _finite(wind) and float(wind)>=30:add("Vent soutenu",-1.5)
    if _finite(gust) and float(gust)>=50:add("Rafales fortes",-2)
    snow=hour.get("snowfall")
    if _finite(snow) and float(snow)>0:add("Neige",-1.5)
    code=hour.get("weather_code")
    if _finite(code) and int(code) in (45,48):add("Brouillard dense",-0.75)
    if _finite(code) and int(code)>=95:add("Orage sévère",-2)
    temps=[float(v) for v in (hour.get("temperature_2m"),hour.get("apparent_temperature")) if _finite(v)]
    if temps:
        heat=max(temps); cold=min(temps)
        if heat>=35:add("Chaleur extrême",-1 if market=="over_1_5" else -2 if market=="over_2_5" else -1.5)
        elif heat>=30:add("Forte chaleur",-0.5 if market=="over_1_5" else -1)
        if cold<=0:add("Froid extrême",-1 if market=="over_1_5" else -1.5 if market=="over_2_5" else -1)
        elif cold<=4:add("Froid marqué",-0.5)
    cap={"over_1_5":2,"over_2_5":4,"btts":3.5}[market]
    return {"valid":True,"points":max(-cap,min(0,points)),"reasons":reasons,"forecast_hour":hour}


def _contextual_predictions(base_markets: dict, match: dict, v3: dict, kickoff: datetime, base: Path, now: datetime,
                            recent_form: dict, analytics: dict) -> tuple[dict,dict]:
    names=[str(match.get("home_team") or ""),str(match.get("away_team") or "")]
    ids=[str(match.get("home_team_id") or ""),str(match.get("away_team_id") or "")]
    diagnostics=[_team_context(ids[i],names[i],str(match.get("competition_slug") or ""),str(match.get("season") or ""),kickoff,analytics) for i in range(2)]
    fatigue=[_fatigue(name,kickoff,recent_form) for name in names]
    raw_fatigue=sum(float(x["points"]) for x in fatigue)
    fatigue_total=max(-5,min(2.5,raw_fatigue))
    both_decline=all(d.get("status")!="insufficient" and d.get("offense")=="défavorable" for d in diagnostics)
    result,breakdown={},{}
    for market in MARKETS:
        raw_dyn=sum(_dynamic_points(d, market) for d in diagnostics)
        dyn=max(-8,min(8,raw_dyn))
        weather=_weather_adjustment(str(match.get("match_id") or ""),kickoff,market,base,now)
        total=max(-13,min(10,dyn+fatigue_total+weather["points"]))
        base_yes=float(base_markets[market]["probability_yes"])
        adjusted_yes=max(1,min(99,round(base_yes+total,2)))
        adjusted_no=round(100-adjusted_yes,2)
        prediction="OUI" if adjusted_yes>=THRESHOLD else "NON"
        result[market]={"probability_yes":adjusted_yes,"probability_no":adjusted_no,"prediction":prediction,"prediction_probability":max(adjusted_yes,adjusted_no),"threshold":THRESHOLD}
        breakdown[market]={"base_probability_yes":base_yes,"dynamic_adjustment":dyn,"fatigue_adjustment":fatigue_total,"weather_adjustment":weather["points"],"total_adjustment":total,"weather":weather,"team_diagnostics":diagnostics,"fatigue":fatigue,"both_offense_decline":both_decline,"probability_stage":"final_after_context_adjustments"}
    return result,breakdown


def _evaluate(record: dict, rows: list[dict]) -> bool:
    actual = record.get("actual") if isinstance(record.get("actual"), dict) else {}
    hs, away = actual.get("home_score"), actual.get("away_score")
    if _valid_score(hs) and _valid_score(away):
        results = {"over_1_5":"OUI" if hs+away>=2 else "NON","over_2_5":"OUI" if hs+away>=3 else "NON","btts":"OUI" if hs>=1 and away>=1 else "NON"}
        record["evaluation"] = {market:{"actual":outcome,"prediction":record["prediction"][market]["prediction"],"success":record["prediction"][market]["prediction"]==outcome} for market,outcome in results.items()}
        record["evaluation_status"]="evaluated"
        return True
    if record.get("evaluation_status")=="evaluated": return False
    mid=str(record.get("match_id") or "")
    for row in rows:
        if str(row.get("match_id") or row.get("provider_match_id") or "")!=mid:continue
        provider=row.get("provider_record") if isinstance(row.get("provider_record"),dict) else {}
        hs=row.get("home_score",provider.get("score_home")); away=row.get("away_score",provider.get("score_away"))
        status=str(row.get("status") or provider.get("status") or "").strip().lower().replace("-","_").replace(" ","_")
        if status not in FINISHED_STATUSES or not (_valid_score(hs) and _valid_score(away)):return False
        record["actual"]={"home_score":hs,"away_score":away}
        return _evaluate(record,[])
    return False


def build_archive(root: Path | str | None = None, now: datetime | None = None, archive_path: Path | None = None) -> dict:
    from pronofoot.status import ROOT
    base=Path(root) if root is not None else ROOT
    current=(now or datetime.now(UTC)).astimezone(UTC)
    archive_file=base/(archive_path or ARCHIVE)
    # One-time bootstrap only: seed the initial V3 history from all available
    # V2 snapshots, including already evaluated fixtures. Every later run is
    # fully independent and never reads the V2 archive again.
    old_archive=_read(archive_file,{})
    old_records=old_archive.get("records",[]) if isinstance(old_archive,dict) else []
    indexed={str(rec.get("match_id")):rec for rec in old_records
             if isinstance(rec,dict) and rec.get("match_id")}
    bootstrap_completed=bool(old_archive.get("initial_history_bootstrap_completed")) if isinstance(old_archive,dict) else False
    bootstrap_imported=0
    if not bootstrap_completed:
        v2_archive=_read(base/"data/processed/prediction-history-v2-poisson.json",{})
        v2_records=v2_archive.get("records") if isinstance(v2_archive,dict) else None
        if isinstance(v2_records,list):
            for source in v2_records:
                if not isinstance(source,dict):continue
                mid=str(source.get("match_id") or "")
                if not mid or mid in indexed:continue
                source_prediction=source.get("prediction") if isinstance(source.get("prediction"),dict) else {}
                base_prediction={market:source_prediction[market] for market in MARKETS
                                 if isinstance(source_prediction.get(market),dict)}
                if len(base_prediction)!=len(MARKETS):continue
                indexed[mid]={
                    "match_id":mid,"competition_slug":source.get("competition_slug"),
                    "season":source.get("season"),"kickoff_utc":source.get("kickoff_utc"),
                    "home_team":source.get("home_team"),"away_team":source.get("away_team"),
                    "snapshot_at_utc":source.get("snapshot_at_utc"),
                    "snapshot_stage":source.get("snapshot_stage") or "initial_history_bootstrap",
                    "source_type":"bootstrap_from_v2_initial_history",
                    "bootstrap_source_engine":"V2",
                    "probability_stage":"bootstrap_v2_base_not_context_adjusted",
                    "context_adjustments_archived":False,
                    "model":source.get("model"),"lambda_home":source.get("lambda_home"),
                    "lambda_away":source.get("lambda_away"),"lambda_total":source.get("lambda_total"),
                    "threshold":source.get("threshold",THRESHOLD),
                    "calibration_status":source.get("calibration_status","not_calibrated"),
                    "base_prediction":base_prediction,"prediction":base_prediction,
                    "actual":source.get("actual") or {"home_score":None,"away_score":None},
                    "evaluation_status":source.get("evaluation_status","pending"),
                    "evaluation":source.get("evaluation",{})
                }
                bootstrap_imported+=1
            bootstrap_completed=True
    goal_payload=_read(base/"data/processed/goal-predictions.json",{})
    goal_matches=goal_payload.get("matches",{}) if isinstance(goal_payload,dict) else {}
    recent_form=_read(base/"data/processed/recent-form.json",{})
    analytics=_load_analytics(base)
    created=0; missing_v3=0
    for raw_mid,goal_match in goal_matches.items():
        if not isinstance(goal_match,dict):continue
        mid=str(raw_mid)
        if not mid or mid in indexed:continue
        kickoff=_dt(goal_match.get("kickoff_utc"))
        if not kickoff or kickoff<=current or (kickoff.date()-current.date()).days!=1:continue
        # Compute V3's own Poisson base probabilities from expected-goals
        # features; do not consume V2's prediction payload or history.
        v3=goal_match.get("expected_goals")
        if not isinstance(v3,dict) or v3.get("status")!="estimated":
            missing_v3+=1;continue
        lh,la=v3.get("lambda_home"),v3.get("lambda_away")
        try:
            markets=_probabilities(lh,la)
        except (TypeError,ValueError,OverflowError):
            missing_v3+=1;continue
        match={**goal_match,"match_id":mid}
        # Live context requires team IDs. If unavailable, diagnostics safely neutralize rather than fabricate.
        if not match.get("home_team_id") or not match.get("away_team_id"):
            for key in ("home_team_id","away_team_id"):
                match.setdefault(key,"")
        try:
            base_prediction={}
            for market in MARKETS:
                item=markets.get(market)
                if not isinstance(item,dict):raise ValueError("Missing V3 market")
                yes,no=float(item["probability_yes"]),float(item["probability_no"])
                if not math.isfinite(yes) or not math.isfinite(no):raise ValueError("Invalid probabilities")
                base_prediction[market]={"probability_yes":round(yes,2),"probability_no":round(no,2),"prediction":str(item.get("prediction") or ("OUI" if yes>=THRESHOLD else "NON")),"prediction_probability":float(item.get("prediction_probability",max(yes,no))),"threshold":int(item.get("threshold",THRESHOLD))}
            if not math.isfinite(float(lh)) or not math.isfinite(float(la)):raise ValueError("Invalid lambdas")
            prediction,context=_contextual_predictions(base_prediction,match,v3,kickoff,base,current,recent_form,analytics)
        except (TypeError,ValueError,KeyError,OverflowError):
            missing_v3+=1;continue
        indexed[mid]={"match_id":mid,"competition_slug":goal_match.get("competition_slug"),"season":goal_match.get("season"),"kickoff_utc":goal_match.get("kickoff_utc"),"home_team":goal_match.get("home_team"),"away_team":goal_match.get("away_team"),"home_team_id":goal_match.get("home_team_id"),"away_team_id":goal_match.get("away_team_id"),"snapshot_at_utc":current.isoformat().replace("+00:00","Z"),"snapshot_stage":"J-1","source_type":"v3_live_base_plus_context_recalculated","probability_stage":"final_after_context_adjustments","context_adjustments_archived":True,"model":v3.get("model"),"lambda_home":lh,"lambda_away":la,"lambda_total":v3.get("total_expected_goals",float(lh)+float(la)),"threshold":THRESHOLD,"calibration_status":v3.get("calibration_status","not_calibrated"),"base_prediction":base_prediction,"context_adjustments":context,"prediction":prediction,"actual":{"home_score":None,"away_score":None},"evaluation_status":"pending"}
        created+=1
    match_rows={}
    for file in (base/"data/processed/matches").glob("*.json"):
        rows=_read(file,[])
        if isinstance(rows,list):match_rows[file.stem]=[r for r in rows if isinstance(r,dict)]
    evaluated_now=0
    for rec in indexed.values():
        slug=str(rec.get("competition_slug") or rec.get("competition") or "")
        if _evaluate(rec,match_rows.get(slug,[])):evaluated_now+=1
    records=sorted(indexed.values(),key=lambda r:str(r.get("kickoff_utc") or ""),reverse=True)
    payload={"schema_version":3,"engine":"V3","model":"v3_snapshot_lambdas_poisson_markets_context_v1","generated_at_utc":current.isoformat().replace("+00:00","Z"),"description":"Archive V3 : import V2 strictement ponctuel pour constituer l’historique initial, puis sélection autonome des matchs J-1 depuis goal-predictions.json, probabilités Poisson propres depuis les lambdas, ajustements contextuels et évaluations V3. Les lignes importées sont explicitement marquées comme base V2 non contextualisée; aucun nouvel import V2 après le bootstrap.","markets":list(MARKETS),"threshold":THRESHOLD,"calibration_status":"not_calibrated","records":records,"snapshots_created_this_run":created,"snapshots_preserved":len(indexed)-created,"evaluated_this_run":evaluated_now,"upcoming_matches_without_v3_prediction":missing_v3,"initial_history_bootstrap_completed":bootstrap_completed,"initial_history_bootstrap_imported_this_run":bootstrap_imported,"initial_history_bootstrap_source":"prediction-history-v2-poisson.json" if bootstrap_completed else None}
    archive_file.parent.mkdir(parents=True,exist_ok=True)
    archive_file.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    return payload


def main():
    payload=build_archive()
    pending=sum(r.get("evaluation_status")=="pending" for r in payload["records"])
    evaluated=sum(r.get("evaluation_status")=="evaluated" for r in payload["records"])
    print(f"Archive V3 : {len(payload['records'])} matchs, {pending} pending, {evaluated} évalués; {payload.get('snapshots_created_this_run',0)} importés.")


if __name__=="__main__":
    main()
