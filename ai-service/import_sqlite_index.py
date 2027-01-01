"""Copy a quiesced SQLite index into an empty, initialized PostgreSQL index."""

import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import time

from index_database import PostgresIndex, preserve_inline_revocations, vector_value


TABLES = {
    "screening_revocations": ("owner", "document", "digest", "document_version", "detected_generation"),
    "deleted_documents": ("owner", "document"),
    "index_generations": ("owner", "document", "generation"),
    "indexed_documents": ("owner", "document", "digest", "signature", "chunks"),
    "chunks": ("owner", "document", "position", "source", "content", "vector", "model"),
}


def import_index(source: Path, destination: PostgresIndex):
    with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as local:
        local.execute("BEGIN")
        if local.execute("SELECT 1 FROM index_leases WHERE expires_at > ? LIMIT 1", (int(time.time()),)).fetchone():
            raise ValueError("Stop index writers and wait for outstanding leases before importing.")
        counts = {}
        with destination:
            destination.execute("LOCK TABLE chunks, deleted_documents, index_generations, indexed_documents, index_leases, screening_revocations IN ACCESS EXCLUSIVE MODE")
            for table in (*TABLES, "index_leases"):
                if destination.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone():
                    raise ValueError("Import requires an empty target index.")
            for table, columns in TABLES.items():
                if table == "screening_revocations" and not local.execute(
                        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='screening_revocations'").fetchone():
                    counts[table] = 0
                    continue
                fields = ", ".join(columns)
                placeholders = ", ".join("?" for _ in columns)
                cursor = local.execute(
                    "SELECT i.owner, i.document, i.digest, g.generation, i.chunks FROM indexed_documents i "
                    "LEFT JOIN index_generations g USING(owner, document)"
                    if table == "indexed_documents" else f"SELECT {fields} FROM {table}"
                )
                counts[table] = 0
                while batch := cursor.fetchmany(200):
                    if table == "chunks":
                        batch = [(*row[:5], vector_value(destination, row[5]), row[6]) for row in batch]
                    elif table == "indexed_documents":
                        # Migration copies retrieval data but cannot attest the stored original.
                        batch = [(*row[:3], json.dumps(["imported-unverified", str(row[3])]), row[4]) for row in batch]
                    destination.executemany(f"INSERT INTO {table} ({fields}) VALUES ({placeholders})", batch)
                    counts[table] += len(batch)
            counts["screening_revocations"] += preserve_inline_revocations(local, destination)
        return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    dsn = os.getenv("AI_INDEX_DSN", "").strip()
    if not dsn:
        parser.error("Set AI_INDEX_DSN for the empty PostgreSQL target.")
    destination = PostgresIndex(dsn)
    try:
        for table, count in import_index(args.source, destination).items():
            print(f"{table}: {count}")
    finally:
        destination.close()
