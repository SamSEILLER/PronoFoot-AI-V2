from pronofoot.normalizer import normalize_match


def test_normalize_match_preserves_provider_record():
    source = {
        "id": 123,
        "date": "2025-08-10T15:00:00Z",
        "home_team": {"id": 1, "name": "Home FC"},
        "away_team": {"id": 2, "name": "Away FC"},
        "home_score": 2,
        "away_score": 1,
        "status": "finished",
        "provider_extra": "kept",
    }
    competition = {"name": "Premier League", "slug": "gb-premier-league"}

    result = normalize_match(source, competition, "2025", "raw.json")

    assert result["match_id"] == 123
    assert result["home_team"] == "Home FC"
    assert result["away_team"] == "Away FC"
    assert result["provider_record"] == source
    assert result["provider_record"]["provider_extra"] == "kept"
