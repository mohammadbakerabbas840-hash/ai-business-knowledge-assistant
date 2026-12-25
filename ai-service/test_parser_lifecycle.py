"""Linux supervision regressions. Workers only write synthetic markers in pytest directories."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time

from fastapi.testclient import TestClient
import pytest

from documents import DocumentError
import main
import parser_gateway
import parser_invocation
import parser_process

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux sessions, subreaping and procfs")

WORKER = r'''
import json, os, signal, subprocess, sys, time
from pathlib import Path
folder = Path(__file__).parent
if sys.argv[1] == "descendant":
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    if sys.argv[2] == "child":
        subprocess.Popen([sys.executable, __file__, "descendant", "grandchild", sys.argv[3]])
    else:
        info = [os.getpgrp(), os.getppid(), os.getpid(), os.environ["TMPDIR"]]
        marker = folder / sys.argv[3]
        marker.with_suffix(".tmp").write_text(json.dumps(info))
        marker.with_suffix(".tmp").replace(marker)
    time.sleep(18)
else:
    label = sys.stdin.buffer.read().decode()
    if label == "ok":
        print(json.dumps({"chunks":[["document", "ok"]]}))
        sys.exit()
    Path(os.environ["TMPDIR"], "partial.png").write_bytes(b"synthetic")
    child = [sys.executable, __file__, "descendant", "child", label]
    if label == "ocr":
        sys.path.insert(0, str(Path.cwd()))
        import ocr
        os.environ.update(OCR_PDFTOPPM=sys.executable, OCR_TESSERACT=sys.executable)
        real = subprocess.run
        def native(args, **kwargs):
            return real(child, **kwargs)
        ocr.subprocess.run = native
        try:
            ocr.read_pages(b"synthetic", [1])
        except ocr.OcrError:
            print(json.dumps({"error":"fixture OCR timeout"}))
    else:
        subprocess.Popen(child, stdout=subprocess.DEVNULL)
        if label == "abandoned":
            while not (folder / label).exists():
                time.sleep(0.01)
            print(json.dumps({"chunks":[["document", "finished"]]}))
        else:
            time.sleep(18)
'''


def wait_for(predicate, seconds=3):
    end = time.monotonic() + seconds
    while not predicate():
        assert time.monotonic() < end, "Lifecycle barrier did not resolve"
        time.sleep(0.01)


def tree(folder, label):
    marker = folder / label
    wait_for(marker.exists)
    leader, child, grandchild, temporary = json.loads(marker.read_text())
    assert len({leader, child, grandchild}) == 3
    assert leader != os.getpgrp()
    return (leader, child, grandchild), Path(temporary)


def inspect_active(folder, label):
    pids, temporary = tree(folder, label)
    assert [os.getsid(pid) for pid in pids] == [pids[0]] * 3
    assert [os.getpgid(pid) for pid in pids] == [pids[0]] * 3
    assert (temporary / "partial.png").exists()
    return pids


def verify_gone(folder, label, start):
    pids, temporary = tree(folder, label)
    # /proc retains zombie entries until a real wait(), unlike a closed socket.
    wait_for(lambda: not any(Path(f"/proc/{pid}").exists() for pid in pids) and not temporary.exists(), 2)
    elapsed = round((time.monotonic() - start) * 1000, 1)
    print(f"B4 {label} elapsed_ms={elapsed} remaining=0 zombies=0 temp=removed")
    return elapsed


@pytest.fixture
def worker(tmp_path, monkeypatch):
    file = tmp_path / "harmless.py"
    file.write_text(WORKER)
    (tmp_path / "ocr.py").write_bytes(Path(__file__).with_name("ocr.py").read_bytes())
    monkeypatch.setattr(parser_process, "WORKER", file)
    return tmp_path


@pytest.mark.parametrize("label", ["timeout", "ocr", "abandoned"])
def test_group_cleanup_on_timeout_ocr_and_success(worker, monkeypatch, label):
    monkeypatch.setenv("PARSER_TIMEOUT_SECONDS", "1" if label == "timeout" else "9")
    started = time.monotonic()
    if label == "abandoned":
        assert parser_process.parse_document("upload.txt", label.encode()) == [("document", "finished")]
    else:
        message = "time limit" if label == "timeout" else "fixture OCR timeout"
        with pytest.raises(DocumentError, match=message):
            parser_process.parse_document("upload.txt", label.encode())
    elapsed = verify_gone(worker, label, started)
    if label == "timeout":
        assert 1000 <= elapsed < 3000
    if label == "ocr":
        assert 4000 <= elapsed < 7000
    assert parser_process.parse_document("upload.txt", b"ok") == [("document", "ok")]


@pytest.fixture
def server(worker, parser_command, local_socket_identity, monkeypatch):
    worker.chmod(0o750)
    path = worker / "p.sock"
    monkeypatch.setenv("PARSER_SOCKET", str(path))
    cmd = list(parser_command)
    cmd[-1] = cmd[-1].replace("import parser_server;", "import parser_process; "
                               "parser_process.WORKER=Path(sys.argv[1]).with_name('harmless.py'); import parser_server;")
    proc = subprocess.Popen([*cmd, str(path)], cwd=Path(__file__).parent)
    try:
        wait_for(parser_gateway.parser_ready, 8)
        yield proc
    finally:
        if proc.poll() is None:
            proc.terminate()
        proc.wait(timeout=10)


def open_request(folder, label):
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(2)
    sock.connect(str(folder / "p.sock"))
    sock.sendall((f"POST /v3/contained/parse?extension=.txt HTTP/1.1\r\nHost: parser\r\n"
                  f"Content-Length: {len(label)}\r\n\r\n{label}").encode())
    inspect_active(folder, label)
    return sock


def test_disconnects_release_slots_and_descriptors_independently(server, worker):
    def descriptors():
        return len(list(Path(f"/proc/{server.pid}/fd").iterdir()))

    assert parser_gateway.parse_upload("test.txt", b"ok") == [("document", "ok")]
    initial = descriptors()
    with open_request(worker, "sibling") as sibling:
        for label in ("first", "second", "third", "fourth"):
            with open_request(worker, label):
                started = time.monotonic()
            verify_gone(worker, label, started)
            inspect_active(worker, "sibling")
            assert parser_gateway.parse_upload("test.txt", b"ok") == [("document", "ok")]
        started = time.monotonic()
        sibling.close()
    verify_gone(worker, "sibling", started)
    wait_for(lambda: descriptors() <= initial)
    print(f"B4 server_fds_before={initial} after={descriptors()}")


def test_graceful_parser_shutdown_reaps_tree(server, worker):
    with open_request(worker, "shutdown"):
        started = time.monotonic()
        server.terminate()
        server.wait(timeout=3)
        assert server.returncode in (0, -signal.SIGTERM)
        verify_gone(worker, "shutdown", started)
    assert not (worker / "p.sock").exists()


def test_gateway_timeout_closes_socket(server, worker, monkeypatch):
    # The server already started with the ordinary timeout. Only the gateway expires first.
    monkeypatch.setenv("PARSER_TIMEOUT_SECONDS", "1")
    started = time.monotonic()
    with pytest.raises(parser_process.ParserUnavailable):
        parser_gateway.parse_upload("fixture.txt", b"gateway")
    assert time.monotonic() - started >= 6
    verify_gone(worker, "gateway", started)
    assert parser_gateway.parse_upload("fixture.txt", b"ok") == [("document", "ok")]


@pytest.mark.parametrize("reason", ["disconnect", "cancel"])
def test_interactive_cancellation_closes_gateway(server, worker, reason):
    async def check():
        disconnect = asyncio.Event()

        class Client:
            async def receive(self):
                await disconnect.wait()
                return {"type": "http.disconnect"}

        task = asyncio.create_task(parser_invocation.run_connected(
            Client(), parser_gateway.parse_upload, "example.txt", reason.encode()))
        await asyncio.to_thread(inspect_active, worker, reason)
        started = time.monotonic()
        if reason == "cancel":
            task.cancel()
        else:
            disconnect.set()
        with pytest.raises(asyncio.CancelledError if reason == "cancel" else parser_process.ParserUnavailable):
            await task
        await asyncio.to_thread(verify_gone, worker, reason, started)

    asyncio.run(check())


@pytest.mark.parametrize("change", ["replace", "detect", "delete"])
def test_superseded_invocation_stops_before_publication(server, worker, monkeypatch, change):
    monkeypatch.setenv("AI_SERVICE_TOKEN", "synthetic")
    monkeypatch.setenv("AI_DATA_DIR", str(worker / "data"))
    monkeypatch.setattr(main, "embed", lambda *_: pytest.fail("obsolete content reached embeddings"))
    data = {"owner_id": "1", "document_id": "2", "generation": "1"}
    with TestClient(main.app, headers={"X-Service-Token": "synthetic"}) as client, ThreadPoolExecutor(1) as pool:
        future = pool.submit(client.post, "/documents", data=data, files={"file": ("example.txt", change.encode())})
        inspect_active(worker, change)
        if change == "replace":
            assert client.post("/documents", data={**data, "generation": "2"},
                               files={"file": ("example.txt", b"ok")}).status_code == 200
        elif change == "detect":
            main.revoke_screening("1", "2", hashlib.sha256(change.encode()).hexdigest(), 1, 1)
        else:
            main.remove("1", "2")
        started = time.monotonic()
        assert future.result(timeout=3).status_code == 409
        verify_gone(worker, change, started)
        with closing(main.database()) as db:
            assert db.execute("SELECT count(*) FROM index_leases").fetchone()[0] == 0
            assert [r[0] for r in db.execute("SELECT content FROM chunks")] == (["ok"] if change == "replace" else [])


def test_disconnected_index_worker_cannot_publish(server, worker, monkeypatch):
    import httpx
    from malware import screening_contract

    monkeypatch.setenv("AI_SERVICE_TOKEN", "synthetic")
    monkeypatch.setenv("AI_DATA_DIR", str(worker / "data"))

    async def check():
        disconnected = asyncio.Event()

        async def endpoint(scope, receive, send):
            body_complete = False

            async def worker_receive():
                nonlocal body_complete
                if body_complete:
                    await disconnected.wait()
                    return {"type": "http.disconnect"}
                message = await receive()
                body_complete = not message.get("more_body", False)
                return message

            await main.app(scope, worker_receive, send)

        headers = {"X-Service-Token": "synthetic", "X-Knowledge-Protocol": "2",
                   "X-Quarantine-Contract": json.dumps(screening_contract())}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=endpoint), headers=headers,
                                     base_url="http://synthetic") as client:
            task = asyncio.create_task(client.post("/documents", data={"owner_id": "1", "document_id": "3",
                                                                      "generation": "1"},
                                                   files={"file": ("worker.txt", b"worker_lost")}))
            await asyncio.to_thread(inspect_active, worker, "worker_lost")
            start = time.monotonic()
            disconnected.set()
            response = await asyncio.wait_for(task, timeout=3)
            assert response.status_code == 503
            await asyncio.to_thread(verify_gone, worker, "worker_lost", start)

    asyncio.run(check())
    with closing(main.database()) as db:
        for table in ("index_leases", "indexed_documents", "chunks"):
            assert db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0


def test_native_ocr_tools_share_one_deadline(monkeypatch):
    import ocr
    from types import SimpleNamespace

    clock, budgets = [100.0], []
    monkeypatch.setattr(ocr, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setenv("OCR_PDFTOPPM", sys.executable)
    monkeypatch.setenv("OCR_TESSERACT", sys.executable)
    monkeypatch.setenv("PARSER_DEADLINE", "105")

    def native(args, **kwargs):
        budgets.append(kwargs["timeout"])
        assert not kwargs.get("start_new_session") and "process_group" not in kwargs
        clock[0] += 3
        return SimpleNamespace(stdout=b"synthetic")

    monkeypatch.setattr(ocr.subprocess, "run", native)
    with pytest.raises(ocr.OcrError, match="time limit"):
        ocr.read_pages(b"synthetic", [1, 2])
    assert budgets == [4, 2]


@pytest.mark.parametrize("failure", ["unconfirmed", "wait_error"])
def test_uncertain_reaping_latches_unhealthy_until_restart(monkeypatch, failure):
    import parser_api
    from threading import Event

    # Isolate the process lifetime latch between tests. Never signal a reused PID.
    monkeypatch.setattr(parser_process, "UNHEALTHY", Event(), raising=False)
    monkeypatch.setattr(parser_process, "STOPPING", Event())
    with TestClient(parser_api.app) as client:
        assert client.get("/health").status_code == 200
        route = "/v3/contained/parse"
        with monkeypatch.context() as fault:
            calls = []
            fault.setattr(os, "killpg", lambda pid, sig: calls.append(sig))

            def unconfirmed(process):
                assert process.returncode == 0
                if failure == "wait_error":
                    raise OSError("Test-only wait failure")
                return True

            fault.setattr(parser_process, "group_alive", unconfirmed)
            response = client.post(route + "?extension=.txt", content=b"synthetic")
            assert response.status_code == 503
            if failure == "unconfirmed":
                assert calls == [signal.SIGTERM, signal.SIGKILL]
        assert client.get("/health").status_code == 503
        monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: pytest.fail("unhealthy parser started another job"))
        assert client.post(route + "?extension=.txt", content=b"blocked").status_code == 503
        with pytest.raises(parser_process.ParserUnavailable):
            parser_process.parse_document("fixture.txt", b"blocked")
        assert not parser_gateway.parser_ready()


def test_b3_health_cannot_qualify_ingestion(monkeypatch):
    import httpx

    def b3(request):
        assert request.method == "GET", "document reached legacy parser"
        return httpx.Response(200, json={"status": "ok", "protocol": "1"})

    monkeypatch.setenv("PARSER_SOCKET", "/run/fixture.sock")
    monkeypatch.setattr(parser_gateway, "ParserTransport", lambda _: httpx.MockTransport(b3))
    assert not parser_gateway.parser_ready()
    with pytest.raises(parser_process.ParserUnavailable):
        parser_gateway.parse_upload("fixture.txt", b"never deliver")


def test_old_gateways_cannot_call_new_parser():
    import parser_api
    with TestClient(parser_api.app) as client:
        assert client.get("/health").json() != {"status": "ok", "protocol": "1"}
        for route in ("/v1/parse", "/parse"):
            assert client.post(route + "?extension=.txt", content=b"rollback").status_code == 404


def test_verified_connection_cannot_reconnect_to_replacement(server, worker, monkeypatch):
    import parser_socket
    replacement = socket.socket(socket.AF_UNIX)
    original = parser_gateway._check_parser
    path = worker / "p.sock"

    def swap(client):
        original(client)
        server.terminate()
        server.wait(timeout=3)
        if path.exists():
            path.unlink()
        replacement.bind(str(path))
        path.chmod(0o660)
        replacement.listen()
        replacement.setblocking(False)

    monkeypatch.setattr(parser_gateway, "_check_parser", swap)
    with replacement:
        # Use the shortest supported gateway budget if the old transport reconnects.
        monkeypatch.setenv("PARSER_TIMEOUT_SECONDS", "1")
        with pytest.raises(parser_process.ParserUnavailable):
            parser_gateway.parse_upload("private.txt", b"synthetic document")
        assert parser_socket.check_socket(path)
        with pytest.raises(BlockingIOError):
            replacement.accept()


def test_shutdown_stalled_body_and_waiting_job(server, worker):
    path = worker / "p.sock"
    with open_request(worker, "busy1"), open_request(worker, "busy2"), \
            socket.socket(socket.AF_UNIX) as partial, socket.socket(socket.AF_UNIX) as queued:
        before = len(list(Path(f"/proc/{server.pid}/fd").iterdir()))
        partial.connect(str(path))
        queued.connect(str(path))
        header = b"POST /v3/contained/parse?extension=.txt HTTP/1.1\r\nHost: parser\r\nContent-Length: 7\r\n\r\n"
        partial.sendall(header + b"x")
        queued.sendall(header + b"waiting")
        # The two running workers are consuming both permits. Prove that a third
        # complete request and the incomplete upload are open at the server.
        wait_for(lambda: len(list(Path(f"/proc/{server.pid}/fd").iterdir())) >= before + 2)
        started = time.monotonic()
        server.terminate()
        server.wait(timeout=3)
        assert server.returncode in (0, -signal.SIGTERM)
        verify_gone(worker, "busy1", started)
        verify_gone(worker, "busy2", started)
        assert not (worker / "waiting").exists()
        assert not path.exists()
        for connection in (partial, queued):
            connection.settimeout(1)
            try:
                while connection.recv(1024):
                    pass
            except ConnectionResetError:
                pass


def test_cancelled_thread_is_drained_before_handler_returns(worker):
    class Client:
        async def receive(self):
            await asyncio.Event().wait()

    async def run():
        task = asyncio.create_task(parser_invocation.run_connected(
            Client(), parser_process.parse_document, "test.txt", b"thread_cancel"))
        pids = await asyncio.to_thread(inspect_active, worker, "thread_cancel")
        started = time.monotonic()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        remaining = [pid for pid in pids if Path(f"/proc/{pid}").exists()]
        await asyncio.to_thread(verify_gone, worker, "thread_cancel", started)
        assert remaining == []
    asyncio.run(run())


def test_shutdown_deadline_closes_listener_even_if_uvicorn_stalls(
        worker, parser_command, local_socket_identity, monkeypatch):
    worker.chmod(0o750)
    path = worker / "p.sock"
    monkeypatch.setenv("PARSER_SOCKET", str(path))
    command = list(parser_command)
    command[-1] = command[-1].replace(
        "import parser_server;", "import parser_server, asyncio; "
        "parser_server.uvicorn.Server.shutdown=lambda *a, **kw: asyncio.Event().wait();")
    proc = subprocess.Popen([*command, str(path)], cwd=Path(__file__).parent)
    try:
        wait_for(parser_gateway.parser_ready, 8)
        start = time.monotonic()
        proc.terminate()
        assert proc.wait(timeout=3) == 1
        assert not path.exists()
        print(f"B4 stalled_drain elapsed_ms={(time.monotonic()-start)*1000:.1f} exit=1 listener=removed")
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=3)
