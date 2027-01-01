"""Bounded, deterministic analytics for private spreadsheet uploads."""
from base64 import b64encode
import csv
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal, localcontext
import io
import json
import operator
import re
from statistics import median
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from openpyxl import Workbook, load_workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.chart import BarChart, Reference
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils.exceptions import InvalidFileException

from documents import DocumentError, validate_archive
from parser_limits import ExportBuffer


NUMBER = re.compile(r"[+-]?(?:\d{1,16}|\d{1,3}(?:,\d{3}){1,4})(?:\.\d{1,8})?")
METHODS = {
    "weighted average": "Sum of value × weight divided by the sum of the weights.",
    "gross profit": "Total revenue less the selected direct cost column.",
    "net profit": "Total revenue less the selected total expenses column.",
    "gross margin": "Gross profit divided by positive total revenue, expressed as a percentage.",
    "net margin": "Net profit divided by positive total revenue, expressed as a percentage.",
    "running total": "Chronological cumulative sum.",
    "cumulative growth": "Percentage change relative to the first cumulative total. A nonpositive first total has no growth baseline.",
    "standard deviation": "Population standard deviation of the selected numerical values.",
    "median": "Middle numerical value, or the mean of the two middle values.",
}


def analyze(extension, payload, options):
    if extension == ".csv":
        try:
            reader = csv.reader(io.StringIO(payload.decode("utf-8-sig"), newline=""), strict=True)
            return summarize({"CSV": reader}, options)
        except (UnicodeError, csv.Error) as error:
            raise DocumentError("Invalid CSV data.") from error
    workbook = None
    try:
        validate_archive(payload)
        workbook = load_workbook(io.BytesIO(payload), read_only=True, data_only=False, keep_links=False)
        worksheets = {}
        for sheet in workbook.worksheets:
            sheet.reset_dimensions()
            worksheets[sheet.title] = iter(
                tuple(None if cell.data_type in {"f", "e"} else cell.value for cell in row)
                for row in sheet.iter_rows()
            )
        return summarize(worksheets, options)
    except (BadZipFile, KeyError, InvalidFileException, ParseError) as error:
        raise DocumentError("Invalid XLSX workbook.") from error
    finally:
        if workbook is not None:
            workbook.close()


def value(cell):
    if cell is None:
        return None
    if isinstance(cell, (date, datetime)):
        return cell.isoformat()
    text = str(cell).strip()
    if len(text) > 1000:
        raise DocumentError("Spreadsheet cell exceeds 1,000 characters.")
    return text or None


def numeric(text):
    if text is not None and NUMBER.fullmatch(text):
        return Decimal(text.replace(",", ""))
    return None


def date_value(text):
    try:
        return datetime.fromisoformat(text).date() if text and len(text) >= 10 else None
    except ValueError:
        return None


def summarize(sheets, options):
    if not 1 <= len(sheets) <= 20:
        raise DocumentError("Choose a workbook with one to twenty sheets.")
    question = options.get("question")
    if question and question.strip().casefold().startswith("compare sheets "):
        result = compare_sheets(sheets, question.strip().rstrip("?"))
        return with_export(result, options, question)
    name = options.get("sheet") or next(iter(sheets))
    if name not in sheets:
        raise DocumentError("The selected sheet is unavailable.")
    rows = iter(sheets[name])
    raw_headers = next(rows, [])
    if not 1 <= len(raw_headers) <= 50:
        raise DocumentError("The sheet must have between 1 and 50 columns.")
    headers = [value(cell) or f"Column {i}" for i, cell in enumerate(raw_headers, 1)]
    if len({header.casefold() for header in headers}) != len(headers):
        raise DocumentError("Column names must be unique.")
    records = []
    cell_chars = 0
    for row_number, row in enumerate(rows, 2):
        if row_number > 1001 or any(cell is not None for cell in row[len(headers):]):
            raise DocumentError("The selected sheet exceeds its row or column limits.")
        cells = tuple(value(cell) for cell in row[:len(headers)]) + (None,) * max(0, len(headers) - len(row))
        cell_chars += sum(len(cell) for cell in cells if cell)
        if cell_chars > 250_000:
            raise DocumentError("The selected sheet exceeds the analytics text limit.")
        if any(cell is not None for cell in cells):
            records.append((row_number, cells))
    columns = []
    for index, header in enumerate(headers):
        present = [row[index] for _, row in records if row[index] is not None]
        kind = "number" if present and all(numeric(cell) is not None for cell in present) else (
            "date" if present and all(date_value(cell) is not None for cell in present) else "text")
        columns.append({"name": header, "type": kind, "missing": len(records) - len(present)})
    result = {"sheets": list(sheets), "sheet": name, "columns": columns, "row_count": len(records),
              "duplicates": len(records) - len({cells for _, cells in records}),
              "rows": [{"row": row, "cells": cells} for row, cells in records[:20]], "analysis": None}
    if question := options.get("question"):
        result["analysis"] = calculate(question, columns, records)
        result["analysis"]["methodology"] = METHODS.get(result["analysis"]["operation"], "Calculated from the listed source rows.")
    return with_export(result, options, question)


def with_export(result, options, question):
    format_name = options.get("export")
    if format_name in {"xlsx", "pdf"}:
        if result["analysis"] is None:
            raise DocumentError("Run a calculation before exporting.")
        source = options.get("source") or ""
        if format_name == "xlsx":
            result["xlsx_base64"] = export_xlsx(result, source, question)
        else:
            from spreadsheet_pdf import build_pdf
            pdf = build_pdf(result, source, options.get("workspace") or "Personal workspace", question,
                            locale=options.get("locale", "en"))
            result["pdf_base64"] = b64encode(pdf).decode("ascii")
    return result


def compare_sheets(sheets, request):
    comparison = re.fullmatch(r'compare sheets "([^"]+)" and "([^"]+)" using (.+)', request, re.I)
    if not comparison:
        raise DocumentError('Use Compare sheets "First Sheet" and "Second Sheet" using a calculation.')
    first, second, question = comparison.groups()
    if first == second or first not in sheets or second not in sheets:
        raise DocumentError("Choose two different sheets in this workbook.")
    results = [summarize(sheets, {"sheet": name, "question": question}) for name in (first, second)]
    comparisons = [item["analysis"] for item in results]
    currencies = {item.get("currency") for item in comparisons if item["results"]}
    if len(currencies) > 1:
        raise DocumentError("The selected sheets have different or unspecified currencies.")
    report = comparisons[0].copy()
    report["currency"] = next(iter(currencies), None)
    report["compared_sheets"] = [first, second]
    report["results"] = [
        {**entry, "source_sheet": name, "label": name + " · " + entry["label"]}
        for name, analysis in zip((first, second), comparisons) for entry in analysis["results"]
    ]
    report["excluded_rows"] = sum(item["excluded_rows"] for item in comparisons)
    report.pop("pivot", None)
    report.pop("ranking", None)
    return {**results[0], "analysis": report}


def export_xlsx(result, source, question):
    workbook = Workbook()
    table = workbook.active
    table.title = "Results"
    metadata = workbook.create_sheet("Method and sources")
    analysis = result["analysis"]
    period = analysis.get("period")
    table.append(["Group", "Calculated value (exact)", "Source rows", "Previous period change (%)", "Source sheet"])
    chart_source = []
    for index, entry in enumerate(analysis["results"], 2):
        raw = entry["value"]
        put_text(table.cell(index, 1), entry["label"])
        put_text(table.cell(index, 2), raw if raw is not None else "Unavailable")
        put_text(table.cell(index, 3), ", ".join(map(str, entry["rows"])))
        put_text(table.cell(index, 5), entry.get("source_sheet", result["sheet"]))
        if period and entry.get("previous_period_change_pct") is not None:
            put_text(table.cell(index, 4), entry["previous_period_change_pct"])
        chart_source.append(raw)
    metadata.append(["Report field", "Value"])
    details = [
        ("Source file", source), ("Sheet", ", ".join(analysis.get("compared_sheets", [result["sheet"]]))), ("Question and filters", question),
        ("Calculation", analysis["operation"]), ("Measure", analysis.get("measure") or ""),
        ("Grouping", analysis.get("group_by") or ""), ("Currency", analysis.get("currency") or ""),
        ("Excluded data rows", str(analysis["excluded_rows"])),
        ("Method", analysis["methodology"] + " Blank required values and unsupported formulas are excluded."),
        ("Generated at (UTC)", datetime.now(UTC).isoformat(timespec="seconds")),
    ]
    if period:
        details.append(("Period", f'{period["interval"]} using {period["date_column"]}, {period["from"] or "first date"} to {period["to"] or "last date"}'))
    for index, (key, detail) in enumerate(details, 2):
        put_text(metadata.cell(index, 1), key)
        put_text(metadata.cell(index, 2), detail)
        metadata.cell(index, 2).alignment = Alignment(wrap_text=True, vertical="top")
    for sheet in (table, metadata):
        sheet.freeze_panes = "A2"
        for cell in sheet[1]:
            cell.fill = PatternFill("solid", fgColor="183A32")
            cell.font = Font(bold=True, color="FFFFFF")
    table.auto_filter.ref = table.dimensions
    for column, width in {"A": 30, "B": 28, "C": 46, "D": 28, "E": 28, "F": 24}.items():
        table.column_dimensions[column].width = width
    metadata.column_dimensions["A"].width = 28
    metadata.column_dimensions["B"].width = 85
    if 2 <= len(chart_source) <= 25 and all(entry is not None for entry in chart_source):
        table.cell(1, 6, "Chart values (rounded)")
        for index, entry in enumerate(chart_source, 2):
            table.cell(index, 6, float(entry))
        chart = BarChart()
        chart.title = "Results overview"
        chart.add_data(Reference(table, min_col=6, min_row=1, max_row=table.max_row), titles_from_data=True)
        chart.set_categories(Reference(table, min_col=1, min_row=2, max_row=table.max_row))
        table.add_chart(chart, "H2")
    buffer = ExportBuffer()
    workbook.save(buffer)
    return b64encode(buffer.getvalue()).decode("ascii")


def put_text(cell, value):
    cell.value = ILLEGAL_CHARACTERS_RE.sub("", value)
    cell.data_type = "s"


def calculate(question, columns, records):
    question = question.strip().rstrip("?").strip()
    question = re.sub(r"^(?:what (?:is|was) the|please calculate|calculate|show me the)\s+", "", question, flags=re.I)
    names = {column["name"].casefold(): index for index, column in enumerate(columns)}
    advanced = parse_advanced_question(question, columns, names)
    if advanced is not None:
        return calculate_advanced(advanced, columns, records)
    period = re.fullmatch(
        r"(.+?)\s+by\s+(month|quarter|year)\s+using\s+(.+?)(?:\s+from\s+(\d{4}-\d{2}-\d{2})\s+to\s+(\d{4}-\d{2}-\d{2}))?",
        question, re.I,
    )
    before_filter = len(records)
    if period:
        question, interval, date_column, start, end = period.groups()
        interval = interval.lower()
        date_index = names.get(date_column.casefold())
        if date_index is None or columns[date_index]["type"] != "date":
            raise DocumentError("Choose an existing ISO date column for the comparison.")
        try:
            low = date.fromisoformat(start) if start else date.min
            high = date.fromisoformat(end) if end else date.max
        except ValueError as error:
            raise DocumentError("Enter valid dates in YYYY-MM-DD format.") from error
        if low > high:
            raise DocumentError("The start date must precede or equal the end date.")
        records = [(number, row) for number, row in records
                   if (day := date_value(row[date_index])) is not None and low <= day <= high]
    operation = re.fullmatch(r"(total|average|minimum|maximum|count)(?:\s+(.+?))?(?:\s+by\s+(.+))?",
                             question, re.I)
    if not operation:
        raise DocumentError("Use total, average, minimum, maximum, or count. For example, total Revenue by Department.")
    method, measure, category = operation.groups()
    method = method.lower()
    index = names.get((measure or "").casefold())
    group = names.get((category or "").casefold())
    if ((measure and index is None) or (category and (group is None or period))
        or (method != "count" and (index is None or columns[index]["type"] != "number"))):
        raise DocumentError("Choose an existing numeric column and an optional grouping column.")
    currency_columns = [i for key, i in names.items() if key in {"currency", "currency code"}]
    currency = None
    if method != "count" and currency_columns:
        if len(currency_columns) != 1:
            raise DocumentError("The sheet has multiple currency columns. Clarify which units apply.")
        currencies = {row[currency_columns[0]].upper() if row[currency_columns[0]] else None
                      for _, row in records if row[index] is not None}
        if len(currencies) > 1 or None in currencies:
            raise DocumentError("The selected rows contain mixed or missing currencies. Use a single currency.")
        currency = next(iter(currencies), None)
    groups = {}
    period_numbers = {}
    for row_number, row in records:
        label = row[group] if group is not None else "All rows"
        if period:
            day = date_value(row[date_index])
            label, sequence = period_key(day, interval)
            period_numbers[label] = sequence
        if label is None or (index is not None and row[index] is None):
            continue
        groups.setdefault(label, []).append((row_number, numeric(row[index]) if method != "count" else Decimal(1)))
    if len(groups) > 100:
        raise DocumentError("Grouping produced more than 100 categories.")
    results = []
    previous = {}
    for label in sorted(groups) if period else groups:
        items = groups[label]
        values = [number for _, number in items]
        number = {"total": lambda: sum(values), "average": lambda: sum(values) / len(values),
                  "minimum": lambda: min(values), "maximum": lambda: max(values),
                  "count": lambda: len(values)}[method]()
        result = {"label": label, "value": str(number), "rows": [row for row, _ in items]}
        if period:
            sequence = period_numbers[label]
            result["previous_period_change_pct"] = percent_change(number, previous.get(sequence - 1))
            previous[sequence] = number
        results.append(result)
    report = {"operation": method, "measure": measure, "group_by": category, "results": results,
              "excluded_rows": before_filter - sum(len(item["rows"]) for item in results)}
    if currency is not None:
        report["currency"] = currency
    if period:
        report["period"] = {"interval": interval, "date_column": date_column, "from": start, "to": end}
    return report


@dataclass(frozen=True)
class Condition:
    column: int
    comparison: str
    operand: str


@dataclass(frozen=True)
class AnalyticsPlan:
    operation: str
    measure: int | None
    secondary: int | None
    groups: tuple[int, ...]
    filters: tuple[tuple[Condition, ...], ...]
    order_by: int | None = None
    pivot: bool = False
    ranking: str | None = None
    limit: int | None = None


FILTER_TERM = re.compile(
    r'\s*([^<>=!"]+?)\s*(<=|>=|!=|=|<|>)\s*("(?:[^"\\]|\\.)*"|[+-]?\d[\d,.\-]*)\s*(AND\b|OR\b|$)', re.I
)
COMPARISONS = {"=": operator.eq, "!=": operator.ne, "<": operator.lt,
               "<=": operator.le, ">": operator.gt, ">=": operator.ge}


def parse_filters(expression, columns, names):
    if expression is None:
        return ()
    clauses = [[]]
    position = 0
    for _ in range(8):
        match = FILTER_TERM.match(expression, position)
        if not match:
            break
        name, comparison, operand, connector = match.groups()
        column = names.get(name.strip().casefold())
        if column is None:
            raise DocumentError("A filter refers to an unknown column.")
        try:
            operand = json.loads(operand) if operand.startswith('"') else operand
        except ValueError as error:
            raise DocumentError("Use double quotes around text filter values.") from error
        kind = columns[column]["type"]
        if (kind == "number" and numeric(operand) is None or kind == "date" and date_value(operand) is None
                or kind == "text" and comparison not in {"=", "!="}):
            raise DocumentError("A filter value or comparison does not match its column type.")
        clauses[-1].append(Condition(column, comparison, operand))
        position = match.end()
        if not connector:
            return tuple(tuple(clause) for clause in clauses)
        if connector.upper() == "OR":
            clauses.append([])
    raise DocumentError('Use up to eight filters, for example Department = "Sales" AND Revenue >= 100.')


def parse_advanced_question(question, columns, names):
    split = re.split(r"\s+where\s+", question, maxsplit=1, flags=re.I)
    body, expression = split[0], split[1] if len(split) == 2 else None
    pivot = body.lower().startswith("pivot ")
    ranking_spec = re.fullmatch(r"(top|bottom)\s+(\d{1,2})\s+by\s+(.+)", body, re.I)
    ranking = None
    limit = None
    if pivot:
        body = body[6:]
    if ranking_spec:
        ranking, count, body = ranking_spec.groups()
        ranking = ranking.lower()
        limit = int(count)
        if not 1 <= limit <= 25:
            raise DocumentError("Choose between one and twenty-five ranked categories.")
    advanced = pivot or ranking or expression is not None or "," in body or re.match(
        r"(weighted average|median|standard deviation|gross profit|net profit|gross margin|net margin|running total|cumulative growth)\b",
        body, re.I)
    if not advanced:
        return None
    ordered = re.fullmatch(r"(running total|cumulative growth)\s+(.+?)\s+ordered by\s+(.+)", body, re.I)
    if ordered:
        if pivot or ranking:
            raise DocumentError("Pivot and ranking requests require a grouped calculation.")
        operation, measure_name, ordered_name = ordered.groups()
        measure = names.get(measure_name.strip().casefold())
        order_by = names.get(ordered_name.strip().casefold())
        if measure is None or columns[measure]["type"] != "number" or order_by is None or columns[order_by]["type"] != "date":
            raise DocumentError("Choose a numeric measure and an ISO date column for the running calculation.")
        return AnalyticsPlan(operation.lower(), measure, None, (), parse_filters(expression, columns, names), order_by)
    pattern = (
        r"(weighted average|median|standard deviation|gross profit|net profit|gross margin|net margin|"
        r"total|average|minimum|maximum|count)(?:\s+(.+?))?(?:\s+(weighted by|less)\s+(.+?))?(?:\s+by\s+(.+))?"
    )
    match = re.fullmatch(pattern, body, re.I)
    if not match:
        raise DocumentError("Use a calculation with existing column names and optional grouping and filters.")
    operation, measure_name, connector, secondary_name, group_names = match.groups()
    operation = operation.lower()
    connector = connector.lower() if connector else None
    measure = names.get(measure_name.strip().casefold()) if measure_name else None
    secondary = names.get(secondary_name.strip().casefold()) if secondary_name else None
    required_connector = "weighted by" if operation == "weighted average" else (
        "less" if operation in {"gross profit", "net profit", "gross margin", "net margin"} else None)
    if connector != required_connector or (connector and (secondary is None or columns[secondary]["type"] != "number")):
        raise DocumentError("Choose an existing numeric weight or cost column.")
    if ((measure_name and measure is None)
            or operation != "count" and (measure is None or columns[measure]["type"] != "number")):
        raise DocumentError("Choose an existing numeric measure column.")
    groups = tuple(names.get(name.strip().casefold(), -1) for name in group_names.split(",")) if group_names else ()
    if len(groups) > 3 or -1 in groups or len(groups) != len(set(groups)):
        raise DocumentError("Choose up to three distinct grouping columns.")
    if pivot and len(groups) != 2 or ranking and not groups:
        raise DocumentError("Choose two grouping columns for a pivot or at least one for ranking.")
    return AnalyticsPlan(operation, measure, secondary, groups, parse_filters(expression, columns, names),
                         pivot=pivot, ranking=ranking, limit=limit)


def match_condition(condition, row, columns):
    value = row[condition.column]
    if value is None:
        return False
    convert = {"number": numeric, "date": date_value, "text": str.casefold}[columns[condition.column]["type"]]
    return COMPARISONS[condition.comparison](convert(value), convert(condition.operand))


def advanced_value(operation, values, secondary):
    if operation == "count":
        return Decimal(len(values))
    total = sum(values, Decimal())
    if operation == "weighted average":
        weight = sum(secondary)
        return sum(value * factor for value, factor in zip(values, secondary)) / weight if weight > 0 else None
    if operation in {"gross profit", "net profit", "gross margin", "net margin"}:
        profit = total - sum(secondary)
        return (profit / total * 100 if total > 0 else None) if operation.endswith("margin") else profit
    if operation == "standard deviation":
        average = total / len(values)
        return (sum((value - average) ** 2 for value in values) / len(values)).sqrt()
    return {"total": lambda: total, "average": lambda: total / len(values),
            "minimum": lambda: min(values), "maximum": lambda: max(values), "median": lambda: median(values)}[operation]()


def calculate_advanced(plan, columns, records):
    selected = [(number, row) for number, row in records if not plan.filters or
                any(all(match_condition(term, row, columns) for term in clause) for clause in plan.filters)]
    groups = {}
    units = set()
    currency_columns = [i for i, column in enumerate(columns) if column["name"].casefold() in {"currency", "currency code"}]
    if len(currency_columns) > 1 and plan.operation != "count":
        raise DocumentError("The sheet has multiple currency columns. Clarify which units apply.")
    for number, row in selected:
        if plan.measure is not None and row[plan.measure] is None or plan.secondary is not None and row[plan.secondary] is None:
            continue
        key = tuple(row[index] for index in plan.groups)
        if plan.order_by is not None:
            key = (row[plan.order_by][:10] if row[plan.order_by] else None,)
        if None in key:
            continue
        amount = Decimal(1) if plan.operation == "count" else numeric(row[plan.measure])
        secondary = numeric(row[plan.secondary]) if plan.secondary is not None else None
        if plan.operation == "weighted average" and secondary < 0:
            raise DocumentError("Weights must be zero or positive.")
        if currency_columns and plan.operation != "count":
            unit = row[currency_columns[0]]
            units.add(unit.upper() if unit else None)
        groups.setdefault(key, []).append((number, amount, secondary))
        if len(groups) > 100:
            raise DocumentError("Grouping produced more than 100 categories.")
    if len(units) > 1 or None in units:
        raise DocumentError("The selected rows contain mixed or missing currencies. Filter to a single currency.")
    results = []
    running = Decimal()
    baseline = None
    with localcontext() as context:
        context.prec = 50
        for label in sorted(groups) if plan.order_by is not None else groups:
            items = groups[label]
            amounts = [amount for _, amount, _ in items]
            if plan.order_by is not None:
                running += sum(amounts)
                if baseline is None:
                    baseline = running
                result = percent_change(running, baseline) if plan.operation == "cumulative growth" else str(running)
            else:
                quantity = advanced_value(plan.operation, amounts, [other for _, _, other in items])
                result = None if quantity is None else str(quantity)
            results.append({"label": " / ".join(label) if label else "All rows", "dimensions": list(label),
                            "value": result, "rows": [number for number, _, _ in items]})
    report = {"operation": plan.operation, "measure": columns[plan.measure]["name"] if plan.measure is not None else None,
            "group_by": ", ".join(columns[index]["name"] for index in plan.groups) or None,
            "currency": next(iter(units), None), "results": results,
            "excluded_rows": len(records) - sum(len(item["rows"]) for item in results)}
    if plan.ranking is not None:
        ranked = sorted((entry for entry in results if entry["value"] is not None),
                        key=lambda entry: Decimal(entry["value"]), reverse=plan.ranking == "top")
        report["results"] = ranked[:plan.limit]
        report["ranking"] = {"direction": plan.ranking, "limit": plan.limit, "total_groups": len(ranked)}
    if plan.pivot:
        categories = list(dict.fromkeys(entry["dimensions"][1] for entry in results))
        if len(categories) > 20:
            raise DocumentError("A pivot can have at most twenty column categories.")
        report["pivot"] = {"row_field": columns[plan.groups[0]]["name"],
                           "column_field": columns[plan.groups[1]]["name"], "columns": categories}
    return report


def period_key(day, interval):
    if interval == "year":
        return f"{day.year:04d}", day.year
    if interval == "quarter":
        quarter = (day.month - 1) // 3 + 1
        return f"{day.year:04d}-Q{quarter}", day.year * 4 + quarter
    return f"{day.year:04d}-{day.month:02d}", day.year * 12 + day.month


def percent_change(number, baseline):
    if baseline is None or baseline <= 0:
        return None
    with localcontext() as precision:
        precision.prec = 64
        return str(((number - baseline) / baseline * 100).quantize(Decimal("0.01")))
