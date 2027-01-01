"""Validate the spreadsheet_analytics wire format before accepting worker or socket data."""
from base64 import b64decode
from datetime import date
from decimal import Decimal
import re

from parser_limits import MAX_EXPORT

BASIC = {"total", "average", "minimum", "maximum", "count"}
ORDERED = {"running total", "cumulative growth"}
ADVANCED = ORDERED | {"weighted average", "median", "standard deviation", "gross profit",
                      "net profit", "gross margin", "net margin"}
NULLABLE = {"weighted average", "gross margin", "net margin", "cumulative growth"}
EXPORTS = {"xlsx_base64": b"PK\x03\x04", "pdf_base64": b"%PDF-"}


def require(condition):
    if not condition:
        raise ValueError("Invalid private spreadsheet response")


def fields(obj, required, optional=()):
    require(isinstance(obj, dict) and required <= obj.keys() <= required.union(optional))


def integer(value, minimum, maximum):
    require(type(value) is int and minimum <= value <= maximum)


def text(value, maximum=1000):
    require(isinstance(value, str) and 0 < len(value) <= maximum)
    value.encode("utf-8")


def array(value, maximum, minimum=0):
    require(isinstance(value, list) and minimum <= len(value) <= maximum)
    return value


def number(value):
    # Decimal strings are emitted with at most 64 digits of context precision.
    # Permit exponent notation and negative values, never NaN, infinities or
    # magnitudes outside the range of supported inputs and calculations.
    text(value, 128)
    require(re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?(?:[Ee][+-]?[0-9]{1,3})?", value))
    require(abs(Decimal(value).adjusted()) <= 128)


def check_period(period, columns):
    fields(period, {"interval", "date_column", "from", "to"})
    require(period["interval"] in ("month", "quarter", "year"))
    text(period["date_column"])
    require(period["date_column"].casefold() in columns)
    if period["from"] is not None or period["to"] is not None:
        for bound in ("from", "to"):
            text(period[bound], 10)
            require(date.fromisoformat(period[bound]).isoformat() == period[bound])
        require(period["from"] <= period["to"])


def check_analysis(report, sheet, columns):
    fields(report, {"operation", "measure", "group_by", "results", "excluded_rows", "methodology"},
           {"currency", "period", "pivot", "ranking", "compared_sheets"})
    operation = report["operation"]
    text(operation)
    require(operation in BASIC | ADVANCED)
    text(report["methodology"])
    if operation != "count" or report["measure"] is not None:
        text(report["measure"])
        require(report["measure"].casefold() in columns)
    if report["group_by"] is not None:
        text(report["group_by"], 3004)  # three names joined by comma and space
    if report.get("currency") is not None:
        text(report["currency"], 3000)  # uppercasing may expand a cell

    compared = "compared_sheets" in report
    if compared:
        first, second = array(report["compared_sheets"], 2, 2)
        require(first == sheet["sheet"] and second != first and second in sheet["sheets"])
        require("ranking" not in report and "pivot" not in report)
    period = "period" in report
    if period:
        require(operation in BASIC and report["group_by"] is None)
        check_period(report["period"], columns)
    integer(report["excluded_rows"], 0, 2000 if compared else sheet["row_count"])
    results = array(report["results"], 200 if compared else 100)
    # The preview is the first 20 non-empty physical rows of the selected
    # sheet. Missing positions in that prefix cannot be evidence. The other
    # sheet in a comparison has no preview and uses its own row numbering.
    preview = {entry["row"] for entry in sheet["rows"]}
    last = max(preview, default=1)
    unseen = sheet["row_count"] - len(preview)
    seen = set()
    counts = {}
    for item in results:
        fields(item, {"label", "rows", "value"}, {"source_sheet", "dimensions", "previous_period_change_pct"})
        require(("source_sheet" in item) == compared)
        source = item.get("source_sheet", sheet["sheet"])
        if compared:
            require(source in report["compared_sheets"])
        counts[source] = counts.get(source, 0) + 1
        require(counts[source] <= 100)
        text(item["label"], 3006 + (len(source) + 3 if compared else 0))
        if item["value"] is not None or operation not in NULLABLE:
            number(item["value"])
        if operation == "count":
            require(item["value"] == str(len(array(item["rows"], 1000, 1))))
        for row in array(item["rows"], 1000, 1):
            integer(row, 2, 1001)
            if source == sheet["sheet"] and row not in preview:
                require(row > last and unseen > 0)
                unseen -= 1
            require((source, row) not in seen)
            seen.add((source, row))
        require(("previous_period_change_pct" in item) == period)
        if item.get("previous_period_change_pct") is not None:
            number(item["previous_period_change_pct"])
        if operation in ADVANCED or "dimensions" in item or "ranking" in report or "pivot" in report:
            require(not period and "dimensions" in item)
            dimensions = array(item["dimensions"], 3)
            for dimension in dimensions:
                text(dimension)
            if operation in ORDERED:
                require(len(dimensions) == 1)
            if "pivot" in report:
                require(len(dimensions) == 2)
            if "ranking" in report:
                require(dimensions)
    if not compared:
        accounted = len(seen) + report["excluded_rows"]
        require(accounted <= sheet["row_count"])
        if "ranking" not in report:
            require(accounted == sheet["row_count"])
    if "ranking" in report:
        rank = report["ranking"]
        fields(rank, {"direction", "limit", "total_groups"})
        require(rank["direction"] in ("top", "bottom") and report["group_by"] is not None)
        integer(rank["limit"], 1, 25)
        integer(rank["total_groups"], 0, 100)
        require(len(results) == min(rank["limit"], rank["total_groups"]))
    if "pivot" in report:
        pivot = report["pivot"]
        fields(pivot, {"row_field", "column_field", "columns"})
        require("ranking" not in report and pivot["row_field"] != pivot["column_field"])
        for key in ("row_field", "column_field"):
            text(pivot[key])
            require(pivot[key].casefold() in columns)
        require(array(pivot["columns"], 20) == list(dict.fromkeys(r["dimensions"][1] for r in results)))


def check_sheet(sheet, options):
    fields(sheet, {"sheets", "sheet", "columns", "row_count", "duplicates", "rows", "analysis"}, EXPORTS)
    for name in array(sheet["sheets"], 20, 1):
        text(name, 32767)
    require(len(set(sheet["sheets"])) == len(sheet["sheets"]) and sheet["sheet"] in sheet["sheets"])
    count = sheet["row_count"]
    integer(count, 0, 1000)
    integer(sheet["duplicates"], 0, max(0, count - 1))
    columns = set()
    for column in array(sheet["columns"], 50, 1):
        fields(column, {"name", "type", "missing"})
        text(column["name"])
        columns.add(column["name"].casefold())
        require(column["type"] in ("text", "number", "date"))
        integer(column["missing"], 0, count)
    require(len(columns) == len(sheet["columns"]))
    previous = 1
    for row in array(sheet["rows"], min(count, 20), min(count, 20)):
        fields(row, {"row", "cells"})
        integer(row["row"], previous + 1, 1001)
        previous = row["row"]
        for cell in array(row["cells"], len(columns), len(columns)):
            if cell is not None:
                text(cell)
    require(count - len(sheet["rows"]) <= 1001 - previous)
    if sheet["analysis"] is not None:
        check_analysis(sheet["analysis"], sheet, columns)
    exports = sheet.keys() & EXPORTS.keys()
    require(len(exports) <= 1)
    if options is not None:
        require(bool(options.get("question")) == (sheet["analysis"] is not None))
        expected = options.get("export")
        require(exports == ({expected + "_base64"} if expected else set()))
        if options.get("sheet") and not (sheet["analysis"] or {}).get("compared_sheets"):
            require(sheet["sheet"] == options["sheet"])
    for key in exports:
        require(sheet["analysis"] is not None)
        text(sheet[key], 4 * ((MAX_EXPORT + 2) // 3))
        binary = b64decode(sheet[key], validate=True)
        require(len(binary) <= MAX_EXPORT and binary.startswith(EXPORTS[key]))
