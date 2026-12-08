from datetime import UTC, datetime, timedelta
from pronofoot.over_1_5_v2_1 import assess_team_rest, adjust_probability

def team_index(kickoff, hours):
    from datetime import timedelta
    date=(kickoff-timedelta(hours=hours)).isoformat().replace("+00:00","Z")
    return {"team":{"matches":[{"date":date}]}}

def test_new_rest_scale_boundaries():
    kickoff=datetime(2026,12,10,tzinfo=UTC)
    cases=[(24,"très élevé",-4),(48,"élevé",-3),(72,"modéré",-2),(96,"faible",-1),(120,"très faible",0),(168,"très faible",0)]
    for hours,category,points in cases:
        result=assess_team_rest("Team",kickoff,team_index(kickoff,hours))
        assert result["category"]==category
        assert result["points"]==points

def test_probability_adjustment_sums_both_teams():
    result=adjust_probability(80,{"points":-4},{"points":-3},65)
    assert result["probability_yes"]==73
    assert result["fatigue_adjustment_points"]==-7
    assert result["selection"]=="OUI"
    # Le seuil par défaut du moteur est également inclusif à 65 %.
    assert adjust_probability(65,{"points":0},{"points":0})["selection"]=="OUI"

def test_both_teams_maximum_penalty():
    result=adjust_probability(80,{"points":-4},{"points":-4},65)
    assert result["probability_yes"]==72
    assert result["fatigue_adjustment_points"]==-8

def test_unavailable_team_does_not_invent_fatigue():
    result=assess_team_rest("missing",datetime(2026,12,10,tzinfo=UTC),{})
    assert result["status"]=="unavailable" and result["points"]==0


def test_team_dynamics_reuses_shared_labels_and_adds_four_signals():
    home_diagnostic = {
        "status": "ok", "offense": "favorable", "defense": "neutre"
    }
    away_diagnostic = {
        "status": "ok", "offense": "défavorable", "defense": "favorable"
    }
    result = adjust_probability(
        70, {"points": -1}, {"points": -2}, 65,
        home_diagnostic, away_diagnostic,
    )
    assert result["team_dynamics_adjustment_points"] == 2
    assert result["fatigue_adjustment_points"] == -3
    assert result["probability_yes"] == 69
    assert result["team_dynamics"]["teams"]["home"]["offense"]["points"] == 2
    assert result["team_dynamics"]["teams"]["away"]["offense"]["points"] == -2


def test_team_dynamics_does_not_apply_insufficient_diagnostics():
    insufficient = {
        "status": "insufficient", "offense": "favorable", "defense": "défavorable"
    }
    result = adjust_probability(
        70, {"points": 0}, {"points": 0}, 65,
        insufficient, {"status": "ok", "offense": "neutre", "defense": "neutre"},
    )
    assert result["team_dynamics_adjustment_points"] == 0
    assert result["team_dynamics"]["teams"]["home"]["offense"]["applied"] is False
    assert result["probability_yes"] == 70
