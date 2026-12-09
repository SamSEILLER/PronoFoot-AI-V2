from pronofoot.selection_rules import apply_frequency_selection, build_historical_frequencies


def _result(probability=50.0):
    return {"status": "available", "probability_yes": probability,
            "probability_no": round(100 - probability, 2), "selection": "NEUTRE"}


def _frequencies(home, away):
    return {
        "status": "available", "market": "over_1_5",
        "home": {"frequency_pct": home, "sample_size": 10, "successes": int(home / 10)},
        "away": {"frequency_pct": away, "sample_size": 10, "successes": int(away / 10)},
    }


def test_non_uses_probability_no_strictly_above_70_not_historical_frequencies():
    result = apply_frequency_selection(_result(29.99), _frequencies(90, 90), 65, "over_1_5")
    assert result["selection"] == "NON"
    assert result["no_threshold_pct"] == 70
    assert result["selection_rule"] == "oui_probability_threshold_then_probability_no_strictly_gt_70"


def test_probability_no_exactly_70_is_neutral():
    result = apply_frequency_selection(_result(30), _frequencies(0, 0), 65, "over_1_5")
    assert result["selection"] == "NEUTRE"


def test_probability_no_below_70_is_neutral_when_oui_not_validated():
    result = apply_frequency_selection(_result(30.01), _frequencies(0, 0), 65, "over_1_5")
    assert result["selection"] == "NEUTRE"


def test_oui_has_priority_over_probability_no():
    result = apply_frequency_selection(_result(65), _frequencies(0, 0), 65, "over_1_5")
    assert result["selection"] == "OUI"


def test_non_does_not_require_historical_frequency_data():
    result = apply_frequency_selection(_result(20), {"status": "unavailable"}, 65, "btts")
    assert result["selection"] == "NON"
    assert result["frequency_gate_status"] == "not_used_for_no_verdict"


def test_btts_frequency_counts_matches_where_both_sides_scored():
    features = {
        "home": {"recent_matches": [
            {"goals_for": 1, "goals_against": 0},
            {"goals_for": 2, "goals_against": 1},
        ]},
        "away": {"recent_matches": [
            {"goals_for": 1, "goals_against": 1},
            {"goals_for": 0, "goals_against": 2},
        ]},
    }
    result = build_historical_frequencies(features, "btts")
    assert result["home"]["frequency_pct"] == 50
    assert result["away"]["frequency_pct"] == 50
