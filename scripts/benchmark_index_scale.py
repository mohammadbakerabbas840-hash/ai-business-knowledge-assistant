"""Measure SQLite persistence and ranking using synthetic vectors, without providers."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import math
from pathlib import Path
import random
import sqlite3
import statistics
import sys
from tempfile import TemporaryDirectory
from time import perf_counter, process_time
import tracemalloc

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ai-service"))
from main import database
from retrieval import rank


WIDTH = 1536
MODEL = "synthetic-1536"
DEPARTMENTS = ("Operations", "Finance", "People Operations", "Logistics", "Training")


def measure(size, trials):
    import os

    with TemporaryDirectory() as directory:
        previous = os.environ.get("AI_DATA_DIR")
        os.environ["AI_DATA_DIR"] = directory
        try:
            db = database()
        finally:
            if previous is None:
                os.environ.pop("AI_DATA_DIR", None)
            else:
                os.environ["AI_DATA_DIR"] = previous
        path = Path(directory) / "knowledge.sqlite"
        rng = random.Random(7819)
        profiles = [[round(rng.uniform(-0.1, 0.1), 4) for _ in range(WIDTH)] for _ in range(100)]
        vectors = [json.dumps(vector, separators=(",", ":")) for vector in profiles]

        def passages():
            for number in range(1, size + 1):
                name = DEPARTMENTS[number % len(DEPARTMENTS)]
                yield ("1", str(number), 0, "Page 1", f"{name} service agreement CASE-{number:05d}. "
                       f"The review threshold is USD {500 + number}. " + "Confirm approvals with the contract owner. " * 16,
                       vectors[number % len(vectors)], MODEL)
                yield ("1", str(number), 1, "Page 2", f"اتفاقية الخدمة رقم {number}. "
                       f"تتم مراجعة طلبات القسم خلال {number % 10 + 1} أيام. " * 12,
                       vectors[(number + 1) % len(vectors)], MODEL)

        started = perf_counter()
        with db:
            db.executemany("INSERT INTO chunks VALUES (?, ?, ?, ?, ?, ?, ?)", passages())
            db.execute("INSERT INTO chunks VALUES (?, ?, ?, ?, ?, ?, ?)",
                       ("2", "1", 0, "Page 1", "Other workspace", vectors[0], MODEL))
        seconds = perf_counter() - started
        db.close()

        def read_records(number, wide):
            connection = sqlite3.connect(path)
            connection.row_factory = sqlite3.Row
            try:
                if wide:
                    records = connection.execute("SELECT * FROM chunks WHERE owner=? AND model=?", ("1", MODEL)).fetchall()
                else:
                    ids = [str((number + shift - 1) % size + 1) for shift in range(min(20, size))]
                    bind = ",".join("?" for _ in ids)
                    records = connection.execute(f"SELECT * FROM chunks WHERE owner=? AND document IN ({bind}) AND model=?",
                                                 ["1", *ids, MODEL]).fetchall()
            finally:
                connection.close()
            return records

        def run_query(number, *, wide=False, strategy="hybrid"):
            start = perf_counter()
            records = read_records(number, wide)
            results = rank(records, profiles[number % len(profiles)], f"CASE-{number:05d} review threshold",
                           strategy=strategy, candidates=10)
            assert results and all(row["owner"] == "1" and row["model"] == MODEL for row in results)
            correct = any(row["document"] == str(number) and row["position"] == 0 for row in results)
            return (perf_counter() - start) * 1000, correct

        def summarize(results):
            times = sorted(value for value, _ in results)
            return {"queries": len(times), "p50_ms": round(statistics.median(times), 2),
                    "p95_ms": round(times[math.ceil(0.95 * len(times)) - 1], 2),
                    "p99_ms": round(times[math.ceil(0.99 * len(times)) - 1], 2),
                    "synthetic_target_at_10": sum(correct for _, correct in results), "errors": 0}

        numbers = [rng.randint(1, size) for _ in range(trials)]
        cpu = process_time()
        started = perf_counter()
        with ThreadPoolExecutor(max_workers=4) as pool:
            bounded = summarize(list(pool.map(run_query, numbers)))
        bounded["process_cpu_seconds"] = round(process_time() - cpu, 3)
        bounded["wall_seconds"] = round(perf_counter() - started, 3)
        wide_numbers = numbers[:3]
        wide = {
            strategy: summarize([run_query(number, wide=True, strategy=strategy) for number in wide_numbers])
            for strategy in ("vector", "hybrid")
        }
        tracemalloc.start()
        try:
            read_records(numbers[0], wide=True)
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()

        with closing(sqlite3.connect(path)) as verification:
            assert verification.execute("PRAGMA quick_check").fetchone()[0] == "ok"
            assert verification.execute("SELECT count(*) FROM chunks WHERE owner='1'").fetchone()[0] == 2 * size
        return {"documents": size, "passages": 2 * size, "sqlite_bytes": path.stat().st_size,
                "bulk_insert_seconds": round(seconds, 3), "bulk_insert_documents_per_second": round(size / seconds, 2),
                "bounded_hybrid_four_workers": bounded, "wide_scan_single_worker": wide,
                "wide_sqlite_fetch_python_peak_bytes": peak}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", nargs="+", type=int, choices=(10, 100, 1000, 10000), default=(10, 100, 1000))
    parser.add_argument("--queries", type=int, choices=range(8, 65), default=24)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    report = {"fixture": "Two bilingual policy passages per document, repeated deterministic 1536-dimensional vector profiles",
              "scope": "Database and ranker only, no parser, provider, Laravel authorization, or generated answers",
              "token_usage": 0, "api_cost_usd": 0, "runs": [measure(size, args.queries) for size in args.sizes]}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(args.output)
