"""Corrective B5 regressions against the private parser trust boundary."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from documents import DocumentError
import parser_api
import parser_gateway as gateway
from parser_invocation import ParserUnavailable
from parser_limits import decode_result
import parser_socket as ipc
from spreadsheet_analytics import analyze


def mock_peer(monkeypatch, handler):
    monkeypatch.setenv("PARSER_SOCKET", "/test/private.sock")
    monkeypatch.setattr(gateway, "_socket_client", lambda _: httpx.Client(
        transport=httpx.MockTransport(handler), base_url="http://parser", trust_env=False))


@pytest.mark.parametrize("protocol", ["2", "3"])
def test_prior_parser_not_qualified_even_for_cache(monkeypatch, protocol):
    def legacy(request):
        assert request.method == "GET", "legacy peer received document"
        return httpx.Response(200, json={"status": "ok", "protocol": protocol})

    mock_peer(monkeypatch, legacy)
    assert not gateway.parser_ready()
    with pytest.raises(ParserUnavailable):
        gateway.parse_upload("synthetic.txt", b"must stay private")


def test_old_client_cannot_submit_to_new_parser(monkeypatch):
    with TestClient(parser_api.app) as client:
        assert client.get("/health").json() == {"status": "ok", "protocol": "3", "containment": "landlock-seccomp-v1"}
        monkeypatch.setattr(parser_api, "parse_document", lambda *_: pytest.fail("legacy dispatch"))
        assert client.post("/v3/parse?extension=.txt", content=b"fixture").status_code == 404
        assert client.post("/v2/parse?extension=.txt", content=b"fixture").status_code == 404


@pytest.mark.parametrize("status", [413, 422, 503])
@pytest.mark.parametrize("body", [
    b'{"detail":"ok"}' + b" " * 4096,
    b'{"detail":' + b'[' * 1100 + b']' * 1100 + b'}',
    b'{"detail":[' + b'0,' * 500 + b'0]}',
    b'{"detail":42}', b'{"detail":null}', b'{"detail":false}', b'{"detail":""}',
    b'{"detail":"one","detail":"two"}', b'{"detail":"failed","other":1}',
    b'{"detail":"\\ud800"}', b'{"detail":"line\\nbreak"}', b'{"detail":"'+ b'x'*251+b'"}',
    b'{"detail":NaN}', b'{}', b'["error"]', b'not json',
], ids=["bytes", "depth", "tokens", "number", "null", "bool", "empty", "duplicate", "extra",
        "surrogate", "control", "length", "nan", "missing", "array", "invalid"])
def test_malformed_errors_fail_closed(monkeypatch, status, body):
    mock_peer(monkeypatch, lambda r: httpx.Response(200, json=ipc.HEALTH) if r.method == "GET"
              else httpx.Response(status, content=body))
    with pytest.raises(ParserUnavailable):
        gateway.parse_upload("a.txt", b"x")


@pytest.mark.parametrize("status", [413, 422])
def test_bounded_document_error_still_supported(monkeypatch, status):
    mock_peer(monkeypatch, lambda r: httpx.Response(200, json=ipc.HEALTH) if r.method == "GET"
              else httpx.Response(status, json={"detail": "Synthetic invalid document"}))
    with pytest.raises(DocumentError, match="Synthetic invalid document"):
        gateway.parse_upload("a.txt", b"x")


def sample(question="Total Amount by Team"):
    return analyze(".csv", b"Team,Amount,Date\nA,123,2026-01-01\nB,42,2026-02-01\n", {"question": question})


@pytest.mark.parametrize("path,bad", [
    (("row_count",), True), (("duplicates",), 3), (("columns", 0, "type"), "formula"),
    (("columns", 0, "missing"), -1), (("columns", 0, "name"), "a"*1001),
    (("rows", 0, "row"), 1002), (("rows", 1, "row"), 2), (("rows", 0, "cells"), ["one"]),
    (("rows", 0, "cells", 0), {}), (("sheets", 0), "other"), (("sheet",), 1),
    (("analysis", "methodology"), []), (("analysis", "operation"), "execute"),
    (("analysis", "results", 0, "rows"), [True]), (("analysis", "results", 0, "rows"), [2, 2]),
    (("analysis", "results", 0, "label"), None), (("analysis", "results", 0, "value"), "Infinity"),
    (("analysis", "results", 0, "value"), "1e999999"), (("analysis", "results", 0, "value"), None),
    (("analysis", "results", 0, "dimensions"), [1]), (("analysis", "results", 0, "extra"), 1),
    (("analysis", "currency"), 12), (("analysis", "group_by"), True),
    (("analysis", "period"), {"interval": "unknown"}), (("analysis", "pivot"), []),
    (("analysis", "ranking"), {"direction": "top", "limit": 0, "total_groups": 2}),
    (("analysis", "compared_sheets"), ["CSV", "CSV"]), (("analysis", "excluded_rows"), -1),
    (("xlsx_base64",), "eA=="), (("pdf_base64",), ""), (("extra",), "unrecognized"),
], ids=lambda v: str(v) if isinstance(v, tuple) else "invalid")
def test_invalid_sheet_contract(path, bad):
    sheet = json.loads(json.dumps(sample()))
    node = sheet
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = bad
    with pytest.raises(ValueError):
        decode_result(json.dumps({"analytics": sheet}).encode(), True)


@pytest.mark.parametrize("bad", [b'{}', b'{"value":9}', b'{"value":NaN}', b'{"value":Infinity}',
                                  b'{"value":-Infinity}', b'{"value":1e999}'])
def test_incomplete_sheet_rejected(bad):
    with pytest.raises(ValueError):
        decode_result(b'{"analytics":' + bad + b'}', True)


def test_nested_duplicate_key_rejected():
    body = json.dumps({"analytics": sample()}).replace('"row": 2', '"row": 2, "row": 2')
    with pytest.raises(ValueError):
        decode_result(body.encode(), True)


def wait_until(check):
    until = time.monotonic() + 2
    while not check():
        assert time.monotonic() < until
        time.sleep(.01)


@pytest.mark.skipif(sys.platform != "linux", reason="Linux private socket and procfs")
def test_incomplete_connections_bounded_at_accept(tmp_path, parser_command, local_socket_identity, monkeypatch):
    tmp_path.chmod(0o750)
    path = tmp_path / "p.sock"
    monkeypatch.setenv("PARSER_SOCKET", str(path))
    proc = subprocess.Popen([*parser_command, str(path)], cwd=Path(__file__).parent,
                            env={"PYTHONDONTWRITEBYTECODE": "1"})
    fds = Path(f"/proc/{proc.pid}/fd")
    try:
        def count():
            return len(list(fds.iterdir()))

        # A client close can precede server-side EOF. Measure the listener
        # with the verified probe still open, then wait for that FD to drain.
        until = time.monotonic() + 8
        with gateway._socket_client(str(path)) as probe:
            while True:
                try:
                    gateway._check_parser(probe)
                    idle = count() - 1
                    break
                except (ParserUnavailable, httpx.HTTPError, OSError, ValueError):
                    assert proc.poll() is None and time.monotonic() < until
                    time.sleep(.05)
        wait_until(lambda: count() == idle)
        with ExitStack() as clients:
            def connect():
                conn = clients.enter_context(socket.socket(socket.AF_UNIX))
                conn.settimeout(1)
                conn.connect(str(path))
                return conn

            for _ in range(8):
                connect().sendall(b"GET /health HTTP/1.1\r\nHost: p")
            wait_until(lambda: count() == idle + 8)
            overflow = connect()
            try:
                assert overflow.recv(1) == b""
            except ConnectionResetError:
                pass
            saturated = count()
            assert saturated == idle + 8
            assert not gateway.parser_ready()
        wait_until(lambda: count() <= saturated - 8)
        assert gateway.parse_upload("a.txt", b"restored") == [("document", "restored")]
        assert gateway.parser_ready()
        print(f"B5 admission saturated_fds={saturated}, recovered_fds={count()}, parse=ok")
    finally:
        proc.terminate()
        proc.wait(timeout=3)
        assert not path.exists()


@pytest.mark.parametrize("literal", [b"NaN", b"Infinity", b"-Infinity", b"1e999", b"1.5"])
def test_non_integer_json_numbers_in_otherwise_valid_sheet(literal):
    body = json.dumps({"analytics": sample()}).encode().replace(b'"row_count": 2', b'"row_count": '+literal)
    with pytest.raises(ValueError):
        decode_result(body, True)


@pytest.mark.parametrize("export", ["pdf", "xlsx"])
def test_result_must_match_requested_export(export):
    body = json.dumps({"analytics": sample()}).encode()
    with pytest.raises(ValueError):
        decode_result(body, True, {"question": "Total Amount by Team", "export": export})
    with pytest.raises(ValueError):
        decode_result(body, True, {})


@pytest.mark.parametrize("question", [
    "Total Amount by month using Date",
    "Pivot total Amount by Team, Date",
    "Top 1 by total Amount by Team",
    "Cumulative growth Amount ordered by Date",
])
def test_real_nested_schemas_and_rejection_of_invalid_metadata(question):
    sheet = sample(question)
    body = json.dumps({"analytics": sheet}).encode()
    assert decode_result(body, True, {"question": question})["analytics"]["row_count"] == 2
    report = sheet["analysis"]
    if "period" in report:
        report["period"].update({"from": "invalid", "to": "2026-03-01"})
    elif "pivot" in report:
        report["pivot"]["columns"] = ["unrelated"]
    elif "ranking" in report:
        report["ranking"]["direction"] = "unknown"
    else:
        report["results"][0]["dimensions"] = []
    with pytest.raises(ValueError):
        decode_result(json.dumps({"analytics": sheet}).encode(), True)


def test_source_rows_follow_physical_preview_positions():
    def report(data):
        sheet = analyze(".csv", data, {"question": "Total Amount"})
        return json.loads(json.dumps({"analytics": sheet}))

    sparse = report(b"Amount\n10\n\n20\n")
    assert decode_result(json.dumps(sparse).encode(), True)["analytics"]["analysis"]["results"][0]["rows"] == [2, 4]
    for wrong in (3, 5, 1001):
        sparse["analytics"]["analysis"]["results"][0]["rows"] = [2, wrong]
        with pytest.raises(ValueError):
            decode_result(json.dumps(sparse).encode(), True)


def test_partial_preview_known_gaps_and_unseen_rows():
    sheet = analyze(".csv", b"Amount\n\n" + b"1\n" * 20 + b"\n2\n", {"question": "Total Amount"})
    assert len(sheet["rows"]) == 20 and sheet["row_count"] == 21
    rows = sheet["analysis"]["results"][0]["rows"]
    assert rows[-1] == 24
    decode_result(json.dumps({"analytics": sheet}).encode(), True)
    rows[-1] = 1001  # Sparse references beyond the prefix are possible.
    decode_result(json.dumps({"analytics": sheet}).encode(), True)
    rows[-1] = 2
    with pytest.raises(ValueError):
        decode_result(json.dumps({"analytics": sheet}).encode(), True)
    rows[-2:] = [25, 26]  # Only one non-empty row exists outside the preview.
    with pytest.raises(ValueError):
        decode_result(json.dumps({"analytics": sheet}).encode(), True)


def test_comparison_does_not_apply_first_preview_to_second_sheet():
    from spreadsheet_analytics import summarize

    sheet = summarize({"First": [["Amount"], [], ["1"]], "Second": [["Amount"], ["2"]]},
                      {"question": 'Compare sheets "First" and "Second" using Total Amount'})
    report = sheet["analysis"]
    assert [item["rows"] for item in report["results"]] == [[3], [2]]
    decode_result(json.dumps({"analytics": sheet}).encode(), True)
    report["results"][0]["rows"] = [2]
    with pytest.raises(ValueError):
        decode_result(json.dumps({"analytics": sheet}).encode(), True)
