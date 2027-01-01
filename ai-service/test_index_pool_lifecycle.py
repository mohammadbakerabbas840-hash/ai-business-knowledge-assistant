from contextvars import copy_context

import pytest
from fastapi.testclient import TestClient
from psycopg_pool import PoolClosed, PoolTimeout

import index_database
import main


@pytest.fixture
def pool_factory(monkeypatch, tmp_path):
    monkeypatch.setenv("AI_MODE", "local")
    monkeypatch.setenv("AI_SERVICE_TOKEN", "offline-lifecycle-fixture")
    monkeypatch.setenv("AI_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("AI_INDEX_DSN", raising=False)
    pools = []

    class FakePool:
        def __init__(self, dsn):
            self.dsn = dsn
            self.closed = 0
            self.borrowed = 0
            self.returned = 0

        def getconn(self, timeout=None):
            if self.closed:
                raise PoolClosed("closed")
            self.borrowed += 1
            return self

        def putconn(self, connection):
            assert connection is self
            self.returned += 1

        def close(self):
            self.closed += 1

    def build(dsn):
        pool = FakePool(dsn)
        pools.append(pool)
        return pool

    monkeypatch.setattr(index_database, "_new_pool", build)
    yield pools
    main.provider_settings.cache_clear()


def test_sqlite_lifespan_does_not_create_a_postgres_pool(pool_factory):
    with TestClient(main.app) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/ready", headers={"X-Service-Token": "offline-lifecycle-fixture"}).status_code == 200
    assert pool_factory == []


def test_unused_configured_pool_is_not_opened_on_shutdown(pool_factory, monkeypatch):
    monkeypatch.setenv("AI_INDEX_DSN", "unused-db")
    with TestClient(main.app) as client:
        assert client.get("/health").status_code == 200
    assert pool_factory == []


def test_readiness_uses_a_short_checkout_budget_when_the_pool_is_saturated(pool_factory, monkeypatch):
    monkeypatch.setenv("AI_INDEX_DSN", "synthetic-saturation")
    original = index_database._new_pool
    waits = []

    def saturated(dsn):
        pool = original(dsn)

        def checkout(timeout=None):
            waits.append(timeout)
            raise PoolTimeout("Synthetic internal connection detail")

        pool.getconn = checkout
        return pool

    monkeypatch.setattr(index_database, "_new_pool", saturated)
    with TestClient(main.app) as client:
        response = client.get("/ready", headers={"X-Service-Token": "offline-lifecycle-fixture"})
        assert response.status_code == 503
        assert response.json() == {"detail": "Service unavailable"}
    assert waits == [1]


def test_lifespans_reuse_then_close_their_own_pool(pool_factory, monkeypatch):
    monkeypatch.setenv("AI_INDEX_DSN", "offline-db")
    request_contexts = []

    def read_index():
        request_contexts.append(copy_context())
        index = main.database()
        index.close()
        return {"status": "ok"}

    # The health route is synchronous, like the index routes. Its body runs
    # in a worker thread and must inherit the lifespan's request pool.
    route = next(route for route in main.app.routes if route.path == "/health")
    monkeypatch.setattr(route.dependant, "call", read_index)
    for expected_pool_count in (1, 2):
        with TestClient(main.app) as client:
            for _ in range(2):
                assert client.get("/health").status_code == 200
            assert len(pool_factory) == expected_pool_count
            assert pool_factory[-1].closed == 0
            assert pool_factory[-1].borrowed == pool_factory[-1].returned == 2
        assert pool_factory[-1].closed == 1
        with pytest.raises(index_database.IndexUnavailable):
            request_contexts[-1].run(main.database)
        assert len(pool_factory) == expected_pool_count


def test_startup_failure_closes_resources_and_allows_a_new_lifespan(pool_factory, monkeypatch):
    original = main.provider_settings

    def broken_startup():
        main.app.state.index_pool.get("offline-db")
        raise RuntimeError("synthetic startup failure")

    broken_startup.cache_clear = original.cache_clear
    with monkeypatch.context() as startup:
        startup.setattr(main, "provider_settings", broken_startup)
        with pytest.raises(RuntimeError, match="synthetic startup failure"):
            with TestClient(main.app):
                pytest.fail("Startup should fail before accepting requests")
    assert len(pool_factory) == 1
    assert pool_factory[0].closed == 1
    assert not hasattr(main.app.state, "index_pool")
    with TestClient(main.app) as client:
        assert client.get("/health").status_code == 200
    assert len(pool_factory) == 1
