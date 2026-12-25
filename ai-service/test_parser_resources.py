"""Harmless, bounded reproductions of resource exhaustion at both parser boundaries."""
import json
import os
from pathlib import Path
import socket
import sys
import threading
import time

import httpx
import pytest

from documents import DocumentError
import parser_process as supervisor
from parser_invocation import ParserUnavailable
from parser_socket import ParserTransport

linux = pytest.mark.skipif(sys.platform != "linux", reason="Linux socket and worker limits")


@pytest.fixture
def synthetic(tmp_path, monkeypatch):
    path = tmp_path / "fixture.py"
    path.write_text(f"import sys\nsys.path.insert(0, {str(supervisor.WORKER.parent)!r})\n" + """
import json, os, subprocess, time
from pathlib import Path
from parser_worker import apply_limits
apply_limits()
name = sys.stdin.buffer.read().splitlines()[-1].decode()
if name == "normal":
    print(json.dumps({"chunks":[["page", "ok"]]}))
    sys.exit()
if name in {"raw", "memory", "cpu", "file", "descriptors"}:
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(40)"],
                             stdout=subprocess.DEVNULL)
    Path("pid").write_text(str(child.pid))
    Path(os.environ["TMPDIR"], "partial").write_bytes(b"temporary")
if name == "raw":
    sys.stdout.buffer.write(b" " * (8*1024*1024) + b'{"chunks":[["page","ok"]]}')
elif name == "memory":
    data = bytearray(350*1024*1024)
elif name == "cpu":
    while True: pass
elif name == "file":
    with open(Path(os.environ["TMPDIR"], "output"), "wb") as output:
        for _ in range(17): output.write(b"x" * 1024**2)
elif name == "descriptors":
    files = [open(os.devnull) for _ in range(80)]
elif name == "chunks":
    print(json.dumps({"chunks":[["page","ok"]]*501}))
elif name == "text":
    print(json.dumps({"chunks":[["page","a"*4001]]}))
elif name == "groups":
    print(json.dumps({"analytics":{"analysis":{"results":[{}]*201}}}))
elif name == "export":
    print(json.dumps({"analytics":{"pdf_base64":"AAAA"*700000}}))
else:
    raise ValueError()
""", encoding="utf-8")
    monkeypatch.setattr(supervisor, "WORKER", path)
    import tempfile
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    return tmp_path


@pytest.mark.parametrize("case", ["raw", "chunks", "text", "groups", "export"])
def test_excess_output_rejected_before_use(synthetic, case, monkeypatch):
    if case == "raw":
        original = json.loads

        def guarded(data, *args, **kwargs):
            assert len(data) <= 8 * 1024**2, "oversized worker output reached JSON decoder"
            return original(data, *args, **kwargs)

        monkeypatch.setattr(json, "loads", guarded)
    with pytest.raises((DocumentError, ParserUnavailable)):
        if case in ("groups", "export"):
            supervisor.analyze_document("a.csv", case.encode(), {})
        else:
            supervisor.parse_document("a.txt", case.encode())
    if case == "raw" and sys.platform == "linux":
        assert not Path("/proc", (synthetic / "pid").read_text()).exists()
    assert supervisor.parse_document("b.txt", b"normal") == [("page", "ok")]


@linux
@pytest.mark.parametrize("case", ["memory", "file", "descriptors", "cpu"])
def test_limit_reaps_children_and_releases_scratch(synthetic, case):
    started = time.monotonic()
    with pytest.raises(DocumentError, match="process limits"):
        supervisor.parse_document("a.txt", case.encode())
    elapsed = time.monotonic() - started
    assert not Path("/proc", (synthetic / "pid").read_text()).exists()
    assert not list((synthetic / "scratch").iterdir())
    assert supervisor.parse_document("b.txt", b"normal") == [("page", "ok")]
    print(f"B5 {case} rejection={elapsed:.3f}s survivors=0 scratch=0 recovery=ok")


@linux
@pytest.mark.parametrize("slow", [True, False])
def test_bounded_health_exchange(tmp_path, local_socket_identity, slow):
    path = tmp_path / "socket"
    tmp_path.chmod(0o750)
    body = (b" " * (0 if slow else 8192)) + b'{"status":"ok","protocol":"3","containment":"landlock-seccomp-v1"}'
    with socket.socket(socket.AF_UNIX) as listener:
        listener.bind(str(path))
        path.chmod(0o660)
        listener.listen()
        listener.settimeout(2)

        def serve():
            peer, _ = listener.accept()
            with peer:
                peer.recv(8192)
                try:
                    peer.sendall(f"HTTP/1.1 200 OK\r\nContent-Length: {len(body)}\r\n\r\n".encode())
                    if slow:
                        for start in range(0, len(body), 4):
                            peer.sendall(body[start:start+4])
                            time.sleep(.06)
                    else:
                        peer.sendall(body)
                except (BrokenPipeError, ConnectionResetError):
                    pass

        thread = threading.Thread(target=serve)
        thread.start()
        try:
            with httpx.Client(transport=ParserTransport(str(path)), timeout=.2, trust_env=False) as client:
                with pytest.raises(httpx.TransportError):
                    client.get("http://parser/health")
        finally:
            thread.join(2)
            assert not thread.is_alive()


@linux
def test_incomplete_body_has_absolute_deadline(private_socket):
    with socket.socket(socket.AF_UNIX) as peer:
        peer.settimeout(4)
        peer.connect(private_socket)
        peer.sendall(b"POST /v3/contained/parse?extension=.txt HTTP/1.1\r\nHost: parser\r\nContent-Length: 10\r\n\r\nx")
        assert peer.recv(128).startswith(b"HTTP/1.1 408")


def test_binary_export_limit_and_adversarial_json():
    from parser_limits import MAX_EXPORT, ExportBuffer, decode_result

    with ExportBuffer() as output:
        output.write(b"x" * MAX_EXPORT)
        with pytest.raises(DocumentError):
            output.write(b"!")
        assert output.tell() == MAX_EXPORT
    with pytest.raises(ValueError, match="nesting"):
        decode_result(b"[" * 1000 + b"]" * 1000, False)
    with pytest.raises(ValueError, match="structure"):
        decode_result(b"[" + b"0," * 60000 + b"0]", False)
    text = '"[quoted] \\ /' * 250
    data = json.dumps({"chunks": [["body", text]]}).encode()
    assert decode_result(data, False)["chunks"][0][1] == text


@linux
def test_limits_inherited_without_raising_stricter_settings():
    import subprocess
    program = """
import resource as r
from parser_worker import apply_limits
r.setrlimit(r.RLIMIT_NOFILE, (48, 64))
apply_limits()
for key, limit in [(r.RLIMIT_CPU,25), (r.RLIMIT_AS,320*1024**2), (r.RLIMIT_FSIZE,16*1024**2),
                   (r.RLIMIT_NOFILE,48), (r.RLIMIT_CORE,0)]:
    assert r.getrlimit(key) == (limit, limit)
"""
    subprocess.run([sys.executable, "-E", "-s", "-c", program],
                   cwd=Path(__file__).parent, check=True, timeout=3)


def test_ocr_native_output_limit(monkeypatch):
    import ocr

    def render(*args, **kwargs):
        assert kwargs["stderr"] == ocr.subprocess.DEVNULL
        kwargs["stdout"].write(b"x" * 2_400_001)

    monkeypatch.setattr(ocr.subprocess, "run", render)
    monkeypatch.setenv("OCR_PDFTOPPM", sys.executable)
    monkeypatch.setenv("OCR_TESSERACT", sys.executable)
    with pytest.raises(ocr.OcrError, match="text limit"):
        ocr.read_pages(b"synthetic", [1])


@linux
def test_oversized_declaration_never_waits_for_body(private_socket):
    with socket.socket(socket.AF_UNIX) as peer:
        peer.settimeout(1)
        peer.connect(private_socket)
        peer.sendall(b"POST /v3/contained/parse?extension=.txt HTTP/1.1\r\nHost: parser\r\nContent-Length: 10485761\r\n\r\n")
        assert peer.recv(128).startswith(b"HTTP/1.1 413")


@linux
@pytest.mark.parametrize("case", ["oversize", "compressed", "short", "slow_header", "slow_body", "413", "422", "503", "302"])
def test_parse_response_on_negotiated_connection(tmp_path, local_socket_identity, case):
    from concurrent.futures import ThreadPoolExecutor
    from http.server import BaseHTTPRequestHandler
    from socketserver import UnixStreamServer

    class Peer(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def do_GET(self):
            assert self.path == "/health"
            self.negotiated = True
            body = b'{"status":"ok","protocol":"3","containment":"landlock-seccomp-v1"}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            assert self.negotiated and self.path == "/v3/contained/parse"
            assert self.rfile.read(int(self.headers["Content-Length"])) == b"fixture"
            self.server.received = True
            self.close_connection = True
            try:
                if case.isdigit():
                    self.wfile.write(f"HTTP/1.1 {case} Error\r\n".encode())
                else:
                    self.wfile.write(b"HTTP/1.1 200 OK\r\n")
                if case == "slow_header":
                    for _ in range(8):
                        self.wfile.write(b"X-Test: x\r\n")
                        time.sleep(.06)
                if case == "compressed":
                    self.wfile.write(b"Content-Encoding: gzip\r\n")
                size = 8 * 1024**2 + 1 if case == "oversize" else 8
                if case.isdigit():
                    size = 2049
                self.wfile.write(f"Content-Length: {size}\r\n\r\n".encode())
                if case == "oversize" or case.isdigit():
                    # No body. The gateway should close on the declaration alone.
                    self.connection.settimeout(1)
                    self.server.closed = self.connection.recv(1) == b""
                elif case == "slow_body":
                    for _ in range(8):
                        self.wfile.write(b"x")
                        time.sleep(.06)
                else:
                    self.wfile.write(b"x" if case == "short" else b"12345678")
            except (BrokenPipeError, ConnectionResetError):
                pass

    path = tmp_path / "test.sock"
    tmp_path.chmod(0o750)
    with UnixStreamServer(str(path), Peer) as listener, ThreadPoolExecutor(1) as pool:
        path.chmod(0o660)
        listener.timeout = 2
        task = pool.submit(listener.handle_request)
        with httpx.Client(transport=ParserTransport(str(path)), timeout=1, trust_env=False) as client:
            assert client.get("http://parser/health").status_code == 200
            with pytest.raises(httpx.TransportError):
                client.post("http://parser/v3/contained/parse", content=b"fixture", timeout=.2)
        task.result(timeout=2)
        assert listener.received
        if case == "oversize" or case.isdigit():
            assert listener.closed
