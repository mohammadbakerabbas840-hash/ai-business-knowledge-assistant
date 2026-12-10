import pytest
from fastapi.testclient import TestClient

import main
from query_router import Intent, calculate, classify


@pytest.mark.parametrize(("question", "intent"), [
    ("Bonjour !", Intent.CONVERSATION),
    ("Hello, what is our leave policy?", Intent.KNOWLEDGE),
    ("Summarize the customer onboarding guide.", Intent.SUMMARIZATION),
    ("Comparez les deux politiques.", Intent.COMPARISON),
    ("كم عدد أيام الإجازة السنوية؟", Intent.NUMERICAL),
    ("What about the second document?", Intent.FOLLOW_UP),
    ("How much?", Intent.AMBIGUOUS),
    ("Which benefits are available to staff?", Intent.KNOWLEDGE),
])
def test_classifies_supported_intents(question, intent):
    assert classify(question).intent == intent


@pytest.mark.parametrize(("expression", "expected"), [
    ("calculate 0.1 + 0.2", "0.3"),
    ("2 × -3", "-6"),
    ("1 / 3", "≈ 0.333333333333"),
    ("10 ÷ 0", None),
])
def test_arithmetic_is_deterministic(expression, expected):
    assert calculate(classify(expression).calculation) == expected
    assert classify("calculate the 2025 expense total from the spreadsheet").calculation is None


def test_direct_routes_skip_index_and_provider(monkeypatch):
    monkeypatch.setenv("AI_SERVICE_TOKEN", "router-test")
    monkeypatch.setattr(main, "database", lambda: pytest.fail("Direct routing called the index"))
    monkeypatch.setattr(main, "provider", lambda *args: pytest.fail("Direct routing called a provider"))
    with TestClient(main.app, headers={"X-Service-Token": "router-test"}) as client:
        def ask(question):
            result = client.post("/chat", json={"owner_id": "1", "document_ids": [], "question": question})
            assert result.status_code == 200
            return result.json()
        assert ask("Hello")["routing"]["intent"] == "conversation"
        assert ask("Bonjour !")["answer"].startswith("Bonjour.")
        assert ask("2 + 3")["answer"] == "5"
        assert ask("How much?")["routing"]["outcome"] == "clarification"
        assert ask("When is the bonus paid?")["routing"]["outcome"] == "documents_required"


def test_ordinal_uses_selected_order_and_recent_questions_are_not_evidence(monkeypatch, tmp_path):
    monkeypatch.setenv("AI_SERVICE_TOKEN", "router-test")
    monkeypatch.setenv("AI_MODE", "local")
    monkeypatch.setenv("AI_DATA_DIR", str(tmp_path))
    with TestClient(main.app, headers={"X-Service-Token": "router-test"}) as client:
        for doc_id, amount in (("1", 30), ("2", 40)):
            result = client.post("/documents", data={"owner_id": "1", "document_id": doc_id},
                                 files={"file": ("policy.txt", f"Parking allowance is {amount} euros.".encode())})
            assert result.status_code == 200
        data = {"owner_id": "1", "document_ids": ["2", "1"], "question": "What about the second document?",
                "history": ["What is the parking allowance? Someone mentioned 99 euros."]}
        answer = client.post("/chat", json=data).json()
        assert answer["routing"]["intent"] == "follow_up"
        assert [source["document_id"] for source in answer["sources"]] == ["1"]
        assert "30 euros" in answer["answer"]
        assert "99 euros" not in answer["answer"]
        assert client.post("/chat", json={**data, "question": "Who invented the telescope?"}).json()["sources"] == []
        missing = client.post("/chat", json={**data, "document_ids": ["1"]}).json()
        assert missing["routing"]["outcome"] == "clarification"
