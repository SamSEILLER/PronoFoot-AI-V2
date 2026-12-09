from datetime import UTC, datetime
from pronofoot.over_2_5_v2_3 import DEFAULT_CONFIG, _weather_assessment, adjust_probability

def test_o25_threshold_is_70_and_inclusive():
    assert DEFAULT_CONFIG["selection"]["minimum_probability_pct"] == 70.0
    assert adjust_probability(70,{"status":"available"},70)["selection"] == "OUI"

def test_weather_is_diagnostic_and_does_not_change_probability():
    weather={"status":"available","adverse_signals":["vent fort"],"signals":{"wind_speed_10m":45}}
    result=adjust_probability(74.25,weather,70)
    assert result["base_probability_yes"] == 74.25
    assert result["weather_adjustment_points"] == 0
    assert result["probability_yes"] == 74.25
    assert result["selection"] == "OUI"

def test_weather_requires_forecast_close_to_kickoff():
    kickoff=datetime(2026,12,10,tzinfo=UTC)
    payload={"forecast_hour":{"time_utc":"2026-12-10T03:00:00Z"}}
    assert _weather_assessment(payload,kickoff)["status"] == "unevaluated"
