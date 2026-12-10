import csv
import io
import re
from pathlib import Path
import posixpath
from zipfile import ZipFile

from docx import Document
from defusedxml import ElementTree
from docx.table import Table
from docx.text.paragraph import Paragraph
from openpyxl import load_workbook
from pypdf import PdfReader

from ocr import OcrError, read_pages
from retrieval import setting

MAX_TEXT = 600_000
MAX_PAGES = 500


class DocumentError(ValueError):
    pass


def validate_archive(data: bytes) -> None:
    with ZipFile(io.BytesIO(data)) as archive:
        entries = archive.infolist()
        if len(entries) > 2048 or sum(entry.file_size for entry in entries) > 40 * 1024 * 1024:
            raise DocumentError("Document archive exceeds the expansion limit")
        if any(entry.flag_bits & 1 for entry in entries):
            raise DocumentError("Encrypted document archives are unsupported")


def spreadsheet(data: bytes) -> list[tuple[str, str]]:
    validate_archive(data)
    workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True, keep_links=False)
    sections = []
    size = 0
    try:
        if len(workbook.worksheets) > 20:
            raise DocumentError("Spreadsheet exceeds the 20 sheet limit")
        for sheet in workbook.worksheets:
            # Recompute the used range from the worksheet rather than trusting the declared dimensions.
            sheet.reset_dimensions()
            headers = []
            for row_number, row in enumerate(sheet.iter_rows(values_only=True), 1):
                if row_number > 1000 or len(row) > 100:
                    raise DocumentError("Spreadsheet exceeds the row or column limit")
                if row_number == 1:
                    headers = [str(value) if value is not None else f"column {index}" for index, value in enumerate(row, 1)]
                    continue
                record = " | ".join(
                    f"{headers[i] if i < len(headers) else f'column {i + 1}'}: {value}"
                    for i, value in enumerate(row) if value is not None
                )
                if record:
                    size += len(record)
                    if size > MAX_TEXT:
                        raise DocumentError("Document exceeds the extracted text limit")
                    sections.append((f"{sheet.title}, row {row_number}", record))
    finally:
        workbook.close()
    return sections


def slides(data: bytes) -> list[tuple[str, str]]:
    validate_archive(data)
    namespaces = {
        "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
        "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
        "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    }
    sections = []
    size = 0
    with ZipFile(io.BytesIO(data)) as archive:
        presentation = ElementTree.fromstring(archive.read("ppt/presentation.xml"))
        relationships = ElementTree.fromstring(archive.read("ppt/_rels/presentation.xml.rels"))
        targets = {item.attrib["Id"]: item.attrib["Target"] for item in relationships
                   if item.get("TargetMode") != "External" and item.get("Type", "").endswith("/slide")}
        order = presentation.findall("./p:sldIdLst/p:sldId", namespaces)
        if len(order) > MAX_PAGES:
            raise DocumentError("Presentation exceeds the 500 slide limit")

        def text(node):
            return "".join(item.text or "" for item in node.findall(".//a:t", namespaces)).strip()

        for number, slide in enumerate(order, 1):
            target = targets[slide.attrib[f"{{{namespaces['r']}}}id"]]
            path = posixpath.normpath(target.lstrip("/") if target.startswith("/") else posixpath.join("ppt", target))
            if not re.fullmatch(r"ppt/slides/[^/]+\.xml", path):
                raise DocumentError("Unsupported slide reference")
            root = ElementTree.fromstring(archive.read(path))
            blocks = []
            tree = root.find(".//p:spTree", namespaces)
            for shape in tree if tree is not None else ():
                table = shape.find(".//a:tbl", namespaces)
                if table is not None:
                    blocks.append("\n".join(" | ".join(text(cell) for cell in row.findall("./a:tc", namespaces))
                                            for row in table.findall("./a:tr", namespaces)))
                else:
                    blocks.extend(text(paragraph) for paragraph in shape.findall(".//a:p", namespaces))
            content = "\n\n".join(block for block in blocks if block.strip())
            size += len(content)
            if size > MAX_TEXT:
                raise DocumentError("Document exceeds the extracted text limit")
            sections.append((f"slide {number}", content))
    return sections


def markdown(text: str) -> list[tuple[str, str]]:
    sections = []
    title = "document"
    blocks = []
    fence = None
    for line in text.splitlines():
        marker = re.match(r"^\s{0,3}(`{3,}|~{3,})", line)
        if marker:
            candidate = marker.group(1)
            if fence is None:
                fence = candidate
            elif candidate[0] == fence[0] and len(candidate) >= len(fence) and not line.strip().strip(candidate[0]).strip():
                fence = None
        heading = re.match(r"^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$", line) if fence is None else None
        if heading:
            if blocks:
                sections.append((title, "\n".join(blocks)))
            title = heading.group(1)[:180]
            blocks = []
        blocks.append(line)
    if blocks:
        sections.append((title, "\n".join(blocks)))
    return sections


def extract(name: str, data: bytes) -> list[tuple[str, str]]:
    extension = Path(name).suffix.lower()
    try:
        if extension == ".pdf":
            pdf = PdfReader(io.BytesIO(data))
            if pdf.is_encrypted or len(pdf.pages) > MAX_PAGES:
                raise DocumentError("Encrypted PDFs and PDFs over 500 pages are unsupported")
            sections = []
            size = 0
            for i, page in enumerate(pdf.pages, 1):
                content = page.extract_text() or ""
                size += len(content)
                if size > MAX_TEXT:
                    raise DocumentError("Document exceeds the extracted text limit")
                sections.append((f"page {i}", content))
            missing = [number for number, (_, content) in enumerate(sections, 1) if not content.strip()]
            recognized = read_pages(data, missing)
            if size + sum(len(text) for text in recognized.values()) > MAX_TEXT:
                raise DocumentError("Document exceeds the extracted text limit")
            for number, text in recognized.items():
                if text:
                    sections[number - 1] = (f"page {number} (OCR)", text)
            if not any(text.strip() for _, text in sections):
                raise DocumentError("PDF has no readable text layer. Apply OCR and upload it again.")
            return sections
        if extension == ".docx":
            validate_archive(data)
            document = Document(io.BytesIO(data))
            sections = []
            heading = "document"
            blocks = []
            for block in document.iter_inner_content():
                if isinstance(block, Paragraph):
                    if block.style and block.style.name.startswith("Heading") and block.text.strip():
                        if blocks:
                            sections.append((heading, "\n\n".join(blocks)))
                        heading = block.text.strip()[:180]
                        blocks = [block.text]
                    elif block.text.strip():
                        blocks.append(block.text)
                elif isinstance(block, Table):
                    blocks.append("\n".join(" | ".join(cell.text for cell in row.cells) for row in block.rows))
            if blocks:
                sections.append((heading, "\n\n".join(blocks)))
            return sections
        if extension == ".csv":
            rows = csv.reader(io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
            headers = next(rows, [])
            if not headers:
                return []
            sections = []
            size = 0
            for row in rows:
                if len(row) != len(headers):
                    raise DocumentError("CSV rows must have the same number of fields as the header")
                record = " | ".join(f"{key}: {value}" for key, value in zip(headers, row, strict=True))
                size += len(record)
                if size > MAX_TEXT:
                    raise DocumentError("Document exceeds the extracted text limit")
                sections.append((f"row {rows.line_num}", record))
            return sections
        if extension == ".xlsx":
            return spreadsheet(data)
        if extension == ".pptx":
            return slides(data)
        if extension in {".txt", ".md", ".markdown"}:
            text = data.decode("utf-8-sig")
            if "\x00" in text:
                raise DocumentError("Text documents must contain UTF-8 text")
            return markdown(text) if extension != ".txt" else [("document", text)]
    except DocumentError:
        raise
    except OcrError as exc:
        raise DocumentError(str(exc)) from exc
    except Exception as exc:
        raise DocumentError("Cannot read the document. Check its format and encoding.") from exc
    raise DocumentError("Unsupported document format")


def chunk(sections: list[tuple[str, str]], *, strategy: str | None = None) -> list[tuple[str, str]]:
    if sum(len(text) for _, text in sections) > MAX_TEXT:
        raise DocumentError("Document exceeds the extracted text limit")
    size = setting("RAG_CHUNK_CHARS", 1200, 200, 4000)
    overlap = setting("RAG_OVERLAP_CHARS", 150, 0, size // 2)
    if strategy is None:
        strategy = "structure"
    if strategy not in {"fixed", "structure"}:
        raise ValueError("Unsupported chunking strategy")
    result = []
    for location, text in sections:
        text = text.strip()
        start = 0
        while start < len(text):
            end = min(start + size, len(text))
            if strategy == "structure" and end < len(text):
                floor = start + size // 2
                boundary = next((cut for pattern in (r"\n\n+", r"\n", r"(?<=[.!?؟])\s+", r"\s+")
                                 if (cut := max((match.end() + floor for match in re.finditer(pattern, text[floor:end])), default=0))), 0)
                end = boundary or end
            content = text[start:end].strip()
            if content:
                result.append((location, content))
                if len(result) > 500:
                    raise DocumentError("Document exceeds the 500 chunk limit")
            if end == len(text):
                break
            next_start = end - overlap
            if overlap and strategy == "structure":
                boundary = re.search(r"\s+", text[next_start:end])
                next_start = next_start + boundary.end() if boundary else end
            start = next_start
    return result
