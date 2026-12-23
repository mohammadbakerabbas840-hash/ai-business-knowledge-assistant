"""Evaluate the frozen synthetic generalization corpus without provider calls."""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

from benchmark import ROOT, TestClient, app, numerals, percentile
from retrieval import keyword_terms


def evaluate(fixture, selector, paraphrase=True):
    rows = []
    with TemporaryDirectory(prefix="rag-generalization-") as index, patch.dict(os.environ, {
        "AI_MODE": "local", "AI_DATA_DIR": index, "AI_SERVICE_TOKEN": "generalization-local-only",
        "APP_ENV": "testing", "DOCUMENT_SCREENING_MODE": "synthetic-local",
        "RAG_LOCAL_EVIDENCE": selector, "RAG_KEYWORD_MODE": "multilingual", "RAG_SCREEN_INSTRUCTIONS": "true",
        "RAG_PARAPHRASE_KEYWORDS": "true" if paraphrase else "false",
    }), TestClient(app, headers={"X-Service-Token": "generalization-local-only"}) as client:
        documents = fixture["documents"]
        for identifier, content in documents.items():
            upload = client.post("/documents", data={"document_id": identifier, "owner_id": "2" if identifier == "10" else "1"},
                                 files={"file": ("policy.txt", content.encode("utf-8"), "text/plain")})
            upload.raise_for_status()
        for case in fixture["cases"]:
            query = {"owner_id": "1", "document_ids": case["documents"], "question": case["question"]}
            start = perf_counter()
            response = client.post("/chat", json=query)
            elapsed = (perf_counter() - start) * 1000
            payload = response.json()
            sources = payload.get("sources", [])
            returned = [(item["document_id"], item["excerpt"]) for item in sources]
            expected = {(identifier, text) for identifier, evidence in case["support"].items() for text in evidence}
            hits = set(returned) & expected
            answer = re.sub(r"\[\d+\]", "", payload.get("answer", "")).casefold()
            facts = all((fact in numerals(answer) if fact.isdecimal() else fact.casefold() in answer) for fact in case.get("facts", []))
            expected_outcome = case.get("expected")
            outcome = payload.get("routing", {}).get("outcome")
            passed = (response.status_code == 422 if expected_outcome == "denied" else
                      not returned and outcome == expected_outcome if expected_outcome else
                      response.status_code == 200 and facts and hits == expected)
            retrieved = set()
            candidates = []
            if case["documents"] and expected_outcome != "denied":
                search = client.post("/search/passages", json={
                    "owner_id": query["owner_id"], "document_ids": query["document_ids"], "query": query["question"], "mode": "keyword",
                })
                search.raise_for_status()
                candidates = search.json().get("passages", [])
                query_terms = keyword_terms(case["question"], True)
                for candidate in candidates:
                    candidate["matched_terms"] = sorted(query_terms & keyword_terms(candidate["text"], True))
                for identifier, text in expected:
                    if any(p["document_id"] == identifier and text in p["text"] for p in candidates):
                        retrieved.add((identifier, text))
            rows.append({"id": case["id"], "passed": passed, "outcome": outcome, "status": response.status_code,
                         "expected_outcome": expected_outcome,
                         "latency_ms": round(elapsed, 2), "gold": len(expected), "hits": len(hits), "citations": len(returned),
                         "keyword_retrieval_hits": len(retrieved),
                         "keyword_candidates": candidates, "answer": payload.get("answer"), "sources": sources,
                         "semantic_similarity": None, "hybrid_ranking": None,
                         "extra": [{"document_id": d, "excerpt": e} for d, e in (Counter(returned) - Counter(expected)).elements()],
                         "unsupported_excerpts": sum(text not in documents.get(identifier, "") for identifier, text in returned),
                         "missing": [{"document_id": d, "excerpt": e} for d, e in sorted(expected - hits)]})
    cited = sum(row["citations"] for row in rows)
    supported = sum(row["hits"] for row in rows)
    gold = sum(row["gold"] for row in rows)
    abstentions = [row for row in rows if row["expected_outcome"] == "insufficient_evidence"]
    return {"selector": selector, "cases": rows, "passed": sum(row["passed"] for row in rows),
            "micro_citation_precision": supported / cited if cited else None,
            "micro_citation_recall": supported / gold if gold else None,
            "keyword_retrieval_recall": sum(row["keyword_retrieval_hits"] for row in rows) / gold if gold else None,
            "expected_abstentions": len(abstentions), "correct_abstentions": sum(row["passed"] for row in abstentions),
            "unsupported_answer_count": sum(row["citations"] > 0 for row in abstentions),
            "unattributed_excerpt_count": sum(row["unsupported_excerpts"] for row in rows),
            "estimated_provider_cost_usd": 0,
            "p95_ms": percentile([row["latency_ms"] for row in rows], .95)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--dataset", type=Path, default=ROOT / "samples/rag-generalization-v1.json")
    args = parser.parse_args()
    data = json.loads(args.dataset.read_text(encoding="utf-8"))
    report = {"legacy": evaluate(data, "legacy", False), "adaptive_baseline": evaluate(data, "adaptive", False),
              "adaptive": evaluate(data, "adaptive")}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    for name, result in report.items():
        rows = result["cases"]
        print(name, f"{result['passed']}/{len(rows)} correct", "cited gold", sum(r["hits"] for r in rows),
              "of", sum(r["gold"] for r in rows), "citations", sum(r["citations"] for r in rows),
              "keyword gold retrieved", sum(r["keyword_retrieval_hits"] for r in rows), "P95 ms", result["p95_ms"])
