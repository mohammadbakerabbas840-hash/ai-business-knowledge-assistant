from io import BytesIO
from pathlib import Path
from uuid import uuid4
import re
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


@pytest.mark.parametrize(("verdict", "failure"), [
    (b"stream: OK\0", None),
    (b"stream: Synthetic-Signature FOUND\0", DocumentError),
    (b"stream: size limit ERROR\0", ScannerUnavailable),
    (b"stream: OK", ScannerUnavailable),
])
def test_scanner_requires_complete_clean_verdict(monkeypatch, verdict, failure):
    source = b"synthetic test content"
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
        assert response.json() == {"status": "ready"}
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
