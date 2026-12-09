from datetime import UTC, datetime
from pronofoot.over_1_5_v3_3 import _weather_assessment, adjust_probability


def test_v33_does_not_apply_unvalidated_weather_weight():
    weather = {"status": "available", "diagnostic": "conditions potentiellement défavorables"}
    result = adjust_probability(72.5, weather, 65.0)
    assert result["probability_yes"] == 72.5
    assert result["weather_adjustment_points"] == 0.0
    assert result["selection"] == "OUI"


def test_v33_marks_missing_weather_as_unevaluated():
    result = _weather_assessment(None, datetime(2026, 12, 10, 17, tzinfo=UTC))
    assert result["status"] == "unevaluated"


def test_v33_flags_strong_weather_without_claiming_probability_effect():
    kickoff = datetime(2026, 12, 10, 17, tzinfo=UTC)
    payload = {"provider":"Open-Meteo","collection_stage":"J-1","retrieved_at_utc":"2026-12-09T06:00:00Z",
               "stadium":{"status":"verified","location_source":"stadium"},
               "forecast_hour":{"time_utc":"2026-12-10T17:00:00Z","temperature_2m":8,
               "precipitation_probability":90,"precipitation":3,"snowfall":0,
               "wind_speed_10m":45,"wind_gusts_10m":65,"weather_code":61}}
    result = _weather_assessment(payload,kickoff)
    assert result["status"] == "available"
    assert result["adverse_signals"]
    adjusted = adjust_probability(70,result,65)
    assert adjusted["weather_adjustment_points"] == 0.0
    assert adjusted["weather"]["adverse_signals"]
