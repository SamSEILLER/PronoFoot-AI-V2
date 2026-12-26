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
