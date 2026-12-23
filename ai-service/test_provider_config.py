import json
import os

from fastapi.testclient import TestClient
import httpx
import pytest

import main
import provider_api
from provider_config import ConfigurationError, load_provider_settings

OPENAI_FIXTURE = "fixture-openai-private-value"
GEMINI_FIXTURE = "fixture-gemini-private-value"
MODEL = "gemini/gemini-3.1-flash-lite"


def write_toml(path, content):
    path.write_text(content, encoding="utf-8")
    path.chmod(0o600)


def test_production_environment_takes_precedence_over_dotenv_aliases_and_toml(tmp_path):
    private = tmp_path / "secrets.toml"
    write_toml(private, f'[openai]\napi_key = "{OPENAI_FIXTURE}"\n[gemini]\napi_key = "{GEMINI_FIXTURE}"')
    settings = load_provider_settings(
        {"AI_MODE": "provider", "OPENAI_API_KEY": "environment-openai", "GOOGLE_API_KEY": "environment-google"},
        {"GEMINI_API_KEY": "dotenv-gemini"}, private,
    )
    assert settings.openai_key == "environment-openai"
    assert settings.gemini_key == "environment-google"
    assert "environment-openai" not in repr(settings) and "environment-google" not in repr(settings)
    alias = load_provider_settings({"GEMINI_API_KEY": "preferred", "GOOGLE_API_KEY": "secondary"}, {}, private)
    assert alias.gemini_key == "preferred"
    assert load_provider_settings({}, {"OPENAI_API_KEY": ""}, private).openai_key == OPENAI_FIXTURE
    assert load_provider_settings({}, {"GEMINI_API_KEY": "dotenv-gemini"}, private).gemini_key == GEMINI_FIXTURE
    assert load_provider_settings({}, {"GOOGLE_API_KEY": "dotenv-google"}, tmp_path / "absent").gemini_key == "dotenv-google"


def test_startup_validates_required_credentials_and_preserves_local_mode(tmp_path, monkeypatch):
    with TestClient(main.app) as client:
        assert client.get("/health").json() == {"status": "ok"}
    monkeypatch.setenv("AI_MODE", "provider")
    with pytest.raises(ConfigurationError, match="OPENAI_API_KEY"):
        with TestClient(main.app):
            pytest.fail("Provider mode started without its embedding key")
    monkeypatch.setenv("OPENAI_API_KEY", OPENAI_FIXTURE)
    monkeypatch.setenv("AI_GENERATION_PROVIDER", "gemini")
    with pytest.raises(ConfigurationError, match="GEMINI_API_KEY"):
        with TestClient(main.app):
            pytest.fail("Gemini default started without its generation key")


def test_configuration_errors_do_not_include_private_values(tmp_path):
    private = tmp_path / "secrets.toml"
    write_toml(private, f'[openai]\napi_key = "{OPENAI_FIXTURE}\n')
    with pytest.raises(ConfigurationError) as error:
        load_provider_settings({}, {}, private)
    assert OPENAI_FIXTURE not in str(error.value)
    assert error.value.__suppress_context__ is True
    private.unlink()
    for url in ("http://api.example.com/v1", f"https://api.example.com/v1?token={OPENAI_FIXTURE}"):
        with pytest.raises(ConfigurationError) as error:
            load_provider_settings({"OPENAI_BASE_URL": url}, {}, private)
        assert OPENAI_FIXTURE not in str(error.value)


def test_openai_configuration_cannot_use_reserved_local_router_identity(tmp_path):
    with pytest.raises(ConfigurationError, match="invalid"):
        load_provider_settings({"AI_MODE": "provider", "OPENAI_API_KEY": OPENAI_FIXTURE,
                                "OPENAI_MODELS": "local-router"}, {}, tmp_path / "absent")


@pytest.mark.skipif(os.name == "nt", reason="Windows local file access is restricted via its ACL")
def test_posix_rejects_a_group_readable_secrets_file(tmp_path):
    private = tmp_path / "secrets.toml"
    write_toml(private, '[openai]\napi_key = "fixture"')
    private.chmod(0o640)
    with pytest.raises(ConfigurationError, match="private regular file"):
        load_provider_settings({}, {}, private)


def test_provider_switch_keeps_embeddings_and_enforces_workspace_consent(tmp_path, monkeypatch):
    write_toml(tmp_path / "secrets.toml",
               f'[openai]\napi_key = "{OPENAI_FIXTURE}"\n[gemini]\napi_key = "{GEMINI_FIXTURE}"')
    monkeypatch.setenv("AI_MODE", "provider")
    monkeypatch.setenv("AI_GENERATION_PROVIDER", "gemini")
    monkeypatch.setenv("AI_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("AI_SERVICE_TOKEN", "fixture-service-token")
    monkeypatch.setattr(main, "scan_document", lambda _content: int(__import__("time").time()))
    monkeypatch.setenv("PARSER_SOCKET", "")
    calls = []
    evidence = "Annual leave is 20 days."
    finish = json.dumps({"claims": [{"text": evidence, "evidence": [{"source_id": 1, "quote": evidence}]}]})

    def send(url, *, json, headers, **options):
        assert options["trust_env"] is False and options["follow_redirects"] is False
        calls.append((url, json.get("model")))
        if url.endswith("/embeddings"):
            assert headers == {"Authorization": "Bearer " + OPENAI_FIXTURE}
            result = {"data": [{"index": i, "embedding": [1.0, 0.0]} for i, _ in enumerate(json["input"])]}
        elif url.endswith("/chat/completions"):
            assert headers == {"Authorization": "Bearer " + OPENAI_FIXTURE}
            assert json["response_format"] == {"type": "json_object"}
            result = {"choices": [{"message": {"content": finish}}]}
        else:
            assert url == provider_api.GEMINI_ENDPOINT + "gemini-3.1-flash-lite:generateContent"
            assert headers == {"x-goog-api-key": GEMINI_FIXTURE}
            assert json["generationConfig"]["responseMimeType"] == "application/json"
            schema = json["generationConfig"]["responseJsonSchema"]
            claim = schema["properties"]["claims"]["items"]
            assert schema["required"] == ["claims"]
            assert claim["required"] == ["text", "evidence"]
            assert claim["properties"]["evidence"]["items"]["properties"]["source_id"]["type"] == "integer"
            assert evidence in json["contents"][0]["parts"][0]["text"]
            result = {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": finish}]}}],
                      "usageMetadata": {"promptTokenCount": 12, "candidatesTokenCount": 4,
                                        "thoughtsTokenCount": 2, "totalTokenCount": 18}}
        return httpx.Response(200, request=httpx.Request("POST", url), json=result)

    original_client = httpx.Client

    def create_client(**options):
        assert options["trust_env"] is False and options["follow_redirects"] is False

        def handle(request):
            headers = ({"Authorization": request.headers["Authorization"]} if "Authorization" in request.headers
                       else {"x-goog-api-key": request.headers["x-goog-api-key"]})
            return send(str(request.url), json=json.loads(request.content), headers=headers,
                        trust_env=options["trust_env"], follow_redirects=options["follow_redirects"])

        return original_client(transport=httpx.MockTransport(handle), **options)

    monkeypatch.setattr(provider_api.httpx, "Client", create_client)
    query = {"owner_id": "1", "document_ids": ["1"], "question": "How much annual leave is offered?"}
    tenant = "org-019c6d1e-1f20-7a00-8000-000000000001"
    with TestClient(main.app, headers={"X-Service-Token": "fixture-service-token", "X-Personal-Provider-Consent": "true"}) as client:
        root = client.get("/", follow_redirects=False)
        assert root.status_code == 307 and root.headers["location"] == "/health"
        assert client.get("/health").json() == {"status": "ok"}
        models = client.get("/models")
        assert models.json()[0]["id"] == MODEL
        for path in ("/health", "/models", "/secrets.toml", "/.env"):
            response = client.get(path)
            assert not any(secret in response.text for secret in (OPENAI_FIXTURE, GEMINI_FIXTURE))
            if path in {"/secrets.toml", "/.env"}:
                assert response.status_code == 404
        for owner in ("1", tenant):
            assert client.post("/documents", data={"owner_id": owner, "document_id": "1"},
                               headers={"X-Allow-Provider": "true"},
                               files={"file": ("policy.txt", evidence.encode())}).status_code == 200
        google = client.post("/chat", json=query).json()
        assert google["model"] == MODEL
        assert google["sources"][0]["excerpt"] == evidence
        assert google["usage"] == {"prompt_tokens": 12, "completion_tokens": 6, "total_tokens": 18}
        assert client.post("/chat", json={**query, "model": "gpt-4.1-mini"}).json()["model"] == "gpt-4.1-mini"
        org_query = {**query, "owner_id": tenant}
        assert client.post("/chat", json=org_query).status_code == 403
        permitted = {"X-Allow-Provider": "true"}
        assert client.post("/chat", json=org_query, headers=permitted).json()["model"] == MODEL
        assert client.post("/chat", json={**org_query, "model": MODEL}, headers=permitted).json()["model"] == MODEL
        assert client.post("/chat", json={**org_query, "model": MODEL},
                           headers={**permitted, "X-Allowed-Models": "gpt-4.1-mini"}).status_code == 422
        assert client.post("/chat", json=org_query, headers={**permitted, "X-Allowed-Models": "gpt-4.1-mini"}).json()["model"] == "gpt-4.1-mini"
        assert client.post("/chat", json=org_query, headers={**permitted, "X-Required-Model": MODEL}).json()["model"] == MODEL
    assert {model for url, model in calls if url.endswith("/embeddings")} == {"text-embedding-3-small"}


@pytest.mark.parametrize(("upstream_status", "expected"), [(429, 502), (302, 502), (200, 502), (None, 504)])
def test_provider_failures_and_reflected_secrets_are_sanitized(tmp_path, monkeypatch, upstream_status, expected):
    settings = load_provider_settings({"OPENAI_API_KEY": OPENAI_FIXTURE}, {}, tmp_path / "absent")

    def send(url, **options):
        if upstream_status is None:
            raise httpx.ReadTimeout(OPENAI_FIXTURE)
        return httpx.Response(upstream_status, request=httpx.Request("POST", url), json={"error": OPENAI_FIXTURE})

    monkeypatch.setattr(provider_api.httpx, "post", send)
    with pytest.raises(main.HTTPException) as error:
        provider_api.call_provider(settings, "embeddings", {"model": "text-embedding-3-small", "input": ["fixture"]})
    assert error.value.status_code == expected
    assert OPENAI_FIXTURE not in error.value.detail
    assert error.value.__suppress_context__ is True
