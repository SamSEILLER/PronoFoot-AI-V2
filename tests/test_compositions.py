from datetime import datetime, timezone

from pronofoot.compositions import _has_lineup_players, _parse_kickoff, _snapshot_for, build_public_compositions


def test_pitchapi_snapshot_windows():
    assert _snapshot_for(168) == "J-7"
    assert _snapshot_for(48) == "J-2"
    assert _snapshot_for(24) == "J-1"
    assert _snapshot_for(8) == "J0"
    assert _snapshot_for(1) == "J0"
    assert _snapshot_for(0) is None


def test_parse_kickoff_normalizes_to_utc():
    value = _parse_kickoff("2026-11-16T10:00:00+01:00")
    assert value == datetime(2026, 11, 16, 9, 0, tzinfo=timezone.utc)


def test_lineup_metadata_is_not_mistaken_for_player_lists():
    metadata = {
        "home": {"formation": "", "confirmed": False, "starters": None, "subs": None},
        "away": {"formation": "", "confirmed": False, "starters": None, "subs": None},
    }
    assert _has_lineup_players(metadata) is False
    metadata["home"]["starters"] = [{"name": "Player A"}]
    assert _has_lineup_players(metadata) is True



def test_public_compositions_include_pitchapi_only(tmp_path):
    import json

    root = tmp_path / "compositions"
    pitchapi = root / "pitchapi" / "match-1"
    legacy = root / "legacy_provider" / "match-1"
    pitchapi.mkdir(parents=True)
    legacy.mkdir(parents=True)
    (pitchapi / "J-7.json").write_text(json.dumps({
        "provider": "PitchAPI", "match_id": "match-1", "status": "metadata_only"
    }), encoding="utf-8")
    (legacy / "J-7.json").write_text(json.dumps({
        "provider": "Legacy", "match_id": "match-1", "status": "provided"
    }), encoding="utf-8")
    (root / "pitchapi-report.json").write_text(json.dumps({"status": "PARTIAL"}), encoding="utf-8")
    (root / "legacy-report.json").write_text(json.dumps({"status": "SUCCESS"}), encoding="utf-8")

    result = build_public_compositions(root, tmp_path / "public.json")
    assert [item["provider"] for item in result["records"]] == ["PitchAPI"]
    assert list(result["sources"]) == ["pitchapi"]
