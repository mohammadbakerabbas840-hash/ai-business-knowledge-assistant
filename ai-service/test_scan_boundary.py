"""Synthetic tests for the private FastAPI boundary, before parsing and scanning."""
import asyncio
import json
from threading import Event
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from fastapi.testclient import TestClient
from starlette.formparsers import MultiPartParser
from starlette.requests import ClientDisconnect

import main
import malware


@pytest.fixture
def internal(monkeypatch, tmp_path):
    monkeypatch.setenv("AI_SERVICE_TOKEN", "synthetic")
    monkeypatch.setenv("AI_DATA_DIR", str(tmp_path))
    return {"X-Service-Token": "synthetic", "X-Knowledge-Protocol": "2",
            "X-Quarantine-Contract": json.dumps(malware.screening_contract())}


@pytest.mark.parametrize("path", ["/documents", "/quarantine/v2/spreadsheet-analysis"])
@pytest.mark.parametrize("invalid,status", [({"X-Service-Token": "wrong"}, 401),
                                             ({"X-Knowledge-Protocol": "1"}, 409)])
def test_auth_precedes_multipart(internal, monkeypatch, path, invalid, status):
    calls = []
    original = MultiPartParser.parse

    async def observe(parser):
        calls.append(True)
        return await original(parser)

    monkeypatch.setattr(MultiPartParser, "parse", observe)
    with TestClient(main.app) as client:
        response = client.post(path, headers=internal | invalid, files={"file": ("a.csv", b"Amount\n2")})
    assert response.status_code == status
    assert not calls


def test_part_limits(internal, monkeypatch):
    monkeypatch.setattr(main, "scan_document", lambda *_: pytest.fail("unexpected scan"))
    with TestClient(main.app, headers=internal) as client:
        file = ("file", ("a.csv", b"Amount\n2"))
        for parts in ([file, file], [file, ("foo", (None, "x" * 4097))],
                      [file] + [(str(i), (None, "x")) for i in range(7)]):
            assert client.post("/documents", files=parts).status_code == 400


def test_body_limits_without_length_and_deadline(internal, monkeypatch):
    monkeypatch.setattr(main, "UPLOAD_SECONDS", .05, raising=False)
    monkeypatch.setattr(main, "UPLOAD_BYTES", 512, raising=False)

    async def body(delay, size):
        yield b'--a\r\nContent-Disposition: form-data; name="file"; filename="a.txt"\r\n\r\n'
        for _ in range(5):
            await asyncio.sleep(delay)
            yield b"x" * size
        yield b"\r\n--a--\r\n"

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test",
                                     headers=internal | {"Content-Type": "multipart/form-data; boundary=a"}) as c:
            for delay, size, expected in ((0, 110, 413), (.02, 1, 408), (0, 1, 422)):
                response = await c.post("/documents", content=body(delay, size))
                assert "content-length" not in response.request.headers
                assert response.status_code == expected
            assert (await c.post("/documents", content=b"x" * 513)).status_code == 413
    asyncio.run(run())


def test_admission_bounded_before_body(internal):
    async def run():
        entered = [asyncio.Event(), asyncio.Event()]
        release = asyncio.Event()

        async def hold(i):
            entered[i].set()
            await release.wait()
            yield b"--a--\r\n"

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test",
                                     headers=internal | {"Content-Type": "multipart/form-data; boundary=a"}) as c:
            jobs = [asyncio.create_task(c.post(path, content=hold(i))) for i, path in
                    enumerate(("/documents", "/spreadsheet-analysis"))]
            try:
                for event in entered:
                    await asyncio.wait_for(event.wait(), 2)
                assert (await c.post("/documents", content=b"--a--\r\n")).status_code == 503
            finally:
                release.set()
                assert [r.status_code for r in await asyncio.gather(*jobs)] == [422, 422]
            assert (await c.post("/documents", content=b"--a--\r\n")).status_code == 422
    asyncio.run(run())


def test_scanner_concurrency_and_recovery(monkeypatch):
    monkeypatch.setenv("CLAMD_HOST", "unused.invalid")
    entered = [Event(), Event()]
    release = Event()
    calls = []

    def snapshot(host):
        calls.append(host)
        if len(calls) <= 2:
            entered[len(calls)-1].set()
            assert release.wait(3)
        raise OSError()

    def offline(*args, **kwargs):
        raise OSError()

    monkeypatch.setattr(malware, "signature_snapshot", snapshot)
    monkeypatch.setattr(malware.socket, "create_connection", offline)
    with ThreadPoolExecutor(2) as pool:
        jobs = []
        try:
            for event in entered:
                jobs.append(pool.submit(malware.scan_document, b"fixture"))
                assert event.wait(2)
            with pytest.raises(malware.ScannerUnavailable, match="busy"):
                malware.scan_document(b"third")
            assert len(calls) == 2
        finally:
            release.set()
        for job in jobs:
            with pytest.raises(malware.ScannerUnavailable):
                job.result()
        with pytest.raises(malware.ScannerUnavailable, match="unavailable"):
            malware.scan_document(b"recovered")
        assert len(calls) == 3


PRIVATE_UPLOADS = ["/quarantine/v2/documents", "/quarantine/v2/spreadsheet-analysis"]
FILE_PART = b'--part\r\nContent-Disposition: form-data; name="file"; filename="data.csv"\r\n\r\nAmount\n2'


@pytest.fixture
def upload_boundary(internal, monkeypatch):
    from starlette import formparsers

    files = []
    calls = []
    spool = formparsers.SpooledTemporaryFile

    def track(*args, **kwargs):
        file = spool(*args, **kwargs)
        files.append(file)
        return file

    def forbidden(*args, **kwargs):
        calls.append(True)
        raise AssertionError("Malformed request reached document processing")

    monkeypatch.setattr(formparsers, "SpooledTemporaryFile", track)
    monkeypatch.setattr(MultiPartParser, "spool_max_size", 1)
    for name in ("ingest_document", "analyze_spreadsheet", "scan_document", "parse_upload"):
        monkeypatch.setattr(main, name, forbidden)
    try:
        yield internal | {"Content-Type": "multipart/form-data; boundary=part"}, files
    finally:
        assert not calls
        assert all(file.closed for file in files)
        # Both slots, not just a spare one, must be available after every exit.
        assert main.UPLOAD_SLOTS.acquire(blocking=False)
        try:
            assert main.UPLOAD_SLOTS.acquire(blocking=False)
            main.UPLOAD_SLOTS.release()
        finally:
            main.UPLOAD_SLOTS.release()


@pytest.mark.parametrize("path", PRIVATE_UPLOADS)
@pytest.mark.parametrize("body", [
    b"--other\r\n\r\nx\r\n--other--\r\n",
    b"--part\r\nBroken Header\r\n\r\nx\r\n--part--\r\n",
    FILE_PART + b"\r\n--part\r\nInvalid Header\r\n\r\n",
    FILE_PART + b"\r\n--other--\r\n",
    FILE_PART + b"\r\n--part\r\nContent-Dis",
    FILE_PART,
], ids=["wrong-boundary", "bad-header", "bad-next-header", "wrong-ending", "partial-header", "early-eof"])
def test_malformed_multipart(upload_boundary, path, body):
    headers, files = upload_boundary
    with TestClient(main.app, headers=headers, raise_server_exceptions=False) as client:
        result = client.post(path, content=body)
    assert result.status_code == 400
    assert result.json() == {"detail": "Invalid multipart data."}
    if body.startswith(FILE_PART):
        assert len(files) == 1


@pytest.mark.parametrize("path", PRIVATE_UPLOADS)
def test_invalid_multipart_options(upload_boundary, path):
    headers, _ = upload_boundary
    # ASGI-level input. An HTTP proxy may reject NUL even earlier.
    headers["Content-Type"] += '; charset="bad\x00charset"'
    with TestClient(main.app, headers=headers, raise_server_exceptions=False) as client:
        result = client.post(path, content=FILE_PART + b"\r\n--part--\r\n")
    assert result.status_code == 400
    assert result.json() == {"detail": "Invalid multipart data."}


@pytest.mark.parametrize("path", PRIVATE_UPLOADS)
@pytest.mark.parametrize("failure", ["timeout", "oversized", "cancelled", "interrupted"])
def test_interrupted_disk_upload(upload_boundary, monkeypatch, path, failure):
    headers, files = upload_boundary
    monkeypatch.setattr(main, "UPLOAD_BYTES", 2048)
    if failure == "timeout":
        monkeypatch.setattr(main, "UPLOAD_SECONDS", .25)

    async def check():
        entered = asyncio.Event()

        async def body():
            yield FILE_PART + b"x" * 1024
            assert files and files[0].fileno() >= 0
            entered.set()
            if failure == "oversized":
                yield b"x" * 1024
            elif failure == "interrupted":
                raise ClientDisconnect()
            else:
                await asyncio.Event().wait()

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test",
                                     headers=headers) as client:
            request = asyncio.create_task(client.post(path, content=body()))
            await asyncio.wait_for(entered.wait(), 2)
            if failure == "cancelled":
                request.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await request
            else:
                expected = {"oversized": 413, "timeout": 408, "interrupted": 400}
                assert (await request).status_code == expected[failure]
            assert files[0].closed
            assert (await client.post(path, content=b"--part--\r\n")).status_code == 422

    asyncio.run(check())
