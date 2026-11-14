from datetime import UTC, datetime, timedelta

from pronofoot.weather_collector import parse_wikidata_point, target_stage


def test_parse_wikidata_point():
    assert parse_wikidata_point("Point(2.333 48.867)") == (48.867, 2.333)
    assert parse_wikidata_point("Point(200 95)") is None
    assert parse_wikidata_point("invalid") is None


def test_target_stage_j7_and_j2():
    now = datetime(2026, 11, 14, 12, tzinfo=UTC)
    assert target_stage(now + timedelta(days=7), now) == "J-7"
    assert target_stage(now + timedelta(days=2), now) == "J-2"
    assert target_stage(now + timedelta(days=5), now) is None
