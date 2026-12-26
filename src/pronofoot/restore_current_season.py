"""Safely restore files from a pre-rebuild snapshot archive."""
from __future__ import annotations

import argparse
import hashlib
import json
import zipfile
from pathlib import Path, PurePosixPath


def restore_snapshot(archive_path: Path, *, dry_run: bool = True, root: Path = Path.cwd()) -> list[str]:
    restored: list[str] = []
    prepared: list[tuple[str, Path, bytes]] = []
    with zipfile.ZipFile(archive_path) as archive:
        names = archive.namelist()
        if "SNAPSHOT-MANIFEST.json" not in names:
            raise ValueError("Manifeste absent du snapshot.")
        manifest = json.loads(archive.read("SNAPSHOT-MANIFEST.json"))
        if manifest.get("schema_version") != 1 or not isinstance(manifest.get("files"), list):
            raise ValueError("Version ou structure de snapshot invalide.")
        for item in manifest["files"]:
            name = item["path"]
            relative = PurePosixPath(name)
            if relative.is_absolute() or ".." in relative.parts or name.startswith("/"):
                raise ValueError(f"Chemin interdit dans le snapshot: {name}")
            if name not in names:
                raise ValueError(f"Fichier absent de l'archive: {name}")
            data = archive.read(name)
            if hashlib.sha256(data).hexdigest() != item["sha256"]:
                raise ValueError(f"Contrôle SHA-256 échoué: {name}")
            destination = root / Path(*relative.parts)
            try:
                destination.resolve().relative_to(root.resolve())
            except ValueError as exc:
                raise ValueError(f"Destination hors du répertoire de restauration: {name}") from exc
            prepared.append((name, destination, data))
        # Tous les chemins et toutes les empreintes sont validés avant la première écriture.
        if not dry_run:
            for name, destination, data in prepared:
                destination.parent.mkdir(parents=True, exist_ok=True)
                temporary = destination.with_suffix(destination.suffix + ".restore-tmp")
                temporary.write_bytes(data)
                temporary.replace(destination)
        restored = [name for name, _, _ in prepared]
    return restored


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--apply", action="store_true", help="Appliquer réellement la restauration.")
    args = parser.parse_args()
    files = restore_snapshot(args.archive, dry_run=not args.apply)
    print(json.dumps({"mode": "apply" if args.apply else "dry-run", "files": files}, indent=2))


if __name__ == "__main__":
    main()
