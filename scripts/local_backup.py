"""Create and verify a local SQLite workspace backup, or restore into a new directory."""
import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import sqlite3
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile


DATABASES = {"application.sqlite", "knowledge.sqlite"}
MANIFEST = "manifest.json"
WINDOWS_DEVICES = {"CON", "PRN", "NUL", "AUX", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def sqlite_snapshot(source: Path, target: Path) -> None:
    if not source.is_file():
        raise ValueError("A source database is missing")
    with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as original, closing(sqlite3.connect(target)) as snapshot:
        original.backup(snapshot)
        if snapshot.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("SQLite integrity check failed")


def safe_member(name: str) -> PurePosixPath:
    path = PurePosixPath(name)
    if (not name or name != path.as_posix() or path.is_absolute() or ".." in path.parts
        or any(part.endswith((".", " ")) for part in path.parts)
        or any(part.split(".")[0].upper() in WINDOWS_DEVICES for part in path.parts)
        or any(char in name for char in '\\:<>|?*"')
        or (name not in DATABASES and not (len(path.parts) > 1 and path.parts[0] == "uploads"))):
        raise ValueError("Unexpected backup member path")
    return path


def create(application: Path, knowledge: Path, uploads: Path, output: Path) -> int:
    if not uploads.is_dir() or uploads.is_symlink() or output.resolve().is_relative_to(uploads.resolve()):
        raise ValueError("Use a dedicated upload directory and place the backup outside it")
    with TemporaryDirectory(prefix="knowledge-backup-") as scratch:
        staging = Path(scratch)
        sqlite_snapshot(application, staging / "application.sqlite")
        sqlite_snapshot(knowledge, staging / "knowledge.sqlite")
        files = {name: staging / name for name in DATABASES}
        for source in uploads.rglob("*"):
            if source.is_symlink() or source.is_junction():
                raise ValueError("Backup uploads cannot include symlinks or junctions")
            if source.is_file():
                key = safe_member("uploads/" + source.relative_to(uploads).as_posix()).as_posix()
                files[key] = source
        with output.open("xb") as archive, ZipFile(archive, "w", compression=ZIP_DEFLATED) as bundle:
            checks = {}
            for name, source in sorted(files.items()):
                digest = hashlib.sha256()
                with source.open("rb") as content, bundle.open(name, "w", force_zip64=True) as entry:
                    for block in iter(lambda: content.read(1024 * 1024), b""):
                        digest.update(block)
                        entry.write(block)
                checks[name] = digest.hexdigest()
            bundle.writestr(MANIFEST, json.dumps({"version": 1, "sha256": checks}))
    return len(files)


def validated_manifest(bundle: ZipFile) -> dict[str, str]:
    names = bundle.namelist()
    if len(set(names)) != len(names) or bundle.getinfo(MANIFEST).file_size > 16 * 1024 * 1024:
        raise ValueError("Invalid backup manifest")
    manifest = json.loads(bundle.read(MANIFEST))
    if not isinstance(manifest, dict):
        raise ValueError("Invalid backup manifest")
    entries = manifest.get("sha256")
    if manifest.get("version") != 1 or not isinstance(entries, dict) or set(names) != {MANIFEST, *entries} or not DATABASES <= entries.keys():
        raise ValueError("Backup entries do not match the manifest")
    # Windows extraction is case insensitive. Reject aliases before writing anything.
    folded = set()
    for name, expected in entries.items():
        safe_member(name)
        if name.casefold() in folded:
            raise ValueError("Backup contains an unsafe filename")
        folded.add(name.casefold())
        with bundle.open(name) as entry:
            if hashlib.file_digest(entry, "sha256").hexdigest() != expected:
                raise ValueError("Backup checksum mismatch")
    return entries


def verify(archive: Path) -> int:
    with ZipFile(archive) as bundle:
        return len(validated_manifest(bundle))


def restore(archive: Path, destination: Path) -> int:
    with ZipFile(archive) as bundle:
        entries = validated_manifest(bundle)
        destination.mkdir(exist_ok=False)
        for name in entries:
            out = destination.joinpath(*safe_member(name).parts)
            out.parent.mkdir(parents=True, exist_ok=True)
            with bundle.open(name) as entry, out.open("xb") as target:
                shutil.copyfileobj(entry, target)
        (destination / "uploads").mkdir(exist_ok=True)
        for name in DATABASES:
            with closing(sqlite3.connect((destination / name).resolve().as_uri() + "?mode=ro", uri=True)) as restored:
                if restored.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                    raise ValueError("Restored SQLite integrity check failed")
    return len(entries)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    backup = commands.add_parser("create")
    for argument in ("application", "knowledge", "uploads", "output"):
        backup.add_argument(argument, type=Path)
    backup.add_argument("--writes-paused", action="store_true", required=True)
    check = commands.add_parser("verify")
    check.add_argument("archive", type=Path)
    recover = commands.add_parser("restore")
    recover.add_argument("archive", type=Path)
    recover.add_argument("destination", type=Path)
    args = parser.parse_args()
    if args.action == "create":
        count = create(args.application, args.knowledge, args.uploads, args.output)
    elif args.action == "verify":
        count = verify(args.archive)
    else:
        count = restore(args.archive, args.destination)
    print(f"{args.action}: {count} entries")


if __name__ == "__main__":
    main()
