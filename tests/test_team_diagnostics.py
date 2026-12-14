from datetime import UTC, datetime, timedelta
import json

from pronofoot.team_diagnostics import build_team_diagnostics, calculate_team_diagnostic


def _analytics():
    kickoff = datetime(2026, 1, 10, tzinfo=UTC)
    matches = {}
    recent_ids = []
    for index in range(8):
        mid = f"m{index}"
        recent_ids.append(mid)
        matches[mid] = {
            "match_id": mid,
            "kickoff_utc": (kickoff - timedelta(days=8-index)).isoformat(),
            "season": "2025/26",
            "home_team_id": "team",
            "away_team_id": f"opp{index}",
            "home_team": "Team",
            "home_score": 1 if index < 3 else 3,
            "away_score": 1 if index < 3 else 2,
        }
    return {"comp": {
        "teams": {"team": {"name": "Team", "recent_match_ids": recent_ids}},
        "matches": matches,
    }}


def test_independent_calculator_classifies_goal_market_direction():
    result = calculate_team_diagnostic(
        "team", "Team", "comp", "2025/26",
        datetime(2026, 1, 10, tzinfo=UTC), _analytics(),
    )
    assert result["status"] == "ok"
    assert result["offense"] == "neutre"  # xG indisponible : pas de convergence vérifiable
    assert result["defense"] == "neutre"  # xGA indisponible : pas de convergence vérifiable
    assert result["individual_states"]["points"] == "hausse"
    assert result["individual_states"]["goals"] == "hausse"
    assert result["individual_states"]["conceded"] == "hausse"
    assert result["individual_states"]["xg"] == "indisponible"
    assert result["individual_states"]["xga"] == "indisponible"


def test_defensive_global_diagnostic_uses_inverse_direction():
    from pronofoot.team_diagnostics import shared_signal

    assert shared_signal(-0.3, -0.2, 0.15, 0.15, inverse=True) == "favorable"
    assert shared_signal(0.3, 0.2, 0.15, 0.15, inverse=True) == "défavorable"
    assert shared_signal(-0.3, 0.2, 0.15, 0.15, inverse=True) == "neutre"


def test_builder_writes_one_shared_json_and_preserves_archived_diagnostics(tmp_path, monkeypatch):
    import pronofoot.team_diagnostics as diagnostics_module

    processed = tmp_path / "data/processed"
    processed.mkdir(parents=True)
    (processed / "goal-predictions.json").write_text(json.dumps({
        "matches": {
            "future": {
                "competition_slug": "comp", "season": "2025/26",
                "kickoff_utc": "2026-01-12T20:00:00Z",
                "home_team": "Team", "away_team": "Opponent",
                "home_team_id": "team", "away_team_id": "opponent",
            }
        }
    }), encoding="utf-8")
    archived = [{"status": "ok", "offense": "neutre", "defense": "favorable"},
                {"status": "ok", "offense": "défavorable", "defense": "neutre"}]
    (processed / "prediction-history-v3-poisson.json").write_text(json.dumps({
        "records": [{"match_id": "old", "team_diagnostics": archived}]
    }), encoding="utf-8")
    monkeypatch.setattr(diagnostics_module, "_load_analytics", lambda _base: _analytics())

    result = build_team_diagnostics(tmp_path, datetime(2026, 1, 10, tzinfo=UTC))
    assert set(result["matches"]) == {"old", "future"}
    assert result["matches"]["old"]["teams"] == archived
    assert result["matches"]["future"]["teams"][0]["status"] == "ok"
    saved = json.loads((processed / "team-diagnostics.json").read_text(encoding="utf-8"))
    assert saved == result
