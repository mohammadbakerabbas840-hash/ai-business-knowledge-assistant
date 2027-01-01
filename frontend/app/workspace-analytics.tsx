import { interfaceFormattingLocale } from './interface-copy';
import { formatInterfaceDate, useFeatureCopy } from './interface-language';
type Frequency = { requests: number | string };

export type UsageReport = {
  days: number;
  from: string;
  requests: number;
  active_users: number;
  average_latency_ms: number | null;
  p95_latency_ms: number | null;
  generation_tokens: number | null;
  estimated_generation_cost_microusd: number | null;
  cost_observations: number;
  providers?: { provider: 'openai' | 'gemini'; requests: number; generation_tokens: number | null;
    estimated_generation_cost_microusd: number | null; cost_observations: number }[];
  documents: number;
  failed_documents: number;
  conversations: number;
  daily: (Frequency & { day: string })[];
  models: (Frequency & { model: string })[];
  intents: (Frequency & { intent: string })[];
  outcomes: (Frequency & { outcome: string })[];
  feedback: { rating: string; responses: number | string }[];
};

export function WorkspaceAnalytics({ report, busy, onRange, onExport, onClose }: {
  report: UsageReport; busy: boolean; onRange: (days: number) => void; onExport: () => void; onClose: () => void;
}) {
  const { t, locale, number } = useFeatureCopy();
  const formattingLocale = interfaceFormattingLocale(locale);
  const dayFormat = new Intl.DateTimeFormat(formattingLocale, { dateStyle: 'medium', timeZone: 'UTC' });
  const dollars = new Intl.NumberFormat(formattingLocale, { style: 'currency', currency: 'USD', minimumFractionDigits: 2, maximumFractionDigits: 6 });
  const highest = Math.max(1, ...report.daily.map(row => Number(row.requests)));
  const costs = report.estimated_generation_cost_microusd;
  const metrics = [
    [t('Chat requests'), number.format(report.requests)], [t('Active accounts'), number.format(report.active_users)],
    [t('Conversations now'), number.format(report.conversations)], [t('Documents now'), number.format(report.documents)],
    [t('Failed documents now'), number.format(report.failed_documents)],
    [t('Average response'), report.average_latency_ms === null ? '—' : number.format(report.average_latency_ms) + ' ms'],
    [t('P95 response'), report.p95_latency_ms === null ? '—' : number.format(report.p95_latency_ms) + ' ms'],
    [t('Known generation tokens'), report.generation_tokens === null ? '—' : number.format(report.generation_tokens)],
    [t('Estimated known generation cost'), costs === null ? '—' : dollars.format(costs / 1_000_000)],
  ];
  const groups = [
    { name: t('Models'), rows: report.models.map(row => [row.model, row.requests]) },
    { name: t('Question categories'), rows: report.intents.map(row => [row.intent, row.requests]) },
    { name: t('Outcomes'), rows: report.outcomes.map(row => [row.outcome, row.requests]) },
    { name: t('Feedback'), rows: report.feedback.map(row => [row.rating, row.responses]) },
  ];
  return <section className="comparisonPanel" aria-labelledby="analytics-title">
    <div className="comparisonToolbar">
      <h2 id="analytics-title">{t("Workspace analytics")}</h2>
      <label>{t("Period")}{' '}<select value={report.days} disabled={busy} onChange={event => onRange(Number(event.target.value))}>
        {[7, 30, 90].map(days => <option key={days} value={days}>{days}{' '}{t("days")}</option>)}
      </select></label>
      <button type="button" disabled={busy} onClick={onExport}>{t("Export JSON")}</button>
      <button type="button" disabled={busy} onClick={onClose}>{t("Close")}</button>
    </div>
    <dl className="analyticsMetrics">{metrics.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
    {report.cost_observations < report.requests && <p className="muted">{t("Cost data is available for")}{' '}{report.cost_observations}{' '}{t("of")}{' '}{report.requests}{' '}{t("recorded requests.")}</p>}
    {!!report.providers?.length && <div className="spreadsheetTable" tabIndex={0} role="region" aria-label={t('Generation by provider')}>
      <table><caption>{t('Generation by provider')}</caption><thead><tr>
        <th scope="col">{t('Provider')}</th><th scope="col">{t('Known generation tokens')}</th>
        <th scope="col">{t('Estimated known generation cost')}</th><th scope="col">{t('Requests with a cost estimate')}</th>
      </tr></thead><tbody>{report.providers.map(row => <tr key={row.provider}>
        <th scope="row">{t(row.provider === 'gemini' ? 'Google Gemini' : 'OpenAI')}</th>
        <td>{row.generation_tokens === null ? '—' : number.format(row.generation_tokens)}</td>
        <td>{row.estimated_generation_cost_microusd === null ? '—' : dollars.format(row.estimated_generation_cost_microusd / 1_000_000)}</td>
        <td>{number.format(row.cost_observations)} / {number.format(row.requests)}</td>
      </tr>)}</tbody></table>
    </div>}
    <h3>{t("Daily chat requests")}</h3>
    {report.daily.length ? <ul className="analyticsBars">{report.daily.map(row => <li key={row.day}>
      <span>{formatInterfaceDate(dayFormat, row.day)}</span><meter min={0} max={highest} value={Number(row.requests)}
        aria-label={t("Requests on") + " " + formatInterfaceDate(dayFormat, row.day)} /><span>{number.format(Number(row.requests))}</span>
    </li>)}</ul> : <p className="muted">{t("No recorded chat requests in this period.")}</p>}
    <div className="analyticsGroups">{groups.map(group => <section key={group.name}>
      <h3>{group.name}</h3>
      {group.rows.length ? <dl>{group.rows.map(([name, count]) => <div key={name}><dt>{String(name).replaceAll('_', ' ')}</dt><dd>{count}</dd></div>)}</dl>
        : <p className="muted">{t("No observations.")}</p>}
    </section>)}</div>
  </section>;
}
