from datetime import UTC, datetime
import json

from pronofoot.status import build_site_status


def test_status_is_green_when_both_sources_are_fresh_and_clean(tmp_path):
    now = datetime(2026, 11, 2, 16, tzinfo=UTC)
    stamp = now.isoformat()
    (tmp_path / "data/processed").mkdir(parents=True)
    (tmp_path / "data/processed/collection_report.json").write_text(json.dumps({
        "status": "COMPLETE", "last_successful_collection_at_utc": stamp,
        "generated_at_utc": stamp, "competitions": [], "competitions_total": 0,
    }))
    odds_dir = tmp_path / "data/processed/odds/unibet/2026-11-02"
    odds_dir.mkdir(parents=True)
    (odds_dir / "collection-report-160000Z.json").write_text(json.dumps({
        "generated_at_utc": stamp, "status": "COMPLETE", "summary": {}, "errors": [],
    }))
    result = build_site_status(tmp_path, now)
    assert result["status"] == "ok"
    assert result["history"]["status"] == "ok"
    assert result["odds"]["status"] == "ok"


def test_status_is_red_only_when_both_sources_failed_and_are_stale(tmp_path):
    now = datetime(2026, 11, 2, 16, tzinfo=UTC)
    old = "2026-10-31T10:00:00+00:00"
    (tmp_path / "data/processed").mkdir(parents=True)
    (tmp_path / "data/processed/collection_report.json").write_text(json.dumps({
        "status": "FAILED", "last_successful_collection_at_utc": old,
        "generated_at_utc": now.isoformat(), "competitions": [],
    }))
    odds_dir = tmp_path / "data/processed/odds/unibet/2026-11-02"
    odds_dir.mkdir(parents=True)
    (odds_dir / "collection-report-160000Z.json").write_text(json.dumps({
        "generated_at_utc": now.isoformat(), "status": "FAILED", "summary": {},
        "errors": [{"error": "provider unavailable"}],
    }))
    result = build_site_status(tmp_path, now)
    assert result["history"]["status"] == "error"
    assert result["odds"]["status"] == "error"
    assert result["status"] == "error"


def test_unmatched_odds_are_informational_when_collection_is_recent(tmp_path):
    now = datetime(2026, 11, 2, 16, tzinfo=UTC)
    stamp = now.isoformat()
    (tmp_path / "data/processed").mkdir(parents=True)
    (tmp_path / "data/processed/collection_report.json").write_text(json.dumps({
        "status": "COMPLETE", "last_successful_collection_at_utc": stamp, "competitions": [],
    }))
    odds_dir = tmp_path / "data/processed/odds/unibet/2026-11-02"
    odds_dir.mkdir(parents=True)
    (odds_dir / "collection-report-160000Z.json").write_text(json.dumps({
        "generated_at_utc": stamp, "status": "COMPLETE",
        "summary": {
            "unmatched_or_ambiguous_fixtures": 3,
            "fixtures_not_matched": 1,
            "fixtures_absent_from_odds_api_feed": 2,
            "events_without_unibet_markets": 1,
        }, "errors": [],
    }))
    result = build_site_status(tmp_path, now)
    assert result["odds"]["status"] == "ok"
    assert result["odds"]["fixtures_not_matched"] == 1
    assert result["odds"]["fixtures_absent_from_odds_api_feed"] == 2
    assert result["status"] == "ok"


def test_project_root_prefers_checkout_when_package_is_installed(monkeypatch, tmp_path):
    from pronofoot import status

    monkeypatch.chdir(tmp_path)
    (tmp_path / ".git").mkdir()
    monkeypatch.delenv("PRONOFOOT_PROJECT_ROOT", raising=False)
    assert status._project_root() == tmp_path.resolve()


def test_project_root_honors_explicit_environment_override(monkeypatch, tmp_path):
    from pronofoot import status

    checkout = tmp_path / "checkout"
    checkout.mkdir()
    monkeypatch.setenv("PRONOFOOT_PROJECT_ROOT", str(checkout))
    assert status._project_root() == checkout.resolve()

def test_status_backfills_split_from_legacy_snapshot_diagnostics(tmp_path):
    now = datetime(2026, 11, 2, 16, tzinfo=UTC)
    stamp = now.isoformat()
    processed = tmp_path / "data/processed"
    processed.mkdir(parents=True)
    (processed / "collection_report.json").write_text(json.dumps({
        "status": "COMPLETE", "last_successful_collection_at_utc": stamp, "competitions": [],
    }))
    snapshot_dir = processed / "odds/unibet/2026-11-02"
    snapshot_dir.mkdir(parents=True)
    (snapshot_dir / "snapshot-160000Z.json").write_text(json.dumps({
        "unmatched_fixtures": [
            {"diagnostic_reason": "team_names_mismatch"},
            {"diagnostic_reason": "event_not_found_in_provider_feed"},
            {"diagnostic_reason": "competition_not_found"},
        ],
    }))
    (snapshot_dir / "collection-report-160000Z.json").write_text(json.dumps({
        "generated_at_utc": stamp, "status": "COMPLETE",
        "snapshot_file": "data/processed/odds/unibet/2026-11-02/snapshot-160000Z.json",
        "summary": {"unmatched_or_ambiguous_fixtures": 3}, "errors": [],
    }))

    result = build_site_status(tmp_path, now)

    assert result["odds"]["fixtures_not_matched"] == 1
    assert result["odds"]["fixtures_absent_from_odds_api_feed"] == 2


def test_weather_status_is_included_and_fresh_when_collection_is_complete(tmp_path):
    now = datetime(2026, 11, 17, 9, tzinfo=UTC)
    stamp = now.isoformat()
    processed = tmp_path / "data/processed"
    processed.mkdir(parents=True)
    (processed / "collection_report.json").write_text(json.dumps({
        "status": "COMPLETE", "last_successful_collection_at_utc": stamp, "competitions": [],
    }))
    odds_dir = processed / "odds/unibet/2026-11-17"
    odds_dir.mkdir(parents=True)
    (odds_dir / "collection-report-090000Z.json").write_text(json.dumps({
        "generated_at_utc": stamp, "status": "COMPLETE", "summary": {}, "errors": [],
    }))
    weather_dir = processed / "weather"
    weather_dir.mkdir()
    (weather_dir / "collection-report.json").write_text(json.dumps({
        "provider": "Open-Meteo", "generated_at_utc": stamp, "status": "COMPLETE",
        "forecasts_saved": 4, "fixtures_considered": 4, "errors": [],
    }))

    result = build_site_status(tmp_path, now)

    assert result["weather"]["status"] == "ok"
    assert result["weather"]["provider"] == "Open-Meteo"
    assert result["weather"]["forecasts_saved"] == 4
    assert result["weather"]["last_success_at_utc"] == stamp.replace("+00:00", "Z")



def test_weather_partial_keeps_fresh_contribution_and_previous_complete_timestamp(tmp_path):
    now = datetime(2026, 11, 18, 9, tzinfo=UTC)
    previous_complete = "2026-11-17T08:00:00Z"
    previous_success = "2026-11-17T08:00:00Z"
    processed = tmp_path / "data/processed"
    weather_dir = processed / "weather"
    weather_dir.mkdir(parents=True)
    (processed / "site-status.json").write_text(json.dumps({
        "weather": {
            "collection_status": "COMPLETE",
            "last_success_at_utc": previous_success,
            "last_complete_success_at_utc": previous_complete,
        }
    }))
    (weather_dir / "collection-report.json").write_text(json.dumps({
        "provider": "Open-Meteo", "generated_at_utc": "2026-11-18T08:28:51Z",
        "status": "PARTIAL", "forecasts_saved": 28, "fixtures_considered": 31,
        "errors": [{"status": "LOCATION_NOT_VERIFIED"}, {"status": "WEATHER_FETCH_FAILED"}],
    }))

    result = build_site_status(tmp_path, now)
    weather = result["weather"]

    assert weather["status"] == "warning"
    assert weather["collection_status"] == "PARTIAL"
    assert weather["forecasts_saved"] == 28
    assert weather["last_success_at_utc"] == "2026-11-18T08:28:51Z"
    assert weather["last_complete_success_at_utc"] == previous_complete
    assert weather["age_hours"] == 0.52
