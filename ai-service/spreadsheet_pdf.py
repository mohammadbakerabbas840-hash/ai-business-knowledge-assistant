"""Render a private report from the deterministic spreadsheet result."""
from datetime import UTC, datetime
from decimal import Decimal
from html import escape
from parser_limits import ExportBuffer
from itertools import groupby
import os
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.utils import simpleSplit
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle

from documents import DocumentError

ARABIC = {
    "Spreadsheet analytics report": "تقرير تحليل جدول البيانات", "Generated at (UTC)": "وقت إنشاء التقرير (UTC)",
    "Workspace": "مساحة العمل", "Personal workspace": "مساحة العمل الشخصية", "Authorized source": "المصدر المصرّح به",
    "Sheet(s)": "أوراق العمل", "Question and applied filters": "السؤال وعوامل التصفية المطبّقة",
    "Key metrics": "المؤشرات الرئيسية", "result groups": "مجموعات النتائج", "excluded rows": "الصفوف المستبعدة",
    "preview-sheet rows": "صفوف ورقة المعاينة", "duplicates on the preview sheet": "الصفوف المكررة في ورقة المعاينة",
    "Calculation methodology": "منهجية الحساب", "Currency": "العملة", "Calculated value": "القيمة المحسوبة",
    "Result chart": "مخطط النتائج", "Group": "المجموعة", "Source sheet": "ورقة المصدر", "Source rows": "صفوف المصدر",
    "Results and source rows": "النتائج وصفوف المصدر", "Unavailable": "غير متاح",
    "No rows matched the calculation.": "لا توجد صفوف تطابق شروط الحساب.", "Page": "صفحة",
    "Blank required values and unsupported formulas are excluded.": "استُبعدت الخانات المطلوبة الفارغة والصيغ غير المدعومة.",
    "total": "المجموع", "count": "العدد", "average": "المتوسط", "minimum": "القيمة الصغرى", "maximum": "القيمة الكبرى",
    "weighted average": "المتوسط المرجّح", "gross profit": "إجمالي الربح", "net profit": "صافي الربح",
    "gross margin": "هامش إجمالي الربح", "net margin": "هامش صافي الربح", "running total": "المجموع التراكمي",
    "cumulative growth": "النمو التراكمي", "standard deviation": "الانحراف المعياري", "median": "الوسيط",
    "All rows": "جميع الصفوف",
}

ARABIC_METHODS = {
    "weighted average": "مجموع حاصل ضرب كل قيمة في وزنها مقسومًا على مجموع الأوزان.",
    "gross profit": "إجمالي الإيرادات مطروحًا منه التكاليف المباشرة المحددة.",
    "net profit": "إجمالي الإيرادات مطروحًا منه إجمالي المصروفات المحددة.",
    "gross margin": "إجمالي الربح مقسومًا على الإيرادات الموجبة، مضروبًا في مئة.",
    "net margin": "صافي الربح مقسومًا على الإيرادات الموجبة، مضروبًا في مئة.",
    "running total": "المجموع التراكمي بالترتيب الزمني.",
    "cumulative growth": "نسبة التغيّر مقارنةً بأول مجموع تراكمي. لا تُحسب النسبة إذا كان المجموع الأول غير موجب.",
    "standard deviation": "الانحراف المعياري السكاني للقيم المختارة.",
    "median": "القيمة الوسطى أو متوسط القيمتين الوسطيتين.",
}
ARABIC_DIGITS = str.maketrans("0123456789.", "٠١٢٣٤٥٦٧٨٩٫")


def report_font():
    candidates = [Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")]
    if os.name == "nt" and os.getenv("WINDIR"):
        candidates.append(Path(os.environ["WINDIR"]) / "Fonts" / "arial.ttf")
    for path in candidates:
        if path.is_file():
            pdfmetrics.registerFont(TTFont("ReportBody", str(path)))
            return "ReportBody"
    raise DocumentError("The PDF report font is unavailable.")


def row_references(rows):
    spans = []
    for _, run in groupby(enumerate(sorted(set(rows))), lambda pair: pair[1] - pair[0]):
        numbers = [number for _, number in run]
        spans.append(str(numbers[0]) if len(numbers) == 1 else f"{numbers[0]}–{numbers[-1]}")
    return ", ".join(spans)


def build_pdf(result, source, workspace, question, *, locale="en"):
    arabic = locale == "ar"
    if arabic:
        from arabic_reshaper import reshape
        from bidi.algorithm import get_display

    def label(key):
        return ARABIC.get(key, key) if arabic else key

    def numeric(value):
        return str(value).translate(ARABIC_DIGITS) if arabic else str(value)

    def visual(value):
        return get_display(reshape(value), base_dir="R") if arabic else value

    font = report_font()
    ink, accent = colors.HexColor("#183a32"), colors.HexColor("#146451")
    section = ParagraphStyle("section", fontName=font, fontSize=13, leading=18, textColor=ink, spaceAfter=6)
    body = ParagraphStyle("body", fontName=font, fontSize=9, leading=13, textColor=ink)
    header = ParagraphStyle("header", parent=body, textColor=colors.white)
    title = ParagraphStyle("title", parent=section, fontSize=21, leading=27)
    if arabic:
        for style in (section, body, header, title):
            style.alignment = TA_RIGHT

    def text(value, style=body, width=500):
        safe = "".join(character for character in str(value) if character.isprintable())
        if arabic:
            lines = simpleSplit(safe, font, style.fontSize, width)
            return Paragraph("<br/>".join(escape(visual(line)) for line in lines), style)
        return Paragraph(escape(safe), style)

    def field(key, value):
        return text(label(key) + ": " + str(value))

    report = result["analysis"]
    items = report["results"]
    sheets = ", ".join(report.get("compared_sheets", [result["sheet"]]))
    output = ExportBuffer()
    doc = SimpleDocTemplate(output, title="Spreadsheet analytics report", leftMargin=43, rightMargin=43, topMargin=42, bottomMargin=48)
    doc.title = label("Spreadsheet analytics report")
    method = ARABIC_METHODS.get(report["operation"], "أُجري الحساب على صفوف المصدر المبينة أدناه.") if arabic else report["methodology"]
    generated = datetime.now(UTC)
    timestamp = numeric(generated.strftime("%d/%m/%Y %H:%M:%S")) if arabic else generated.isoformat(timespec="seconds")
    story = [text(doc.title, title),
             field("Generated at (UTC)", timestamp),
             field("Workspace", label(workspace) if workspace == "Personal workspace" else workspace),
             field("Authorized source", source), field("Sheet(s)", sheets),
             Spacer(1, 10), text(label("Question and applied filters"), section), text(question), Spacer(1, 10),
             text(label("Key metrics"), section),
             field("result groups", numeric(len(items))), field("excluded rows", numeric(report["excluded_rows"])),
             field("preview-sheet rows", numeric(result["row_count"])), field("duplicates on the preview sheet", numeric(result["duplicates"])),
             Spacer(1, 10), text(label("Calculation methodology"), section), text(label(report["operation"])),
             text(method),
             text(label("Blank required values and unsupported formulas are excluded.")),
             ]
    if report.get("currency"):
        story.append(field("Currency", report["currency"]))
    if len(items) == 1:
        story.append(field("Calculated value", numeric(items[0]["value"]) if items[0]["value"] is not None else label("Unavailable")))
    values = [(item["label"], Decimal(item["value"])) for item in items if item["value"] is not None]
    if 2 <= len(values) <= 12 and (largest := max(abs(value) for _, value in values)):
        from reportlab.graphics.shapes import Drawing, Line, Rect, String

        chart = Drawing(490, len(values) * 16 + 10)
        chart.add(Line(284, 0, 284, len(values) * 16 + 6, strokeColor=ink))
        for index, (group_label, value) in enumerate(values):
            y = (len(values) - index - 1) * 16 + 4
            scaled = float(value / largest) * 160
            chart.add(String(0, y + 1, visual(numeric(index + 1) + " " + group_label[:22]), fontName=font, fontSize=8))
            chart.add(Rect(284 + min(0, scaled), y, abs(scaled), 10, fillColor=accent, strokeColor=None))
        story.extend([Spacer(1, 8), text(label("Result chart"), section), chart])
    widths = [158, 99, 87, 158]
    rows = [[text(label(heading), header, width - 12) for heading, width in
             zip(("Group", "Calculated value", "Source sheet", "Source rows"), widths, strict=True)]]
    rows.extend([text(label(item["label"]) if item["label"] == "All rows" else item["label"], width=146),
                 text(numeric(item["value"]) if item["value"] is not None else label("Unavailable"), width=87),
                 text(item.get("source_sheet", result["sheet"]), width=75),
                 text(numeric(row_references(item["rows"])), width=146)] for item in items)
    story.extend([Spacer(1, 10), text(label("Results and source rows"), section)])
    if items:
        table = LongTable([row[::-1] for row in rows] if arabic else rows,
                          colWidths=widths[::-1] if arabic else widths, repeatRows=1, splitInRow=1)
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), accent), ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#eef5f1")]),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5), ("TOPPADDING", (0, 0), (-1, -1), 5),
        ]))
        story.append(table)
    else:
        story.append(text(label("No rows matched the calculation.")))

    def page_number(canvas, document):
        canvas.setFont(font, 9)
        canvas.setFillColor(ink)
        page = visual(label("Page") + " " + numeric(document.page))
        if arabic:
            canvas.drawString(43, 29, page)
        else:
            canvas.drawRightString(document.pagesize[0] - 43, 29, page)

    doc.build(story, onFirstPage=page_number, onLaterPages=page_number)
    return output.getvalue()
