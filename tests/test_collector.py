import json

from pronofoot.collector import (
    extract_match_records,
    merge_normalized_records,
    save_season_payload,
    select_latest_seasons,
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
