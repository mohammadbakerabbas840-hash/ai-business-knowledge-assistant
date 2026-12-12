'use client';

import { formatInterfaceDecimal, useFeatureCopy } from './interface-language';

import { useRef, useState } from 'react';

type ChartValue = { label: string; value: string | null; dimensions?: string[] };
type ChartKind = 'bar' | 'line' | 'area' | 'scatter' | 'pie' | 'donut' | 'stacked';
const colors = ['#176555', '#245b90', '#9a4616', '#71558a', '#447038', '#963e61', '#594b35', '#2c6f78'];

function timePosition(label: string) {
  const quarter = /^(\d{4})-Q([1-4])$/.exec(label);
  if (quarter) return Date.UTC(Number(quarter[1]), (Number(quarter[2]) - 1) * 3, 1);
  return Date.parse(label.length === 4 ? label + '-01-01' : label.length === 7 ? label + '-01' : label);
}

export function SpreadsheetChart({ values, timeline, additive, pivotColumns }: {
  values: ChartValue[]; timeline: boolean; additive: boolean; pivotColumns?: string[];
}) {
  const { t, locale, number } = useFeatureCopy();
  const [kind, setKind] = useState<ChartKind>('bar');
  const [category, setCategory] = useState('');
  const [focus, setFocus] = useState<number | null>(null);
  const [expanded, setExpanded] = useState(false);
  const [hiddenSeries, setHiddenSeries] = useState<string[]>([]);
  const dialog = useRef<HTMLDialogElement>(null);
  const points = values.filter(item => item.value !== null && item.label.toLowerCase().includes(category.trim().toLowerCase()))
    .map(item => ({ ...item, amount: Number(item.value) }));
  const visible = points.slice(0, 30);
  const validPie = additive && visible.length >= 2 && points.length === visible.length &&
    visible.length <= colors.length && visible.every(item => item.amount > 0);
  const validStack = additive && !!pivotColumns && pivotColumns.length >= 2 && pivotColumns.length <= colors.length;
  const mode = ((kind === 'pie' || kind === 'donut') && !validPie) || (kind === 'stacked' && !validStack) ? 'bar'
    : !timeline && (kind === 'line' || kind === 'area' || kind === 'scatter') ? 'bar' : kind;
  const minimum = Math.min(0, ...visible.map(item => item.amount));
  const maximum = Math.max(0, ...visible.map(item => item.amount));
  const scale = maximum - minimum || 1;
  const y = (value: number) => 175 - (value - minimum) * 155 / scale;
  const distance = 560 / Math.max(1, visible.length);
  const times = timeline && mode !== 'bar' ? visible.map(item => timePosition(item.label)) : [];
  const span = times.length > 1 && times.every((time, index) => Number.isFinite(time) && (index === 0 || time >= times[index - 1]))
    ? times[times.length - 1] - times[0] : 0;
  const x = (index: number) => span > 0 ? 30 + 550 * (times[index] - times[0]) / span : 25 + distance * (index + 0.5);
  const path = visible.map((item, index) => x(index) + ',' + y(item.amount)).join(' ');
  const sum = visible.reduce((total, item) => total + item.amount, 0);
  let boundary = 0;
  const slices = (mode === 'pie' || mode === 'donut') ? visible.map((item, index) => {
    const start = boundary;
    boundary += item.amount / sum * 100;
    return colors[index] + ' ' + start + '% ' + boundary + '%';
  }).join(', ') : '';
  const selected = focus === null ? undefined : visible[focus];

  const plot = <div className="chartGraphic" key={mode + ':' + category}>
    {mode === 'stacked' && pivotColumns ? <StackedPivotChart points={points} columns={pivotColumns} hidden={hiddenSeries}
      toggle={name => setHiddenSeries(items => items.includes(name) ? items.filter(item => item !== name) : [...items, name])} /> : <>
    {!!visible.length && (slices ? <div className={'spreadsheetPie' + (mode === 'donut' ? ' spreadsheetDonut' : '')}
      aria-hidden="true" style={{ background: 'conic-gradient(' + slices + ')' }} /> :
      <svg className="spreadsheetPlot" viewBox="0 0 610 200" aria-hidden="true">
        <line x1="25" x2="585" y1={y(0)} y2={y(0)} stroke="currentColor" />
        {mode === 'area' && <polygon fill={colors[0]} opacity="0.25"
          points={x(0) + ',' + y(0) + ' ' + path + ' ' + x(visible.length - 1) + ',' + y(0)} />}
        {(mode === 'line' || mode === 'area') && <polyline fill="none" strokeWidth="3" stroke={colors[0]} points={path} />}
        {visible.map((item, index) => mode === 'bar'
          ? <rect key={index} x={x(index) - distance * 0.34} y={Math.min(y(0), y(item.amount))}
              width={distance * 0.68} height={Math.max(1, Math.abs(y(0) - y(item.amount)))} fill={colors[0]}
              opacity={focus === null || focus === index ? 1 : 0.35}><title>{item.label}: {formatInterfaceDecimal(locale, item.value ?? '')}</title></rect>
          : <circle key={index} cx={x(index)} cy={y(item.amount)} r={focus === index ? 7 : 4} fill={colors[0]}>
            <title>{item.label}: {formatInterfaceDecimal(locale, item.value ?? '')}</title>
          </circle>)}
      </svg>)}
    {!!slices && <ul className="spreadsheetLegend">{visible.map((item, index) => <li key={index}>
      <button type="button" aria-pressed={focus === index} onClick={() => setFocus(focus === index ? null : index)}>
        <span aria-hidden="true" style={{ background: colors[index] }} /> <bdi>{item.label}</bdi>
      </button>
    </li>)}</ul>}</>}
  </div>;
  const exactValue = selected && <p role="status"><bdi>{selected.label}</bdi>{' · '}<bdi>{formatInterfaceDecimal(locale, selected.value ?? '')}</bdi></p>;

  return <figure className="spreadsheetChart" aria-label={t("Spreadsheet result chart")}>
    <figcaption>{t("Result chart")}</figcaption>
    <div className="comparisonToolbar">
      <label>{t("Chart type")}{' '}<select value={mode} onChange={event => setKind(event.target.value as ChartKind)}>
        <option value="bar">{t("Bar")}</option>
        {validStack && <option value="stacked">{t('Stacked bar')}</option>}
        {timeline && <><option value="line">{t("Line")}</option><option value="area">{t("Area")}</option><option value="scatter">{t("Scatter")}</option></>}
        {validPie && <><option value="pie">{t("Pie")}</option><option value="donut">{t("Donut")}</option></>}
      </select></label>
      <label>{t("Filter chart labels")}{' '}<input type="search" maxLength={90} value={category}
        onChange={event => { setCategory(event.target.value); setFocus(null); }} /></label>
      <label>{t("Inspect value")}{' '}<select value={focus ?? ''} onChange={event => setFocus(event.target.value === '' ? null : Number(event.target.value))}>
        <option value="">{t("Select a group")}</option>
        {visible.map((item, index) => <option key={index} value={index}>{item.label}</option>)}
      </select></label>
      <button type="button" disabled={!visible.length} onClick={() => { dialog.current?.showModal(); setExpanded(true); }}>{t('Open large chart')}</button>
    </div>
    {!expanded && exactValue}
    {!visible.length && <p>{t("No chart values match this filter.")}</p>}
    {points.length > visible.length && <p>{t("Showing the first")}{' '}{number.format(visible.length)}{' '}{t("chart groups. All results are available in the table.")}</p>}
    {!expanded && plot}
    <dialog className="chartDialog" ref={dialog} aria-label={t('Spreadsheet result chart')} onClose={() => setExpanded(false)}>
      <div className="paletteHeading"><h2>{t('Result chart')}</h2>
        <button type="button" onClick={() => dialog.current?.close()}>{t('Close')}</button></div>
      {expanded && <>{plot}{exactValue}<div className="spreadsheetTable" tabIndex={0} role="region" aria-label={t('Spreadsheet analysis results')}>
        <table><thead><tr><th scope="col">{t('Group')}</th><th scope="col">{t('Value')}</th></tr></thead>
          <tbody>{visible.map((item, index) => <tr key={index}>
            <th scope="row" dir="auto">{item.label}</th><td><bdi>{formatInterfaceDecimal(locale, item.value ?? '')}</bdi></td>
          </tr>)}</tbody></table>
      </div></>}
    </dialog>
  </figure>;
}

function StackedPivotChart({ points, columns, hidden, toggle }: {
  points: (ChartValue & { amount: number })[]; columns: string[]; hidden: string[]; toggle: (column: string) => void;
}) {
  const { t, locale } = useFeatureCopy();
  const groups = [...new Set(points.flatMap(point => point.dimensions?.[0] ?? []))].slice(0, 30);
  const grouped = new Map<string, (typeof points)[number][]>();
  for (const point of points) {
    const [group, series] = point.dimensions ?? [];
    if (group === undefined || series === undefined || hidden.includes(series) || !groups.includes(group)) continue;
    const entries = grouped.get(group) ?? [];
    entries.push(point);
    grouped.set(group, entries);
  }
  const segments = groups.map(group => {
    let positive = 0;
    let negative = 0;
    return (grouped.get(group) ?? []).map(point => {
      const start = point.amount < 0 ? negative : positive;
      if (point.amount < 0) negative += point.amount;
      else positive += point.amount;
      return { point, start, end: start + point.amount };
    });
  });
  const stops = segments.flatMap(group => group.map(segment => segment.end));
  const minimum = Math.min(0, ...stops);
  const maximum = Math.max(0, ...stops);
  const y = (value: number) => 175 - (value - minimum) * 155 / (maximum - minimum || 1);
  const width = 560 / Math.max(1, groups.length);
  return <>
    <svg className="spreadsheetPlot" viewBox="0 0 610 200" aria-hidden="true">
      <line x1="25" x2="585" y1={y(0)} y2={y(0)} stroke="currentColor" />
      {segments.map((group, groupIndex) => group.map(({ point, start, end }, index) => <rect key={groupIndex + ':' + index}
        x={25 + width * (groupIndex + .16)} y={Math.min(y(start), y(end))} width={width * .68} height={Math.abs(y(start) - y(end))}
        fill={colors[columns.indexOf(point.dimensions?.[1] ?? '')]}>
        <title>{point.label}: {formatInterfaceDecimal(locale, point.value ?? '')}</title>
      </rect>))}
    </svg>
    <ul className="spreadsheetLegend" aria-label={t('Visible series')}>{columns.map((column, index) => <li key={column}>
      <button type="button" aria-pressed={!hidden.includes(column)} onClick={() => toggle(column)}>
        <span aria-hidden="true" style={{ background: colors[index] }} /> <bdi>{column}</bdi>
      </button>
    </li>)}</ul>
  </>;
}
