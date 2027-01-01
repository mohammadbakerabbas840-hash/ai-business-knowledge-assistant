'use client';

import { formatInterfaceDate, formatInterfaceDecimal, translateInterfaceValue, useFeatureCopy } from './interface-language';

import { useState } from 'react';
import { flushSync } from 'react-dom';
import { SpreadsheetChart } from './spreadsheet-chart';

export type SpreadsheetResult = {
  sheets: string[];
  sheet: string;
  columns: { name: string; type: string; missing: number }[];
  row_count: number;
  duplicates: number;
  xlsx_base64?: string;
  rows: { row: number; cells: (string | null)[] }[];
  analysis: {
    operation: string;
    measure: string | null;
    group_by: string | null;
    excluded_rows: number;
    methodology?: string;
    currency?: string | null;
    pivot?: { row_field: string; column_field: string; columns: string[] };
    ranking?: { direction: 'top' | 'bottom'; limit: number; total_groups: number };
    compared_sheets?: string[];
    period?: { interval: string; date_column: string; from: string | null; to: string | null };
    results: { label: string; value: string | null; rows: number[]; dimensions?: string[]; source_sheet?: string;
      previous_period_change_pct?: string | null }[];
  } | null;
};

export function SpreadsheetWorkspace({ documents, request, exportResults, downloadXlsx, downloadPdf }: {
  documents: { id: number; name: string }[];
  request: (id: number, options: { sheet?: string; question?: string; export?: 'xlsx' }) => Promise<SpreadsheetResult>;
  exportResults: (data: SpreadsheetResult) => void;
  downloadXlsx: (data: string) => void;
  downloadPdf: (id: number, options: { sheet: string; question: string }) => Promise<void>;
}) {
  const { t, date, number, locale } = useFeatureCopy();
  const [documentId, selectDocument] = useState('');
  const [sheet, selectSheet] = useState('');
  const [sheets, setSheets] = useState<string[]>([]);
  const [question, setQuestion] = useState('');
  const [submittedQuestion, setSubmittedQuestion] = useState('');
  const [calculatedAt, setCalculatedAt] = useState('');
  const [result, setResult] = useState<SpreadsheetResult | null>(null);
  const [order, setOrder] = useState(false);
  const [resultFilter, setResultFilter] = useState('');
  const [resultPage, setResultPage] = useState(0);
  const [exporting, setExporting] = useState(false);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  async function load(options: { sheet?: string; question?: string }) {
    setBusy(true);
    setError('');
    try {
      const next = await request(Number(documentId), options);
      setResult(next);
      setResultPage(0);
      setResultFilter('');
      setSheets(next.sheets);
      selectSheet(next.sheet);
      setSubmittedQuestion(options.question ?? '');
      setCalculatedAt(options.question ? new Date().toISOString() : '');
    } catch (reason) {
      const status = reason instanceof Error && 'status' in reason ? reason.status : 0;
      if (status === 401 || status === 403 || status === 404 || status === 409) {
        setResult(null);
        setSheets([]);
        selectSheet('');
      }
      setError(reason instanceof Error ? reason.message : t("Spreadsheet analysis failed."));
    } finally {
      setBusy(false);
    }
  }

  async function exportAnalysis(format: 'xlsx' | 'csv' | 'print' | 'pdf') {
    setBusy(true);
    setExporting(true);
    setError('');
    try {
      if (format === 'pdf') {
        await downloadPdf(Number(documentId), { sheet, question: submittedQuestion });
        return;
      }
      const exported = await request(Number(documentId), {
        sheet, question: submittedQuestion, ...(format === 'xlsx' ? { export: format } : {}),
      });
      if (!exported.analysis) throw new Error(t("The spreadsheet report could not be exported."));
      if (format === 'xlsx') {
        if (!exported.xlsx_base64) throw new Error(t("The spreadsheet report could not be exported."));
        downloadXlsx(exported.xlsx_base64);
      } else if (format === 'csv') {
        exportResults(exported);
      } else {
        flushSync(() => {
          setResult(exported);
          setCalculatedAt(new Date().toISOString());
        });
        window.print();
      }
    } catch (reason) {
      const status = reason instanceof Error && 'status' in reason ? reason.status : 0;
      if ([401, 403, 404, 409].includes(Number(status))) setResult(null);
      setError(reason instanceof Error ? reason.message : t("Spreadsheet export failed."));
    } finally {
      setBusy(false);
      setExporting(false);
    }
  }
  const values = result?.analysis?.results ?? [];
  const filteredValues = values.filter(item => item.label.toLocaleLowerCase().includes(resultFilter.trim().toLocaleLowerCase()));
  const orderedValues = order ? filteredValues.toSorted((left, right) =>
    (right.value === null ? -Infinity : Number(right.value)) - (left.value === null ? -Infinity : Number(left.value))) : filteredValues;
  const pageCount = Math.max(1, Math.ceil(orderedValues.length / 25));
  const activePage = Math.min(resultPage, pageCount - 1);
  const maximum = Math.max(1, ...values.map(item => Math.abs(Number(item.value))));
  const analysis = result?.analysis;
  const operation = analysis ? translateInterfaceValue(locale, analysis.operation) : '';
  function displayValue(value: string | null) {
    return value === null ? t('Unavailable') : formatInterfaceDecimal(locale, value);
  }
  function displayPercentage(value?: string | null) {
    if (value == null) return t('Unavailable');
    return displayValue(value) + (locale === 'ar' ? '٪' : '%');
  }
  return <section className="comparisonPanel" aria-label={t("Spreadsheet analytics")}>
    {!documents.length && <p>{t("Upload and index a CSV or XLSX file to analyze it here.")}</p>}
    {!!documents.length && <form className="comparisonToolbar" onSubmit={event => { event.preventDefault(); void load({ sheet: sheet || undefined }); }}>
      <label>{t("Spreadsheet")}{' '}<select value={documentId} disabled={busy} onChange={event => {
        selectDocument(event.target.value); selectSheet(''); setSheets([]); setResult(null); setError('');
      }}>
        <option value="">{t("Choose a document")}</option>
        {documents.map(item => <option value={item.id} key={item.id}>{item.name}</option>)}
      </select></label>
      {!!sheets.length && <label>{t("Sheet")}{' '}<select value={sheet} disabled={busy} onChange={event => {
        selectSheet(event.target.value); setResult(null); setError('');
      }}>
        {sheets.map(name => <option key={name}>{name}</option>)}
      </select></label>}
      <button disabled={!documentId || busy}>{t("Load sheet")}</button>
    </form>}
    {busy && <p role="status" className="activityLabel">{exporting ? t("Preparing download…") : t("Reading spreadsheet…")}</p>}
    {error && <p role="alert" className="error">{error}</p>}
    {result && <>
      <p dir="auto">{result.sheet}</p>
      <dl className="overviewMetrics" aria-label={t("Spreadsheet key metrics")}>
        <div><dt>{t("Data rows")}</dt><dd>{number.format(result.row_count)}</dd></div>
        <div><dt>{t("Duplicate rows")}</dt><dd>{number.format(result.duplicates)}</dd></div>
        {result.analysis && <div><dt>{t("Excluded rows")}</dt><dd>{number.format(result.analysis.excluded_rows)}</dd></div>}
        {values.length === 1 && <div><dt dir="auto">{operation}</dt>
          <dd><bdi>{displayValue(values[0].value)}</bdi> <bdi>{result.analysis?.currency}</bdi></dd></div>}
      </dl>
      <div className="spreadsheetTable" tabIndex={0} role="region" aria-label={t("Spreadsheet preview table")}>
        <table>
          <caption>{t("First")}{' '}{number.format(result.rows.length)}{' '}{t("data rows and column quality")}</caption>
          <thead><tr><th scope="col">{t("Source row")}</th>{result.columns.map(column => <th scope="col" key={column.name}>
            <bdi>{column.name}</bdi><br /><small>{translateInterfaceValue(locale, column.type)} · {number.format(column.missing)}{' '}{t("missing")}</small>
          </th>)}</tr></thead>
          <tbody>{result.rows.map(row => <tr key={row.row}><th scope="row">{number.format(row.row)}</th>
            {row.cells.map((cell, index) => <td key={index} dir="auto">{cell ?? '—'}</td>)}</tr>)}</tbody>
        </table>
      </div>
      <form className="comparisonToolbar" onSubmit={event => {
        event.preventDefault(); void load({ sheet, question: question.trim() });
      }}>
        <label>{t("Analysis question")}{' '}<input value={question} onChange={event => setQuestion(event.target.value)}
          aria-describedby="spreadsheet-period-help" maxLength={160} placeholder="Total Revenue by Department" dir="auto" required /></label>
        <div id="spreadsheet-period-help">
          <p>{t("Use your sheet’s column names. For a date comparison, try “Total Revenue by month using Date”.")}</p>
          <p>{t("For multiple groups and filters, try")}{' '}<bdi>Total Revenue by Team, Region where Currency = "USD" AND Revenue &gt; 0</bdi>{t(". For a pivot, put")}{' '}<bdi>Pivot</bdi>{' '}{t("before the calculation. For ranking, try")}{' '}<bdi>Top 5 by total Revenue by Team</bdi>.</p>
          {sheets.length > 1 && <p>{t("Use")}{' '}<bdi>Compare sheets "January" and "February" using total Revenue</bdi>{' '}{t("to compare two workbook sheets.")}</p>}
        </div>
        <button disabled={busy || !question.trim()}>{t("Analyze")}</button>
      </form>
      {result.analysis && <>
        <article className="spreadsheetPrintReport" aria-label={t("Spreadsheet report")}>
          <h1>{t("Spreadsheet analysis report")}</h1>
          <dl>
            <dt>{t("Source document")}</dt><dd dir="auto">{documents.find(document => String(document.id) === documentId)?.name}</dd>
            <dt>{t("Sheet")}</dt><dd dir="auto">{result.analysis.compared_sheets?.join(', ') ?? result.sheet}</dd>
            <dt>{t("Question and filters")}</dt><dd dir="auto">{submittedQuestion}</dd>
            <dt>{t("Calculation")}</dt><dd>{operation} · {number.format(result.analysis.excluded_rows)}{' '}{t("excluded rows")}</dd>
            {result.analysis.currency && <><dt>{t("Currency")}</dt><dd>{result.analysis.currency}</dd></>}
            <dt>{t("Calculated at")}</dt><dd><time dateTime={calculatedAt}>{formatInterfaceDate(date, calculatedAt)}</time></dd>
          </dl>
          <p>{translateInterfaceValue(locale, result.analysis.methodology ?? 'Calculated from the listed source rows.')}{' '}{t("Blank required values and unsupported formulas are excluded.")}</p>
          {values.length >= 2 && values.length <= 12 && <figure className="spreadsheetPrintValues">
            <figcaption>{t("Result magnitudes")}</figcaption>
            <ul>{values.filter(item => item.value !== null).map(item => <li key={(item.source_sheet ?? result.sheet) + ':' + item.rows[0]}>
              <bdi>{item.label}</bdi> <meter min={0} max={maximum} value={Math.abs(Number(item.value))}
                aria-label={(t("Absolute value for") + " ") + item.label} /> <bdi>{displayValue(item.value)}</bdi>
            </li>)}</ul>
          </figure>}
          <table>
            <caption>{t("Calculated values and source rows")}</caption>
            <thead><tr><th scope="col">{t("Group")}</th><th scope="col">{t("Value")}</th>
              {result.analysis.period && <th scope="col">{t("Previous period change")}</th>}
              <th scope="col">{t("Source rows")}</th></tr></thead>
            <tbody>{values.map(item => <tr key={(item.source_sheet ?? result.sheet) + ':' + item.rows[0]}>
              <th scope="row" dir="auto">{item.label}</th><td><bdi>{displayValue(item.value)}</bdi></td>
              {result.analysis?.period && <td><bdi>{displayPercentage(item.previous_period_change_pct)}</bdi></td>}
              <td>{item.rows.map(value => number.format(value)).join(locale === 'ar' ? '، ' : ', ')}</td>
            </tr>)}</tbody>
          </table>
        </article>
        <p role="status">{operation}{result.analysis.measure && <> · <bdi>{result.analysis.measure}</bdi></>}
          {result.analysis.group_by ? (" " + t("· Grouped by") + " ") + result.analysis.group_by : ''}
          {result.analysis.currency ? (" " + t("· Currency") + " ") + result.analysis.currency : ''}
          {' · ' + number.format(result.analysis.excluded_rows) + (" " + t("excluded rows"))}</p>
        {result.analysis.period && <p dir="auto">{t("Grouped by")}{' '}{translateInterfaceValue(locale, result.analysis.period.interval)}{' '}{t("using")}{' '}<bdi>{result.analysis.period.date_column}</bdi>.
          {result.analysis.period.from && result.analysis.period.to && <> {t('Dates')} <bdi>{formatInterfaceDecimal(locale, result.analysis.period.from)}</bdi>{' '}{t('to')}{' '}<bdi>{formatInterfaceDecimal(locale, result.analysis.period.to)}</bdi>{' '}{t('inclusive.')}</>}
          {(" " + t("Percentage change uses the preceding period when its value is positive."))}
        </p>}
        {result.analysis.ranking && <p>{t("Showing")}{' '}{translateInterfaceValue(locale, result.analysis.ranking.direction)} {number.format(values.length)}{' '}{t("of")}{' '}{number.format(result.analysis.ranking.total_groups)}{' '}{t("groups.")}</p>}
        {result.analysis.pivot && values.length > 0 && <div className="spreadsheetTable" tabIndex={0} role="region" aria-label={t("Pivot result")}>
          <table>
            <caption dir="auto">{result.analysis.pivot.row_field}{' '}{t("by")}{' '}{result.analysis.pivot.column_field}</caption>
            <thead><tr><th scope="col" dir="auto">{result.analysis.pivot.row_field}</th>
              {result.analysis.pivot.columns.map(column => <th scope="col" key={column} dir="auto">{column}</th>)}</tr></thead>
            <tbody>{[...new Set(values.map(item => item.dimensions?.[0] ?? ''))].map(group => <tr key={group}>
              <th scope="row" dir="auto">{group}</th>
              {result.analysis!.pivot!.columns.map(column => <td key={column}>
                <bdi>{displayValue(values.find(item => item.dimensions?.[0] === group && item.dimensions?.[1] === column)?.value ?? null)}</bdi>
              </td>)}
            </tr>)}</tbody>
          </table>
        </div>}
        {values.length ? <>
          <button type="button" onClick={() => { setOrder(!order); setResultPage(0); }} aria-pressed={order}>{t("Sort by largest value")}</button>
          <button type="button" disabled={busy} onClick={() => void exportAnalysis('csv')}>{t("Export CSV")}</button>
          <button type="button" disabled={busy} onClick={() => void exportAnalysis('xlsx')}>{t("Export XLSX")}</button>
          <button type="button" disabled={busy} onClick={() => void exportAnalysis('pdf')}>{t('Download PDF')}</button>
          <button type="button" disabled={busy} onClick={() => void exportAnalysis('print')}>{t("Print or save PDF")}</button>
          <SpreadsheetChart key={submittedQuestion} values={values} pivotColumns={result.analysis.pivot?.columns}
            timeline={!result.analysis.compared_sheets && (Boolean(result.analysis.period) ||
              ['running total', 'cumulative growth'].includes(result.analysis.operation))}
            additive={['total', 'count'].includes(result.analysis.operation) && !result.analysis.compared_sheets} />
          <label className="resultFilter">{t('Filter result groups')}{' '}<input type="search" value={resultFilter} dir="auto" maxLength={90}
            onChange={event => { setResultFilter(event.target.value); setResultPage(0); }} /></label>
          {!orderedValues.length && <p role="status">{t('No groups match this filter.')}</p>}
          <div className="spreadsheetTable" tabIndex={0} role="region" aria-label={t("Spreadsheet analysis results")}>
            <table>
              <caption>{t("Calculated values and spreadsheet source rows")}</caption>
              <thead><tr><th scope="col">{t("Group")}</th><th scope="col">{t("Value")}</th>{result.analysis.period && <th scope="col">{t("Previous period change")}</th>}<th scope="col">{t("Relative magnitude")}</th><th scope="col">{t("Source rows")}</th></tr></thead>
              <tbody>{orderedValues.slice(activePage * 25, (activePage + 1) * 25).map(item =>
                <tr key={(item.source_sheet ?? result.sheet) + ':' + item.rows[0]}><th scope="row" dir="auto">{item.label}</th><td><bdi>{displayValue(item.value)}</bdi></td>
                  {result.analysis?.period && <td><bdi>{displayPercentage(item.previous_period_change_pct)}</bdi></td>}
                  <td>{item.value !== null && <meter min={0} max={maximum} value={Math.abs(Number(item.value))}
                    aria-label={(t("Absolute value for") + " ") + item.label} />}</td>
                  <td>{item.rows.map(value => number.format(value)).join(locale === 'ar' ? '، ' : ', ')}</td></tr>)}</tbody>
            </table>
          </div>
          {pageCount > 1 && <div className="previewPages">
            <button type="button" disabled={activePage === 0} onClick={() => setResultPage(activePage - 1)}>{t('Previous page')}</button>
            <span role="status">{number.format(activePage + 1)} / {number.format(pageCount)}</span>
            <button type="button" disabled={activePage === pageCount - 1} onClick={() => setResultPage(activePage + 1)}>{t('Next page')}</button>
          </div>}
        </> : <p>{t("No rows matched this calculation.")}</p>}
      </>}
    </>}
  </section>;
}
