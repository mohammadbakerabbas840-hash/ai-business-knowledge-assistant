"""PostgreSQL storage for the existing authorized retrieval pipeline."""

from contextlib import contextmanager
from contextvars import ContextVar
import os
import re
from threading import Lock


class IndexUnavailable(RuntimeError):
    pass


def _new_pool(dsn):
    from psycopg.rows import dict_row
    from psycopg_pool import ConnectionPool

    def configure(connection):
        connection.execute("SET search_path TO knowledge_index, public")
        connection.execute("SET statement_timeout TO '15s'")
        connection.execute("SET lock_timeout TO '5s'")

    pool = ConnectionPool(
        dsn, min_size=0, max_size=4, timeout=30, open=False, configure=configure, max_idle=60,
        kwargs={"autocommit": True, "row_factory": dict_row, "connect_timeout": 10, "prepare_threshold": None},
        max_waiting=16,
    )
    try:
        pool.open()
    except Exception:
        pool.close()
        raise
    return pool


class IndexPool:
    """Own the lazy PostgreSQL pool for one application lifespan."""

    def __init__(self):
        self._lock = Lock()
        self._pool = None
        self._dsn = None
        self._closed = False

    def get(self, dsn):
        with self._lock:
            if self._closed:
                raise IndexUnavailable("PostgreSQL index unavailable")
            if self._pool is None:
                self._pool = _new_pool(dsn)
                self._dsn = dsn
            elif self._dsn != dsn:
                raise IndexUnavailable("PostgreSQL index configuration changed during application lifespan")
            return self._pool

    def close(self):
        with self._lock:
            self._closed = True
            pool, self._pool = self._pool, None
            self._dsn = None
        if pool is not None:
            pool.close()


request_index_pool = ContextVar("request_index_pool", default=None)


@contextmanager
def index_errors():
    from psycopg import Error
    from psycopg_pool import PoolClosed, PoolTimeout, TooManyRequests
    try:
        yield
    except (Error, PoolClosed, PoolTimeout, TooManyRequests):
        raise IndexUnavailable("PostgreSQL index unavailable") from None


class PostgresIndex:
    def __init__(self, dsn, *, acquisition_timeout=None):
        owner = request_index_pool.get()
        self._standalone = IndexPool() if owner is None else None
        try:
            with index_errors():
                self.pool = (owner or self._standalone).get(dsn)
                self.connection = self.pool.getconn(timeout=acquisition_timeout)
        except Exception:
            if self._standalone is not None:
                self._standalone.close()
            raise

    def execute(self, query, params=()):
        with index_errors():
            return self.connection.execute(query.replace("?", "%s"), params)

    def executemany(self, query, params):
        with index_errors(), self.connection.cursor() as cursor:
            cursor.executemany(query.replace("?", "%s"), params)

    def __enter__(self):
        self.transaction = self.connection.transaction()
        with index_errors():
            self.transaction.__enter__()
        return self

    def __exit__(self, *error):
        with index_errors():
            return self.transaction.__exit__(*error)

    def close(self):
        try:
            self.pool.putconn(self.connection)
        finally:
            if self._standalone is not None:
                self._standalone.close()


def configured_postgres(*, acquisition_timeout=None):
    dsn = os.getenv("AI_INDEX_DSN", "").strip()
    return PostgresIndex(dsn, acquisition_timeout=acquisition_timeout) if dsn else None


def index_write(db, owner, document):
    if isinstance(db, PostgresIndex):
        db.execute("SELECT pg_advisory_xact_lock(hashtextextended(?, 0))", (f"knowledge_index:{owner}/{document}",))
    else:
        db.execute("BEGIN IMMEDIATE")


def preserve_inline_revocations(source, destination) -> int:
    """Migrate the earlier SQLite marker before its index entry can be overwritten."""
    count = 0
    for owner, document, digest, marker in source.execute(
            "SELECT owner, document, digest, signature FROM indexed_documents WHERE substr(signature,1,8)='revoked:'"):
        match = re.fullmatch(r"revoked:([1-9][0-9]{0,9}):([0-9]{1,19})", marker)
        if not match:
            raise IndexUnavailable("Invalid legacy screening marker")
        result = destination.execute("""INSERT INTO screening_revocations
            (owner, document, digest, document_version, detected_generation)
            VALUES (?, ?, ?, ?, ?) ON CONFLICT DO NOTHING""",
            (owner, document, digest, int(match[1]), int(match[2])))
        count += result.rowcount
    return count


def vector_value(db, vector_json):
    return None if isinstance(db, PostgresIndex) and vector_json == "[]" else vector_json
