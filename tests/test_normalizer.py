from pronofoot.normalizer import normalize_match


def test_normalize_pitchapi_match_and_preserve_source():
    source = {
        "id": "m_ABC123",
        "date": "2025-08-10",
        "time_utc": "2025-08-10T15:00:00Z",
        "league": {"id": "l_DEF456", "name": "Premier League"},
        "home_team": {"id": "t_HOME01", "name": "Home FC"},
        "away_team": {"id": "t_AWAY01", "name": "Away FC"},
        "score_home": 2,
        "score_away": 1,
        "status": "finished",
        "provider_extra": "kept",
    }
    competition = {"name": "Premier League", "slug": "gb-premier-league"}

    result = normalize_match(source, competition, "2025/2026", "raw.json")

    assert result["provider_match_id"] == "m_ABC123"
    assert result["provider_competition_id"] == "l_DEF456"
    assert result["kickoff_utc"] == "2025-08-10T15:00:00Z"
    assert result["home_team"] == "Home FC"
    assert result["away_team"] == "Away FC"
    assert result["home_score"] == 2
    assert result["provider_record"] == source
