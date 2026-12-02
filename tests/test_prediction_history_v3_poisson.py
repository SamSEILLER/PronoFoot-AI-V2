import json
import math
from datetime import UTC, datetime

from pronofoot.prediction_history_v3_poisson import build_archive, _probabilities, _dynamic_points, _fatigue, _weather_adjustment, _scorer_absence_adjustment, _contextual_predictions
from pronofoot.team_diagnostics import shared_signal


def test_fatigue_matches_accented_team_names_and_uses_seven_days_only():
    kickoff = datetime(2026, 12, 2, 20, tzinfo=UTC)
    recent_form = {
        "teams": {
            "atletico madrid": {
                "matches": [
                    {"date": "2026-11-28T17:30:00Z"},
                    {"date": "2026-11-25T20:00:00Z"},
                    {"date": "2026-11-22T20:00:00Z"},
                    {"date": "2026-10-01T20:00:00Z"},
                ]
            }
        }
    }
    result = _fatigue("Atlético Madrid", kickoff, recent_form)
    assert result["rest_days"] == 4
    assert result["matches_7d"] == 2
    assert result["category"] == "réduite"
    assert result["points"] == -2.5
    assert "matches_14d" not in result


def test_fatigue_is_unavailable_only_when_no_prior_match_exists():
    kickoff = datetime(2026, 12, 2, 20, tzinfo=UTC)
    result = _fatigue("Atlético Madrid", kickoff, {"teams": {}})
    assert result == {
        "category": "indisponible",
        "rest_days": None,
        "matches_7d": 0,
        "points": 0,
    }


def test_dynamic_points_uses_canonical_goal_potential_defense_signal():
    # defense est déjà orienté vers le potentiel de buts : aucune inversion ici.
    cases = [
        ("favorable", "favorable", 4),
        ("favorable", "neutre", 2),
        ("neutre", "favorable", 2),
        ("défavorable", "défavorable", -4),
        ("défavorable", "neutre", -2),
        ("neutre", "défavorable", -2),
        ("favorable", "défavorable", -1),
        ("défavorable", "favorable", -1),
        ("neutre", "neutre", 0),
    ]
    for offense, defense, expected in cases:
        diagnostic = {"status": "ok", "offense": offense, "defense": defense}
        assert _dynamic_points(diagnostic, "over_1_5") == expected


def test_weather_barreme_thresholds_and_common_minus_eight_cap(tmp_path):
    kickoff = datetime(2026, 12, 2, 20, tzinfo=UTC)
    now = datetime(2026, 12, 2, 13, tzinfo=UTC)
    weather_dir = tmp_path / "data/processed/weather"
    weather_dir.mkdir(parents=True)
    base_hour = {
        "time_utc": kickoff.isoformat().replace("+00:00", "Z"),
        "precipitation": 0, "rain": 0, "wind_speed_10m": 0,
        "wind_gusts_10m": 0, "snowfall": 0, "weather_code": 0,
        "temperature_2m": 15, "apparent_temperature": 15,
    }

    cases = [
        ({"precipitation": 2}, -2, "Pluie significative"),
        ({"precipitation": 5}, -4, "Pluie forte"),
        ({"wind_speed_10m": 30}, -2, "Vent soutenu"),
        ({"wind_gusts_10m": 50}, -4, "Rafales fortes"),
        ({"snowfall": 0.1}, -4, "Neige"),
        ({"weather_code": 45}, -2, "Brouillard dense"),
        ({"weather_code": 95}, -4, "Orage sévère"),
        ({"temperature_2m": 30, "apparent_temperature": 30}, -2, "Forte chaleur"),
        ({"temperature_2m": 35, "apparent_temperature": 35}, -4, "Chaleur extrême"),
        ({"temperature_2m": 4, "apparent_temperature": 4}, -2, "Froid marqué"),
        ({"temperature_2m": 0, "apparent_temperature": 0}, -4, "Froid extrême"),
    ]
    for index, (override, expected, reason) in enumerate(cases):
        match_id = f"weather-{index}"
        hour = {**base_hour, **override}
        (weather_dir / f"{match_id}.json").write_text(json.dumps({
            "match_id": match_id, "stadium": {"status": "verified"},
            "retrieved_at_utc": now.isoformat().replace("+00:00", "Z"),
            "forecast_hour": hour,
        }))
        result = _weather_adjustment(match_id, kickoff, "over_1_5", tmp_path, now)
        assert result["points"] == expected
        assert result["reasons"][0]["reason"] == reason

    match_id = "weather-cap"
    hour = {**base_hour, "precipitation": 5, "wind_speed_10m": 30,
            "wind_gusts_10m": 50, "snowfall": 0.1}
    (weather_dir / f"{match_id}.json").write_text(json.dumps({
        "match_id": match_id, "stadium": {"status": "verified"},
        "retrieved_at_utc": now.isoformat().replace("+00:00", "Z"),
        "forecast_hour": hour,
    }))
    capped = _weather_adjustment(match_id, kickoff, "btts", tmp_path, now)
    assert sum(item["points"] for item in capped["reasons"]) == -14
    assert capped["points"] == -8


def _v2_record(mid, status="pending", kickoff="2026-12-02T20:00:00Z"):
    return {
        "match_id": mid, "competition_slug": "test", "season": "2026/27",
        "kickoff_utc": kickoff, "home_team": f"Home {mid}", "away_team": f"Away {mid}",
        "snapshot_stage": "J-1", "evaluation_status": status,
    }


def _goal_prediction(mid, lh=1.5, la=1.0):
    return {
        "competition_slug": "test", "season": "2026/2027",
        "kickoff_utc": "2026-12-02T20:00:00Z",
        "home_team": f"Home {mid}", "away_team": f"Away {mid}",
        "home_team_id": f"home-{mid}", "away_team_id": f"away-{mid}",
        "expected_goals": {
            "status": "estimated", "model": "method_c_test",
            "lambda_home": lh, "lambda_away": la,
            "total_expected_goals": lh + la, "calibration_status": "not_calibrated",
        },
    }


def _mark_v3_bootstrap_completed(processed_path):
    archive = processed_path / "prediction-history-v3-poisson.json"
    payload = json.loads(archive.read_text()) if archive.exists() else {"records": []}
    payload["initial_history_bootstrap_completed"] = True
    archive.write_text(json.dumps(payload))


def _write_inputs(tmp_path, v2_records, goal_matches):
    p = tmp_path / "data/processed"
    (p / "matches").mkdir(parents=True)
    (p / "prediction-history-v2-poisson.json").write_text(json.dumps({"records": v2_records}))
    (p / "goal-predictions.json").write_text(json.dumps({"matches": goal_matches}))
    live_matches = {}
    for mid, record in goal_matches.items():
        expected = record.get("expected_goals", {})
        if expected.get("status") != "estimated":
            continue
        lh, la = expected.get("lambda_home", 1.5), expected.get("lambda_away", 1.0)
        markets = _probabilities(lh, la)
        live_matches[mid] = {"status": "available", "model": "method_c_test", "lambda_home": lh, "lambda_away": la, "lambda_total": expected.get("total_expected_goals", lh + la), "calibration_status": "not_calibrated", "markets": markets}
    (p / "over-under-v2-predictions.json").write_text(json.dumps({"matches": live_matches}))
    return p


def test_v3_penalizes_confirmed_unavailable_recent_goal_scorers_for_all_markets(tmp_path):
    kickoff = datetime(2026, 12, 2, 20, tzinfo=UTC)
    analytics = {
        "test": {
            "teams": {
                "home-id": {"recent_match_ids": ["past-1"]},
                "away-id": {"recent_match_ids": ["past-2"]},
            },
            "matches": {
                "past-1": {
                    "kickoff_utc": "2026-11-28T20:00:00Z", "shots_status": "available",
                    "shots": {"periods": [{"shots": [
                        {"event_type": "Goal", "team_id": "home-id", "player": {"id": "p1", "name": "Álvaro Núñez"}},
                        {"event_type": "AttemptSaved", "team_id": "home-id", "player": {"id": "p2", "name": "Other Player"}},
                    ]}]},
                },
                "past-2": {
                    "kickoff_utc": "2026-11-29T20:00:00Z", "shots_status": "available",
                    "shots": {"periods": [{"shots": [
                        {"event_type": "Goal", "team_id": "away-id", "player": {"id": "p3", "name": "Away Scorer"}},
                    ]}]},
                },
            },
        },
    }
    availability = {
        "fixture-1": {
            "checked_at_utc": "2026-12-02T10:00:00Z",
            "facts": [
                {"player_name": "Alvaro Nunez", "team_side": "home", "status": "unavailable",
                 "confidence": "confirmed", "category": "injury", "source_url": "https://example.test/a"},
                {"player_name": "Away Scorer", "team_side": "away", "status": "unavailable",
                 "confidence": "probable", "category": "injury", "source_url": "https://example.test/b"},
            ],
        },
    }
    match = {
        "match_id": "fixture-1", "competition_slug": "test",
        "home_team_id": "home-id", "away_team_id": "away-id",
    }
    result = _scorer_absence_adjustment(match, kickoff, analytics, availability)
    assert result["points"] == -5
    assert [item["name"] for item in result["unavailable"]] == ["Álvaro Núñez"]
    assert result["coverage"] == "available"

    base_markets = _probabilities(1.5, 1.0)
    diagnostics = [
        {"status": "ok", "offense": "neutre", "defense": "neutre"},
        {"status": "ok", "offense": "neutre", "defense": "neutre"},
    ]
    predictions, context = _contextual_predictions(
        base_markets, match, {"status": "estimated"}, kickoff, tmp_path,
        datetime(2026, 12, 2, 12, tzinfo=UTC), {"teams": {}}, analytics,
        diagnostics, availability,
    )
    for market in ("over_1_5", "over_2_5", "btts"):
        assert context[market]["scorer_absence_adjustment"] == -5
        assert context[market]["total_adjustment"] == -5
        assert predictions[market]["probability_yes"] == max(
            1, round(base_markets[market]["probability_yes"] - 5, 2)
        )


def test_v3_does_not_penalize_doubtful_or_unconfirmed_scorers(tmp_path):
    kickoff = datetime(2026, 12, 2, 20, tzinfo=UTC)
    analytics = {"test": {
        "teams": {"home-id": {"recent_match_ids": ["past-1"]}, "away-id": {"recent_match_ids": []}},
        "matches": {"past-1": {
            "kickoff_utc": "2026-11-28T20:00:00Z", "shots_status": "available",
            "shots": {"periods": [{"shots": [
                {"event_type": "Goal", "team_id": "home-id", "player": {"name": "Scorer"}}
            ]}]},
        }},
    }}
    availability = {"fixture-2": {"facts": [
        {"player_name": "Scorer", "team_side": "home", "status": "doubtful", "confidence": "probable"}
    ]}}
    result = _scorer_absence_adjustment(
        {"match_id": "fixture-2", "competition_slug": "test", "home_team_id": "home-id", "away_team_id": "away-id"},
        kickoff, analytics, availability,
    )
    assert result["points"] == 0
    assert result["unavailable"] == []


def test_probabilities_produce_only_binary_markets():
    markets = _probabilities(1.5, 1.0)
    assert set(markets) == {"over_1_5", "over_2_5", "btts"}
    for market in markets.values():
        assert market["prediction"] in {"OUI", "NON"}
        assert market["probability_yes"] + market["probability_no"] == 100
        assert market["threshold"] == 70
    total = 2.5
    expected_over15 = (1 - math.exp(-total) * (1 + total)) * 100
    assert markets["over_1_5"]["probability_yes"] == round(expected_over15, 2)


def test_v3_builds_its_own_j1_fixture_set_without_v2_archive(tmp_path):
    ids = ["m1", "m2", "m3"]
    # V2 has a different pending fixture: V3 must ignore this archive queue.
    v2 = [_v2_record("v2-only")]
    goals = {mid: _goal_prediction(mid, 1.4, 1.1) for mid in ids}
    p = _write_inputs(tmp_path, v2, goals)
    _mark_v3_bootstrap_completed(p)
    (p / "over-under-v2-predictions.json").unlink()
    result = build_archive(tmp_path, datetime(2026, 12, 1, tzinfo=UTC))
    pending = [r for r in result["records"] if r["evaluation_status"] == "pending"]
    assert {r["match_id"] for r in pending} == set(ids)
    assert "v2-only" not in {r["match_id"] for r in result["records"]}
    assert result["snapshots_created_this_run"] == 3
    assert all(r["source_type"] == "v3_live_base_plus_context_recalculated" for r in pending)
    assert all(set(r["prediction"]) == {"over_1_5", "over_2_5", "btts"} for r in pending)
    assert all(r["context_adjustments_archived"] is True for r in pending)
    assert all(r["probability_stage"] == "final_after_context_adjustments" for r in pending)
    assert all(r["context_adjustments"][market]["total_adjustment"] == 0 for r in pending for market in ("over_1_5", "over_2_5", "btts"))


def test_v3_preserves_old_evaluated_and_pending_snapshots(tmp_path):
    p = _write_inputs(tmp_path, [_v2_record("new")], {"new": _goal_prediction("new")})
    _mark_v3_bootstrap_completed(p)
    archive = p / "prediction-history-v3-poisson.json"
    evaluated = {
        "match_id": "old-evaluated", "competition_slug": "test", "kickoff_utc": "2026-11-20T20:00:00Z",
        "home_team": "Old H", "away_team": "Old A", "evaluation_status": "evaluated",
        "actual": {"home_score": 2, "away_score": 1},
        "prediction": _probabilities(1.5, 1.0), "lambda_home": 1.5, "lambda_away": 1.0,
    }
    stale = dict(evaluated, match_id="old-pending", evaluation_status="pending", actual={"home_score": None, "away_score": None})
    archive.write_text(json.dumps({"records": [evaluated, stale], "initial_history_bootstrap_completed": True}))
    result = build_archive(tmp_path, datetime(2026, 12, 1, tzinfo=UTC))
    ids = {r["match_id"] for r in result["records"]}
    assert ids == {"new", "old-evaluated", "old-pending"}
    assert result["snapshots_preserved"] == 2
    assert next(r for r in result["records"] if r["match_id"] == "old-evaluated")["evaluation_status"] == "evaluated"


def test_missing_v3_prediction_is_not_fabricated(tmp_path):
    missing = _goal_prediction("missing")
    missing["expected_goals"]["status"] = "unavailable"
    p = _write_inputs(tmp_path, [], {"missing": missing})
    _mark_v3_bootstrap_completed(p)
    result = build_archive(tmp_path, datetime(2026, 12, 1, tzinfo=UTC))
    assert result["records"] == []
    assert result["upcoming_matches_without_v3_prediction"] == 1


def test_archive_evaluates_final_score_for_same_v2_fixture(tmp_path):
    p = _write_inputs(tmp_path, [_v2_record("m1")], {"m1": _goal_prediction("m1", 1.5, 1.0)})
    _mark_v3_bootstrap_completed(p)
    (p / "matches/test.json").write_text(json.dumps([
        {"match_id": "m1", "status": "finished", "home_score": 2, "away_score": 1}
    ]))
    result = build_archive(tmp_path, datetime(2026, 12, 1, tzinfo=UTC))
    record = result["records"][0]
    assert record["evaluation_status"] == "evaluated"
    assert record["evaluation"]["over_1_5"]["success"] is True
    assert record["evaluation"]["over_2_5"]["success"] is False
    assert record["evaluation"]["btts"]["success"] is False


def test_v3_archive_applies_fatigue_and_valid_weather_context(tmp_path):
    kickoff = "2026-12-02T20:00:00Z"
    v2 = [_v2_record("m-context", kickoff=kickoff)]
    goals = {"m-context": _goal_prediction("m-context", 1.5, 1.0)}
    p = _write_inputs(tmp_path, v2, goals)
    _mark_v3_bootstrap_completed(p)
    recent_form = {
        "teams": {
            "home m-context": {"matches": [{"date": "2026-12-01T20:00:00Z"}]},
            "away m-context": {"matches": [{"date": "2026-12-01T20:00:00Z"}]},
        }
    }
    (p / "recent-form.json").write_text(json.dumps(recent_form))
    weather_dir = p / "weather"
    weather_dir.mkdir()
    (weather_dir / "m-context.json").write_text(json.dumps({
        "match_id": "m-context", "stadium": {"status": "verified"},
        "retrieved_at_utc": "2026-12-01T12:00:00Z",
        "forecast_hour": {
            "time_utc": kickoff, "precipitation": 6, "rain": 6,
            "wind_speed_10m": 0, "wind_gusts_10m": 0, "snowfall": 0,
            "weather_code": 0, "temperature_2m": 15, "apparent_temperature": 15,
        }
    }))
    result = build_archive(tmp_path, datetime(2026, 12, 1, 13, tzinfo=UTC))
    record = result["records"][0]
    assert record["context_adjustments"]["over_1_5"]["fatigue_adjustment"] == -5
    assert record["context_adjustments"]["over_1_5"]["weather_adjustment"] == -4
    assert record["context_adjustments"]["over_1_5"]["total_adjustment"] == -9
    assert record["context_adjustments"]["over_2_5"]["weather_adjustment"] == -4
    assert record["context_adjustments"]["over_2_5"]["total_adjustment"] == -9
    assert record["context_adjustments"]["btts"]["weather_adjustment"] == -4
    assert record["context_adjustments"]["btts"]["total_adjustment"] == -9
    assert record["prediction"]["over_1_5"]["probability_yes"] == max(
        1, min(99, round(record["base_prediction"]["over_1_5"]["probability_yes"] - 9, 2))
    )


def test_v3_refreshes_pending_future_archive_with_current_weather_barreme(tmp_path):
    kickoff = "2026-12-03T20:00:00Z"
    goals = {"m-refresh": {**_goal_prediction("m-refresh"), "kickoff_utc": kickoff}}
    p = _write_inputs(tmp_path, [], goals)
    base_prediction = _probabilities(1.5, 1.0)
    old_record = {
        "match_id": "m-refresh", "competition_slug": "test", "season": "2026/2027",
        "kickoff_utc": kickoff, "home_team": "Home m-refresh", "away_team": "Away m-refresh",
        "home_team_id": "home-m-refresh", "away_team_id": "away-m-refresh",
        "snapshot_at_utc": "2026-12-02T04:00:00Z", "snapshot_stage": "J-1",
        "source_type": "v3_live_base_plus_context_recalculated",
        "probability_stage": "final_after_context_adjustments", "context_adjustments_archived": True,
        "lambda_home": 1.5, "lambda_away": 1.0, "lambda_total": 2.5,
        "base_prediction": base_prediction, "prediction": base_prediction,
        "team_diagnostics": [
            {"status": "ok", "offense": "neutre", "defense": "neutre"},
            {"status": "ok", "offense": "neutre", "defense": "neutre"},
        ],
        "context_adjustments": {
            market: {"weather_adjustment": -0.5, "total_adjustment": -0.5}
            for market in ("over_1_5", "over_2_5", "btts")
        },
        "actual": {"home_score": None, "away_score": None},
        "evaluation_status": "pending",
    }
    archive = p / "prediction-history-v3-poisson.json"
    archive.write_text(json.dumps({
        "records": [old_record], "initial_history_bootstrap_completed": True
    }))
    weather_dir = p / "weather"
    weather_dir.mkdir()
    (weather_dir / "m-refresh.json").write_text(json.dumps({
        "match_id": "m-refresh", "stadium": {"status": "verified"},
        "retrieved_at_utc": "2026-12-02T12:00:00Z",
        "forecast_hour": {
            "time_utc": kickoff, "precipitation": 0, "rain": 0,
            "wind_speed_10m": 0, "wind_gusts_10m": 0, "snowfall": 0,
            "weather_code": 0, "temperature_2m": 4, "apparent_temperature": 4,
        },
    }))
    result = build_archive(tmp_path, datetime(2026, 12, 2, 13, tzinfo=UTC))
    record = result["records"][0]
    assert result["snapshots_refreshed_this_run"] == 1
    assert record["context_adjustments_archived"] is True
    assert all(
        record["context_adjustments"][market]["weather_adjustment"] == -2
        for market in ("over_1_5", "over_2_5", "btts")
    )
    assert all(
        record["context_adjustments"][market]["total_adjustment"] == -2
        for market in ("over_1_5", "over_2_5", "btts")
    )


def test_v3_bootstraps_all_missing_v2_history_once_with_explicit_provenance(tmp_path):
    old = _v2_record("bootstrap-old", status="evaluated", kickoff="2026-11-30T20:00:00Z")
    old["prediction"] = _probabilities(1.5, 1.0)
    old["actual"] = {"home_score": 2, "away_score": 1}
    old["evaluation"] = {}
    p = _write_inputs(tmp_path, [old], {})
    first = build_archive(tmp_path, datetime(2026, 12, 1, tzinfo=UTC))
    record = first["records"][0]
    assert record["match_id"] == "bootstrap-old"
    assert record["source_type"] == "bootstrap_from_v2_initial_history"
    assert record["context_adjustments_archived"] is False
    assert record["probability_stage"] == "bootstrap_v2_base_not_context_adjusted"
    assert first["initial_history_bootstrap_completed"] is True
    assert first["initial_history_bootstrap_imported_this_run"] == 1

    later = _v2_record("later-v2-only")
    archive = p / "prediction-history-v2-poisson.json"
    v2_payload = json.loads(archive.read_text())
    v2_payload["records"].append(later)
    archive.write_text(json.dumps(v2_payload))
    second = build_archive(tmp_path, datetime(2026, 12, 2, tzinfo=UTC))
    assert {item["match_id"] for item in second["records"]} == {"bootstrap-old"}
    assert second["initial_history_bootstrap_imported_this_run"] == 0



def test_dynamic_points_apply_common_market_oriented_scale():
    # Defense is already oriented by its effect on goal-market potential.
    cases = [
        ("favorable", "favorable", 4),   # a leakier defense favors goal totals
        ("favorable", "neutre", 2),
        ("neutre", "favorable", 2),
        ("défavorable", "défavorable", -4),  # a stronger defense hurts goal totals
        ("défavorable", "neutre", -2),
        ("neutre", "défavorable", -2),
        ("favorable", "défavorable", -1),
        ("défavorable", "favorable", -1),
        ("neutre", "neutre", 0),
    ]
    for offense, stored_defense, expected in cases:
        diag = {"status": "ok", "offense": offense, "defense": stored_defense}
        assert _dynamic_points(diag, "over_1_5") == expected
        assert _dynamic_points(diag, "over_2_5") == expected


def test_dynamic_points_use_same_scale_for_all_markets_and_insufficient_signals():
    cases = [
        ("favorable", "favorable", 4),
        ("favorable", "neutre", 2),
        ("neutre", "favorable", 2),
        ("défavorable", "défavorable", -4),
        ("défavorable", "neutre", -2),
        ("neutre", "défavorable", -2),
        ("favorable", "défavorable", -1),
        ("défavorable", "favorable", -1),
        ("neutre", "neutre", 0),
    ]
    insufficient = {"status": "insufficient", "offense": "favorable", "defense": "défavorable"}
    for offense, stored_defense, expected in cases:
        diag = {"status": "ok", "offense": offense, "defense": stored_defense}
        for market in ("over_1_5", "over_2_5", "btts"):
            assert _dynamic_points(diag, market) == expected
    for market in ("over_1_5", "over_2_5", "btts"):
        assert _dynamic_points(insufficient, market) == 0


def test_dynamic_adjustment_cap_is_plus_or_minus_eight_for_all_markets():
    # Two teams with a +4 signal each reach the +8 cap on every market.
    diagnostics = [
        {"status": "ok", "offense": "favorable", "defense": "favorable"},
        {"status": "ok", "offense": "favorable", "defense": "favorable"},
    ]
    for market in ("over_1_5", "over_2_5", "btts"):
        assert max(-8, min(8, sum(_dynamic_points(d, market) for d in diagnostics))) == 8



def test_shared_offense_diagnostic_neutralizes_conflicting_goals_and_xg():
    # Real Sociedad / Real Madrid example: goals down, xG up.
    assert shared_signal(-1.20, 0.44, 0.25, 0.20) == "neutre"
    assert shared_signal(-0.40, 0.72, 0.25, 0.20) == "neutre"
    assert shared_signal(-0.40, -0.30, 0.25, 0.20) == "défavorable"
    assert shared_signal(0.40, 0.30, 0.25, 0.20) == "favorable"


def test_shared_defense_diagnostic_is_market_oriented():
    # Falling conceded goals and xGA mean a stronger defense: unfavorable to goals.
    assert shared_signal(-0.20, -0.30, 0.15, 0.15) == "défavorable"
    # Rising conceded goals and xGA mean a leakier defense: favorable to goals.
    assert shared_signal(0.30, 0.25, 0.15, 0.15) == "favorable"
    # Conflicting defensive indicators are neutral.
    assert shared_signal(-0.30, 0.25, 0.15, 0.15) == "neutre"


def test_shared_diagnostic_uses_single_available_indicator_and_neutral_band():
    assert shared_signal(-0.30, None, 0.25, 0.20) == "défavorable"
    assert shared_signal(None, 0.30, 0.25, 0.20) == "favorable"
    assert shared_signal(0.10, None, 0.25, 0.20) == "neutre"
    assert shared_signal(None, None, 0.25, 0.20) == "neutre"
