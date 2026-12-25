"""Private parser endpoint exposed only on the shared Unix socket."""
import asyncio
import json

from fastapi import FastAPI, HTTPException, Request
from starlette.requests import ClientDisconnect
from parser_invocation import run_connected
from parser_limits import MAX_RESPONSE
from starlette.responses import JSONResponse
from parser_socket import HEALTH, PARSE_PATH

from documents import DocumentError
from parser_process import ParserUnavailable, admitting, analyze_document, parse_document

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


def require_available():
    if not admitting():
        raise HTTPException(503, "Private parser unavailable")


@app.get("/health")
async def health():
    require_available()
    return HEALTH


@app.post(PARSE_PATH)
async def parse(request: Request, extension: str):
    require_available()
    if extension not in {".pdf", ".docx", ".txt", ".csv", ".xlsx", ".pptx", ".md", ".markdown"}:
        raise HTTPException(422, "Unsupported document format")
    analytics = request.headers.get("X-Spreadsheet-Options")
    options = None
    if analytics is not None:
        if extension not in {".csv", ".xlsx"} or len(analytics) > 8000:
            raise HTTPException(422, "Invalid spreadsheet request")
        try:
            options = json.loads(analytics)
        except json.JSONDecodeError:
            raise HTTPException(422, "Invalid spreadsheet request") from None
        if (not isinstance(options, dict) or options.keys() - {"sheet", "question", "source", "export", "workspace", "locale"}
            or options.get("export") not in (None, "xlsx", "pdf")
            or options.get("locale") not in (None, "en", "ar")
            or any(not isinstance(value, str) or len(value) > limit
                   for name, limit in (("sheet", 100), ("question", 160), ("source", 255), ("workspace", 100))
                   if (value := options.get(name)) is not None)):
            raise HTTPException(422, "Invalid spreadsheet request")
    maximum = 10 * 1024**2
    length = request.headers.get("content-length")
    if length is not None and (len(length) > 10 or not length.isdecimal() or int(length) > maximum):
        raise HTTPException(413, "Maximum document size is 10 MB", headers={"Connection": "close"})
    content = bytearray()
    try:
        try:
            async with asyncio.timeout(3):
                async for block in request.stream():
                    require_available()
                    if len(content) + len(block) > maximum:
                        raise HTTPException(413, "Maximum document size is 10 MB", headers={"Connection": "close"})
                    content.extend(block)
        except TimeoutError:
            raise HTTPException(408, "Document transfer timed out", headers={"Connection": "close"}) from None
        if options is not None:
            result = {"analytics": await run_connected(request, analyze_document, "upload" + extension, bytes(content), options)}
        else:
            result = {"chunks": await run_connected(request, parse_document, "upload" + extension, bytes(content))}
        response = JSONResponse(result)
        if len(response.body) > MAX_RESPONSE:
            raise DocumentError("Parser output exceeds the size limit.")
        return response
    except DocumentError as exc:
        raise HTTPException(422, str(exc)) from exc
    except (ClientDisconnect, ParserUnavailable) as exc:
        raise HTTPException(503, str(exc)) from exc
