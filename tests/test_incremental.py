import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from pronofoot.incremental import sync_played_matches_incrementally


class FakeDateClient:
    def __init__(self, responses=None, fail_on=None):
        self.responses = responses or {}
        self.fail_on = fail_on
        self.calls = []

    def get_matches_by_date(self, match_date, status="played"):
        self.calls.append((match_date, status))
        if match_date == self.fail_on:
            raise RuntimeError("temporary PitchAPI failure")
        return {"data": {"date": match_date, "matches": self.responses.get(match_date, [])}}


def _record(match_id, league_id="l_TEST01", home_score=1, away_score=0):
    return {
        "id": match_id,
        "league": {"id": league_id, "name": "Test League"},
        "home_team": {"id": "t_HOME01", "name": "Home"},
        "away_team": {"id": "t_AWAY01", "name": "Away"},
        "date": "2026-11-16",
        "time_utc": "2026-11-16T18:00:00Z",
        "status": "finished",
        "score_home": home_score,
        "score_away": away_score,
    }


def test_incremental_sync_updates_known_match_adds_new_fixture_and_filters_other_leagues(tmp_path):
    matches_root = tmp_path / "matches"
    matches_root.mkdir()
    (matches_root / "test-league.json").write_text(json.dumps([
        {
            "provider_match_id": "m_OLD001",
            "season": "2026/2027",
            "competition_slug": "test-league",
            "home_score": None,
            "provider_record": {},
        }
    ]), encoding="utf-8")

    future_root = tmp_path / "matches_future"
    future_root.mkdir()
    (future_root / "test-league.json").write_text(json.dumps([
        {"provider_match_id": "m_NEW001", "season": "2026/2027"}
    ]), encoding="utf-8")

    competition = {
        "name": "Test League",
        "slug": "test-league",
        "provider_id": "l_TEST01",
        "mapping_status": "matched",
    }
    client = FakeDateClient({
        "2026-11-15": [_record("m_OLD001", home_score=2, away_score=1)],
        "2026-11-16": [
            _record("m_NEW001", home_score=3, away_score=0),
            _record("m_OTHER1", league_id="l_OTHER1"),
        ],
    })

    report = sync_played_matches_incrementally(
        client,
        [competition],
        {"test-league": ["2026/2027"]},
        matches_root=matches_root,
        future_root=future_root,
        future_raw_root=tmp_path / "future_raw",
        raw_root=tmp_path / "raw_dates",
        state_path=tmp_path / "state.json",
        now=datetime(2026, 11, 16, 12, tzinfo=UTC),
        initial_lookback_days=1,
        overlap_days=0,
    )

    saved = json.loads((matches_root / "test-league.json").read_text(encoding="utf-8"))
    by_id = {item["provider_match_id"]: item for item in saved}
    assert set(by_id) == {"m_OLD001", "m_NEW001"}
    assert by_id["m_OLD001"]["home_score"] == 2
    assert by_id["m_NEW001"]["season"] == "2026/2027"
    assert by_id["m_NEW001"]["home_score"] == 3
    assert report["api_requests"] == 2
    assert report["new_matches"] == 1
    assert report["existing_matches_refreshed"] == 1
    assert report["configured_competition_matches"] == 2
    state = json.loads((tmp_path / "state.json").read_text(encoding="utf-8"))
    assert state["last_successful_date"] == "2026-11-16"


def test_incremental_sync_does_not_advance_cursor_when_a_date_request_fails(tmp_path):
    state_path = tmp_path / "state.json"
    state_path.write_text(json.dumps({"last_successful_date": "2026-11-15"}), encoding="utf-8")
    competition = {
        "name": "Test League",
        "slug": "test-league",
        "provider_id": "l_TEST01",
        "mapping_status": "matched",
    }
    client = FakeDateClient(fail_on="2026-11-16")

    with pytest.raises(RuntimeError, match="temporary PitchAPI failure"):
        sync_played_matches_incrementally(
            client,
            [competition],
            {"test-league": ["2026/2027"]},
            matches_root=tmp_path / "matches",
            future_root=tmp_path / "future",
            future_raw_root=tmp_path / "future_raw",
            raw_root=tmp_path / "raw_dates",
            state_path=state_path,
            now=datetime(2026, 11, 16, 12, tzinfo=UTC),
            initial_lookback_days=1,
            overlap_days=0,
        )

    state = json.loads(state_path.read_text(encoding="utf-8"))
    assert state["last_successful_date"] == "2026-11-15"
    assert not (tmp_path / "raw_dates").exists()


def test_incremental_sync_is_idempotent_for_replayed_dates(tmp_path):
    competition = {
        "name": "Test League",
        "slug": "test-league",
        "provider_id": "l_TEST01",
        "mapping_status": "matched",
    }
    client = FakeDateClient({"2026-11-16": [_record("m_REPEAT1")]})
    args = dict(
        client=client,
        competitions=[competition],
        seasons_by_slug={"test-league": ["2026/2027"]},
        matches_root=tmp_path / "matches",
        future_root=tmp_path / "future",
        future_raw_root=tmp_path / "future_raw",
        raw_root=tmp_path / "raw_dates",
        state_path=tmp_path / "state.json",
        now=datetime(2026, 11, 16, 12, tzinfo=UTC),
        initial_lookback_days=1,
        overlap_days=0,
    )

    first = sync_played_matches_incrementally(**args)
    second = sync_played_matches_incrementally(**args)
    saved = json.loads((tmp_path / "matches/test-league.json").read_text(encoding="utf-8"))
    assert len(saved) == 1
    assert first["new_matches"] == 1
    assert second["new_matches"] == 0
    assert second["existing_matches_refreshed"] == 1
