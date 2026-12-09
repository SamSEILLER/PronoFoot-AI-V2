from pronofoot.selection_rules import apply_frequency_selection, build_historical_frequencies


def _result(probability=50.0):
    return {"status": "available", "probability_yes": probability, "selection": "NON"}


def _frequencies(home, away):
    return {
        "status": "available", "market": "over_1_5",
        "home": {"frequency_pct": home, "sample_size": 10, "successes": int(home / 10)},
        "away": {"frequency_pct": away, "sample_size": 10, "successes": int(away / 10)},
    }


def test_non_requires_both_frequencies_at_or_below_no_threshold():
    result = apply_frequency_selection(_result(), _frequencies(20, 35), 65, "over_1_5")
    assert result["selection"] == "NON"
    assert result["no_threshold_pct"] == 35


def test_one_frequency_above_threshold_means_neutral():
    result = apply_frequency_selection(_result(), _frequencies(20, 40), 65, "over_1_5")
    assert result["selection"] == "NEUTRE"
    assert result["no_threshold_pct"] == 35


def test_oui_has_priority_over_low_historical_frequencies():
    result = apply_frequency_selection(_result(65), _frequencies(0, 0), 65, "over_1_5")
    assert result["selection"] == "OUI"


def test_threshold_is_dynamic_for_each_oui_threshold():
    result = apply_frequency_selection(_result(), _frequencies(30, 30), 70, "over_1_5")
    assert result["selection"] == "NON"
    assert result["no_threshold_pct"] == 30


def test_missing_frequency_never_creates_non():
    result = apply_frequency_selection(_result(), {"status": "unavailable"}, 70, "btts")
    assert result["selection"] == "NEUTRE"
    assert result["frequency_gate_status"] == "unavailable"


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
