"""Create a restorable snapshot before a current-season rebuild."""
from __future__ import annotations

import hashlib
import json
import zipfile
from datetime import UTC, datetime
from pathlib import Path


def create_snapshot(
    config_path: Path = Path("config/competitions.json"),
    raw_root: Path = Path("data/raw/pitchapi"),
    processed_root: Path = Path("data/processed/matches"),
    stats_path: Path = Path("data/processed/season-goals.json"),
    report_path: Path = Path("data/processed/current-season-rebuild-report.json"),
    archive_path: Path = Path("artifacts/current-season-before-rebuild.zip"),
    root: Path = Path.cwd(),
) -> dict:
    config = json.loads(config_path.read_text(encoding="utf-8"))
    competitions = config.get("competitions")
    if not isinstance(competitions, list) or not competitions:
        raise ValueError("Aucune compétition configurée pour le snapshot.")

    paths: set[Path] = {stats_path, report_path}
    for competition in competitions:
        slug = str(competition.get("slug") or "")
        if not slug or Path(slug).name != slug:
            raise ValueError(f"Slug de compétition invalide: {slug!r}")
        paths.add(processed_root / f"{slug}.json")
        raw_dir = raw_root / slug
        if raw_dir.exists():
            paths.update(p for p in raw_dir.rglob("*") if p.is_file())

    archive_path.parent.mkdir(parents=True, exist_ok=True)
    files = []
    with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(paths):
            if not path.is_file():
                continue
            relative = path.resolve().relative_to(root.resolve()).as_posix()
            data = path.read_bytes()
            archive.writestr(relative, data)
            files.append({"path": relative, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)})
        manifest = {
            "schema_version": 1,
            "created_at_utc": datetime.now(UTC).isoformat(),
            "files": files,
        }
        archive.writestr("SNAPSHOT-MANIFEST.json", json.dumps(manifest, indent=2) + "\n")
    return {"archive": str(archive_path), "files": len(files), "manifest": manifest}
