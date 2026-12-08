import pytest
from pronofoot.over_under_model_v2 import over_probability, btts_probability, predict_markets, build_predictions, _market

def test_over_15_probability_known_value():
    assert over_probability(2.6, 1) == pytest.approx(0.7326, abs=0.0001)
def test_over_25_probability_known_value():
    assert over_probability(2.6, 2) == pytest.approx(0.4816, abs=0.0001)
def test_markets_complement_and_threshold():
    result = predict_markets(1.2, 1.4)
    assert result["markets"]["over_1_5"]["prediction"] == "OUI"
    assert result["markets"]["over_2_5"]["prediction"] == "NON"
    for market in result["markets"].values(): assert market["probability_yes"] + market["probability_no"] == pytest.approx(100)
def test_thresholds_are_market_specific_and_inclusive():
    result = predict_markets(1.2, 1.4)["markets"]
    assert result["over_1_5"]["threshold"] == 65
    assert result["over_2_5"]["threshold"] == 70
    assert result["btts"]["threshold"] == 70
    assert _market(0.65, 65)["prediction"] == "OUI"
    assert _market(0.6499, 65)["prediction"] == "NON"
    assert _market(0.70)["prediction"] == "OUI"
    assert _market(0.6999)["prediction"] == "NON"
def test_invalid_lambda_unavailable():
    assert predict_markets(None, 1.0)["status"] == "unavailable"
    with pytest.raises(ValueError): over_probability(-1, 1)
def test_build_predictions_preserves_unavailable():
    payload = build_predictions({"matches": {"x": {"expected_goals": {"status": "unavailable"}}}})
    assert payload["matches"]["x"]["status"] == "unavailable"


def test_btts_probability_from_home_and_away_lambdas():
    assert btts_probability(1.45, 1.10) == pytest.approx(0.5107, abs=0.001)
    assert btts_probability(0.0, 1.1) == 0.0
    with pytest.raises(ValueError):
        btts_probability(-0.1, 1.0)


def test_btts_market_added_and_complementary():
    result = predict_markets(1.45, 1.10)
    market = result["markets"]["btts"]
    assert market["probability_yes"] == pytest.approx(51.07, abs=0.1)
    assert market["probability_yes"] + market["probability_no"] == pytest.approx(100)
    assert market["prediction"] == "NON"
