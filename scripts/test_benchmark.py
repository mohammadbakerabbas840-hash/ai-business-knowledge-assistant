from httpx import Response

from benchmark import corpus, score


def test_correct_text_cited_to_wrong_document_does_not_receive_credit():
    case = next(case for _, _, _, cases in corpus() for case in cases if case["category"] == "comparison")
    sources = [{**source, "document_id": case["document_ids"][0]} for source in case["expected_support"]]
    result = score(case, Response(200, json={
        "answer": " ".join(case["expected_answer_contains"]), "sources": sources,
    }), elapsed=1)

    assert result["pass"] is False
    assert result["recall"] == 0.5


def test_duplicate_or_unselected_evidence_does_not_inflate_scores():
    case = next(case for _, _, _, cases in corpus() for case in cases if case["category"] == "factual")
    source = case["expected_support"][0]
    result = score(case, Response(200, json={
        "answer": " ".join(case["expected_answer_contains"]),
        "sources": [source, source, {**source, "document_id": "999"}],
    }), elapsed=1)

    assert result["pass"] is False
    assert result["returned_only_selected_documents"] is False
    assert result["recall"] == 1.0
    assert result["precision"] == 1 / 3


def test_number_in_citation_marker_does_not_count_as_answer_content():
    case = next(case for _, _, _, cases in corpus() for case in cases if case["category"] == "numerical")
    source = case["expected_support"][0]
    expected_number = int(case["expected_answer_contains"][0])
    response = Response(200, json={"answer": f'Relevant excerpts:\n\nResponse time unknown [{expected_number}]',
                                  "sources": [{**source, "id": expected_number}]})
    result = score(case, response, elapsed=1, documents={source["document_id"]: source["excerpt"]})
    assert result["recall"] == 1.0
    assert result["expected_answer_content_present"] is False
    assert result["extractive_provenance"] is False
    assert result["pass"] is False
