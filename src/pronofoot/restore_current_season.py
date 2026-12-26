"""Safely restore files from a pre-rebuild snapshot archive."""
from __future__ import annotations

import argparse
import hashlib
import json
import zipfile
from pathlib import Path, PurePosixPath


def _safe_destination(name: str, root: Path) -> Path:
    relative = PurePosixPath(name)
    if relative.is_absolute() or ".." in relative.parts or name.startswith("/"):
        raise ValueError(f"Chemin interdit dans le snapshot: {name}")
    destination = root / Path(*relative.parts)
    try:
        destination.resolve().relative_to(root.resolve())
    except ValueError as exc:
        raise ValueError(f"Destination hors du répertoire de restauration: {name}") from exc
    return destination


def restore_snapshot(archive_path: Path, *, dry_run: bool = True, root: Path = Path.cwd()) -> list[str]:
    operations: list[str] = []
    prepared: list[tuple[str, Path, bytes]] = []
    removals: dict[str, Path] = {}
    with zipfile.ZipFile(archive_path) as archive:
        names = archive.namelist()
        if "SNAPSHOT-MANIFEST.json" not in names:
            raise ValueError("Manifeste absent du snapshot.")
        manifest = json.loads(archive.read("SNAPSHOT-MANIFEST.json"))
        if manifest.get("schema_version") != 1 or not isinstance(manifest.get("files"), list):
            raise ValueError("Version ou structure de snapshot invalide.")

        archived_paths: set[str] = set()
        for item in manifest["files"]:
            name = item["path"]
            destination = _safe_destination(name, root)
            if name not in names:
                raise ValueError(f"Fichier absent de l'archive: {name}")
            data = archive.read(name)
            if hashlib.sha256(data).hexdigest() != item["sha256"]:
                raise ValueError(f"Contrôle SHA-256 échoué: {name}")
            archived_paths.add(name)
            prepared.append((name, destination, data))

        # Les nouveaux fichiers créés dans les emplacements gérés sont supprimés au rollback.
        # Les anciennes archives sans managed_paths restent compatibles.
        managed_paths = manifest.get("managed_paths", [])
        if not isinstance(managed_paths, list):
            raise ValueError("Liste managed_paths invalide.")
        for item in managed_paths:
            kind, name = item.get("kind"), item.get("path")
            if kind not in {"file", "directory"} or not isinstance(name, str):
                raise ValueError("Entrée managed_paths invalide.")
            managed = _safe_destination(name, root)
            if kind == "file":
                if name not in archived_paths and managed.is_file():
                    removals[name] = managed
                continue
            if managed.exists():
                if not managed.is_dir():
                    raise ValueError(f"Répertoire géré invalide: {name}")
                for candidate in managed.rglob("*"):
                    if not candidate.is_file():
                        continue
                    relative = candidate.resolve().relative_to(root.resolve()).as_posix()
                    if relative not in archived_paths:
                        # Un lien symbolique est supprimé comme lien, jamais suivi hors du dépôt.
                        _safe_destination(relative, root)
                        removals[relative] = candidate

        # Tous les chemins, empreintes et suppressions sont validés avant la première écriture.
        if not dry_run:
            for name, destination, data in prepared:
                destination.parent.mkdir(parents=True, exist_ok=True)
                temporary = destination.with_suffix(destination.suffix + ".restore-tmp")
                temporary.write_bytes(data)
                temporary.replace(destination)
            for destination in removals.values():
                destination.unlink(missing_ok=True)

        operations = [f"RESTORE: {name}" for name, _, _ in prepared]
        operations.extend(f"REMOVE: {name}" for name in sorted(removals))
    return operations


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--apply", action="store_true", help="Appliquer réellement la restauration.")
    args = parser.parse_args()
    operations = restore_snapshot(args.archive, dry_run=not args.apply)
    print(json.dumps({"mode": "apply" if args.apply else "dry-run", "operations": operations}, indent=2))


if __name__ == "__main__":
    main()
