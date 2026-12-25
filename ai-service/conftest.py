import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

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
    for name in ("PARSER_SOCKET", "CLAMD_HOST", "REQUIRE_MALWARE_SCAN", "RENDER", "RENDER_SERVICE_ID",
                 "RENDER_GIT_COMMIT", "AI_PROVIDER_QUALIFICATION_ONLY"):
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


@pytest.fixture(scope="session")
def parser_command():
    # Unprivileged unit tests model both peers with the invoking account.
    # The Compose gate checks the real distinct numeric identities.
    return [sys.executable, "-B", "-c", (
        "import os,sys,parser_socket as ipc; from pathlib import Path; "
        "ipc.PARSER=ipc.API=(os.geteuid(),os.getegid()); ipc.SOCKET_GID=os.getegid(); "
        "import parser_server; parser_server.serve(Path(sys.argv[1]))"
    )]


@pytest.fixture
def local_socket_identity(monkeypatch):
    if sys.platform == "linux":
        import parser_socket as ipc
        monkeypatch.setattr(ipc, "PARSER", (os.geteuid(), os.getegid()))
        monkeypatch.setattr(ipc, "SOCKET_GID", os.getegid())


@pytest.fixture(scope="session")
def private_socket(parser_command):
    if sys.platform != "linux":
        yield None
        return
    import httpx

    with tempfile.TemporaryDirectory() as folder:
        path = str(Path(folder) / "parser.sock")
        Path(folder).chmod(0o750)
        proc = subprocess.Popen([*parser_command, path], cwd=Path(__file__).parent,
                                env={"PYTHONDONTWRITEBYTECODE": "1"})
        try:
            started = time.monotonic()
            with httpx.Client(transport=httpx.HTTPTransport(uds=path), timeout=1, trust_env=False) as client:
                while proc.poll() is None and time.monotonic() - started < 8:
                    try:
                        if client.get("http://parser/health").is_success:
                            break
                    except httpx.HTTPError:
                        pass
                    time.sleep(.05)
                else:
                    pytest.fail(f"Private parser failed to start within 8 seconds (exit={proc.poll()})")
            yield path
        finally:
            proc.terminate()
            proc.wait(timeout=10)


@pytest.fixture
def parser_fixture(monkeypatch, private_socket, local_socket_identity):
    if private_socket:
        monkeypatch.setenv("PARSER_SOCKET", private_socket)
    else:
        # Windows has no supported UDS deployment. Exercise the same API in-process.
        import parser_api
        import parser_gateway

        monkeypatch.setenv("PARSER_SOCKET", "/test/parser.sock")
        original = parser_gateway._socket_client
        monkeypatch.setattr(parser_gateway, "_socket_client", lambda path: (
            TestClient(parser_api.app) if path == "/test/parser.sock" else original(path)))
