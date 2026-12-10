"""Verify search mode wiring with synthetic vectors and metadata-only baselines."""
import argparse
import json
import os
from pathlib import Path
from statistics import median
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ai-service"))
from fastapi.testclient import TestClient
import main


FIXTURES = [
    ("reimbursement ceiling", "Travel expenses are capped at USD 120.", "Travel expense manual", [1.0, 0.0, 0.0]),
    ("incident acknowledgment", "Incident acknowledgment target is four hours.", "Response playbook", [0.0, 1.0, 0.0]),
    ("كم عدد أيام الإجازة السنوية", "الإجازة السنوية 25 يوما.", "Employee handbook", [0.0, 0.0, 1.0]),
    ("annual leave", "الإجازة السنوية 25 يوما.", "Employee handbook", [0.0, 0.0, 1.0]),
]


def evaluate():
    records = list(dict.fromkeys((text, title, tuple(vector)) for _, text, title, vector in FIXTURES))
    documents = {text: str(index) for index, (text, _, _) in enumerate(records, 1)}
    query_vectors = {question: vector for question, _, _, vector in FIXTURES}
    with TemporaryDirectory() as folder, patch.dict(os.environ, {
        "AI_DATA_DIR": folder, "AI_MODE": "provider", "AI_SERVICE_TOKEN": "synthetic-search-fixture",
        "OPENAI_API_KEY": "fixture-only", "OPENAI_BASE_URL": main.OPENAI_ENDPOINT,
    }), patch.object(main, "embed", side_effect=lambda texts: [query_vectors[text] for text in texts]):
        main.provider_settings.cache_clear()
        try:
            model = main.embedding_model()
            conn = main.database()
            try:
                with conn:
                    conn.executemany("INSERT INTO chunks VALUES (?, ?, ?, ?, ?, ?, ?)", [
                        ("1", documents[text], 0, "section 1", text, json.dumps(vector), model)
                        for text, _, vector in records
                    ])
            finally:
                conn.close()
            results = {}
            with TestClient(main.app, headers={"X-Service-Token": "synthetic-search-fixture"}) as client:
                for mode in ("metadata", "keyword", "vector", "hybrid"):
                    cases = []
                    for query, expected, _, _ in FIXTURES:
                        started = perf_counter()
                        if mode == "metadata":
                            ranked = [documents[text] for text, title, _ in records if query.casefold() in title.casefold()]
                        else:
                            response = client.post("/search/passages", json={
                                "owner_id": "1", "document_ids": list(documents.values()), "query": query, "mode": mode,
                            })
                            response.raise_for_status()
                            ranked = [item["document_id"] for item in response.json()["passages"]]
                        index = ranked.index(documents[expected]) + 1 if documents[expected] in ranked else 0
                        cases.append({"query": query, "target_rank": index,
                                      "elapsed_ms": round((perf_counter() - started) * 1000, 3)})
                    results[mode] = {
                        "hit_at_1": sum(case["target_rank"] == 1 for case in cases),
                        "recall_at_10": sum(0 < case["target_rank"] <= 10 for case in cases) / len(cases),
                        "mrr": round(sum(1 / case["target_rank"] for case in cases if case["target_rank"]) / len(cases), 3),
                        "median_ms": round(median(case["elapsed_ms"] for case in cases), 3),
                        "cases": cases,
                    }
        finally:
            main.provider_settings.cache_clear()
    return {"fixture": "Four authored questions against three passages. Semantic vectors are assigned by construction.",
            "scope": "The metadata branch models the existing title substring baseline. The other branches exercise FastAPI.",
            "provider_requests": 0, "results": results}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    path = parser.parse_args().output
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(evaluate(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(path)
