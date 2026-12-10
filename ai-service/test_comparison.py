import pytest
from io import BytesIO
from docx import Document
from fastapi.testclient import TestClient

from comparison import compare_documents, numeric_change
import main


def test_docx_report_preserves_citations_and_labels_user_edits(monkeypatch):
    monkeypatch.setenv("AI_SERVICE_TOKEN", "report-test")
    monkeypatch.setattr(main, "provider", lambda *args: pytest.fail("Export must not call the provider"))
    body = {"title": "Reviewed draft", "body": "Parking limit is 70 euros [1].", "edited": True,
            "sources": [{"id": 1, "name": "policy.txt", "location": "page 2", "excerpt": "Parking limit is 70 euros."}]}
    with TestClient(main.app) as client:
        assert client.post("/reports/docx", json=body).status_code == 401
        response = client.post("/reports/docx", headers={"X-Service-Token": "report-test"}, json=body)
    assert response.status_code == 200
    saved = Document(BytesIO(response.content))
    text = "\n".join(paragraph.text for paragraph in saved.paragraphs)
    assert "User-edited draft." in text
    assert "[1] policy.txt — page 2" in text
    assert "Parking limit is 70 euros [1]." in text


def test_text_diff_keeps_sources_and_counts_changed_blocks():
    def rows(doc_id, cells):
        return [{"document": doc_id, "source": f"row {index + 2}", "position": index, "content": cell}
                for index, cell in enumerate(cells)]
    left = rows("1", ["Removed", "Keep", "Hotel limit: 20 euros.", "Keep last"])
    right = rows("2", ["Keep", "Hotel limit: 35 euros.", "Keep last", "Added"])
    report = compare_documents(["1", "2"], left + right)["comparisons"][0]
    assert report["counts"] == {"added": 1, "removed": 1, "modified": 1}
    change = next(item for item in report["changes"] if item["kind"] == "modified")
    assert change["numeric_change"] == {"before": "20", "after": "35", "delta": "15"}
    assert change["before"][0]["location"] == "row 4"
    assert change["after"][0]["location"] == "row 3"


@pytest.mark.parametrize(("before", "after"), [
    ("Limit: 20 USD", "Limit: 35 EUR"),
    ("Limit: 1,200 EUR", "Limit: 2,100 EUR"),
    ("Policy effective 2025-01-01", "Policy effective 2026-01-01"),
])
def test_numeric_changes_require_unambiguous_unchanged_context(before, after):
    assert numeric_change(before, after) is None


def test_comparison_endpoint_checks_every_document_and_uses_no_provider(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_SERVICE_TOKEN", "comparison-test")
    monkeypatch.setenv("AI_MODE", "local")
    monkeypatch.setenv("AI_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(main, "provider", lambda *args: pytest.fail("Comparison must never use a provider"))
    with TestClient(main.app, headers={"X-Service-Token": "comparison-test"}) as client:
        for owner, doc, amount in (("1", "1", 20), ("1", "2", 35), ("2", "3", 99)):
            response = client.post("/documents", data={"owner_id": owner, "document_id": doc},
                                   files={"file": ("policy.txt", f"Hotel limit: {amount} euros.".encode())})
            assert response.status_code == 200
        query = {"owner_id": "1", "document_ids": ["2", "1"]}
        result = client.post("/compare", json=query).json()
        assert result["baseline_id"] == "2"
        assert result["comparisons"][0]["changes"][0]["numeric_change"]["delta"] == "-15"
        assert client.post("/compare", json={**query, "document_ids": ["1", "3"]}).status_code == 422
        assert client.post("/compare", json={**query, "document_ids": ["1", "1"]}).status_code == 422
        assert client.post("/compare", json=query, headers={"X-Service-Token": "invalid"}).status_code == 401
