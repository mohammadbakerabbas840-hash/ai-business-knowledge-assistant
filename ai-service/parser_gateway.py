import os
import json
from pathlib import Path
import sys

import httpx
from httpx import Client

from documents import DocumentError
from parser_limits import MAX_HEALTH, decode_error, decode_object, decode_result
from parser_socket import HEALTH, PARSE_PATH, ParserTransport
from parser_process import ParserUnavailable, admitting, analyze_document, parse_document
from retrieval import setting
from malware import screening_required


def _fallback_allowed() -> bool:
    # Only the explicit, unscanned local fixture profile may share the API process boundary.
    return (not screening_required() and os.getenv("AI_MODE") == "local"
            and os.getenv("REQUIRE_MALWARE_SCAN", "").lower() in {"", "false", "0", "no", "off"}
            and os.getenv("AI_PROVIDER_QUALIFICATION_ONLY", "") in {"", "false", "0"}
            and not os.getenv("RENDER_GIT_COMMIT") and not os.getenv("CLAMD_HOST"))


def _socket_client(path: str) -> Client:
    if sys.platform != "linux" or not Path(path).is_absolute():
        raise ParserUnavailable("Private document parser requires an absolute Linux socket path.")
    return Client(transport=ParserTransport(path), timeout=1, trust_env=False,
                  follow_redirects=False, base_url="http://parser")


def _check_parser(client: Client) -> None:
    response = client.get("/health")
    if response.status_code != 200 or decode_object(response.content, MAX_HEALTH, 1, 16) != HEALTH:
        raise ParserUnavailable("Incompatible private parser.")


def parser_ready() -> bool:
    socket = os.getenv("PARSER_SOCKET")
    if not socket:
        return _fallback_allowed() and admitting()
    try:
        with _socket_client(socket) as client:
            _check_parser(client)
            return True
    except (ParserUnavailable, httpx.HTTPError, OSError, ValueError):
        return False


def parse_upload(filename: str, data: bytes, analytics: dict | None = None):
    socket = os.getenv("PARSER_SOCKET")
    if not socket:
        if not _fallback_allowed():
            raise ParserUnavailable("The private document parser is required.")
        if analytics is not None:
            return analyze_document(filename, data, analytics)
        return parse_document(filename, data)
    extension = Path(filename).suffix.lower()
    deadline = setting("PARSER_TIMEOUT_SECONDS", 35, 1, 120)
    try:
        with _socket_client(socket) as client:
            _check_parser(client)
            headers = {"X-Spreadsheet-Options": json.dumps(analytics)} if analytics is not None else {}
            response = client.post(PARSE_PATH, params={"extension": extension}, content=data,
                                   headers=headers, timeout=httpx.Timeout(deadline + 5, connect=3))
            if response.status_code != 200:
                detail = decode_error(response.content)
                if response.status_code in {413, 422}:
                    raise DocumentError(detail)
                raise ParserUnavailable("Private document parser is unavailable.")
            result = decode_result(response.content, analytics is not None, analytics)
            if analytics is not None:
                return result["analytics"]
            return [(location, text) for location, text in result["chunks"]]
    except DocumentError:
        raise
    except (httpx.HTTPError, OSError, TypeError, AttributeError, KeyError, ValueError) as exc:
        raise ParserUnavailable("Private document parser is unavailable.") from exc
