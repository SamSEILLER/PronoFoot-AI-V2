from pronofoot.selection_rules import apply_frequency_selection


def _result(probability=50.0):
    return {"status": "available", "probability_yes": probability,
            "probability_no": round(100 - probability, 2), "selection": "NEUTRE"}


def test_non_when_probability_yes_is_strictly_below_40():
    result = apply_frequency_selection(_result(39.99), None, 65, "over_1_5")
    assert result["selection"] == "NON"
    assert result["no_threshold_pct"] == 60
    assert result["selection_rule"] == "oui_at_market_threshold_no_if_probability_yes_strictly_lt_40_else_neutral"


def test_probability_yes_exactly_40_is_neutral():
    result = apply_frequency_selection(_result(40), None, 65, "over_1_5")
    assert result["selection"] == "NEUTRE"


def test_probability_yes_between_40_and_65_is_neutral():
    result = apply_frequency_selection(_result(40.01), None, 65, "over_1_5")
    assert result["selection"] == "NEUTRE"


def test_oui_threshold_is_inclusive():
    result = apply_frequency_selection(_result(65), None, 65, "over_1_5")
    assert result["selection"] == "OUI"


def test_probability_yes_below_65_and_above_40_is_neutral():
    result = apply_frequency_selection(_result(64.99), None, 65, "btts")
    assert result["selection"] == "NEUTRE"


def test_selection_rules_are_independent_of_historical_frequencies():
    low = apply_frequency_selection(_result(20), {"status": "available"}, 65, "btts")
    high = apply_frequency_selection(_result(20), {"status": "unavailable"}, 65, "btts")
    assert low["selection"] == high["selection"] == "NON"
