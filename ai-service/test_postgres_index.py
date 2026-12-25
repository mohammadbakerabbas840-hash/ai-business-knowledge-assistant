import hashlib
import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier, Event
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

import main
from import_sqlite_index import import_index
from index_database import IndexUnavailable, PostgresIndex


@pytest.fixture
def postgres(monkeypatch, parser_fixture):
    dsn = os.getenv("TEST_PGVECTOR_DSN")
    if not dsn:
        pytest.skip("Requires a disposable pgvector database")
    monkeypatch.setenv("AI_INDEX_DSN", dsn)
    monkeypatch.setenv("AI_SERVICE_TOKEN", "storage-test-token")
    monkeypatch.setenv("AI_MODE", "provider")
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-storage-test-key")
    monkeypatch.setenv("AI_GENERATION_PROVIDER", "openai")
    monkeypatch.setattr(main, "scan_document", lambda _content: int(__import__("time").time()))
    main.provider_settings.cache_clear()
    try:
        yield dsn
    finally:
        main.provider_settings.cache_clear()


def test_postgres_persists_vector_generations_and_tombstones_across_app_lifecycles(postgres, monkeypatch):
    owner = str(uuid4().int % 10**14 + 10**14)
    outsider = str(int(owner) + 1)
    monkeypatch.setattr(main, "embed", lambda texts: [[1.0, 0.0, 0.5] for _ in texts])
    create = {"owner_id": owner, "document_id": "11", "generation": 1}
    headers = {"X-Service-Token": "storage-test-token", "X-Personal-Provider-Consent": "true"}
    files = {"file": ("policy.txt", b"Annual leave is 25 days.")}
    with TestClient(main.app, headers=headers) as client:
        assert client.post("/documents", data=create, files=files).json() == {"chunks": 1}
    with TestClient(main.app, headers=headers) as client:
        assert client.post("/index/status", json={"owner_id": owner, "document_ids": ["11"]}).json() == {
            "documents": {"11": {"generation": 1, "chunks": 1}},
        }
        assert client.post("/index/status", json={"owner_id": outsider, "document_ids": ["11"]}).json() == {"documents": {}}
        source = {"owner_id": owner, "document_ids": ["11"], "query": "Annual leave", "mode": "vector"}
        result = client.post("/search/passages", json=source)
        assert result.status_code == 200, result.text
        assert result.json()["passages"][0]["text"] == "Annual leave is 25 days."
        digest = hashlib.sha256(files["file"][1]).hexdigest()
        permitted = client.post("/search/passages", json={**source, "screening": {"11": f"{digest}:1:1"}})
        assert permitted.json()["passages"] == result.json()["passages"]
        mismatched = client.post("/search/passages", json={**source, "screening": {"11": f"{digest}:1:0"}})
        assert mismatched.json()["passages"] == []
        stale = {"11": f"{digest}:2:1"}
        assert client.post("/search/passages", json={**source, "screening": stale}).json()["passages"] == []
        assert client.post("/index/status", json={"owner_id": owner, "document_ids": ["11"],
                                                 "screening": stale}).json()["documents"] == {}
        assert client.post("/documents", data={**create, "generation": 0}, files=files).status_code == 409
        assert client.delete(f"/documents/{owner}/11").status_code == 204
        assert client.post("/documents", data={**create, "generation": 2}, files=files).status_code == 409


def test_postgres_lease_excludes_a_second_worker_and_deletion_fences_the_first(postgres, monkeypatch):
    owner = str(uuid4().int % 10**14 + 10**14)
    started = Event()
    resume = Event()

    def embed(texts):
        started.set()
        assert resume.wait(timeout=8)
        return [[1.0, 0.5] for _ in texts]

    monkeypatch.setattr(main, "embed", embed)
    data = {"owner_id": owner, "document_id": "12", "generation": 1}
    files = {"file": ("policy.txt", b"Synthetic concurrent index policy.")}
    with TestClient(main.app, headers={"X-Service-Token": "storage-test-token", "X-Personal-Provider-Consent": "true"}) as client, ThreadPoolExecutor(1) as worker:
        first = worker.submit(client.post, "/documents", data=data, files=files)
        try:
            assert started.wait(timeout=8)
            assert client.post("/documents", data=data, files=files).status_code == 409
            assert client.delete(f"/documents/{owner}/12").status_code == 204
        finally:
            resume.set()
        assert first.result(timeout=10).status_code == 409
        assert client.post("/index/status", json={"owner_id": owner, "document_ids": ["12"]}).json() == {"documents": {}}

        started.clear()
        resume.clear()
        data = {**data, "document_id": "13", "generation": 2}
        identity = {**data, "version": 1, "generation": 1, "sha256": hashlib.sha256(files["file"][1]).hexdigest()}
        first = worker.submit(client.post, "/documents", data=data, files=files)
        try:
            assert started.wait(timeout=8)
            for _ in range(2):
                assert client.post("/screening/revoke", json=identity).status_code == 204
        finally:
            resume.set()
        assert first.result(timeout=10).status_code == 409
        assert client.post("/documents", data={**data, "generation": 3}, files=files).status_code == 422
        assert client.post("/index/status", json={"owner_id": owner, "document_ids": ["13"]}).json() == {"documents": {}}


def test_postgres_concurrent_requests_reserve_against_one_daily_budget(postgres, monkeypatch):
    monkeypatch.setenv("AI_PROVIDER_RATES", '{"synthetic-model":[0,1000000]}')
    monkeypatch.setenv("AI_PROVIDER_DAILY_MICRO_USD", "10")
    owner = str(uuid4().int % 10**14 + 10**14)
    barrier = Barrier(2, timeout=10)

    def request(_):
        token = main.provider_owner.set(owner)
        try:
            barrier.wait()
            main.reserve_provider("chat/completions", {"model": "synthetic-model", "max_completion_tokens": 10})
            return 200
        except main.ProviderError as error:
            return error.status_code
        finally:
            main.provider_owner.reset(token)

    with ThreadPoolExecutor(max_workers=2) as workers:
        assert sorted(workers.map(request, range(2))) == [200, 429]


def test_sqlite_index_can_import_once_without_mutating_source(postgres, monkeypatch, tmp_path):
    if os.getenv("TEST_PGVECTOR_IMPORT") != "1":
        pytest.skip("Import requires an empty, dedicated pgvector database")
    monkeypatch.delenv("AI_INDEX_DSN")
    monkeypatch.setenv("AI_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("AI_MODE", "local")
    main.provider_settings.cache_clear()
    owner = "329118"
    with TestClient(main.app, headers={"X-Service-Token": "storage-test-token"}) as client:
        upload = client.post("/documents", data={"owner_id": owner, "document_id": "1"},
                             files={"file": ("policy.txt", b"Synthetic archived policy.")})
        assert upload.status_code == 200
        main.revoke_screening(owner, "2", hashlib.sha256(b"Revoked original").hexdigest(), 1, 0)
    sqlite_file = Path(tmp_path) / "knowledge.sqlite"
    with sqlite3.connect(sqlite_file) as legacy:
        legacy.execute("""INSERT INTO indexed_documents (owner, document, digest, signature, chunks)
                       VALUES (?, '3', ?, 'revoked:2:1', 1)""", (owner, hashlib.sha256(b"Archived detection").hexdigest()))
    original = sqlite_file.read_bytes()
    malformed = tmp_path / "invalid-vector.sqlite"
    malformed.write_bytes(original)
    with sqlite3.connect(malformed) as corrupt:
        corrupt.execute("UPDATE chunks SET vector=?", ("not a vector",))
    target = PostgresIndex(postgres)
    try:
        with pytest.raises(IndexUnavailable):
            import_index(malformed, target)
        assert target.execute("SELECT count(*) AS total FROM index_generations").fetchone()["total"] == 0
        imported = import_index(sqlite_file, target)
        assert imported["chunks"] == 1
        assert imported["screening_revocations"] == 2
        assert target.execute("SELECT content, vector FROM chunks WHERE owner=?", (owner,)).fetchone() == {
            "content": "Synthetic archived policy.", "vector": None,
        }
        with pytest.raises(ValueError, match="empty target"):
            import_index(sqlite_file, target)
    finally:
        target.close()
    assert sqlite_file.read_bytes() == original
    monkeypatch.setenv("AI_INDEX_DSN", postgres)
    monkeypatch.setenv("DOCUMENT_SCREENING_MODE", "required")
    with TestClient(main.app, headers={"X-Service-Token": "storage-test-token"}) as client:
        rejected = client.post("/documents", data={"owner_id": owner, "document_id": "2", "generation": 1},
                               files={"file": ("revoked.txt", b"Revoked original")})
        assert rejected.status_code == 422 and rejected.headers["X-Screening-Revoked"] == "true"
        assert client.post("/documents", data={"owner_id": owner, "document_id": "3", "version": 2, "generation": 2},
                           files={"file": ("archived.txt", b"Archived detection")}).status_code == 422
        request = {"owner_id": owner, "document_id": "1"}
        assert client.post("/preview", json=request).status_code == 404
        assert client.post("/documents", data={**request, "generation": 1},
                           files={"file": ("policy.txt", b"Synthetic archived policy.")}).status_code == 200
        assert client.post("/preview", json=request).status_code == 200
