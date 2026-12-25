"""Offline B2 boundary checks. No provider or scanner network calls."""
import json
import socket
import sys
import time

import httpx
import pytest
from fastapi.testclient import TestClient

import main
import malware
import parser_gateway
import readiness_probe
from parser_process import ParserUnavailable


@pytest.mark.parametrize("overrides", [
    {"DOCUMENT_SCREENING_MODE": "required"}, {"APP_ENV": "production"},
    {"RENDER": "true"}, {"RENDER_SERVICE_ID": "fixture"}, {"REQUIRE_MALWARE_SCAN": "true"},
    {"AI_MODE": "provider", "OPENAI_API_KEY": "synthetic"},
    {"RENDER_GIT_COMMIT": "fixture"}, {"AI_PROVIDER_QUALIFICATION_ONLY": "true"},
    {"AI_MODE": ""}, {"REQUIRE_MALWARE_SCAN": "unknown"}, {"CLAMD_HOST": "scanner"},
])
def test_fallback_denied_on_strict_hosted_or_ambiguous_settings(monkeypatch, overrides):
    monkeypatch.delenv("PARSER_SOCKET", raising=False)
    for key, value in overrides.items():
        monkeypatch.setenv(key, value)
    assert not parser_gateway.parser_ready()
    for options in (None, {"export": "xlsx"}):
        with pytest.raises(ParserUnavailable):
            parser_gateway.parse_upload("fixture.csv", b"Amount\n1\n", options)


def test_explicit_local_profile_can_parse_without_a_socket(monkeypatch):
    monkeypatch.delenv("PARSER_SOCKET", raising=False)
    assert parser_gateway.parser_ready()
    assert parser_gateway.parse_upload("test.txt", b"Fixture") == [("document", "Fixture")]


@pytest.mark.skipif(sys.platform != "linux", reason="Linux socket semantics")
def test_stale_socket_is_not_ready(monkeypatch, tmp_path):
    path = str(tmp_path / "stale.sock")
    with socket.socket(socket.AF_UNIX) as stale:
        stale.bind(path)
    monkeypatch.setenv("PARSER_SOCKET", path)
    assert not parser_gateway.parser_ready()
    with pytest.raises(ParserUnavailable):
        parser_gateway.parse_upload("fixture.txt", b"data")


@pytest.mark.parametrize("problem", ["denied", "old", "malformed"])
def test_bad_parser_handshake_rejects_before_upload(monkeypatch, problem):
    monkeypatch.setenv("PARSER_SOCKET", "/run/parser.sock")

    def callback(request):
        assert request.method == "GET"
        if problem == "denied":
            raise httpx.ConnectError("Permission denied")
        return httpx.Response(200, content=b'{"status":"ok"}' if problem == "old" else b"broken")

    monkeypatch.setattr(parser_gateway, "ParserTransport", lambda path: httpx.MockTransport(callback))
    assert not parser_gateway.parser_ready()
    with pytest.raises(ParserUnavailable):
        parser_gateway.parse_upload("fixture.txt", b"data")


def test_cached_ingestion_and_spreadsheet_require_parser_but_screened_reads_do_not(monkeypatch, tmp_path, parser_fixture):
    monkeypatch.setenv("AI_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("AI_SERVICE_TOKEN", "synthetic")
    monkeypatch.setenv("DOCUMENT_SCREENING_MODE", "required")
    scans = []
    monkeypatch.setattr(main, "scan_document", lambda data: scans.append(len(data)) or int(time.time()))
    monkeypatch.setattr(main, "scanner_ready", lambda: True)
    files = {"file": ("fixture.csv", b"Team,Amount\nNorth,42\n")}
    source = {"owner_id": "1", "document_id": "9"}
    with TestClient(main.app, headers={"X-Service-Token": "synthetic"}) as client:
        first = client.post("/documents", data=source, files=files)
        assert first.status_code == 200
        proof = json.loads(first.headers["X-Document-Screening"])
        identity = dict(source, generation=0, version=1, sha256=proof["sha256"])
        # A live B4 peer is just as ineligible for cached ingestion as an outage.
        with monkeypatch.context() as legacy:
            def old_peer(request):
                assert request.method == "GET"
                return httpx.Response(200, json={"status": "ok", "protocol": "2"})

            legacy.setenv("PARSER_SOCKET", "/test/b4.sock")
            legacy.setattr(parser_gateway, "_socket_client", lambda _: httpx.Client(
                transport=httpx.MockTransport(old_peer), base_url="http://parser", trust_env=False))
            assert client.get("/ready").status_code == 503
            cached = client.post("/documents", data=source, files=files)
            assert cached.status_code == 503
            assert cached.headers["X-Index-Error"] == "parser_unavailable"
        monkeypatch.setenv("PARSER_SOCKET", "/missing/fixture.sock")
        assert client.get("/health").status_code == 200
        assert client.get("/ready").status_code == 503
        for generation in (0, 1):
            retry = client.post("/documents", data=dict(source, generation=generation), files=files)
            assert retry.status_code == 503
            assert retry.headers["X-Index-Error"] == "parser_unavailable"
        for export in (None, "xlsx", "pdf"):
            form = {"screening_identity": json.dumps(identity), "question": "Total Amount"}
            if export:
                form["export"] = export
            assert client.post("/spreadsheet-analysis", data=form, files=files).status_code == 503
        assert len(scans) == 7
        selection = {"9": proof["sha256"] + ":1:0"}
        assert client.post("/preview", json=dict(source, screening=selection)).status_code == 200
        assert client.post("/preview", json=dict(source, owner_id="2", screening=selection)).status_code == 404

        def detected(_):
            raise malware.MalwareDetected("Synthetic detection")

        monkeypatch.setattr(main, "scan_document", detected)
        denied = client.post("/documents", data=source, files=files)
        assert denied.headers["X-Screening-Revoked"] == "true"
        assert client.post("/preview", json=dict(source, screening=selection)).status_code == 404


@pytest.mark.raw_screening_contract
def test_compose_probe_with_strict_authentication(monkeypatch, tmp_path, parser_fixture):
    monkeypatch.setenv("AI_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("AI_SERVICE_TOKEN", "synthetic")
    monkeypatch.setenv("DOCUMENT_SCREENING_MODE", "required")
    monkeypatch.setattr(main, "scanner_ready", lambda: True)
    with TestClient(main.app) as client:
        assert client.get("/ready").status_code == 401
        assert client.get("/ready", headers={"X-Service-Token": "synthetic"}).status_code == 409
        assert readiness_probe.ready(client)
        with monkeypatch.context() as mismatch:
            mismatch.setattr(readiness_probe, "screening_contract", lambda: {"mode": "synthetic-local"})
            assert not readiness_probe.ready(client)
        monkeypatch.delenv("PARSER_SOCKET", raising=False)
        assert not readiness_probe.ready(client)
        assert client.get("/health").status_code == 200
