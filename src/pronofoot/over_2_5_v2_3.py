"""O25 V2.3 — O25 V2 baseline plus qualitative weather criterion only."""
from __future__ import annotations
import json
from datetime import UTC, datetime
from pathlib import Path
from pronofoot.status import ROOT
from pronofoot.selection_rules import NO_RULE_TEXT, apply_frequency_selection

DEFAULT_CONFIG={"schema_version":1,"engine":"O25 V2.3","market":"over_2_5",
                "selection":{"minimum_probability_pct":70.0}}

def _read(path: Path) -> dict:
    try:
        value=json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value,dict) else {}
    except (OSError,ValueError):
        return {}

def _weather_assessment(payload: dict|None, kickoff: datetime|None) -> dict:
    if not isinstance(payload,dict):
        return {"status":"unevaluated","diagnostic":"météo indisponible","signals":{}}
    forecast=payload.get("forecast_hour")
    if not isinstance(forecast,dict):
        return {"status":"unevaluated","diagnostic":"prévision horaire absente","signals":{}}
    def parse(value):
        try:
            result=datetime.fromisoformat(str(value).replace("Z","+00:00"))
            return result.astimezone(UTC) if result.tzinfo else None
        except (ValueError,TypeError):
            return None
    forecast_time=forecast.get("time_utc")
    forecast_dt=parse(forecast_time)
    retrieved=payload.get("retrieved_at_utc") or payload.get("updated_at_utc")
    if not forecast_dt or not kickoff or abs((forecast_dt-kickoff).total_seconds())>5400:
        return {"status":"unevaluated","diagnostic":"créneau météo trop éloigné du coup d'envoi","signals":{}}
    def num(key):
        value=forecast.get(key)
        return float(value) if isinstance(value,(int,float)) and not isinstance(value,bool) else None
    signals={key:num(key) for key in ("temperature_2m","precipitation_probability","precipitation",
        "snowfall","wind_speed_10m","wind_gusts_10m","weather_code")}
    adverse=[]
    t=signals["temperature_2m"]; rain=signals["precipitation"]; pop=signals["precipitation_probability"]
    snow=signals["snowfall"]; wind=signals["wind_speed_10m"]; gust=signals["wind_gusts_10m"]; code=signals["weather_code"]
    if t is not None and (t>=30 or t<=0): adverse.append("température extrême")
    if rain is not None and rain>=2: adverse.append("pluie soutenue")
    if pop is not None and pop>=80: adverse.append("fort risque de précipitations")
    if snow is not None and snow>0: adverse.append("neige")
    if wind is not None and wind>=40: adverse.append("vent fort")
    if gust is not None and gust>=60: adverse.append("rafales fortes")
    if code is not None and int(code) in {71,73,75,77,85,86,95,96,99}: adverse.append("phénomène météo marqué (code WMO)")
    missing=[key for key,value in signals.items() if value is None]
    return {"status":"partial" if missing else "available",
        "diagnostic":"conditions potentiellement défavorables" if adverse else "aucun signal météo sévère détecté",
        "adverse_signals":sorted(set(adverse)),"missing_variables":missing,"signals":signals,
        "retrieved_at_utc":retrieved,"forecast_time_utc":forecast_time,
        "forecast_horizon":payload.get("collection_stage"),
        "location_status":(payload.get("stadium") or {}).get("status"),
        "location_source":(payload.get("stadium") or {}).get("location_source"),
        "provider":payload.get("provider","Open-Meteo")}

def adjust_probability(base: float, weather: dict, threshold: float=70.0) -> dict:
    final=round(max(0.0,min(100.0,float(base))),2)
    return {"status":"available","market":"over_2_5","base_probability_yes":round(float(base),2),
        "weather_adjustment_points":0.0,"weather":weather,"probability_yes":final,
        "probability_no":round(100-final,2),"threshold_pct":threshold,
        "selection":"OUI" if final >= threshold else "NON" if final <= 100 - threshold else "NEUTRE" if final <= 100 - threshold else "NEUTRE","calibration_status":"not_calibrated",
        "probability_note":"La météo est un facteur qualitatif ; aucun poids n'est appliqué avant validation historique."}

def build_predictions(root: Path|str|None=None) -> dict:
    base=Path(root) if root is not None else ROOT
    config=_read(base/"config/o25-v2-3.json") or DEFAULT_CONFIG
    threshold=float(config.get("selection",{}).get("minimum_probability_pct",70))
    source=_read(base/"data/processed/o25-v2-predictions.json")
    weather_dir=base/"data/processed/weather"
    out={}
    for mid,item in source.get("matches",{}).items():
        if not isinstance(item,dict): continue
        try:
            kickoff=datetime.fromisoformat(str(item.get("kickoff_utc")).replace("Z","+00:00")).astimezone(UTC)
        except (ValueError,TypeError):
            out[str(mid)]={"match_id":str(mid),"status":"unavailable","reason":"invalid_kickoff"}
            continue
        if item.get("status")!="available" or not isinstance(item.get("probability_yes"),(int,float)):
            out[str(mid)]={"match_id":str(mid),"status":"unavailable","reason":"o25_v2_unavailable"}
            continue
        weather=_weather_assessment(_read(weather_dir/f"{mid}.json"),kickoff)
        result=adjust_probability(float(item["probability_yes"]),weather,threshold)
        result=apply_frequency_selection(result,item.get("historical_frequencies"),threshold,"over_2_5")
        out[str(mid)]={"match_id":str(mid),"competition_slug":item.get("competition_slug"),
            "season":item.get("season"),"kickoff_utc":item.get("kickoff_utc"),
            "home_team":item.get("home_team"),"away_team":item.get("away_team"),
            "expected_goals":item.get("expected_goals",{}),**result,"base_engine":"O25 V2"}
    available=sum(x.get("status")=="available" for x in out.values())
    evaluated=sum(x.get("status")=="available" and x["weather"]["status"] in {"available","partial"} for x in out.values())
    return {"schema_version":1,"engine":"O25 V2.3","model":"o25_v2_3_baseline_weather_only",
        "generated_at_utc":datetime.now(UTC).isoformat().replace("+00:00","Z"),
        "threshold":threshold,"base_engine":"O25 V2","weather_method":"open_meteo_hourly_kickoff_forecast",
        "calibration_status":"not_calibrated","matches":out,
        "quality":{"matches_total":len(out),"matches_available":available,
            "matches_with_weather_evaluated":evaluated,"matches_weather_unevaluated":available-evaluated}}

def main():
    payload=build_predictions()
    output=ROOT/"data/processed/o25-v2-3-predictions.json"
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(f"O25 V2.3 : {payload['quality']['matches_available']}/{payload['quality']['matches_total']} prédictions; météo évaluée {payload['quality']['matches_with_weather_evaluated']}.")
if __name__=="__main__": main()
