from pronofoot.over_1_5_v2_2 import adjust_probability


def test_v22_adds_team_dynamics_to_same_fatigue_base():
    result = adjust_probability(
        70.0,
        {"points": -1.0},
        {"points": 0.0},
        65.0,
        {"status": "ok", "offense": "favorable", "defense": "neutre"},
        {"status": "ok", "offense": "défavorable", "defense": "neutre"},
    )
    assert result["probability_yes"] == 69.0
    assert result["fatigue_adjustment_points"] == -1.0
    assert result["team_dynamics_adjustment_points"] == 0.0
    assert result["team_dynamics"]["status"] == "available"
