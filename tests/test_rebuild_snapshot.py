import json
import zipfile

import pytest

from pronofoot.rebuild_snapshot import create_snapshot
from pronofoot.restore_current_season import restore_snapshot


def test_snapshot_can_restore_original_files_and_remove_new_files(tmp_path):
    config = tmp_path / "competitions.json"
    config.write_text(json.dumps({"competitions": [{"slug": "league-one"}]}))
    raw = tmp_path / "raw" / "league-one"
    raw.mkdir(parents=True)
    (raw / "2026.json").write_text('{"raw": true}')
    processed = tmp_path / "processed"
    processed.mkdir()
    original = processed / "league-one.json"
    original.write_text('[{"season":"2026/2027"}]')
    stats = processed / "season-goals.json"
    stats.write_text('{"competitions":[]}')
    report = processed / "report.json"
    report.write_text('{"status":"old"}')
    archive = tmp_path / "snapshot.zip"

    create_snapshot(config, tmp_path / "raw", processed, stats, report, archive, root=tmp_path)
    original.write_text("[]")
    (raw / "2026.json").write_text("{}")
    created_after_snapshot = raw / "new-season.json"
    created_after_snapshot.write_text('{"new": true}')

    dry_run_operations = restore_snapshot(archive, dry_run=True, root=tmp_path)
    assert sum(item.startswith("RESTORE:") for item in dry_run_operations) == 4
    assert "REMOVE: raw/league-one/new-season.json" in dry_run_operations
    assert created_after_snapshot.exists()

    restore_snapshot(archive, dry_run=False, root=tmp_path)
    assert original.read_text() == '[{"season":"2026/2027"}]'
    assert (raw / "2026.json").read_text() == '{"raw": true}'
    assert not created_after_snapshot.exists()


def test_restore_rejects_path_traversal(tmp_path):
    archive = tmp_path / "bad.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("SNAPSHOT-MANIFEST.json", json.dumps({
            "schema_version": 1,
            "files": [{"path": "../outside.txt", "sha256": "x"}],
        }))
        z.writestr("../outside.txt", "bad")
    with pytest.raises(ValueError, match="Chemin interdit"):
        restore_snapshot(archive, root=tmp_path)


def test_snapshot_archive_path_is_created_under_workspace(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    config = tmp_path / "config" / "competitions.json"
    config.parent.mkdir()
    config.write_text(json.dumps({"competitions": [{"slug": "league-one"}]}))
    processed = tmp_path / "data" / "processed" / "matches"
    processed.mkdir(parents=True)
    stats = tmp_path / "data" / "processed" / "season-goals.json"
    report = tmp_path / "data" / "processed" / "current-season-rebuild-report.json"

    result = create_snapshot(
        config_path=config.relative_to(tmp_path),
        raw_root=tmp_path / "data" / "raw" / "pitchapi",
        processed_root=processed,
        stats_path=stats,
        report_path=report,
        root=tmp_path,
    )

    archive = tmp_path / "artifacts" / "current-season-before-rebuild.zip"
    assert result["archive"] == str(archive)
    assert archive.is_file()
    with zipfile.ZipFile(archive) as snapshot:
        assert "SNAPSHOT-MANIFEST.json" in snapshot.namelist()


def test_module_entry_point_creates_snapshot(monkeypatch, tmp_path):
    import runpy
    import sys

    config = tmp_path / "config" / "competitions.json"
    config.parent.mkdir()
    config.write_text(json.dumps({"competitions": [{"slug": "league-one"}]}))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        sys,
        "argv",
        ["pronofoot.rebuild_snapshot"],
    )
    source = __import__("inspect").getsourcefile(create_snapshot)
    assert source is not None
    runpy.run_module("pronofoot.rebuild_snapshot", run_name="__main__")
    archive = tmp_path / "artifacts" / "current-season-before-rebuild.zip"
    assert archive.is_file()
    with zipfile.ZipFile(archive) as snapshot:
        assert "SNAPSHOT-MANIFEST.json" in snapshot.namelist()
