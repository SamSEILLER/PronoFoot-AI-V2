from pronofoot.lambda_reference import calculate_base_lambdas


def _row(mid, day, home, away, hs, aws):
    return {
        "match_id": mid, "competition_slug": "test", "season": "2026/2027",
        "status": "finished", "kickoff_utc": f"2026-08-{day:02d}T12:00:00Z",
        "home_team_id": home, "away_team_id": away,
        "home_score": hs, "away_score": aws,
    }


def test_shared_base_lambdas_use_exact_four_team_matches_and_competition_history():
    history = [
        _row("h1", 1, "home", "x1", 2, 1),
        _row("h2", 2, "home", "x2", 4, 2),
        _row("a1", 3, "x3", "away", 1, 2),
        _row("a2", 4, "x4", "away", 2, 4),
        _row("other", 5, "x5", "x6", 1, 1),
    ]
    fixture = {
        "competition_slug": "test", "season": "2026/2027",
        "kickoff_utc": "2026-08-06T12:00:00Z",
        "home_team_id": "home", "away_team_id": "away",
    }

    result = calculate_base_lambdas(history, fixture)

    # Home attack = 3; away concedes = 1.5; league home mean = 2.
    # Away attack = 3; home concedes = 1.5; league away mean = 2.
    assert result["status"] == "estimated"
    assert result["lambda_home"] == 2.25
    assert result["lambda_away"] == 2.25
    assert result["samples"] == {"home_venue": 2, "away_venue": 2, "competition": 5}


def test_shared_base_lambdas_exclude_other_seasons_and_same_or_future_kickoffs():
    history = [
        _row("old", 1, "home", "away", 5, 0) | {"season": "2025/2026"},
        _row("same", 2, "home", "away", 5, 0),
        _row("future", 3, "home", "away", 5, 0),
    ]
    fixture = {
        "competition_slug": "test", "season": "2026/2027",
        "kickoff_utc": "2026-08-02T12:00:00Z",
        "home_team_id": "home", "away_team_id": "away",
    }

    result = calculate_base_lambdas(history, fixture)

    assert result["status"] == "unavailable"
    assert result["reason"] == "no_competition_history"

def test_shared_base_lambdas_use_at_most_five_team_venue_matches():
    history = []
    for day in range(1, 7):
        history.append(_row(f"h{day}", day, "home", f"x{day}", 2, 1))
        history.append(_row(f"a{day}", day + 6, f"y{day}", "away", 1, 2))
    fixture = {
        "competition_slug": "test", "season": "2026/2027",
        "kickoff_utc": "2026-08-20T12:00:00Z",
        "home_team_id": "home", "away_team_id": "away",
    }

    result = calculate_base_lambdas(history, fixture)

    assert result["status"] == "estimated"
    assert result["samples"]["home_venue"] == 5
    assert result["samples"]["away_venue"] == 5
