import json
from datetime import UTC, datetime

from pronofoot.season_stats import build_season_goal_stats


def _root(tmp_path, matches: list, competitions=None):
    (tmp_path / "config").mkdir()
    (tmp_path / "data/processed/matches").mkdir(parents=True)
    (tmp_path / "config/competitions.json").write_text(json.dumps({
        "competitions": competitions or [{"name": "Ligue test", "country": "France", "slug": "test"}]
    }), encoding="utf-8")
    (tmp_path / "data/processed/matches/test.json").write_text(json.dumps(matches), encoding="utf-8")
    return tmp_path


def _match(**overrides):
    row = {
        "match_id": "m1", "competition_slug": "test", "season": "2026/2027",
        "status": "finished", "home_team": "Alpha", "home_team_id": "a",
        "away_team": "Beta", "away_team_id": "b", "home_score": 2, "away_score": 1,
    }
    return {**row, **overrides}


def test_counts_goal_markets_for_both_teams(tmp_path):
    result = build_season_goal_stats(_root(tmp_path, [_match()]),
        datetime(2026, 11, 9, tzinfo=UTC))
    alpha, beta = result["competitions"][0]["teams"]
    assert alpha["team_id"] == "a"
    assert alpha["played"] == beta["played"] == 1
    assert alpha["scored_0_count"] == 0
    assert alpha["scored_2plus_count"] == 1
    assert alpha["scored_0_percentage"] == 0.0
    assert alpha["scored_2plus_percentage"] == 100.0
    assert beta["scored_0_count"] == 0
    assert beta["scored_2plus_count"] == 0
    assert alpha["markets"]["over_2_5"] == {"count": 1, "played": 1, "percentage": 100.0}
    assert beta["markets"]["under_2_5"]["count"] == 0


def test_only_same_competition_and_latest_season_are_counted(tmp_path):
    matches = [
        _match(match_id="new"),
        _match(match_id="old", season="2025/2026", home_score=0, away_score=0),
        _match(match_id="other", competition_slug="other", home_score=5, away_score=0),
    ]
    result = build_season_goal_stats(_root(tmp_path, matches))
    competition = result["competitions"][0]
    assert competition["season"] == "2026/2027"
    assert competition["matches_counted"] == 1
    assert result["quality"]["excluded"]["outside_selected_season"] == 1
    assert result["quality"]["excluded"]["wrong_competition"] == 1


def test_excludes_unfinished_and_invalid_scores(tmp_path):
    matches = [
        _match(match_id="scheduled", status="scheduled", home_score=None, away_score=None),
        _match(match_id="bad-score", home_score=True),
        _match(match_id="negative", away_score=-1),
    ]
    result = build_season_goal_stats(_root(tmp_path, matches))
    assert result["quality"]["matches_counted"] == 0
    assert result["quality"]["excluded"]["not_finished"] == 1
    assert result["quality"]["excluded"]["invalid_score"] == 2


def test_duplicate_match_ids_are_counted_once(tmp_path):
    result = build_season_goal_stats(_root(tmp_path, [_match(), _match(home_score=4)]))
    assert result["quality"]["matches_counted"] == 1
    assert result["quality"]["excluded"]["duplicate_match_id"] == 1


def test_percentages_and_thresholds_are_exact(tmp_path):
    matches = [
        _match(match_id="a", home_score=0, away_score=0),
        _match(match_id="b", home_score=1, away_score=1),
        _match(match_id="c", home_score=2, away_score=1),
        _match(match_id="d", home_score=2, away_score=2),
    ]
    result = build_season_goal_stats(_root(tmp_path, matches))
    alpha = next(team for team in result["competitions"][0]["teams"] if team["team_id"] == "a")
    assert alpha["markets"]["over_0_5"]["count"] == 3
    assert alpha["markets"]["over_1_5"]["count"] == 3
    assert alpha["markets"]["over_2_5"]["count"] == 2
    assert alpha["markets"]["over_3_5"]["count"] == 1
    assert alpha["markets"]["under_2_5"]["count"] == 2
    assert alpha["markets"]["under_2_5"]["percentage"] == 50.0


def test_missing_team_identity_is_excluded(tmp_path):
    result = build_season_goal_stats(_root(tmp_path, [_match(away_team_id=None)]))
    assert result["quality"]["excluded"]["missing_team_identity"] == 1
    assert result["quality"]["matches_counted"] == 0



def test_missing_match_source_file_is_reported(tmp_path):
    root = _root(tmp_path, [_match()])
    (root / "data/processed/matches/test.json").unlink()

    result = build_season_goal_stats(root)

    assert result["quality"]["source_files_missing"] == [
        "data/processed/matches/test.json"
    ]
    assert result["quality"]["matches_scanned"] == 0
    assert result["quality"]["matches_counted"] == 0


def test_invalid_match_source_json_is_reported(tmp_path):
    root = _root(tmp_path, [_match()])
    (root / "data/processed/matches/test.json").write_text("{invalid", encoding="utf-8")

    result = build_season_goal_stats(root)

    assert result["quality"]["source_files_invalid"] == [
        "data/processed/matches/test.json"
    ]
    assert result["quality"]["matches_scanned"] == 0


def test_matches_without_id_are_reported_but_still_counted(tmp_path):
    result = build_season_goal_stats(_root(tmp_path, [
        _match(match_id=None, provider_match_id=None)
    ]))

    assert result["quality"]["matches_missing_id"] == 1
    assert result["quality"]["matches_counted"] == 1


def test_missing_competition_config_is_reported(tmp_path):
    root = _root(tmp_path, [_match()])
    (root / "config/competitions.json").unlink()

    result = build_season_goal_stats(root)

    assert result["quality"]["source_files_missing"] == ["config/competitions.json"]
    assert result["quality"]["competitions_configured"] == 0
    assert result["competitions"] == []


def test_team_scoring_frequencies_use_team_goals_not_match_total(tmp_path):
    matches = [
        _match(match_id="zero", home_score=0, away_score=3),
        _match(match_id="one", home_score=1, away_score=0),
        _match(match_id="two", home_score=2, away_score=1),
        _match(match_id="three", home_score=4, away_score=0),
    ]
    result = build_season_goal_stats(_root(tmp_path, matches))
    alpha = next(team for team in result["competitions"][0]["teams"] if team["team_id"] == "a")
    beta = next(team for team in result["competitions"][0]["teams"] if team["team_id"] == "b")

    assert alpha["played"] == beta["played"] == 4
    assert alpha["scored_0_count"] == 1
    assert alpha["scored_0_percentage"] == 25.0
    assert alpha["scored_2plus_count"] == 2
    assert alpha["scored_2plus_percentage"] == 50.0
    assert beta["scored_0_count"] == 2
    assert beta["scored_0_percentage"] == 50.0
    assert beta["scored_2plus_count"] == 1
    assert beta["scored_2plus_percentage"] == 25.0

def _pre_match(match_id, kickoff, home="a", away="b", hs=2, aws=1, **extra):
    row = {
        "match_id": match_id, "competition_slug": "test", "season": "2026/2027",
        "status": "finished", "kickoff_utc": kickoff,
        "home_team_id": home, "away_team_id": away,
        "home_score": hs, "away_score": aws,
    }
    return {**row, **extra}


def test_pre_match_features_use_only_strictly_earlier_matches():
    from pronofoot.season_stats import build_pre_match_features

    rows = [
        _pre_match("m1", "2026-08-01T12:00:00Z", hs=3, aws=0),
        _pre_match("m2", "2026-08-08T12:00:00Z", home="a", away="c", hs=1, aws=1),
    ]
    result = build_pre_match_features(rows)["matches"]["m2"]
    assert result["home"]["venue"]["played"] == 1
    assert result["home"]["selected"]["goals_for_per_match"] == 3
    assert result["away"]["venue"]["played"] == 0
    assert result["away"]["selected_source"] == "competition_fallback"
    assert result["away"]["selected"]["goals_for_per_match"] == 0


def test_pre_match_same_kickoff_results_do_not_leak():
    from pronofoot.season_stats import build_pre_match_features

    rows = [
        _pre_match("m1", "2026-08-01T12:00:00Z", home="a", away="b"),
        _pre_match("m2", "2026-08-01T12:00:00Z", home="b", away="c"),
        _pre_match("m3", "2026-08-08T12:00:00Z", home="a", away="c"),
    ]
    result = build_pre_match_features(rows)["matches"]
    assert result["m1"]["home"]["selected"]["played"] == 0
    assert result["m2"]["home"]["selected"]["played"] == 0
    assert result["m3"]["home"]["selected"]["played"] == 1


def test_pre_match_isolates_competition_and_season():
    from pronofoot.season_stats import build_pre_match_features

    rows = [
        _pre_match("m1", "2026-08-01T12:00:00Z"),
        _pre_match("m2", "2026-08-08T12:00:00Z", competition_slug="other"),
        _pre_match("m3", "2026-08-08T12:00:00Z", season="2025/2026"),
    ]
    result = build_pre_match_features(rows)["matches"]
    assert result["m2"]["home"]["selected_source"] == "unavailable"
    assert result["m3"]["home"]["selected_source"] == "unavailable"


def test_pre_match_rejects_unzoned_dates_but_keeps_scheduled_fixture():
    from pronofoot.season_stats import build_pre_match_features

    rows = [
        _pre_match("bad-date", "not-a-date"),
        _pre_match("no-zone", "2026-08-01T12:00:00"),
        _pre_match("scheduled", "2026-08-01T12:00:00Z", status="scheduled"),
    ]
    result = build_pre_match_features(rows)
    assert list(result["matches"]) == ["scheduled"]
    assert result["matches"]["scheduled"]["home"]["selected"]["played"] == 0
    assert result["matches"]["scheduled"]["away"]["selected"]["played"] == 0
    assert result["quality"]["matches_skipped"] == 2


def test_pre_match_rejects_unsupported_match_statuses():
    from pronofoot.season_stats import build_pre_match_features

    rows = [
        _pre_match("scheduled", "2026-08-01T12:00:00Z", status="scheduled"),
        _pre_match("unknown", "2026-08-02T12:00:00Z", status="postponed"),
    ]
    result = build_pre_match_features(rows)
    assert "scheduled" in result["matches"]
    assert "unknown" not in result["matches"]
    assert result["quality"]["matches_skipped"] == 1


def test_pre_match_fallback_uses_venue_then_overall_then_competition():
    from pronofoot.season_stats import build_pre_match_features

    rows = [
        _pre_match("m1", "2026-08-01T12:00:00Z", home="a", away="b", hs=2, aws=0),
        _pre_match("m2", "2026-08-08T12:00:00Z", home="c", away="a", hs=1, aws=1),
        _pre_match("m3", "2026-08-15T12:00:00Z", home="a", away="d"),
    ]
    result = build_pre_match_features(rows)["matches"]["m3"]
    assert result["home"]["selected_source"] == "venue"
    assert result["home"]["selected"]["played"] == 1
    assert result["away"]["selected_source"] == "competition_fallback"
    assert result["away"]["selected"]["played"] == 2



def test_pre_match_features_include_fixtures_without_using_their_scores():
    from pronofoot.season_stats import build_pre_match_features

    rows = [
        _pre_match("played", "2026-08-01T12:00:00Z", home="a", away="b", hs=3, aws=0),
        _pre_match(
            "fixture-1", "2026-08-08T12:00:00Z", home="a", away="c",
            status="scheduled", hs=None, aws=None,
        ),
        _pre_match(
            "fixture-2", "2026-08-15T12:00:00Z", home="a", away="d",
            status="upcoming", hs=None, aws=None,
        ),
    ]
    result = build_pre_match_features(rows)["matches"]
    assert result["fixture-1"]["home"]["selected"]["played"] == 1
    assert result["fixture-1"]["home"]["selected"]["goals_for_per_match"] == 3
    assert result["fixture-2"]["home"]["selected"]["played"] == 1
    assert result["fixture-2"]["home"]["selected"]["goals_for_per_match"] == 3


def test_pre_match_fixture_at_same_kickoff_does_not_leak_completed_result():
    from pronofoot.season_stats import build_pre_match_features

    rows = [
        _pre_match("played", "2026-08-01T12:00:00Z", home="a", away="b", hs=2, aws=0),
        _pre_match(
            "same-time-fixture", "2026-08-01T12:00:00Z", home="a", away="c",
            status="scheduled", hs=None, aws=None,
        ),
    ]
    result = build_pre_match_features(rows)["matches"]
    assert result["same-time-fixture"]["home"]["selected"]["played"] == 0



def test_exports_competition_goal_baseline_and_last_ten_team_matches(tmp_path):
    matches = [
        _match(match_id=f"m{i}", kickoff_utc=f"2026-08-{i+1:02d}T12:00:00Z",
               home_score=i % 4, away_score=(i + 1) % 3)
        for i in range(12)
    ]
    result = build_season_goal_stats(_root(tmp_path, matches))
    competition = result["competitions"][0]
    alpha = next(team for team in competition["teams"] if team["team_id"] == "a")

    expected_totals = [row["home_score"] + row["away_score"] for row in matches]
    assert competition["baseline"]["matches_counted"] == 12
    assert competition["baseline"]["average_total_goals"] == round(sum(expected_totals) / 12, 4)
    assert competition["baseline"]["over_1_5_percentage"] == round(
        sum(total >= 2 for total in expected_totals) * 100 / 12, 2
    )
    assert len(alpha["recent_matches"]) == 10
    assert alpha["recent_matches"][0]["match_id"] == "m11"
    assert alpha["recent_matches"][-1]["match_id"] == "m2"
    assert alpha["recent_matches"][0]["goals_for"] == matches[11]["home_score"]
    assert alpha["recent_matches"][0]["goals_against"] == matches[11]["away_score"]
