import json
import hashlib
import sqlite3
from zipfile import ZipFile

import pytest

from local_backup import create, restore, verify


def test_backup_round_trip_verifies_both_databases_and_files(tmp_path):
    app = tmp_path / "test-app.sqlite"
    index = tmp_path / "test-index.sqlite"
    for db in (app, index):
        with sqlite3.connect(db) as connection:
            connection.execute("CREATE TABLE evidence (name TEXT)")
            connection.execute("INSERT INTO evidence VALUES (?)", (db.name,))
        connection.close()
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    (uploads / "fixture.txt").write_text("Synthetic business document.", encoding="utf-8")
    artifact = tmp_path / "backup.zip"
    assert create(app, index, uploads, artifact) == 3
    assert verify(artifact) == 3
    restored = tmp_path / "restored"
    assert restore(artifact, restored) == 3
    assert (restored / "uploads/fixture.txt").read_text(encoding="utf-8") == "Synthetic business document."
    with sqlite3.connect(restored / "application.sqlite") as connection:
        assert connection.execute("SELECT name FROM evidence").fetchone() == (app.name,)
    connection.close()
    with sqlite3.connect(restored / "knowledge.sqlite") as connection:
        assert connection.execute("SELECT name FROM evidence").fetchone() == (index.name,)
    connection.close()
    with pytest.raises(FileExistsError):
        restore(artifact, restored)


def test_untrusted_archive_cannot_write_outside_restore_directory(tmp_path):
    archive = tmp_path / "malformed.zip"
    with ZipFile(archive, "w") as bundle:
        expected = hashlib.sha256(b"synthetic").hexdigest()
        entries = {"application.sqlite": expected, "knowledge.sqlite": expected, "../outside.txt": expected}
        for name in entries:
            bundle.writestr(name, b"synthetic")
        bundle.writestr("manifest.json", json.dumps({"version": 1, "sha256": entries}))
    destination = tmp_path / "restored"
    with pytest.raises(ValueError, match="Unexpected backup member path"):
        restore(archive, destination)
    assert not destination.exists()
    assert not (tmp_path / "outside.txt").exists()
