from pronofoot.btts_v2_2 import adjust_probability

def test_threshold_and_dynamic_points():
    result=adjust_probability(69,70,{"status":"ok","offense":"favorable","defense":"neutre"},{"status":"ok","offense":"défavorable","defense":"neutre"})
    assert result["probability_yes"]==69
    assert result["threshold_pct"]==70
    assert result["selection"]=="NEUTRE"
    assert result["team_dynamics_adjustment_points"]==0

def test_missing_diagnostics_are_not_measured_neutral():
    result=adjust_probability(69,70,None,None)
    assert result["team_dynamics"]["status"]=="insufficient"
    assert result["team_dynamics"]["teams"]["home"]["offense"]["applied"] is False
