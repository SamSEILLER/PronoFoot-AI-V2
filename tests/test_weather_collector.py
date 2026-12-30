from datetime import UTC, datetime, timedelta

from pronofoot.weather_collector import forecast_days_for_kickoff, resolve_stadium, target_stage


def test_resolve_stadium_prefers_verified_stadium_coordinates():
    registry = {"teams": {"t_home": {
        "team_name": "Club test",
        "stadium_name": "Stade test",
        "home_stadium": {"name": "Stade test", "city": "Ville test", "coordinates": {"latitude": 48.1, "longitude": 7.2}, "city_coordinates": {"latitude": 48.2, "longitude": 7.3}, "status": "verified"},
    }}}
    result = resolve_stadium({"home_team_id": "t_home"}, registry)
    assert result["status"] == "verified"
    assert result["location_source"] == "stadium"
    assert result["latitude"] == 48.1
    assert result["longitude"] == 7.2


def test_resolve_stadium_falls_back_to_verified_city_coordinates():
    registry = {"teams": {"t_home": {
        "team_name": "Club test",
        "stadium_name": "Stade test",
        "home_stadium": {"name": "Stade test", "city": "Ville test", "coordinates": None, "city_coordinates": {"latitude": 48.2, "longitude": 7.3}, "status": "verified"},
    }}}
    result = resolve_stadium({"home_team_id": "t_home"}, registry)
    assert result["status"] == "verified"
    assert result["location_source"] == "city"
    assert result["latitude"] == 48.2
    assert result["longitude"] == 7.3


def test_resolve_stadium_skips_unverified_location():
    registry = {"teams": {"t_home": {
        "team_name": "Club test",
        "home_stadium": {"name": "Stade test", "coordinates": None, "city_coordinates": None, "status": "pending_verification"},
    }}}
    result = resolve_stadium({"home_team_id": "t_home"}, registry)
    assert result["status"] == "unverified"
    assert result["reason"] == "no_verified_stadium_or_city_coordinates"


def test_target_stage_j7_and_j2():
    now = datetime(2026, 11, 14, 12, tzinfo=UTC)
    assert target_stage(now + timedelta(days=7), now) == "J-7"
    assert target_stage(now + timedelta(days=2), now) == "J-2"
    assert target_stage(now + timedelta(days=5), now) == "J-5"
    assert target_stage(now + timedelta(days=4), now) == "J-4"
    assert target_stage(now + timedelta(days=3), now) == "J-3"
    assert target_stage(now + timedelta(days=1), now) == "J-1"
    assert target_stage(now, now) is None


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
    kept = json.loads((tmp_path / "weather_archive/match-123.json").read_text(encoding="utf-8"))
    assert kept["collection_stage"] == "J-2"
    assert all("weather" not in match for match in saved)  # fichier des matchs inchangé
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
    (tmp_path / "weather_archive").mkdir()
    (tmp_path / "weather_archive/played.json").write_text(json.dumps({"original": True}), encoding="utf-8")
    past_file = past_dir / "league.json"
    past_file.write_text(json.dumps([{"provider_match_id": "played"}]), encoding="utf-8")

    archived, deleted, errors = archive_played_weather(weather_dir, past_dir)

    saved = json.loads((tmp_path / "weather_archive/played.json").read_text(encoding="utf-8"))
    assert archived == 0
    assert deleted == 1
    assert errors == []
    assert saved["original"] is True
    assert not (weather_dir / "played.json").exists()
    assert (weather_dir / "not-played.json").exists()


def test_resolve_stadium_uses_verified_match_specific_venue_when_present():
    registry = {"teams": {"t_home": {"team_name": "Club test", "home_stadium": {
        "name": "Stade habituel", "city": "Ville A",
        "coordinates": {"latitude": 48.1, "longitude": 7.2}, "status": "verified"
    }}}}
    result = resolve_stadium({"home_team_id": "t_home", "match_venue": {
        "name": "Stade neutre", "city": "Ville B", "status": "verified",
        "coordinates": {"latitude": 49.1, "longitude": 8.2}
    }}, registry)
    assert result["venue_type"] == "match_venue"
    assert result["stadium_name"] == "Stade neutre"
    assert result["latitude"] == 49.1


def test_resolve_stadium_ignores_unverified_match_venue_and_uses_home_ground():
    registry = {"teams": {"t_home": {"team_name": "Club test", "home_stadium": {
        "name": "Stade habituel", "city": "Ville A",
        "coordinates": {"latitude": 48.1, "longitude": 7.2}, "status": "verified"
    }}}}
    result = resolve_stadium({"home_team_id": "t_home", "match_venue": {
        "name": "Stade neutre", "city": "Ville B", "status": "unverified",
        "coordinates": {"latitude": 49.1, "longitude": 8.2}
    }}, registry)
    assert result["venue_type"] == "regular_home_stadium"
    assert result["stadium_name"] == "Stade habituel"
    assert result["latitude"] == 48.1


def test_resolve_stadium_uses_verified_external_match_venue_registry_entry():
    registry = {"teams": {"t_home": {"team_name": "Club test", "home_stadium": {
        "name": "Stade habituel", "city": "Ville A",
        "coordinates": {"latitude": 48.1, "longitude": 7.2}, "status": "verified"
    }}}}
    venue = {"name": "Stade neutre", "city": "Ville B", "status": "verified",
             "coordinates": {"latitude": 49.1, "longitude": 8.2}}
    result = resolve_stadium({"home_team_id": "t_home"}, registry, venue)
    assert result["venue_type"] == "match_venue"
    assert result["stadium_name"] == "Stade neutre"
    assert result["latitude"] == 49.1



def test_run_collection_uses_nested_verified_match_venue_override(tmp_path, monkeypatch):
    import json
    import pronofoot.weather_collector as weather

    fixtures_dir = tmp_path / "fixtures"
    weather_dir = tmp_path / "weather"
    reference_dir = tmp_path / "reference"
    past_dir = tmp_path / "past"
    for directory in (fixtures_dir, weather_dir, reference_dir, past_dir):
        directory.mkdir()

    match_id = "m_3FjwuH"
    kickoff = datetime(2026, 11, 25, 20, tzinfo=UTC)
    (fixtures_dir / "competition.json").write_text(json.dumps([{
        "provider_match_id": match_id,
        "match_category": "future",
        "kickoff_utc": kickoff.isoformat(),
        "home_team_id": "t_shakhtar",
        "home_team": "Shakhtar Donetsk",
        "away_team": "Fenerbahçe",
        "competition": "UEFA Champions League",
        "competition_slug": "uefa-champions-league",
    }]), encoding="utf-8")

    stadiums_path = reference_dir / "stadiums.json"
    stadiums_path.write_text(json.dumps({"provider": "Static project registry", "teams": {
        "t_shakhtar": {"team_name": "Shakhtar Donetsk", "home_stadium": {
            "name": "Current home venue not established",
            "coordinates": None,
            "city_coordinates": None,
            "status": "current_home_venue_unresolved",
        }}
    }}), encoding="utf-8")
    venues_path = reference_dir / "match_venues.json"
    venues_path.write_text(json.dumps({"schema_version": 1, "matches": {
        match_id: {
            "name": "Stamford Bridge",
            "city": "London, United Kingdom",
            "coordinates": {"latitude": 51.4817, "longitude": -0.19103},
            "status": "verified",
            "source": {"provider": "official club announcement"},
        }
    }}), encoding="utf-8")

    monkeypatch.setattr(weather, "FIXTURES_DIR", fixtures_dir)
    monkeypatch.setattr(weather, "WEATHER_DIR", weather_dir)
    monkeypatch.setattr(weather, "STADIUMS_FILE", stadiums_path)
    monkeypatch.setattr(weather, "MATCH_VENUES_FILE", venues_path)
    # Les chemins par défaut des fonctions de chargement sont liés à la définition.
    monkeypatch.setattr(weather, "load_stadium_registry", lambda: json.loads(stadiums_path.read_text(encoding="utf-8")))
    monkeypatch.setattr(weather, "load_match_venue_registry", lambda: json.loads(venues_path.read_text(encoding="utf-8")))
    monkeypatch.setattr(weather, "ROOT", tmp_path)

    requested_stadiums = []
    def fake_forecast(stadium, _kickoff, _now):
        requested_stadiums.append(stadium)
        return {
            "provider": "Open-Meteo",
            "request_attempts": 1,
            "retrieved_at_utc": "2026-11-19T12:00:00+00:00",
            "latitude": stadium["latitude"],
            "longitude": stadium["longitude"],
            "forecast_hour": {"time_utc": kickoff.isoformat()},
        }

    monkeypatch.setattr(weather, "fetch_match_forecast", fake_forecast)
    report = weather.run_collection(now=datetime(2026, 11, 19, 12, tzinfo=UTC))

    assert report["status"] == "COMPLETE", report["errors"]
    assert report["forecasts_saved"] == 1
    assert report["unverified_stadiums"] == 0
    assert requested_stadiums[0]["venue_type"] == "match_venue"
    assert requested_stadiums[0]["stadium_name"] == "Stamford Bridge"
    assert requested_stadiums[0]["latitude"] == 51.4817
    assert requested_stadiums[0]["longitude"] == -0.19103
    saved = json.loads((weather_dir / f"{match_id}.json").read_text(encoding="utf-8"))
    assert saved["stadium"]["venue_type"] == "match_venue"
    assert saved["latitude"] == 51.4817
    assert saved["longitude"] == -0.19103


def test_load_match_venue_registry_defaults_to_empty(tmp_path):
    from pronofoot.weather_collector import load_match_venue_registry
    assert load_match_venue_registry(tmp_path / "missing.json") == {"schema_version": 1, "matches": {}}


def test_load_match_venue_registry_rejects_invalid_shape(tmp_path):
    import json
    import pytest
    from pronofoot.weather_collector import load_match_venue_registry
    path = tmp_path / "venues.json"
    path.write_text(json.dumps({"schema_version": 1, "venues": []}), encoding="utf-8")
    with pytest.raises(ValueError):
        load_match_venue_registry(path)


def test_resolve_stadium_does_not_use_historical_inactive_ground_as_weather_fallback():
    registry = {"teams": {"t_shakhtar": {"team_name": "Shakhtar Donetsk", "home_stadium": {
        "name": "Current home venue not established", "coordinates": None,
        "city_coordinates": None, "status": "current_home_venue_unresolved"
    }, "historical_stadium": {
        "name": "Donbas Arena", "coordinates": {"latitude": 48.020833, "longitude": 37.809722},
        "status": "historical_inactive"
    }}}}
    result = resolve_stadium({"home_team_id": "t_shakhtar"}, registry)
    assert result["status"] == "unverified"
    assert result["reason"] == "no_verified_stadium_or_city_coordinates"



def test_open_meteo_request_retries_timeout_then_succeeds(monkeypatch):
    from unittest.mock import Mock
    import requests
    import pronofoot.weather_collector as weather

    response = Mock()
    response.status_code = 200
    response.raise_for_status.return_value = None
    response.json.return_value = {"hourly": {"time": []}}
    calls = []

    def fake_get(*args, **kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            raise requests.Timeout("temporary timeout")
        return response

    monkeypatch.setattr(weather.requests, "get", fake_get)
    monkeypatch.setattr(weather.time, "sleep", lambda _delay: None)

    payload, attempts = weather._request_open_meteo({"latitude": 48.0})

    assert payload == {"hourly": {"time": []}}
    assert attempts == 2
    assert len(calls) == 2
    assert calls[0]["timeout"] == weather.REQUEST_TIMEOUT == 30
    assert calls[0]["headers"]["User-Agent"] == weather.USER_AGENT


def test_open_meteo_request_does_not_retry_non_transient_http_error(monkeypatch):
    from unittest.mock import Mock
    import requests
    import pytest
    import pronofoot.weather_collector as weather

    response = Mock()
    response.status_code = 400
    error = requests.HTTPError("bad request", response=response)
    response.raise_for_status.side_effect = error
    calls = []

    def fake_get(*args, **kwargs):
        calls.append(kwargs)
        return response

    monkeypatch.setattr(weather.requests, "get", fake_get)
    monkeypatch.setattr(weather.time, "sleep", lambda _delay: pytest.fail("unexpected retry"))

    with pytest.raises(requests.HTTPError):
        weather._request_open_meteo({"latitude": 48.0})

    assert len(calls) == 1


def test_open_meteo_request_stops_after_initial_attempt_and_four_retries(monkeypatch):
    import requests
    import pytest
    import pronofoot.weather_collector as weather

    calls = []
    def fake_get(*args, **kwargs):
        calls.append(kwargs)
        raise requests.Timeout("still unavailable")

    delays = []
    monkeypatch.setattr(weather.requests, "get", fake_get)
    monkeypatch.setattr(weather.time, "sleep", delays.append)

    with pytest.raises(requests.Timeout) as error:
        weather._request_open_meteo({"latitude": 48.0})

    assert len(calls) == 4
    assert delays == [2.0, 4.0, 8.0]
    assert error.value.request_attempts == 4



def test_forecast_days_are_adapted_to_kickoff_with_timezone_margin():
    now = datetime(2026, 11, 19, 12, tzinfo=UTC)
    assert forecast_days_for_kickoff(now + timedelta(days=2), now) == 4
    assert forecast_days_for_kickoff(now + timedelta(days=7), now) == 9
    assert forecast_days_for_kickoff(now + timedelta(days=14), now) == 16


def test_fetch_match_forecast_requests_only_adapted_window_and_keeps_hourly_variables(monkeypatch):
    from unittest.mock import Mock
    import pronofoot.weather_collector as weather

    now = datetime(2026, 11, 19, 12, tzinfo=UTC)
    kickoff = datetime(2026, 11, 22, 18, tzinfo=UTC)
    target_unix = int(kickoff.timestamp())
    response = Mock()
    response.raise_for_status.return_value = None
    response.json.return_value = {
        "timezone": "Europe/Paris",
        "hourly": {
            "time": [target_unix],
            **{key: [1] for key in weather.HOURLY_VARIABLES},
        },
    }
    captured = {}
    def fake_get(_url, params, **kwargs):
        captured.update(params)
        return response

    monkeypatch.setattr(weather.requests, "get", fake_get)
    result = weather.fetch_match_forecast(
        {"latitude": 48.0, "longitude": 2.0}, kickoff, now
    )

    assert captured["forecast_days"] == 5
    assert captured["hourly"] == ",".join(weather.HOURLY_VARIABLES)
    assert result["forecast_days_requested"] == 5
    assert result["forecast_hour"]["time_utc"] == kickoff.isoformat()


def test_fixture_has_unresolved_playoff_participant():
    from pronofoot.weather_collector import fixture_has_unresolved_participant

    assert fixture_has_unresolved_participant({"home_team": "New England Revolution/Philadelphia Union", "away_team": "Columbus Crew"})
    assert fixture_has_unresolved_participant({"home_team": "TBD", "away_team": "Columbus Crew"})
    assert not fixture_has_unresolved_participant({"home_team": "New England Revolution", "away_team": "Columbus Crew"})
