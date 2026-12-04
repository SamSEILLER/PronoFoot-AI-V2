from datetime import UTC, datetime, timedelta
from pronofoot.over_1_5_v3 import assess_team_rest, adjust_probability

def test_fatigue_high_rest():
    kickoff=datetime(2026,12,10,tzinfo=UTC)
    index={"team":{"matches":[{"date":"2026-12-08T12:00:00Z"}]}}
    assert assess_team_rest("Team",kickoff,index)["category"]=="élevée"
    assert assess_team_rest("Team",kickoff,index)["points"]==-1.5

def test_fatigue_reduced():
    kickoff=datetime(2026,12,10,tzinfo=UTC)
    index={"team":{"matches":[{"date":"2026-12-06T12:00:00Z"}]}}
    assert assess_team_rest("Team",kickoff,index)["category"]=="réduite"

def test_probability_adjustment_and_threshold():
    result=adjust_probability(72.0,{"points":-1.5},{"points":-0.75},70)
    assert result["probability_yes"]==69.75
    assert result["probability_no"]==30.25
    assert result["selection"]=="NON"

def test_unavailable_team_does_not_invent_fatigue():
    result=assess_team_rest("missing",datetime(2026,12,10,tzinfo=UTC),{})
    assert result["status"]=="unavailable" and result["points"]==0
