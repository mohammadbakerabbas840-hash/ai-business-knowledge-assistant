"""Score synthetic live RAG evidence and merge independent claim review labels."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
from statistics import mean, median


def paired_metrics(evidence, review):
    from evaluate_live_rag import GEMINI, MODELS

    cases = {row[0]: row for row in evidence["cases"]}
    ids = evidence["document_ids"]
    generations = {item["request_id"]: item for item in evidence["upstream"] if item["kind"] == "generation"}
    rows = []
    for answer in evidence["answers"]:
        case, model = answer["case"], answer["provider"]
        expected = [(str(ids[key]), passage) for key, passage in cases[case][3]]
        context = generations.get(answer["request_id"], {}).get("context", [])
        citations = answer.get("sources", [])

        def supports(source, gold):
            document, text = gold
            return str(source["document_id"]) == document and text in source["excerpt"]

        def precision(sources):
            return (sum(any(supports(source, target) for target in expected) for source in sources) / len(sources)
                    if sources else None)

        def recall(sources):
            return (sum(any(supports(source, target) for source in sources) for target in expected) / len(expected)
                    if expected else None)

        reviewed = review.get(model, {}).get(case)
        abstained = answer["status"] == 200 and not citations and answer.get("routing", {}).get("outcome") == "insufficient_evidence"
        rows.append({
            "case": case, "model": model, "status": answer["status"], "elapsed_ms": answer["elapsed_ms"],
            "context_precision": precision(context) if expected else None, "context_recall": recall(context),
            "citation_precision": precision(citations) if expected else None, "citation_completeness": recall(citations),
            "abstained": abstained, "expected_abstention": not expected,
            "citation_count": len(citations),
            "relevant_citation_count": sum(any(supports(source, target) for target in expected) for source in citations),
            "review": reviewed,
        })

    by_kind = Counter(item["kind"] for item in evidence["upstream"])
    rates = evidence["rates_per_million_usd"]
    cost = {"embeddings": 0, **{model: 0 for model in MODELS}}
    tokens = {kind: {"input": 0, "output": 0} for kind in cost}
    unmetered = 0
    for recorded in evidence["upstream"]:
        model = recorded["model"]
        key = "embeddings" if recorded["kind"] == "embeddings" else model
        usage = recorded.get("usage")
        if usage is None:
            unmetered += 1
            continue
        if model == GEMINI:
            source = usage.get("prompt_tokens", usage.get("promptTokenCount", 0))
            target = usage.get("completion_tokens", usage.get("candidatesTokenCount", 0) + usage.get("thoughtsTokenCount", 0))
        else:
            source, target = usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0)
        tokens[key]["input"] += source
        tokens[key]["output"] += target
        cost[key] += (source * rates[key][0] + target * rates[key][1]) / 1_000_000

    def aggregate(batch, key):
        values = [row[key] for row in batch if row[key] is not None]
        return round(mean(values), 4) if values else None

    models = {}
    for model in MODELS:
        batch = [row for row in rows if row["model"] == model]
        checked = [row["review"] for row in batch if row["review"] is not None]
        claims = [supported for item in checked for supported in item["claims_supported"]]
        times = sorted(row["elapsed_ms"] for row in batch)
        cited = sum(row["citation_count"] for row in batch)
        models[model] = {
            "cases": len(batch), "reviewed_cases": len(checked),
            "correct": sum(check["correct"] for check in checked) if checked else None,
            "abstentions_correct": sum(row["abstained"] and row["expected_abstention"] for row in batch),
            "abstentions_expected": sum(row["expected_abstention"] for row in batch),
            "unexpected_abstentions": sum(row["abstained"] and not row["expected_abstention"] for row in batch),
            "context_recall": aggregate(batch, "context_recall"),
            "context_precision": aggregate(batch, "context_precision"),
            "citation_relevance": round(sum(row["relevant_citation_count"] for row in batch) / cited, 4) if cited else None,
            "citations_returned": cited,
            "citation_completeness": aggregate(batch, "citation_completeness"),
            "claims_reviewed": len(claims), "supported_claims": sum(claims),
            "faithfulness": round(mean(claims), 4) if claims else None,
            "unsupported_claim_rate": round(1 - mean(claims), 4) if claims else None,
            "p50_ms": median(times) if times else None, "p95_ms": times[math.ceil(.95 * len(times)) - 1] if times else None,
        }
    return {"provider_calls": by_kind, "tokens": tokens, "estimated_usd": {key: round(value, 8) for key, value in cost.items()},
            "total_estimated_usd": round(sum(cost.values()), 8), "requests_without_usage": unmetered,
            "controls": evidence["controls"], "models": models, "cases": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("--review", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    options = parser.parse_args()
    load = lambda path: json.loads(path.read_text(encoding="utf-8"))
    score = paired_metrics(load(options.evidence), load(options.review) if options.review else {})
    options.output.write_text(json.dumps(score, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({key: value for key, value in score.items() if key != "cases"}, indent=2))
