"""Private parser endpoint exposed only on the shared Unix socket."""
import json

from fastapi import FastAPI, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from documents import DocumentError
from parser_process import ParserUnavailable, analyze_document, parse_document

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/parse")
async def parse(request: Request, extension: str):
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
    content = bytearray()
    async for block in request.stream():
        if len(content) + len(block) > 10 * 1024 * 1024:
            raise HTTPException(413, "Maximum document size is 10 MB")
        content.extend(block)
    try:
        if options is not None:
            return {"analytics": await run_in_threadpool(analyze_document, "upload" + extension, bytes(content), options)}
        chunks = await run_in_threadpool(parse_document, "upload" + extension, bytes(content))
    except DocumentError as exc:
        raise HTTPException(422, str(exc)) from exc
    except ParserUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    return {"chunks": chunks}
