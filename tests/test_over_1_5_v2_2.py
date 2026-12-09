from pronofoot.over_1_5_v2_2 import adjust_probability


def test_v22_uses_team_dynamics_without_rest_or_fatigue():
    result = adjust_probability(
        70.0,
        65.0,
        {"status": "ok", "offense": "favorable", "defense": "neutre"},
        {"status": "ok", "offense": "défavorable", "defense": "neutre"},
    )
    assert result["probability_yes"] == 70.0
    assert result["team_dynamics_adjustment_points"] == 0.0
    assert result["team_dynamics"]["status"] == "available"
    assert "fatigue_adjustment_points" not in result
    assert "fatigue" not in result
