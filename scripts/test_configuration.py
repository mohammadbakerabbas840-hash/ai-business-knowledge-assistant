from check_configuration import check


def test_detects_incompatible_embedding_and_invalid_hosted_settings_without_disclosure(tmp_path):
    errors = check(
        {"AI_SERVICE_TOKEN": "synthetic-private-value", "AI_MODE": "provider", "OPENAI_API_KEY": "synthetic-key",
         "AI_INDEX_DSN": "postgresql://example.test/test?sslmode=require"},
        {"AI_SERVICE_TOKEN": "different-value", "AI_SERVICE_URL": "http://ai:8001/api",
         "APP_DEBUG": "true", "DOCUMENT_STORAGE_DISK": "s3"},
        {"LARAVEL_URL": "https://synthetic-private-value@api.example.test"},
        secrets=tmp_path / "absent", hosted=True, indexed_with="local-excerpts",
    )
    for expected in ("matching", "AI_SERVICE_URL", "LARAVEL_URL", "credentials", "APP_DEBUG", "verify-full", "embedding signature"):
        assert any(expected in error for error in errors)
    assert all("synthetic-private-value" not in error for error in errors)


def test_local_contract_and_missing_provider_credential(tmp_path):
    ai = {"AI_SERVICE_TOKEN": "fixture-local", "AI_MODE": "local"}
    laravel = {"AI_SERVICE_TOKEN": "fixture-local", "AI_SERVICE_URL": "http://127.0.0.1:8001"}
    frontend = {"LARAVEL_URL": "http://127.0.0.1:8000"}
    assert check(ai, laravel, frontend, secrets=tmp_path / "absent", indexed_with="local-excerpts") == []
    assert check({**ai, "AI_MODE": "provider"}, laravel, frontend, secrets=tmp_path / "absent") == [
        "FastAPI provider configuration is invalid. Check the AI mode, credentials, endpoint and model allowlist."
    ]
