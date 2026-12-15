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
def postgres(monkeypatch):
    dsn = os.getenv("TEST_PGVECTOR_DSN")
    if not dsn:
        pytest.skip("Requires a disposable pgvector database")
    monkeypatch.setenv("AI_INDEX_DSN", dsn)
    monkeypatch.setenv("AI_SERVICE_TOKEN", "storage-test-token")
    monkeypatch.setenv("AI_MODE", "provider")
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-storage-test-key")
    monkeypatch.setenv("AI_GENERATION_PROVIDER", "openai")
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
    sqlite_file = Path(tmp_path) / "knowledge.sqlite"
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
        assert import_index(sqlite_file, target)["chunks"] == 1
        assert target.execute("SELECT content, vector FROM chunks WHERE owner=?", (owner,)).fetchone() == {
            "content": "Synthetic archived policy.", "vector": None,
        }
        with pytest.raises(ValueError, match="empty target"):
            import_index(sqlite_file, target)
    finally:
        target.close()
    assert sqlite_file.read_bytes() == original
