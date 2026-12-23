from io import BytesIO
from pathlib import Path
from uuid import uuid4
import re
import hashlib
import json
import shutil
import socket
import struct
import subprocess
import sys
from threading import Thread
import time

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject, NumberObject

import main
import parser_api
import parser_process
from documents import DocumentError
import malware
from malware import ScannerUnavailable, scan_document
from parser_gateway import parse_upload


def test_child_cannot_read_provider_key(monkeypatch, tmp_path):
    worker = tmp_path / "test_worker.py"
    worker.write_text(
        "import json, os\n"
        "assert 'OPENAI_API_KEY' not in os.environ\n"
        "assert 'AI_SERVICE_TOKEN' not in os.environ\n"
        "print(json.dumps({'chunks': [['document', 'verified']]}))\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic")
    monkeypatch.setenv("AI_SERVICE_TOKEN", "synthetic")
    monkeypatch.setattr(parser_process, "WORKER", worker)
    assert parser_process.parse_document("sample.txt", b"sample") == [("document", "verified")]


def test_parser_has_a_wall_clock_deadline(monkeypatch, tmp_path):
    worker = tmp_path / "test_worker.py"
    worker.write_text("import time\ntime.sleep(20)\n", encoding="utf-8")
    monkeypatch.setattr(parser_process, "WORKER", worker)
    monkeypatch.setenv("PARSER_TIMEOUT_SECONDS", "1")
    with pytest.raises(DocumentError, match="time limit"):
        parser_process.parse_document("sample.txt", b"sample")


@pytest.mark.parametrize(("verdict", "signature_age", "failure"), [
    (b"stream: OK\0", 0, None),
    (b"stream: OK\0", 86401, ScannerUnavailable),
    (b"stream: OK\0", -60, ScannerUnavailable),
    (b"stream: Synthetic-Signature FOUND\0", 86401, DocumentError),
    (b"stream: size limit ERROR\0", 0, ScannerUnavailable),
    (b"stream: OK", 0, ScannerUnavailable),
])
def test_scanner_requires_complete_clean_verdict(monkeypatch, verdict, signature_age, failure):
    source = b"synthetic test content"
    current = int(time.time())
    monkeypatch.setattr(malware, "signature_snapshot", lambda _host: (1, current - signature_age))
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen()
        server.settimeout(5)
        monkeypatch.setenv("CLAMD_HOST", "127.0.0.1")
        monkeypatch.setenv("CLAMD_PORT", str(server.getsockname()[1]))
        observed = []

        def serve():
            with server.accept()[0] as client, client.makefile("rb") as request:
                observed.append(request.read(len(b"zINSTREAM\0")))
                size = struct.unpack(">I", request.read(4))[0]
                observed.append(request.read(size))
                observed.append(request.read(4))
                client.sendall(verdict)

        thread = Thread(target=serve, daemon=True)
        thread.start()
        if failure:
            with pytest.raises(failure):
                scan_document(source)
        else:
            scan_document(source)
        thread.join(timeout=5)
        assert observed == [b"zINSTREAM\0", source, b"\0" * 4]


def test_required_scanner_blocks_ingest_before_parsing(monkeypatch, tmp_path):
    monkeypatch.setenv("AI_SERVICE_TOKEN", "synthetic")
    monkeypatch.setenv("AI_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("REQUIRE_MALWARE_SCAN", "true")
    monkeypatch.delenv("CLAMD_HOST", raising=False)
    monkeypatch.setattr(main, "parse_upload", lambda *args: pytest.fail("Unscanned file reached parser"))
    with TestClient(main.app, headers={"X-Service-Token": "synthetic"}) as client:
        response = client.post("/documents", data={"owner_id": "1", "document_id": "1"},
                               files={"file": ("sample.txt", b"synthetic")})
    assert response.status_code == 503
    assert "required" in response.json()["detail"]


def test_hosted_local_mode_does_not_accept_synthetic_screening_bypass(monkeypatch, tmp_path):
    monkeypatch.setenv("AI_SERVICE_TOKEN", "synthetic")
    monkeypatch.setenv("AI_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("RENDER", "true")
    monkeypatch.setattr(main, "parse_upload", lambda *_: pytest.fail("Unscanned file reached parser"))
    headers = {"X-Service-Token": "synthetic", "X-Knowledge-Protocol": "2",
               "X-Quarantine-Contract": json.dumps(main.screening_contract())}
    with TestClient(main.app, headers=headers) as client:
        response = client.post("/documents", data={"owner_id": "1", "document_id": "1"},
                               files={"file": ("sample.txt", b"synthetic")})
    assert response.status_code == 503
    assert response.headers["X-Index-Error"] == "scanner_unavailable"


@pytest.mark.raw_screening_contract
@pytest.mark.parametrize("mismatch", ["old", "missing", "malformed", "synthetic", "strict-to-synthetic", "revision", "no_protocol"])
def test_wire_contract_rejects_replaced_or_misconfigured_ai_before_parsing(monkeypatch, tmp_path, mismatch):
    monkeypatch.setenv("AI_SERVICE_TOKEN", "synthetic")
    monkeypatch.setenv("AI_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("DOCUMENT_SCREENING_MODE", "required")
    monkeypatch.setenv("RELEASE_REVISION", "abcdef1")
    monkeypatch.setattr(main, "scan_document", lambda *_: pytest.fail("Incompatible request reached scanner"))
    headers = {"X-Service-Token": "synthetic", "X-Knowledge-Protocol": "2",
               "X-Quarantine-Contract": json.dumps(main.screening_contract()), "X-Expected-Revision": "abcdef1"}
    if mismatch == "old":
        headers["X-Knowledge-Protocol"] = "1"
    elif mismatch == "no_protocol":
        headers.pop("X-Knowledge-Protocol")
    elif mismatch == "missing":
        headers.pop("X-Quarantine-Contract")
    elif mismatch == "malformed":
        headers["X-Quarantine-Contract"] = "{"
    elif mismatch == "synthetic":
        headers["X-Quarantine-Contract"] = json.dumps({**main.screening_contract(), "mode": "synthetic-local"})
    elif mismatch == "strict-to-synthetic":
        monkeypatch.setenv("DOCUMENT_SCREENING_MODE", "synthetic-local")
    else:
        headers["X-Expected-Revision"] = "abcdef2"
    with TestClient(main.app, headers=headers) as client:
        response = client.post("/quarantine/v2/documents", data={"owner_id": "1", "document_id": "1"},
                               files={"file": ("sample.txt", b"synthetic")})
    assert response.status_code == 409


def test_spreadsheet_detection_fences_exact_index_and_outage_does_not_revoke(monkeypatch, tmp_path):
    monkeypatch.setenv("AI_SERVICE_TOKEN", "synthetic")
    monkeypatch.setenv("AI_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("DOCUMENT_SCREENING_MODE", "required")
    started = int(time.time())
    monkeypatch.setattr(main, "scan_document", lambda _: started)
    selector = {"owner_id": "1", "document_id": "9"}
    content = b"Team,Amount\nFinance,25\n"
    digest = hashlib.sha256(content).hexdigest()
    files = {"file": ("fixture.csv", content)}
    identity = {**selector, "sha256": digest, "version": 1, "generation": 0}
    with TestClient(main.app, headers={"X-Service-Token": "synthetic"}) as client:
        assert client.post("/documents", data=selector, files=files).status_code == 200
        for screening, status in (({}, 404), (None, 200), ({"9": digest + ":1:9"}, 404)):
            assert client.post("/preview", json={**selector, "screening": screening}).status_code == status

        def outage(_):
            raise ScannerUnavailable("Fixture scanner outage")

        monkeypatch.setattr(main, "scan_document", outage)
        data = {"screening_identity": json.dumps(identity)}
        assert client.post("/spreadsheet-analysis", data=data, files=files).status_code == 503
        assert client.post("/preview", json=selector).status_code == 200
        with monkeypatch.context() as future:
            future.setattr(time, "time", lambda: started + 604800)
            assert client.post("/preview", json=selector).status_code == 404

        def infected(_):
            raise malware.MalwareDetected("Fixture detection")

        monkeypatch.setattr(main, "scan_document", infected)
        assert client.post("/screening/revoke", json={**identity, "version": 2}).status_code == 204
        assert client.post("/preview", json=selector).status_code == 200
        with monkeypatch.context() as unavailable:
            def failed_write(*_):
                raise main.IndexUnavailable("Synthetic write failure")
            unavailable.setattr(main, "revoke_screening", failed_write)
            pending = client.post("/spreadsheet-analysis", data=data, files=files)
            assert pending.status_code == 422
            assert pending.headers["X-Screening-Revoked"] == "false"
        detected = client.post("/spreadsheet-analysis", data=data, files=files)
        assert detected.status_code == 422
        assert detected.headers["X-Screening-Revoked"] == "true"
        assert client.post("/preview", json=selector).status_code == 404
        assert client.post("/screening/revoke", json=identity).status_code == 204
        monkeypatch.setattr(main, "scan_document", lambda _: started)
        assert client.post("/documents", data=selector, files=files).status_code == 422


def test_clean_receipt_binds_bytes_version_and_generation_and_legacy_index_is_excluded(monkeypatch, tmp_path):
    monkeypatch.setenv("AI_SERVICE_TOKEN", "synthetic")
    monkeypatch.setenv("AI_DATA_DIR", str(tmp_path))
    data = {"owner_id": "1", "document_id": "9", "version": 2}
    contents = b"Annual leave is 45 days."
    files = {"file": ("synthetic.txt", contents)}
    with TestClient(main.app, headers={"X-Service-Token": "synthetic"}) as client:
        legacy = client.post("/documents", data=data, files=files)
        assert legacy.status_code == 200
        assert "X-Document-Screening" not in legacy.headers
        monkeypatch.setenv("DOCUMENT_SCREENING_MODE", "required")
        assert client.post("/index/status", json={"owner_id": "1", "document_ids": ["9"]}).json() == {"documents": {}}
        assert client.post("/preview", json={"owner_id": "1", "document_id": "9"}).status_code == 404
        monkeypatch.setattr(main, "scan_document", lambda payload: int(time.time()) if payload == contents else None)
        response = client.post("/documents", data={**data, "generation": 1}, files=files)
        assert response.status_code == 200, response.text
        receipt = json.loads(response.headers["X-Document-Screening"])
        assert receipt == {
            "owner": "1", "document_id": "9", "version": 2, "generation": 1,
            "sha256": hashlib.sha256(contents).hexdigest(),
            "policy": malware.SCREENING_POLICY, "scanned_at": receipt["scanned_at"],
            "signature_at": receipt["signature_at"],
        }
        assert client.post("/preview", json={"owner_id": "1", "document_id": "9"}).status_code == 200
        assert client.post("/preview", json={"owner_id": "1", "document_id": "9",
            "screening": {"9": f'{receipt["sha256"]}:2:1'}}).status_code == 200
        assert client.post("/preview", json={"owner_id": "1", "document_id": "9",
            "screening": {"9": f'{receipt["sha256"]}:2:0'}}).status_code == 404
        for version, expected in [(2, True), (1, False)]:
            selection = {"9": f'{receipt["sha256"]}:{version}:1'}
            status = client.post("/index/status", json={"owner_id": "1", "document_ids": ["9"], "screening": selection})
            assert status.status_code == 200
            assert bool(status.json()["documents"]) == expected
            preview = client.post("/preview", json={"owner_id": "1", "document_id": "9", "screening": selection})
            assert preview.status_code == (200 if expected else 404)
        assert client.post("/preview", json={"owner_id": "2", "document_id": "9"}).status_code == 404
        with main.database() as db:
            db.execute("UPDATE indexed_documents SET document_version=3 WHERE owner='1' AND document='9'")
        changed = {"9": f'{receipt["sha256"]}:3:1'}
        assert client.post("/index/status", json={"owner_id": "1", "document_ids": ["9"],
                                                 "screening": changed}).json()["documents"] == {}
        with main.database() as db:
            db.execute("UPDATE indexed_documents SET document_version=2, digest=? WHERE owner=? AND document=?",
                       ("0" * 64, "1", "9"))
        assert client.post("/preview", json={"owner_id": "1", "document_id": "9"}).status_code == 404


@pytest.mark.parametrize(("verdict", "status", "reason"), [
    (b"stream: Synthetic-Signature FOUND\0", 422, "malware_detected"),
    (b"stream: incomplete scan ERROR\0", 503, "scanner_unavailable"),
    (None, 503, "scanner_unavailable"),
])
def test_rejected_stream_never_reaches_parser_embedding_or_index(monkeypatch, tmp_path, verdict, status, reason):
    monkeypatch.setenv("AI_SERVICE_TOKEN", "synthetic")
    monkeypatch.setenv("AI_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("DOCUMENT_SCREENING_MODE", "required")
    monkeypatch.setattr(malware, "signature_snapshot", lambda _host: (1, int(time.time())))
    monkeypatch.setattr(main, "parse_upload", lambda *_: pytest.fail("Rejected file reached parser"))
    monkeypatch.setattr(main, "embed", lambda *_: pytest.fail("Rejected file reached provider processing"))
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen()
        server.settimeout(3)
        monkeypatch.setenv("CLAMD_HOST", "127.0.0.1")
        monkeypatch.setenv("CLAMD_PORT", str(server.getsockname()[1]))
        if verdict is None:
            # Force only the network read to time out. The request still exercises the real scanner adapter.
            connect = socket.create_connection

            class TimeoutOnRead(socket.socket):
                def recv(self, *_):
                    raise TimeoutError()

            def connect_for_test(*args, **kwargs):
                original = connect(*args, **kwargs)
                return TimeoutOnRead(fileno=original.detach())

            monkeypatch.setattr(socket, "create_connection", connect_for_test)

        def serve():
            with server.accept()[0] as connection, connection.makefile("rb") as request:
                assert request.read(10) == b"zINSTREAM\0"
                size = struct.unpack(">I", request.read(4))[0]
                request.read(size + 4)
                if verdict is not None:
                    connection.sendall(verdict)

        worker = Thread(target=serve, daemon=True)
        worker.start()
        with TestClient(main.app, headers={"X-Service-Token": "synthetic"}) as client:
            response = client.post("/documents", data={"owner_id": "1", "document_id": "8"},
                                   files={"file": ("synthetic.txt", b"synthetic")})
            assert response.status_code == status
            assert response.headers["X-Index-Error"] == reason
            assert client.post("/index/status", json={"owner_id": "1", "document_ids": ["8"]}).json() == {"documents": {}}
        worker.join(timeout=3)


def test_readiness_requires_configured_dependencies_without_exposing_them(monkeypatch, tmp_path):
    monkeypatch.setenv("AI_MODE", "local")
    monkeypatch.setenv("AI_SERVICE_TOKEN", "fixture")
    monkeypatch.setenv("AI_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("PARSER_SOCKET", raising=False)
    monkeypatch.delenv("CLAMD_HOST", raising=False)
    identifier = str(uuid4())
    with TestClient(main.app) as client:
        assert client.get("/ready").status_code == 401
        headers = {"X-Service-Token": "fixture", "X-Request-Id": identifier}
        monkeypatch.setenv("REQUIRE_MALWARE_SCAN", "false")
        response = client.get("/ready", headers=headers)
        assert response.json() == {"status": "ready", "quarantine": main.screening_contract()}
        assert response.headers["X-Request-Id"] == identifier
        monkeypatch.setenv("REQUIRE_MALWARE_SCAN", "true")
        unavailable = client.get("/ready", headers=headers)
        assert unavailable.status_code == 503
        assert unavailable.json() == {"detail": "Service unavailable"}


def test_parser_api_accepts_only_bounded_supported_uploads():
    with TestClient(parser_api.app) as client:
        response = client.post("/parse", params={"extension": ".txt"}, content=b"Parking allowance is 70 euros.")
        assert response.json() == {"chunks": [["document", "Parking allowance is 70 euros."]]}
        assert client.post("/parse", params={"extension": ".exe"}, content=b"synthetic").status_code == 422
        assert client.post("/parse", params={"extension": ".txt"}, content=b"x" * (10 * 1024 * 1024 + 1)).status_code == 413


def test_spreadsheet_options_are_validated_and_sent_to_child_via_stdin(monkeypatch, tmp_path):
    worker = tmp_path / "sheet_worker.py"
    worker.write_text(
        "import json, sys\n"
        "assert sys.argv[1:] == ['.csv', '--analytics']\n"
        "assert json.loads(sys.stdin.buffer.readline()) == {'question': 'Total Revenue'}\n"
        "assert sys.stdin.buffer.read() == b'Revenue\\n9\\n'\n"
        "print(json.dumps({'analytics': {'value': 9}}))\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(parser_process, "WORKER", worker)
    with TestClient(parser_api.app) as client:
        url = "/parse?extension=.csv"
        response = client.post(url, headers={"X-Spreadsheet-Options": '{"question":"Total Revenue"}'},
                               content=b"Revenue\n9\n")
        assert response.json() == {"analytics": {"value": 9}}
        for invalid in ("null", "[]", '{"question":0}', '{"extra":"field"}'):
            invalid_response = client.post(url, headers={"X-Spreadsheet-Options": invalid}, content=b"Revenue\n9\n")
            assert invalid_response.status_code == 422
            assert invalid_response.json() == {"detail": "Invalid spreadsheet request"}


def test_configured_private_parser_failure_does_not_fall_back(monkeypatch, tmp_path):
    monkeypatch.setenv("PARSER_SOCKET", str(tmp_path / "missing.sock"))
    with pytest.raises(parser_process.ParserUnavailable, match="Private document parser"):
        parse_upload("sample.txt", b"must not fall back to parsing in the API service")


@pytest.mark.skipif(sys.platform != "linux", reason="Deployment uses a Linux Unix-domain socket")
def test_private_parser_socket_round_trip(monkeypatch, tmp_path):
    sock = tmp_path / "parser.sock"
    monkeypatch.setenv("PARSER_SOCKET", str(sock))
    process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "parser_api:app", "--uds", str(sock), "--no-access-log"],
        cwd=Path(parser_api.__file__).parent,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 8
        while not sock.exists() and process.poll() is None and time.monotonic() < deadline:
            time.sleep(.05)
        assert sock.exists()
        assert parse_upload("sample.txt", b"Private parser fixture.") == [("document", "Private parser fixture.")]
    finally:
        process.terminate()
        process.wait(timeout=10)


@pytest.mark.skipif(not shutil.which("pdftoppm") or not shutil.which("tesseract"),
                    reason="Poppler and Tesseract are required for the real OCR check")
@pytest.mark.parametrize("language", ["eng", "ara"])
def test_real_ocr_recovers_text_from_an_image_only_pdf(monkeypatch, tmp_path, language):
    def put_stream(writer, page, content):
        stream = DecodedStreamObject()
        stream.set_data(content)
        page[NameObject("/Contents")] = writer._add_object(stream)

    # Rasterize a synthetic page and embed only the resulting pixels in the upload.
    document = tmp_path / "original.pdf"
    from reportlab.pdfgen.canvas import Canvas

    canvas = Canvas(str(document), pagesize=(600, 400))
    expected = "Parking allowance 70 euros"
    if language == "ara":
        from arabic_reshaper import reshape
        from bidi.algorithm import get_display
        from spreadsheet_pdf import report_font

        expected = "موقف السيارات"
        canvas.setFont(report_font(), 36)
        canvas.drawRightString(560, 245, get_display(reshape("رسوم موقف السيارات سبعون يورو"), base_dir="R"))
    else:
        canvas.setFont("Helvetica", 26)
        canvas.drawString(40, 245, expected)
    canvas.save()
    image = tmp_path / "page"
    renderer = shutil.which("pdftoppm")
    subprocess.run([renderer, "-gray", "-r", "120", "-singlefile", str(document), str(image)], check=True, timeout=10)
    pgm = image.with_suffix(".pgm").read_bytes()
    header = re.match(rb"P5\n(\d+) (\d+)\n255\n", pgm)
    assert header is not None
    width, height = map(int, header.groups())
    pixels = DecodedStreamObject()
    pixels.set_data(pgm[header.end():])
    pixels.update({
        NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Image"),
        NameObject("/ColorSpace"): NameObject("/DeviceGray"), NameObject("/BitsPerComponent"): NumberObject(8),
        NameObject("/Width"): NumberObject(width), NameObject("/Height"): NumberObject(height),
    })
    raster = PdfWriter()
    page = raster.add_blank_page(width=600, height=400)
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/XObject"): DictionaryObject({NameObject("/Scan"): raster._add_object(pixels)}),
    })
    put_stream(raster, page, b"q 600 0 0 400 0 0 cm /Scan Do Q")
    upload = BytesIO()
    raster.write(upload)
    monkeypatch.setenv("OCR_PDFTOPPM", str(Path(renderer).resolve()))
    monkeypatch.setenv("OCR_TESSERACT", str(Path(shutil.which("tesseract")).resolve()))
    monkeypatch.setenv("OCR_LANGUAGES", language)
    result = parser_process.parse_document("scan.pdf", upload.getvalue())
    assert result[0][0] == "page 1 (OCR)"
    assert expected in result[0][1]


def test_ingest_detection_survives_lost_response_and_missing_index(monkeypatch, tmp_path):
    monkeypatch.setenv("AI_SERVICE_TOKEN", "synthetic")
    monkeypatch.setenv("AI_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("DOCUMENT_SCREENING_MODE", "required")
    files = {"file": ("fixture.txt", b"Synthetic screening fixture.")}
    source = {"owner_id": "1", "document_id": "42", "version": 3, "generation": 1}

    def infected(_):
        raise malware.MalwareDetected("Fixture detection")

    monkeypatch.setattr(main, "scan_document", infected)
    with TestClient(main.app, headers={"X-Service-Token": "synthetic"}) as client:
        assert client.post("/documents", data=source, files=files).status_code == 422
    monkeypatch.setattr(main, "scan_document", lambda _: int(time.time()))
    with TestClient(main.app, headers={"X-Service-Token": "synthetic"}) as client:
        retry = client.post("/documents", data={**source, "generation": 2}, files=files)
        assert retry.status_code == 422
        assert retry.headers["X-Index-Error"] == "malware_detected"
        assert retry.headers["X-Screening-Revoked"] == "true"
        assert client.post("/documents", data={**source, "owner_id": "2"}, files=files).status_code == 200
        assert client.post("/documents", data={**source, "version": 4}, files=files).status_code == 200
        assert client.post("/documents", data={**source, "generation": 3},
                           files={"file": ("fixture.txt", b"Different original.")}).status_code == 200


def test_readiness_requires_current_scanner_signatures(monkeypatch):
    monkeypatch.setenv("CLAMD_HOST", "synthetic")
    monkeypatch.setattr(malware, "scanner_responding", lambda _: True)
    for offset, expected in [(-86401, False), (60, False), (0, True)]:
        monkeypatch.setattr(malware, "signature_snapshot", lambda _: (42, int(time.time()) + offset))
        assert malware.scanner_ready() is expected
    monkeypatch.setattr(malware, "scanner_responding", lambda _: False)
    assert not malware.scanner_ready()


def test_upgrade_keeps_an_earlier_inline_revocation(monkeypatch, tmp_path):
    import sqlite3

    monkeypatch.setenv("AI_DATA_DIR", str(tmp_path))
    digest = hashlib.sha256(b"Synthetic archived original").hexdigest()
    with sqlite3.connect(tmp_path / "knowledge.sqlite") as legacy:
        legacy.execute("""CREATE TABLE indexed_documents (owner TEXT, document TEXT, digest TEXT,
                        signature TEXT, chunks INTEGER, PRIMARY KEY(owner,document))""")
        legacy.execute("INSERT INTO indexed_documents VALUES ('1','2',?,'revoked:4:2',1)", (digest,))
    with main.database() as db:
        with pytest.raises(main.HTTPException, match="screening was revoked"):
            main.require_unrevoked(db, ("1", "2"), digest, 4)
        main.require_unrevoked(db, ("1", "2"), digest, 5)
