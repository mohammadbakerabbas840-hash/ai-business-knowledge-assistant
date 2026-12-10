"""Render authorized report text as DOCX data without invoking a model."""
from io import BytesIO
import re

from docx import Document
from pydantic import BaseModel, ConfigDict, Field


class ReportSource(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: int = Field(ge=1, le=20)
    name: str = Field(max_length=255)
    location: str = Field(min_length=1, max_length=255)
    excerpt: str = Field(min_length=1, max_length=4096)


class ReportExport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=120)
    body: str = Field(min_length=1, max_length=16000)
    edited: bool
    sources: list[ReportSource] = Field(min_length=1, max_length=20)


def render_report(report: ReportExport) -> bytes:
    def clean(value: str) -> str:
        return re.sub(r"[^\x09\x0A\x0D\x20-\uD7FF\uE000-\uFFFD\U00010000-\U0010FFFF]", "\uFFFD", value)

    document = Document()
    document.add_heading(clean(report.title), level=0)
    if report.edited:
        document.add_paragraph("User-edited draft. Verify edited statements against the cited sources.")
    for line in report.body.splitlines():
        if line.strip():
            document.add_paragraph(clean(line))
    document.add_heading("Sources", level=1)
    for source in report.sources:
        name = source.name.strip() or "Original filename unavailable"
        document.add_paragraph(clean(f"[{source.id}] {name} — {source.location}"))
        document.add_paragraph(clean(source.excerpt))
    stream = BytesIO()
    document.save(stream)
    return stream.getvalue()
