from __future__ import annotations

import math

import pytest

from pronofoot.over_2_5_v3_1 import THRESHOLD_PCT, over_2_5_probability, predict_o25


def test_o25_probability_matches_independent_poisson_formula() -> None:
    lh, la = 1.2, 1.1
    total = lh + la
    expected = 1 - math.exp(-total) * (1 + total + total * total / 2)
    assert over_2_5_probability(lh, la) == pytest.approx(expected)


def test_v31_selects_yes_at_inclusive_70_percent_threshold() -> None:
    # Find a total lambda whose O2.5 probability is above the 70% gate.
    result = predict_o25({"status": "estimated", "lambda_home": 2.0, "lambda_away": 1.8})
    assert result["status"] == "available"
    assert result["threshold_pct"] == THRESHOLD_PCT
    assert result["probability_yes"] >= 70
    assert result["selection"] == "OUI"


def test_v31_below_70_percent_is_neutral_not_no() -> None:
    result = predict_o25({"status": "estimated", "lambda_home": 0.8, "lambda_away": 0.8})
    assert result["status"] == "available"
    assert result["probability_yes"] < 70
    assert result["selection"] == "NEUTRE"


def test_v31_rejects_invalid_lambdas() -> None:
    with pytest.raises(ValueError):
        over_2_5_probability(-0.1, 1.0)
