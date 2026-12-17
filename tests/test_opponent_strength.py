from pronofoot.opponent_strength import _level, calculate_opponent_strength


def _row(mid, day, home, away, hs, aws):
    return {
        "match_id": mid,
        "competition_slug": "test",
        "season": "2026/2027",
        "status": "finished",
        "kickoff_utc": f"2026-08-{day:02d}T12:00:00Z",
        "home_team_id": home,
        "away_team_id": away,
        "home_team": home,
        "away_team": away,
        "home_score": hs,
        "away_score": aws,
    }


def test_ppm_strength_bands_and_inverse_coefficients():
    assert _level(-0.50) == ("very_weak", 0.80, 1.20)
    assert _level(-0.20) == ("weak", 0.90, 1.10)
    assert _level(0.0) == ("average", 1.00, 1.00)
    assert _level(0.20) == ("strong", 1.10, 0.90)
    assert _level(0.50) == ("very_strong", 1.20, 0.80)


def test_correction_is_applied_match_by_match_before_season_average():
    history = [
        _row("a1", 1, "A", "X", 2, 0),
        _row("b1", 1, "Y", "B", 0, 1),
        _row("a2", 2, "A", "B", 2, 1),
    ]
    fixture = {
        "match_id": "future",
        "competition_slug": "test",
        "season": "2026/2027",
        "kickoff_utc": "2026-08-03T12:00:00Z",
        "home_team_id": "A",
        "away_team_id": "B",
        "home_team": "A",
        "away_team": "B",
    }

    result = calculate_opponent_strength(history, fixture)

    assert result["status"] == "estimated"
    # A's home sample contains only a1; a2 is an away match for B and
    # therefore is not part of A's home sample. With no prior PPM at a1,
    # its coefficient remains neutral.
    assert result["home"]["played"] == 1
    assert result["home"]["goals_scored_corrected_per_match"] == 2.0
    assert result["home"]["goals_conceded_corrected_per_match"] == 0.0
    # B's away sample contains b1 and a2. At b1 there is no prior PPM;
    # at a2, A has 3 PPM and B 0 PPM, so B's goals are adjusted by 1.20
    # (scored) and 0.80 (conceded).
    assert result["away"]["played"] == 2
    assert result["away"]["goals_scored_corrected_per_match"] == 1.2
    assert result["away"]["goals_conceded_corrected_per_match"] == 0.9


def test_under_three_matches_creates_warning_without_changing_formula():
    history = [
        _row("a1", 1, "A", "X", 1, 0),
        _row("b1", 1, "Y", "B", 0, 1),
    ]
    fixture = {
        "match_id": "future",
        "competition_slug": "test",
        "season": "2026/2027",
        "kickoff_utc": "2026-08-02T12:00:00Z",
        "home_team_id": "A",
        "away_team_id": "B",
        "home_team": "A",
        "away_team": "B",
    }

    result = calculate_opponent_strength(history, fixture)

    assert result["status"] == "estimated"
    assert result["low_sample_warning"] is True
    assert result["sample_warning_threshold_matches"] == 3
    assert result["home"]["goals_scored_corrected_per_match"] == 1.0

def test_zero_match_opponent_still_shows_low_sample_warning():
    fixture = {
        "match_id": "future",
        "competition_slug": "test",
        "season": "2026/2027",
        "kickoff_utc": "2026-08-02T12:00:00Z",
        "home_team_id": "A",
        "away_team_id": "B",
        "home_team": "A",
        "away_team": "B",
    }

    result = calculate_opponent_strength([], fixture)

    assert result["status"] == "unavailable"
    assert result["low_sample_warning"] is True
    assert len(result["warnings"]) == 2
