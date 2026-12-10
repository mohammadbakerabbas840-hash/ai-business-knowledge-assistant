from base64 import b64decode
from io import BytesIO

from openpyxl import Workbook, load_workbook
from pypdf import PdfReader
import pytest

from documents import DocumentError
from parser_process import analyze_document


def test_downloadable_pdf_uses_calculated_values_and_repeats_source_headings():
    rows = "\n".join(f"Team {i},2" for i in range(1, 72))
    result = analyze_document("teams.csv", ("Team,Revenue\n" + rows).encode(), {
        "question": "Total Revenue by Team where Revenue >= 2", "source": "teams.csv",
        "workspace": "Synthetic finance", "export": "pdf",
    })
    reader = PdfReader(BytesIO(b64decode(result["pdf_base64"])))
    pages = [page.extract_text() for page in reader.pages]
    assert len(pages) >= 2
    assert "Spreadsheet analytics report" in pages[0]
    assert "Synthetic finance" in pages[0] and "teams.csv" in pages[0]
    assert "Total Revenue by Team where Revenue >= 2" in pages[0]
    assert "Team 71" in pages[-1]
    assert "Source rows" in pages[-1]
    assert all(f"Page {i}" in page for i, page in enumerate(pages, 1))


def test_arabic_pdf_embeds_shaped_labels_and_preserves_mixed_script_values():
    result = analyze_document("teams.csv", "Team,Revenue\nقسم المبيعات,12.50\nFinance,3.75\n".encode(), {
        "question": "Total Revenue by Team", "source": "بيانات Atlas.csv",
        "workspace": "مساحة الاختبار", "export": "pdf", "locale": "ar",
    })
    reader = PdfReader(BytesIO(b64decode(result["pdf_base64"])))
    assert reader.metadata.title == "تقرير تحليل جدول البيانات"
    text = reader.pages[0].extract_text()
    assert "Finance" in text and "Atlas.csv" in text
    assert "١٢٫٥٠" in text
    assert any("\ufb50" <= glyph <= "\ufeff" for glyph in text)


def test_csv_grouped_totals_keep_independent_source_rows():
    data = b'Department,Revenue,Date\nSales,"1,200.50",2026-01-01\nSales,99.50,2026-01-02\nOps,,2026-01-03\nSales,99.50,2026-01-02\n'
    result = analyze_document("revenue.csv", data, {"question": "What was the total Revenue by Department?"})
    assert result["row_count"] == 4 and result["duplicates"] == 1
    assert result["columns"] == [{"name": "Department", "type": "text", "missing": 0},
                                  {"name": "Revenue", "type": "number", "missing": 1},
                                  {"name": "Date", "type": "date", "missing": 0}]
    assert result["analysis"]["excluded_rows"] == 1
    assert result["analysis"]["results"] == [{"label": "Sales", "value": "1399.50", "rows": [2, 3, 5]}]


def test_xlsx_selects_requested_sheet_and_ignores_formulas():
    workbook = Workbook()
    workbook.active.append(["Other data"])
    sheet = workbook.create_sheet("Revenue")
    sheet.append(["USD"])
    sheet.append([12])
    sheet.append(["=12+20"])
    sheet.append([18])
    buffer = BytesIO()
    workbook.save(buffer)
    result = analyze_document("revenue.xlsx", buffer.getvalue(), {"sheet": "Revenue", "question": "Average USD"})
    assert result["sheets"] == ["Sheet", "Revenue"]
    assert result["analysis"]["results"] == [{"label": "All rows", "value": "15", "rows": [2, 4]}]


def test_monthly_comparison_filters_dates_and_defines_missing_or_zero_baselines():
    data = (b"Date,Revenue\n2026-04-01,90\n2026-01-01,200\n2026-02-28,300\n"
            b"2026-05-01,0\n2026-06-01,100\n2025-12-31,900\n,500\n")
    result = analyze_document("revenue.csv", data, {
        "question": "Total Revenue by month using Date from 2026-01-01 to 2026-06-01",
    })["analysis"]
    assert result["excluded_rows"] == 2
    assert [(item["label"], item["value"], item["rows"], item["previous_period_change_pct"]) for item in result["results"]] == [
        ("2026-01", "200", [3], None), ("2026-02", "300", [4], "50.00"), ("2026-04", "90", [2], None),
        ("2026-05", "0", [5], "-100.00"), ("2026-06", "100", [6], None),
    ]


@pytest.mark.parametrize(("interval", "labels"), [
    ("quarter", ["2025-Q4", "2026-Q1"]), ("year", ["2025", "2026"]),
])
def test_period_comparison_uses_calendar_boundaries(interval, labels):
    result = analyze_document("revenue.csv", b"Date,Revenue\n2025-12-31,5\n2026-01-01,6\n", {
        "question": f"Total Revenue by {interval} using Date",
    })["analysis"]["results"]
    assert [item["label"] for item in result] == labels
    assert result[1]["previous_period_change_pct"] == "20.00"


@pytest.mark.parametrize("bounds", ["2026-02-30 to 2026-03-01", "2026-03-01 to 2026-02-01"])
def test_period_comparison_rejects_invalid_date_ranges(bounds):
    with pytest.raises(DocumentError, match="date"):
        analyze_document("revenue.csv", b"Date,Revenue\n2026-01-01,5\n", {
            "question": f"Total Revenue by month using Date from {bounds}",
        })


@pytest.mark.parametrize("currency", ["EUR", ""])
def test_numeric_aggregations_reject_mixed_or_missing_currency_units(currency):
    sheet = f"Date,Revenue,Currency\n2026-01-01,5,USD\n2026-02-01,6,{currency}\n".encode()
    with pytest.raises(DocumentError, match="mixed or missing currencies"):
        analyze_document("revenue.csv", sheet, {"question": "Total Revenue by month using Date"})


@pytest.mark.parametrize(("data", "error"), [
    (b"A,A\n1,2\n", "unique"),
    (b"A\n" + b"1\n" * 1001, "row or column limits"),
    (b"A\n1\n", "Use total"),
])
def test_invalid_or_unsupported_analysis_fails_explicitly(data, error):
    with pytest.raises(DocumentError, match=error):
        analyze_document("revenue.csv", data, {"question": "Run another operation"})


def test_invalid_workbook_and_zero_margin_denominator():
    with pytest.raises(DocumentError, match="Invalid XLSX workbook"):
        analyze_document("revenue.xlsx", b"This is not a zip container.", {})
    report = analyze_document("revenue.csv", b"Revenue,Costs\n0,30\n", {
        "question": "Gross margin Revenue less Costs",
    })["analysis"]
    assert report["results"][0]["value"] is None
    assert report["results"][0]["rows"] == [2]


def test_analysis_at_the_row_limit_is_exact_and_rejects_additional_rows():
    fixture = b"Amount\n" + b"0.25\n" * 1000
    result = analyze_document("bounded.csv", fixture, {"question": "Total Amount"})
    assert result["row_count"] == 1000
    assert result["analysis"]["results"][0]["value"] == "250.00"
    with pytest.raises(DocumentError, match="row or column limits"):
        analyze_document("too-large.csv", fixture + b"0.25\n", {"question": "Total Amount", "export": "pdf"})


BUSINESS_ROWS = (b"Date,Team,Region,Revenue,Costs,Units,Currency\n"
                 b"2026-01-02,Sales,East,200,120,3,USD\n"
                 b"2026-01-01,Sales,East,100,80,1,USD\n"
                 b"2026-01-03,Sales,West,300,180,6,USD\n"
                 b"2026-01-05,Ops,East,80,90,0,USD\n"
                 b"2026-01-09,Research and Design,East,900,400,9,EUR\n"
                 b"2026-01-12,Ops,East,,20,1,USD\n")


def test_multiple_filters_and_groups_preserve_source_rows():
    question = 'Total Revenue by Team, Region where Team = "Sales" AND Revenue <= 200 OR Team = "Ops"'
    report = analyze_document("business.csv", BUSINESS_ROWS, {"question": question})["analysis"]
    assert report["currency"] == "USD"
    assert report["excluded_rows"] == 3
    assert report["results"] == [
        {"label": "Sales / East", "dimensions": ["Sales", "East"], "value": "300", "rows": [2, 3]},
        {"label": "Ops / East", "dimensions": ["Ops", "East"], "value": "80", "rows": [5]},
    ]


@pytest.mark.parametrize(("operation", "expected"), [
    ("Weighted average Revenue weighted by Units", "175"),
    ("Gross profit Revenue less Costs", "100"),
    ("Net profit Revenue less Costs", "100"),
    ("Gross margin Revenue less Costs", "33.333333333333333333333333333333333333333333333333"),
    ("Net margin Revenue less Costs", "33.333333333333333333333333333333333333333333333333"),
    ("Median Revenue", "150"),
    ("Standard deviation Revenue", "50"),
])
def test_deterministic_financial_and_statistical_operations(operation, expected):
    question = f'{operation} where Team = "Sales" AND Region = "East"'
    items = analyze_document("business.csv", BUSINESS_ROWS, {"question": question})["analysis"]["results"]
    assert [(item["value"], item["rows"]) for item in items] == [(expected, [2, 3])]


@pytest.mark.parametrize(("operation", "expected"), [
    ("Running total", ["100", "300", "600"]),
    ("Cumulative growth", ["0.00", "200.00", "500.00"]),
])
def test_running_operations_use_chronological_order(operation, expected):
    question = f'{operation} Revenue ordered by Date where Team = "Sales"'
    results = analyze_document("business.csv", BUSINESS_ROWS, {"question": question})["analysis"]["results"]
    assert [row["value"] for row in results] == expected
    assert [row["rows"] for row in results] == [[3], [2], [4]]


def test_quoted_filter_values_zero_weights_and_invalid_filters():
    question = 'Total Revenue where Team = "Research and Design"'
    report = analyze_document("business.csv", BUSINESS_ROWS, {"question": question})["analysis"]
    assert report["currency"] == "EUR"
    assert report["results"][0]["value"] == "900"
    zero = analyze_document("business.csv", BUSINESS_ROWS, {
        "question": 'Weighted average Revenue weighted by Units where Team = "Ops"',
    })["analysis"]
    assert zero["results"][0]["value"] is None
    for question, error in [
        ('Total Revenue where Team > "Sales"', "column type"),
        ('Total Revenue where Team = "Sales" OR', "up to eight"),
        ('Total Revenue by Team, Region', "mixed or missing currencies"),
        ('Total Revenue where Department = "Sales"', "unknown column"),
    ]:
        with pytest.raises(DocumentError, match=error):
            analyze_document("business.csv", BUSINESS_ROWS, {"question": question})


def test_xlsx_export_preserves_exact_values_sources_and_treats_formula_like_strings_as_text():
    report = analyze_document("business.csv", b"Team,Revenue\n=2+2,1234567890123456.1234\nSales,12.50\n",
                              {"question": "Total Revenue by Team", "source": "=source.csv", "export": "xlsx"})
    workbook = load_workbook(BytesIO(b64decode(report["xlsx_base64"])), data_only=False)
    assert workbook["Results"]["A2"].data_type == "s"
    assert workbook["Results"]["A2"].value == "=2+2"
    assert workbook["Results"]["B2"].value == "1234567890123456.1234"
    assert workbook["Results"]["C2"].value == "2"
    assert workbook["Method and sources"]["B2"].data_type == "s"
    assert workbook["Method and sources"]["B2"].value == "=source.csv"
    assert len(workbook["Results"]._charts) == 1
    workbook.close()


def test_pivot_and_ranked_category_results_match_manual_totals():
    pivot = analyze_document("business.csv", BUSINESS_ROWS, {
        "question": 'Pivot total Revenue by Team, Region where Currency = "USD"',
    })["analysis"]
    assert pivot["pivot"] == {"row_field": "Team", "column_field": "Region", "columns": ["East", "West"]}
    assert [(item["dimensions"], item["value"]) for item in pivot["results"]] == [
        (["Sales", "East"], "300"), (["Sales", "West"], "300"), (["Ops", "East"], "80"),
    ]
    for direction, expected in [("Top", "600"), ("Bottom", "80")]:
        result = analyze_document("business.csv", BUSINESS_ROWS, {
            "question": f'{direction} 1 by total Revenue by Team where Currency = "USD"',
        })["analysis"]
        assert result["ranking"] == {"direction": direction.lower(), "limit": 1, "total_groups": 2}
        assert result["results"][0]["value"] == expected


def test_comparing_sheets_references_independent_row_numbers_and_rejects_mixed_units():
    workbook = Workbook()
    first = workbook.active
    first.title = "January"
    first.append(["Revenue", "Currency"])
    first.append([25, "USD"])
    first.append([45, "USD"])
    second = workbook.create_sheet("February")
    second.append(["Revenue", "Currency"])
    second.append([200, "USD"])
    question = 'Compare sheets "January" and "February" using total Revenue'
    buffer = BytesIO()
    workbook.save(buffer)
    analysis = analyze_document("comparison.xlsx", buffer.getvalue(), {"question": question})["analysis"]
    assert [(item["source_sheet"], item["value"], item["rows"]) for item in analysis["results"]] == [
        ("January", "70", [2, 3]), ("February", "200", [2]),
    ]
    second["B2"] = "EUR"
    buffer = BytesIO()
    workbook.save(buffer)
    with pytest.raises(DocumentError, match="different or unspecified currencies"):
        analyze_document("comparison.xlsx", buffer.getvalue(), {"question": question})
