import pytest

import provider_config


@pytest.fixture(autouse=True)
def isolate_provider_configuration(monkeypatch, tmp_path):
    monkeypatch.setattr(provider_config, "LOCAL_ENV", {})
    monkeypatch.setattr(provider_config, "SERVICE_DIR", tmp_path)
    for name in (*provider_config.KEY_NAMES, "OPENAI_BASE_URL", "OPENAI_MODEL", "OPENAI_MODELS",
                 "GEMINI_MODEL", "GEMINI_MODELS", "EMBEDDING_MODEL", "AI_GENERATION_PROVIDER"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("AI_MODE", "local")
    provider_config.provider_settings.cache_clear()
    yield
    provider_config.provider_settings.cache_clear()
