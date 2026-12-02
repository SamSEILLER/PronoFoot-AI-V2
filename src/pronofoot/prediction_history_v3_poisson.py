"""Maintain a permanent V3 Poisson archive with final contextual probabilities."""
from __future__ import annotations

import json
import math
import unicodedata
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


def _dynamic_points(diag: dict, market: str = "btts") -> int:
    """Apply the canonical goal-potential diagnostics without any direction inversion."""
    if not diag or diag.get("status") == "insufficient":
        return 0
    offense = diag.get("offense")
    defense = diag.get("defense")
    # Convention commune aux trois marchés : defense décrit directement
    # son effet sur le potentiel de buts (hausse encaissés/xGA = favorable).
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


def _normalize_team_key(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", str(value or "").casefold())
    return " ".join("".join(ch for ch in normalized if not unicodedata.combining(ch)).split())


def _normalize_player_key(value: Any) -> str:
    normalized = unicodedata.normalize("NFKD", str(value or "").casefold())
    return " ".join("".join(ch for ch in normalized if not unicodedata.combining(ch)).split())


def _load_match_analytics(base: Path) -> dict[str, dict]:
    """Load partitioned recent-match shot events indexed by competition."""
    manifest = _read(base / "data/processed/match-analytics-manifest.json", {})
    result: dict[str, dict] = {}
    for partition in manifest.get("partitions", []) if isinstance(manifest, dict) else []:
        slug = str(partition.get("competition_id") or "")
        if not slug:
            continue
        teams: dict[str, dict] = {}
        matches: dict[str, dict] = {}
        for file_info in partition.get("files", []):
            relative = str(file_info.get("path") or "")
            if not relative or relative.startswith("/") or ".." in Path(relative).parts:
                continue
            payload = _read(base / "data/processed/match-analytics" / relative, {})
            for team in payload.get("teams", []) if isinstance(payload, dict) else []:
                team_id = str(team.get("team_id") or "")
                if team_id:
                    existing = teams.setdefault(team_id, dict(team))
                    ids = list(dict.fromkeys([*(existing.get("recent_match_ids") or []), *(team.get("recent_match_ids") or [])]))
                    existing["recent_match_ids"] = ids
            for match in payload.get("matches", []) if isinstance(payload, dict) else []:
                match_id = str(match.get("match_id") or "")
                if match_id:
                    matches[match_id] = match
        result[slug] = {"teams": teams, "matches": matches}
    return result


def _scorer_absence_adjustment(
    match: dict, kickoff: datetime, analytics_index: dict[str, dict],
    availability_index: dict[str, dict],
) -> dict:
    """Penalize only confirmed unavailable players who scored in the team's last 10 matches."""
    mid = str(match.get("match_id") or "")
    availability = availability_index.get(mid)
    competition = analytics_index.get(str(match.get("competition_slug") or ""))
    if not availability or not competition:
        return {"points": 0, "unavailable": [], "scorers": [], "coverage": "unavailable"}

    facts: dict[tuple[str, str], dict] = {}
    observations = list(availability.get("previous_observations") or []) + [availability]
    for observation in observations:
        if not isinstance(observation, dict):
            continue
        checked = observation.get("checked_at_utc") or ""
        for fact in observation.get("facts") or []:
            if not isinstance(fact, dict) or fact.get("team_side") not in {"home", "away"}:
                continue
            player_key = _normalize_player_key(fact.get("player_name"))
            if not player_key:
                continue
            key = (str(fact["team_side"]), player_key)
            stamp = str(fact.get("fact_checked_at_utc") or checked)
            previous = facts.get(key)
            if previous is None or stamp >= str(previous.get("_effective_at") or ""):
                facts[key] = {**fact, "_effective_at": stamp}

    scorers: list[dict] = []
    unavailable: list[dict] = []
    any_goal_data = False
    for side in ("home", "away"):
        team_id = str(match.get(side + "_team_id") or "")
        if not team_id:
            continue
        team = competition["teams"].get(team_id) or {}
        recent_ids = team.get("recent_match_ids") or []
        previous_matches = []
        for previous_id in recent_ids:
            previous = competition["matches"].get(str(previous_id))
            previous_kickoff = _dt(previous.get("kickoff_utc")) if isinstance(previous, dict) else None
            if previous and previous_kickoff and previous_kickoff < kickoff:
                previous_matches.append(previous)
        previous_matches.sort(key=lambda item: str(item.get("kickoff_utc") or ""), reverse=True)
        team_scorers: dict[str, dict] = {}
        for previous in previous_matches[:10]:
            if previous.get("shots_status") != "available":
                continue
            periods = (previous.get("shots") or {}).get("periods") or []
            if not isinstance(periods, list):
                continue
            any_goal_data = True
            for period in periods:
                for shot in period.get("shots") or []:
                    if (str(shot.get("event_type") or "").casefold() != "goal"
                            or str(shot.get("team_id") or "") != team_id):
                        continue
                    player = shot.get("player") if isinstance(shot.get("player"), dict) else {}
                    player_name = str(player.get("name") or "")
                    player_key = _normalize_player_key(player_name)
                    if player_key:
                        team_scorers[player_key] = {"name": player_name, "player_id": player.get("id"), "team_side": side}
        for player_key, player in team_scorers.items():
            scorers.append(player)
            fact = facts.get((side, player_key))
            if fact and fact.get("status") == "unavailable" and fact.get("confidence") == "confirmed":
                unavailable.append({**player, "category": fact.get("category"), "details": fact.get("details"), "source_url": fact.get("source_url")})

    return {
        "points": -5 * len(unavailable),
        "unavailable": unavailable,
        "scorers": scorers,
        "coverage": "available" if any_goal_data else "unavailable",
    }


def _fatigue(team_name: str, kickoff: datetime, recent_form: dict) -> dict:
    teams = recent_form.get("teams") or {}
    target = _normalize_team_key(team_name)
    team_data = next((value for key, value in teams.items() if _normalize_team_key(key) == target), {})
    rows = team_data.get("matches") or []
    dates = [d for row in rows if (d:=_dt(row.get("date"))) and d<kickoff]
    last = max(dates) if dates else None
    rest = (kickoff-last).days if last else None
    # Fatigue is intentionally based only on the seven days preceding kickoff.
    n7 = sum(1 for d in dates if (kickoff-d).total_seconds()<=7*86400)
    category = "indisponible" if rest is None else "élevée" if rest<=2 or n7>=3 else "réduite" if rest<=4 or n7>=2 else "repos favorable" if 5<=rest<=7 and n7<=1 else "normal"
    points = -5 if category=="élevée" else -2.5 if category=="réduite" else 1.5 if category=="repos favorable" and rest>=6 else 1 if category=="repos favorable" else 0
    return {"category":category,"rest_days":rest,"matches_7d":n7,"points":points}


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
    if _finite(precip): add("Pluie forte",-4) if float(precip)>=5 else add("Pluie significative",-2) if float(precip)>=2 else None
    wind,gust=hour.get("wind_speed_10m"),hour.get("wind_gusts_10m")
    if _finite(wind) and float(wind)>=30:add("Vent soutenu",-2)
    if _finite(gust) and float(gust)>=50:add("Rafales fortes",-4)
    snow=hour.get("snowfall")
    if _finite(snow) and float(snow)>0:add("Neige",-4)
    code=hour.get("weather_code")
    if _finite(code) and int(code) in (45,48):add("Brouillard dense",-2)
    if _finite(code) and int(code)>=95:add("Orage sévère",-4)
    temps=[float(v) for v in (hour.get("temperature_2m"),hour.get("apparent_temperature")) if _finite(v)]
    if temps:
        heat=max(temps); cold=min(temps)
        if heat>=35:add("Chaleur extrême",-4)
        elif heat>=30:add("Forte chaleur",-2)
        if cold<=0:add("Froid extrême",-4)
        elif cold<=4:add("Froid marqué",-2)
    return {"valid":True,"points":max(-8,min(0,points)),"reasons":reasons,"forecast_hour":hour}


def _contextual_predictions(base_markets: dict, match: dict, v3: dict, kickoff: datetime, base: Path, now: datetime,
                            recent_form: dict, analytics: dict, team_diagnostics: list[dict] | None = None,
                            availability_index: dict[str, dict] | None = None) -> tuple[dict,dict]:
    names=[str(match.get("home_team") or ""),str(match.get("away_team") or "")]
    diagnostics=team_diagnostics if isinstance(team_diagnostics,list) and len(team_diagnostics)==2 else [
        {"status":"insufficient","offense":"neutral","defense":"neutral","label":"Diagnostics indépendants indisponibles"},
        {"status":"insufficient","offense":"neutral","defense":"neutral","label":"Diagnostics indépendants indisponibles"},
    ]
    fatigue=[_fatigue(name,kickoff,recent_form) for name in names]
    raw_fatigue=sum(float(x["points"]) for x in fatigue)
    fatigue_total=max(-5,min(2.5,raw_fatigue))
    scorer_absence=_scorer_absence_adjustment(match,kickoff,analytics,availability_index or {})
    scorer_points=int(scorer_absence["points"])
    both_decline=all(d.get("status")!="insufficient" and d.get("offense")=="défavorable" for d in diagnostics)
    result,breakdown={},{}
    for market in MARKETS:
        raw_dyn=sum(_dynamic_points(d, market) for d in diagnostics)
        dyn=max(-8,min(8,raw_dyn))
        weather=_weather_adjustment(str(match.get("match_id") or ""),kickoff,market,base,now)
        contextual_total=max(-13,min(10,dyn+fatigue_total+weather["points"]))
        total=contextual_total+scorer_points
        base_yes=float(base_markets[market]["probability_yes"])
        adjusted_yes=max(1,min(99,round(base_yes+total,2)))
        adjusted_no=round(100-adjusted_yes,2)
        prediction="OUI" if adjusted_yes>=THRESHOLD else "NON"
        result[market]={"probability_yes":adjusted_yes,"probability_no":adjusted_no,"prediction":prediction,"prediction_probability":max(adjusted_yes,adjusted_no),"threshold":THRESHOLD}
        breakdown[market]={"base_probability_yes":base_yes,"dynamic_adjustment":dyn,"fatigue_adjustment":fatigue_total,"weather_adjustment":weather["points"],"scorer_absence_adjustment":scorer_points,"unavailable_goal_scorers":scorer_absence["unavailable"],"scorer_absence_coverage":scorer_absence["coverage"],"contextual_adjustment_before_scorers":contextual_total,"total_adjustment":total,"weather":weather,"team_diagnostics":diagnostics,"fatigue":fatigue,"both_offense_decline":both_decline,"probability_stage":"final_after_context_adjustments"}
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
    diagnostics_payload=_read(base/"data/processed/team-diagnostics.json",{})
    diagnostics_by_match=diagnostics_payload.get("matches",{}) if isinstance(diagnostics_payload,dict) else {}
    analytics_index=_load_match_analytics(base)
    availability_payload=_read(base/"data/processed/player-availability/chatgpt-latest.json",{})
    availability_index={str(item.get("match_id") or ""):item for item in availability_payload.get("records",[])
                        if isinstance(item,dict) and item.get("match_id")} if isinstance(availability_payload,dict) else {}
    # Backfill the archive from the independent feed; never classify here.
    for mid, record in indexed.items():
        shared = diagnostics_by_match.get(mid) if isinstance(diagnostics_by_match, dict) else None
        teams = shared.get("teams") if isinstance(shared, dict) else None
        if isinstance(teams, list) and len(teams) == 2:
            record["team_diagnostics"] = teams

    # Pending future V3 snapshots must receive the current context barèmes on
    # every rebuild. Otherwise an old archived snapshot would bypass updated
    # weather/fatigue/dynamic rules in the consolidated feed.
    refreshed=0
    for mid, record in indexed.items():
        kickoff=_dt(record.get("kickoff_utc"))
        if (record.get("evaluation_status") != "pending" or not kickoff or kickoff <= current
                or record.get("source_type") != "v3_live_base_plus_context_recalculated"
                or record.get("context_adjustments_archived") is not True):
            continue
        base_prediction=record.get("base_prediction")
        if not isinstance(base_prediction,dict) or any(not isinstance(base_prediction.get(m),dict) for m in MARKETS):
            continue
        lh,la=record.get("lambda_home"),record.get("lambda_away")
        if not _finite(lh) or not _finite(la):
            continue
        shared=diagnostics_by_match.get(mid) if isinstance(diagnostics_by_match,dict) else None
        team_diagnostics=shared.get("teams") if isinstance(shared,dict) else record.get("team_diagnostics")
        if not isinstance(team_diagnostics,list) or len(team_diagnostics)!=2:
            team_diagnostics=[
                {"status":"insufficient","offense":"neutral","defense":"neutral","label":"Diagnostics indépendants indisponibles"},
                {"status":"insufficient","offense":"neutral","defense":"neutral","label":"Diagnostics indépendants indisponibles"},
            ]
        goal_match=goal_matches.get(mid) if isinstance(goal_matches.get(mid),dict) else {}
        match={**record,**goal_match,"match_id":mid}
        match.setdefault("home_team_id",record.get("home_team_id") or "")
        match.setdefault("away_team_id",record.get("away_team_id") or "")
        v3_context={"status":"estimated","lambda_home":float(lh),"lambda_away":float(la),
                    "model":record.get("model"),"total_expected_goals":record.get("lambda_total")}
        try:
            prediction,context=_contextual_predictions(
                base_prediction,match,v3_context,kickoff,base,current,recent_form,analytics_index,team_diagnostics,availability_index
            )
        except (TypeError,ValueError,KeyError,OverflowError):
            continue
        record.update({
            "team_diagnostics":team_diagnostics,
            "context_adjustments":context,
            "prediction":prediction,
            "snapshot_at_utc":current.isoformat().replace("+00:00","Z"),
            "context_recalculated_at_utc":current.isoformat().replace("+00:00","Z"),
        })
        refreshed+=1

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
            shared_record=diagnostics_by_match.get(mid) if isinstance(diagnostics_by_match,dict) else None
            team_diagnostics=shared_record.get("teams") if isinstance(shared_record,dict) else None
            if not isinstance(team_diagnostics,list) or len(team_diagnostics)!=2:
                team_diagnostics=[
                    {"status":"insufficient","offense":"neutral","defense":"neutral","label":"Diagnostics indépendants indisponibles"},
                    {"status":"insufficient","offense":"neutral","defense":"neutral","label":"Diagnostics indépendants indisponibles"},
                ]
            prediction,context=_contextual_predictions(base_prediction,match,v3,kickoff,base,current,recent_form,analytics_index,team_diagnostics,availability_index)
        except (TypeError,ValueError,KeyError,OverflowError):
            missing_v3+=1;continue
        indexed[mid]={"match_id":mid,"competition_slug":goal_match.get("competition_slug"),"season":goal_match.get("season"),"kickoff_utc":goal_match.get("kickoff_utc"),"home_team":goal_match.get("home_team"),"away_team":goal_match.get("away_team"),"home_team_id":goal_match.get("home_team_id"),"away_team_id":goal_match.get("away_team_id"),"snapshot_at_utc":current.isoformat().replace("+00:00","Z"),"snapshot_stage":"J-1","source_type":"v3_live_base_plus_context_recalculated","probability_stage":"final_after_context_adjustments","context_adjustments_archived":True,"model":v3.get("model"),"lambda_home":lh,"lambda_away":la,"lambda_total":v3.get("total_expected_goals",float(lh)+float(la)),"threshold":THRESHOLD,"calibration_status":v3.get("calibration_status","not_calibrated"),"base_prediction":base_prediction,"team_diagnostics":team_diagnostics,"context_adjustments":context,"prediction":prediction,"actual":{"home_score":None,"away_score":None},"evaluation_status":"pending"}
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
    payload={"schema_version":3,"engine":"V3","model":"v3_snapshot_lambdas_poisson_markets_context_v1","generated_at_utc":current.isoformat().replace("+00:00","Z"),"description":"Archive V3 : import V2 strictement ponctuel pour constituer l’historique initial, puis sélection autonome des matchs J-1 depuis goal-predictions.json, probabilités Poisson propres depuis les lambdas, ajustements contextuels et évaluations V3. Les lignes importées sont explicitement marquées comme base V2 non contextualisée; aucun nouvel import V2 après le bootstrap.","markets":list(MARKETS),"threshold":THRESHOLD,"calibration_status":"not_calibrated","records":records,"snapshots_created_this_run":created,"snapshots_refreshed_this_run":refreshed,"snapshots_preserved":len(indexed)-created-refreshed,"evaluated_this_run":evaluated_now,"upcoming_matches_without_v3_prediction":missing_v3,"initial_history_bootstrap_completed":bootstrap_completed,"initial_history_bootstrap_imported_this_run":bootstrap_imported,"initial_history_bootstrap_source":"prediction-history-v2-poisson.json" if bootstrap_completed else None}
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
