from pronofoot.over_2_5_v2_2 import DEFAULT_CONFIG, adjust_probability

def test_o25_threshold_is_70_and_inclusive():
    assert DEFAULT_CONFIG["selection"]["minimum_probability_pct"] == 70.0
    assert adjust_probability(70,70)["selection"] == "OUI"

def test_team_dynamics_adds_four_signals_without_changing_o25_base():
    home={"status":"ok","offense":"favorable","defense":"défavorable"}
    away={"status":"ok","offense":"favorable","defense":"neutre"}
    result=adjust_probability(72.5,70,home,away)
    assert result["base_probability_yes"] == 72.5
    assert result["team_dynamics_adjustment_points"] == 2.0
    assert result["probability_yes"] == 74.5
    assert result["threshold_pct"] == 70

def test_missing_diagnostic_is_zero_but_not_measured_neutral():
    result=adjust_probability(69,70,None,None)
    assert result["team_dynamics_adjustment_points"] == 0
    assert result["team_dynamics"]["status"] == "insufficient"
    assert result["team_dynamics"]["teams"]["home"]["status"] == "unavailable"
