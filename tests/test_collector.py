import json
from datetime import date

from pronofoot.collector import (
    extract_match_records,
    merge_normalized_records,
    resolve_competition_catalogue,
    save_season_payload,
    select_latest_seasons,
    sync_future_matches,
)


def test_select_latest_pitchapi_seasons():
    seasons = ["2023/2024", "2025/2026", "2024/2025"]
    assert select_latest_seasons(seasons, 2) == ["2025/2026", "2024/2025"]


def test_extract_official_data_matches_envelope():
    records = [{"id": "m_ABC123"}, {"id": "m_DEF456"}]
    assert extract_match_records({"data": {"league": {}, "matches": records}}) == records
    assert extract_match_records({"data": {"matches": []}}) == []


def test_raw_season_path_handles_slash(tmp_path):
    path = save_season_payload(
        {"data": {"matches": []}},
        {"name": "Premier League", "slug": "gb-premier-league"},
        "2025/2026",
        raw_root=tmp_path,
    )
    assert path.name == "2025-2026.json"
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["response"] == {"data": {"matches": []}}


def test_merge_keeps_records_without_ids():
    existing = [{"provider_match_id": "m_ABC123"}, {"provider_match_id": None, "v": "old"}]
    incoming = [{"provider_match_id": "m_ABC123", "v": "updated"}, {"provider_match_id": None, "v": "new"}]
    merged = merge_normalized_records(existing, incoming)
    assert len(merged) == 3
    assert merged[0]["v"] == "updated"
    assert merged[1]["v"] == "old"
    assert merged[2]["v"] == "new"


def test_future_sync_moves_only_ids_confirmed_as_played(tmp_path):
    competition = {"name": "Premier League", "slug": "gb-premier-league"}
    raw_file = tmp_path / "future.json"
    future_root = tmp_path / "matches_future"
    future_root.mkdir()
    (future_root / "gb-premier-league.json").write_text(json.dumps([
        {"provider_match_id": "m_done", "match_category": "future", "kickoff_utc": "2026-11-04T18:00:00Z"},
        {"provider_match_id": "m_postponed", "match_category": "future", "kickoff_utc": "2026-11-05T18:00:00Z"},
    ]), encoding="utf-8")

    path, moved = sync_future_matches(
        [{"id": "m_new", "status": "scheduled", "time_utc": "2026-11-06T18:00:00Z"}],
        competition,
        "2026",
        raw_file,
        played_match_ids={"m_done"},
        output_root=future_root,
        collection_date=date(2026, 11, 3),
    )
    saved = json.loads(path.read_text(encoding="utf-8"))
    ids = {item["provider_match_id"] for item in saved}
    assert moved == 1
    assert ids == {"m_postponed", "m_new"}
    assert all(item["match_category"] == "future" for item in saved)


def test_resolve_competitions_only_by_explicit_name_match():
    configured = [
        {"name": "Premier League", "slug": "gb-premier-league"},
        {"name": "Ligue des champions UEFA", "slug": "uefa-champions-league"},
    ]
    catalogue = {
        "data": {
            "leagues": [
                {"id": "l_ABC123", "name": "Premier League", "seasons": ["2025/2026"]},
                {"id": "l_DEF456", "name": "UEFA Champions League", "seasons": ["2025/2026"]},
            ]
        }
    }
    result = resolve_competition_catalogue(configured, catalogue)
    assert result[0]["provider_id"] == "l_ABC123"
    assert result[0]["available_seasons"] == ["2025/2026"]
    assert result[1]["provider_id"] is None
    assert result[1]["mapping_status"] == "not_found"


def test_resolve_competitions_supports_declared_aliases():
    configured = [{"name": "Ligue des champions UEFA", "aliases": ["UEFA Champions League"]}]
    catalogue = {"data": {"leagues": [{"id": "l_DEF456", "name": "UEFA Champions League", "seasons": []}]}}
    result = resolve_competition_catalogue(configured, catalogue)
    assert result[0]["provider_id"] == "l_DEF456"


def test_explicit_provider_id_is_validated_with_name_and_country():
    configured = [{
        "name": "Belgian Pro League",
        "aliases": ["First Division A"],
        "provider_id": "l_2L6d1F",
        "provider_country_code": "BEL",
    }]
    catalogue = {"data": {"leagues": [{
        "id": "l_2L6d1F",
        "name": "First Division A",
        "country_code": "BEL",
        "seasons": ["2024/2025", "2025/2026", "2026/2027"],
    }]}}
    result = resolve_competition_catalogue(configured, catalogue)
    assert result[0]["mapping_status"] == "matched"
    assert result[0]["provider_id"] == "l_2L6d1F"
    assert result[0]["provider_name"] == "First Division A"
    assert len(result[0]["available_seasons"]) == 3


def test_explicit_provider_id_rejects_country_mismatch():
    configured = [{
        "name": "Premier League",
        "provider_id": "l_4WFCIZ",
        "provider_country_code": "ENG",
    }]
    catalogue = {"data": {"leagues": [{
        "id": "l_4WFCIZ", "name": "Premier League", "country_code": "SCO",
    }]}}
    result = resolve_competition_catalogue(configured, catalogue)
    assert result[0]["provider_id"] is None
    assert result[0]["mapping_status"] == "provider_country_mismatch"


def test_explicit_provider_id_rejects_name_mismatch():
    configured = [{
        "name": "Premier League",
        "provider_id": "l_4WFCIZ",
        "provider_country_code": "ENG",
    }]
    catalogue = {"data": {"leagues": [{
        "id": "l_4WFCIZ", "name": "Championship", "country_code": "ENG",
    }]}}
    result = resolve_competition_catalogue(configured, catalogue)
    assert result[0]["provider_id"] is None
    assert result[0]["mapping_status"] == "provider_name_mismatch"

 
def test_future_sync_keeps_only_utc_collection_date_through_day_plus_thirteen(tmp_path):
    from datetime import date

    competition = {"name": "Premier League", "slug": "gb-premier-league"}
    path, moved = sync_future_matches(
        [
            {"id": "m_today", "time_utc": "2026-11-03T00:00:00Z"},
            {"id": "m_day7", "time_utc": "2026-11-10T23:59:59Z"},
            {"id": "m_day13", "time_utc": "2026-11-16T23:59:59Z"},
            {"id": "m_old", "time_utc": "2026-11-02T23:59:59Z"},
            {"id": "m_day14", "time_utc": "2026-11-17T00:00:00Z"},
            {"id": "m_missing", "status": "scheduled"},
            {"id": "m_invalid", "time_utc": "not-a-date"},
        ],
        competition, "2026", tmp_path / "raw.json", set(),
        output_root=tmp_path / "processed",
        collection_date=date(2026, 11, 3),
    )
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert moved == 4  # 4 enregistrements retirés : hors fenêtre ou kickoff invalide
    assert {item["provider_match_id"] for item in saved} == {"m_today", "m_day7", "m_day13"}


def test_future_sync_removes_stale_existing_matches_outside_window(tmp_path):
    from datetime import date

    competition = {"name": "Premier League", "slug": "gb-premier-league"}
    root = tmp_path / "processed"
    root.mkdir()
    (root / "gb-premier-league.json").write_text(json.dumps([
        {"provider_match_id": "m_expired", "kickoff_utc": "2026-11-02T18:00:00Z"},
        {"provider_match_id": "m_later", "kickoff_utc": "2026-11-17T18:00:00Z"},
        {"provider_match_id": "m_inside", "kickoff_utc": "2026-11-09T18:00:00Z"},
    ]), encoding="utf-8")

    path, moved = sync_future_matches(
        [], competition, "2026", tmp_path / "raw.json", set(),
        output_root=root, collection_date=date(2026, 11, 3),
    )
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert moved == 2  # le match expiré et celui au-delà de J+7 sont retirés
    assert {item["provider_match_id"] for item in saved} == {"m_inside"}

def test_uefa_competitions_match_current_pitchapi_catalogue_codes():
    """Protège les IDs UEFA réels et leur code pays commun INT-2."""
    configured = [
        {
            "name": "Ligue des champions UEFA",
            "aliases": ["Champions League"],
            "provider_id": "l_0bfbkO",
            "provider_country_code": "INT-2",
        },
        {
            "name": "Ligue Europa UEFA",
            "aliases": ["Europa League"],
            "provider_id": "l_38d9HA",
            "provider_country_code": "INT-2",
        },
    ]
    catalogue = {"data": {"leagues": [
        {
            "id": "l_0bfbkO",
            "name": "Champions League",
            "country_code": "INT-2",
            "seasons": ["2025/2026", "2026/2027"],
        },
        {
            "id": "l_38d9HA",
            "name": "Europa League",
            "country_code": "INT-2",
            "seasons": ["2025/2026", "2026/2027"],
        },
    ]}}

    result = resolve_competition_catalogue(configured, catalogue)

    assert [item["mapping_status"] for item in result] == ["matched", "matched"]
    assert [item["provider_id"] for item in result] == ["l_0bfbkO", "l_38d9HA"]
    assert [item["provider_country_code"] for item in result] == ["INT-2", "INT-2"]



def test_unresolved_competition_reports_same_country_candidates():
    configured = [{
        "name": "J1 League", "aliases": ["Japan J1 League"],
        "provider_country_code": "JPN",
    }]
    catalogue = {"data": {"leagues": [
        {"id": "l_JPN123", "name": "J.League", "country_code": "JPN",
         "seasons": ["2026"]},
        {"id": "l_KOR123", "name": "K League 1", "country_code": "KOR",
         "seasons": ["2026"]},
    ]}}
    result = resolve_competition_catalogue(configured, catalogue)
    assert result[0]["mapping_status"] == "not_found"
    assert result[0]["provider_id"] is None
    assert result[0]["catalogue_candidates"] == [
        {"id": "l_JPN123", "name": "J.League", "country_code": "JPN",
         "seasons": ["2026"]}
    ]


def test_j1_league_matches_verified_pitchapi_catalogue_entry():
    configured = [{
        "name": "J1 League",
        "aliases": ["Japan J1 League", "J. League"],
        "provider_id": "l_2ApGa4",
        "provider_country_code": "JPN",
    }]
    catalogue = {"data": {"leagues": [{
        "id": "l_2ApGa4",
        "name": "J. League",
        "country_code": "JPN",
        "seasons": ["2022", "2023", "2024", "2025", "2026"],
    }]}}
    result = resolve_competition_catalogue(configured, catalogue)
    assert result[0]["mapping_status"] == "matched"
    assert result[0]["provider_id"] == "l_2ApGa4"
    assert result[0]["provider_name"] == "J. League"
    assert result[0]["available_seasons"] == ["2022", "2023", "2024", "2025", "2026"]
