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
    assert target_stage(now + timedelta(days=5), now) == "J-5"
    assert target_stage(now + timedelta(days=4), now) == "J-4"
    assert target_stage(now + timedelta(days=3), now) == "J-3"
    assert target_stage(now + timedelta(days=1), now) is None


def test_archive_played_weather_moves_single_forecast_and_deletes_temp_file(tmp_path):
    import json
    from pronofoot.weather_collector import archive_played_weather

    weather_dir = tmp_path / "weather"
    past_dir = tmp_path / "matches"
    weather_dir.mkdir()
    past_dir.mkdir()
    weather_file = weather_dir / "match-123.json"
    weather_file.write_text(json.dumps({
        "match_id": "match-123",
        "collection_stage": "J-2",
        "temperature_2m": 8,
        "forecast_hour": {"temperature_2m": 8},
    }), encoding="utf-8")
    past_file = past_dir / "league.json"
    past_file.write_text(json.dumps([
        {"provider_match_id": "match-123", "match_category": "past"},
        {"provider_match_id": "match-other", "match_category": "past"},
    ]), encoding="utf-8")

    archived, deleted, errors = archive_played_weather(weather_dir, past_dir)

    saved = json.loads(past_file.read_text(encoding="utf-8"))
    assert archived == 1
    assert deleted == 1
    assert errors == []
    assert saved[0]["weather"]["forecast"]["collection_stage"] == "J-2"
    assert saved[1].get("weather") is None
    assert not weather_file.exists()


def test_archive_played_weather_is_idempotent_and_keeps_unplayed_forecast(tmp_path):
    import json
    from pronofoot.weather_collector import archive_played_weather

    weather_dir = tmp_path / "weather"
    past_dir = tmp_path / "matches"
    weather_dir.mkdir()
    past_dir.mkdir()
    (weather_dir / "played.json").write_text(json.dumps({"collection_stage": "J-2"}), encoding="utf-8")
    (weather_dir / "not-played.json").write_text(json.dumps({"collection_stage": "J-7"}), encoding="utf-8")
    past_file = past_dir / "league.json"
    past_file.write_text(json.dumps([
        {"provider_match_id": "played", "weather": {"forecast": {"original": True}}},
    ]), encoding="utf-8")

    archived, deleted, errors = archive_played_weather(weather_dir, past_dir)

    saved = json.loads(past_file.read_text(encoding="utf-8"))
    assert archived == 0
    assert deleted == 1
    assert errors == []
    assert saved[0]["weather"]["forecast"]["original"] is True
    assert not (weather_dir / "played.json").exists()
    assert (weather_dir / "not-played.json").exists()
