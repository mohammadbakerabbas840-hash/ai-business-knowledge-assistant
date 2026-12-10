"""Run document parsing with bounded execution and a minimal child environment."""
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import BoundedSemaphore

from documents import DocumentError
from retrieval import setting

WORKER = Path(__file__).with_name("parser_worker.py")
SLOTS = BoundedSemaphore(2)
FORWARDED_SETTINGS = (
    "SystemRoot", "WINDIR", "TEMP", "TMP", "TMPDIR", "RAG_CHUNK_CHARS", "RAG_OVERLAP_CHARS",
    "OCR_TESSERACT", "OCR_PDFTOPPM", "OCR_LANGUAGES", "TESSDATA_PREFIX",
)


class ParserUnavailable(RuntimeError):
    pass


def parse_document(filename: str, content: bytes) -> list[tuple[str, str]]:
    return [(location, text) for location, text in run_worker(filename, content, [])["chunks"]]


def analyze_document(filename: str, content: bytes, options: dict) -> dict:
    encoded = json.dumps(options, ensure_ascii=False).encode("utf-8")
    if len(encoded) > 2500:
        raise DocumentError("Invalid spreadsheet request.")
    return run_worker(filename, encoded + b"\n" + content, ["--analytics"])["analytics"]


def run_worker(filename: str, content: bytes, arguments: list[str]) -> dict:
    if not SLOTS.acquire(timeout=2):
        raise ParserUnavailable("Document parsing is busy. Retry shortly.")
    try:
        environment = {key: os.environ[key] for key in FORWARDED_SETTINGS if key in os.environ}
        try:
            result = subprocess.run(
                [sys.executable, "-E", "-s", str(WORKER), Path(filename).suffix.lower(), *arguments],
                input=content,
                capture_output=True,
                timeout=setting("PARSER_TIMEOUT_SECONDS", 35, 1, 120),
                cwd=WORKER.parent,
                env=environment,
                check=False,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
        except subprocess.TimeoutExpired as exc:
            raise DocumentError("Document parsing exceeded the time limit.") from exc
        except OSError as exc:
            raise ParserUnavailable("Document parser is unavailable.") from exc
        if result.returncode != 0:
            raise DocumentError("Document parsing could not complete within the process limits.")
        try:
            payload = json.loads(result.stdout)
        except (UnicodeError, ValueError) as exc:
            raise ParserUnavailable("Invalid document parser response.") from exc
        if "error" in payload:
            raise DocumentError(payload["error"])
        return payload
    finally:
        SLOTS.release()
