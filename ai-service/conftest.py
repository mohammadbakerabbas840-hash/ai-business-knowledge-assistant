import json

import pytest

from fastapi.testclient import TestClient

import provider_config


@pytest.fixture(autouse=True)
def isolate_provider_configuration(monkeypatch, tmp_path):
    monkeypatch.setattr(provider_config, "LOCAL_ENV", {})
    monkeypatch.setattr(provider_config, "SERVICE_DIR", tmp_path)
    for name in (*provider_config.KEY_NAMES, "OPENAI_BASE_URL", "OPENAI_MODEL", "OPENAI_MODELS",
                 "GEMINI_MODEL", "GEMINI_MODELS", "EMBEDDING_MODEL", "AI_GENERATION_PROVIDER"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("AI_MODE", "local")
    monkeypatch.setenv("APP_ENV", "testing")
    monkeypatch.setenv("DOCUMENT_SCREENING_MODE", "synthetic-local")
    for name in ("CLAMD_HOST", "REQUIRE_MALWARE_SCAN", "RENDER", "RENDER_SERVICE_ID"):
        monkeypatch.delenv(name, raising=False)
    provider_config.provider_settings.cache_clear()
    yield
    provider_config.provider_settings.cache_clear()

@pytest.fixture(autouse=True)
def authenticate_contract_for_legacy_offline_fixtures(monkeypatch, request):
    if request.node.get_closest_marker("raw_screening_contract"):
        return
    build_request = TestClient.build_request

    def qualified(client, *args, **kwargs):
        outgoing = build_request(client, *args, **kwargs)
        if outgoing.headers.get("X-Service-Token") and "X-Knowledge-Protocol" not in outgoing.headers:
            from malware import screening_contract
            outgoing.headers["X-Knowledge-Protocol"] = "2"
            outgoing.headers["X-Quarantine-Contract"] = json.dumps(screening_contract())
        return outgoing

    monkeypatch.setattr(TestClient, "build_request", qualified)


def pytest_configure(config):
    config.addinivalue_line("markers", "raw_screening_contract: test the exact wire headers without fixture adaptation")
