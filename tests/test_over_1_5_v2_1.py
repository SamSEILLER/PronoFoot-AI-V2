from pronofoot.over_1_5_v2_1 import adjust_probability


def test_v21_applies_fatigue_without_team_dynamics():
    result = adjust_probability(
        70.0,
        {"points": -1.0},
        {"points": 0.0},
        65.0,
        {"status": "ok", "offense": "favorable", "defense": "favorable"},
        {"status": "ok", "offense": "favorable", "defense": "favorable"},
    )
    assert result["probability_yes"] == 69.0
    assert result["fatigue_adjustment_points"] == -1.0
    assert "team_dynamics_adjustment_points" not in result
    assert "team_dynamics" not in result
