from pronofoot.v5_absences import _adjust

FACT = {"player_name": "José Test", "status": "unavailable", "confidence": "confirmed"}


def test_lambda_drops_with_absent_scorer():
    value, absent = _adjust(2.0, [FACT], ["josetest"] * 4 + ["autre"] * 6)
    assert value == 1.6
    assert absent[0]["goals"] == 4


def test_reduction_is_capped_and_needs_enough_goals():
    assert _adjust(2.0, [FACT], ["josetest"] * 10)[0] == 1.5
    assert _adjust(2.0, [FACT], ["josetest"] * 3)[0] == 2.0


def test_doubtful_counts_half_and_return_counts_nothing():
    goals = ["josetest"] * 4 + ["autre"] * 6
    assert _adjust(2.0, [{**FACT, "status": "doubtful"}], goals)[0] == 1.8
    assert _adjust(2.0, [{**FACT, "status": "available"}], goals)[0] == 2.0
