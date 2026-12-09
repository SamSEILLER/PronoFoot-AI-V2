from pronofoot.btts_v2_3 import adjust_probability

def test_weather_is_qualitative_and_threshold_is_70():
    weather={"status":"available","signals":{"wind_speed_10m":45},"adverse_signals":["vent fort"]}
    result=adjust_probability(69,weather,70)
    assert result["probability_yes"]==69
    assert result["weather_adjustment_points"]==0
    assert result["threshold_pct"]==70
    assert result["selection"]=="NEUTRE"
