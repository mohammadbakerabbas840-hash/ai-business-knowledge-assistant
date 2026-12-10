import os
import json
from pathlib import Path
import sys

import httpx

from documents import DocumentError
from parser_process import ParserUnavailable, analyze_document, parse_document
from retrieval import setting


def parser_ready() -> bool:
    socket = os.getenv("PARSER_SOCKET")
    if not socket:
        return True
    if sys.platform == "win32":
        return False
    try:
        with httpx.Client(transport=httpx.HTTPTransport(uds=socket), timeout=1, trust_env=False) as client:
            return client.get("http://parser/health").is_success
    except httpx.HTTPError:
        return False


def parse_upload(filename: str, data: bytes, analytics: dict | None = None):
    socket = os.getenv("PARSER_SOCKET")
    if not socket:
        if analytics is not None:
            return analyze_document(filename, data, analytics)
        return parse_document(filename, data)
    if sys.platform == "win32":
        raise ParserUnavailable("Private document parser sockets require the Linux deployment.")
    extension = Path(filename).suffix.lower()
    deadline = setting("PARSER_TIMEOUT_SECONDS", 35, 1, 120)
    try:
        with httpx.Client(transport=httpx.HTTPTransport(uds=socket),
                          timeout=httpx.Timeout(deadline + 5, connect=3), trust_env=False) as client:
            headers = {"X-Spreadsheet-Options": json.dumps(analytics)} if analytics is not None else {}
            response = client.post("http://parser/parse", params={"extension": extension}, content=data, headers=headers)
            if response.status_code in {413, 422}:
                detail = response.json().get("detail")
                raise DocumentError(detail if isinstance(detail, str) and len(detail) <= 250 else "Document parsing failed.")
            response.raise_for_status()
            if analytics is not None:
                return response.json()["analytics"]
            chunks = response.json()["chunks"]
            if not isinstance(chunks, list) or len(chunks) > 500:
                raise ValueError()
            if any(not isinstance(chunk, list) or len(chunk) != 2 or
                   not all(isinstance(item, str) for item in chunk) for chunk in chunks):
                raise ValueError()
            return [(location, text) for location, text in chunks]
    except DocumentError:
        raise
    except (httpx.HTTPError, TypeError, AttributeError, KeyError, ValueError) as exc:
        raise ParserUnavailable("Private document parser is unavailable.") from exc
