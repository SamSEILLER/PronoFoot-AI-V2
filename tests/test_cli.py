"""Tests du point d'entrée de collecte."""
from pronofoot.cli import _season_value


def test_season_value_from_string():
    assert _season_value("2025/2026") == "2025/2026"


def test_season_value_from_object():
    assert _season_value({"season": "2025/2026"}) == "2025/2026"
