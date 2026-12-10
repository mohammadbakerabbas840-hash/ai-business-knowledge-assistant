import { useFeatureCopy } from './interface-language';
type Excerpt = { location: string; position: number; text: string; truncated: boolean };
type Change = {
  kind: 'added' | 'removed' | 'modified';
  before: Excerpt[];
  after: Excerpt[];
  before_count: number;
  after_count: number;
  numeric_change: { before: string; after: string; delta: string } | null;
};
export type ComparisonReport = {
  baseline_id: string;
  documents: { id: string; name: string; version_number?: number | null }[];
  comparisons: { document_id: string; counts: Record<Change['kind'], number>; changes: Change[]; omitted_changes: number }[];
};

function Excerpts({ title, rows, count }: { title: string; rows: Excerpt[]; count: number }) {
  const { t } = useFeatureCopy();
  return <div className="diffSide">
    <strong dir="auto">{title}</strong>
    {!rows.length && <p className="muted">{t("No passage on this side.")}</p>}
    {rows.map(row => <figure key={row.position}>
      <figcaption dir="auto">{row.location}{' '}{t("· Passage")}{' '}{row.position}</figcaption>
      <blockquote dir="auto">{row.text}{row.truncated ? '…' : ''}</blockquote>
    </figure>)}
    {count > rows.length && <small>{count - rows.length}{' '}{t("more passages in this block.")}</small>}
  </div>;
}

export function DocumentComparison({ report, busy, onClose, onExport }: {
  report: ComparisonReport; busy: boolean; onClose: () => void; onExport: () => void;
}) {
  const { t } = useFeatureCopy();
  const names = new Map(report.documents.map(document => [
    document.id, document.version_number ? `${document.name} · Version ${document.version_number}` : document.name,
  ]));
  const baseline = names.get(report.baseline_id) ?? 'Baseline';
  return <section className="comparisonPanel" aria-labelledby="comparison-heading">
    <div className="comparisonToolbar">
      <h2 id="comparison-heading">{t("Document comparison")}</h2>
      <button type="button" disabled={busy} onClick={onExport}>{t("Export JSON")}</button>
      <button type="button" disabled={busy} onClick={onClose}>{t("Close")}</button>
    </div>
    <p className="muted">{t("Compares indexed passages. The first selected document is the baseline.")}</p>
    {report.comparisons.map(target => {
      const name = names.get(target.document_id) ?? 'Comparison document';
      const changed = target.counts.added + target.counts.removed + target.counts.modified;
      return <article key={target.document_id} className="comparisonTarget">
        <h3 dir="auto">{baseline} / {name}</h3>
        <p>{target.counts.added}{' '}{t("added ·")}{' '}{target.counts.removed}{' '}{t("removed ·")}{' '}{target.counts.modified}{' '}{t("modified blocks")}</p>
        {!changed && <p>{t("No changes in indexed text.")}</p>}
        {target.changes.map((change, index) => <section className="diffBlock" key={index}>
          <h4>{change.kind}</h4>
          {change.numeric_change && <p>{t("Number changed from")}{' '}<bdi>{change.numeric_change.before}</bdi>{' '}{t("to")}{' '}<bdi>{change.numeric_change.after}</bdi>{' '}{t("· Difference")}{' '}<bdi>{change.numeric_change.delta}</bdi></p>}
          <div className="diffGrid">
            <Excerpts title={baseline} rows={change.before} count={change.before_count} />
            <Excerpts title={name} rows={change.after} count={change.after_count} />
          </div>
        </section>)}
        {target.omitted_changes > 0 && <p className="muted">{target.omitted_changes}{' '}{t("additional change blocks are outside the excerpt limit.")}</p>}
      </article>;
    })}
  </section>;
}
