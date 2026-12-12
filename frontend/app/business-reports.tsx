import { useFeatureCopy } from './interface-language';
import { useId, useState } from 'react';
import { AnswerContent } from './answer-content';

const templates = {
  executive: 'Executive summary', performance: 'Performance report', policy: 'Policy summary',
  research: 'Research report', department: 'Department report', comparison: 'Document comparison',
} as const;

export type ReportSummary = { id: number; title: string; template: keyof typeof templates };
export type ReportDraft = ReportSummary & {
  body: string;
  model: string;
  edited_at: string | null;
  sources: { id: number; name: string; excerpt: string; location: string }[];
};

function Editor({ draft, busy, onSave, onExport, onDelete }: {
  draft: ReportDraft; busy: boolean; onSave: (title: string, body: string) => void;
  onExport: () => void; onDelete: () => void;
}) {
  const { t } = useFeatureCopy();
  const [title, setTitle] = useState(draft.title);
  const [body, setBody] = useState(draft.body);
  const [preview, setPreview] = useState(false);
  const evidenceId = useId();
  const dirty = title !== draft.title || body !== draft.body;
  return <>
    <h3>{t("Draft preview")}</h3>
    <p className="muted">{draft.edited_at ? (t("User-edited draft. Verify edited claims against the sources.")) : (t("Verify the draft against its sources before sharing."))}</p>
    <form className="reportEditor" onSubmit={event => { event.preventDefault(); onSave(title, body); }}>
      <label>{t("Title")}<input value={title} onChange={event => setTitle(event.target.value)} required maxLength={120} dir="auto" /></label>
      <label>{t("Report text")}<textarea value={body} onChange={event => setBody(event.target.value)} required maxLength={16000} rows={9} dir="auto" /></label>
      <div className="comparisonToolbar">
        <button type="button" aria-expanded={preview} onClick={() => setPreview(value => !value)}>{t('Preview edited text')}</button>
        <button disabled={busy || !dirty}>{t("Save edits")}</button>
        <button type="button" disabled={busy || dirty} onClick={onExport}>{t("Download DOCX")}</button>
        <button type="button" disabled={busy} onClick={onDelete}>{t("Delete draft")}</button>
      </div>
    </form>
    {preview && <section className="reportReading">
      <h3 dir="auto">{title}</h3>
      <AnswerContent text={body} citations={draft.sources.map(source => source.id)} outline onCitation={id => {
        const target = document.getElementById(evidenceId + '-' + id);
        if (target instanceof HTMLDetailsElement) {
          target.open = true;
          target.querySelector('summary')?.focus();
        }
      }} />
    </section>}
    {draft.sources.map(source => <details key={source.id} id={evidenceId + '-' + source.id}>
      <summary dir="auto">[{source.id}] {source.name} · {source.location}</summary>
      <p dir="auto">{source.excerpt}</p>
    </details>)}
  </>;
}

export function BusinessReports({ reports, draft, busy, selected, onGenerate, onOpen, onSave, onExport, onDelete, onClose }: {
  reports: ReportSummary[]; draft: ReportDraft | null; busy: boolean; selected: number;
  onGenerate: (template: string) => void; onOpen: (id: number) => void;
  onSave: (title: string, body: string) => void; onExport: () => void; onDelete: () => void; onClose: () => void;
}) {
  const { t } = useFeatureCopy();
  const [template, setTemplate] = useState('executive');
  return <section className="comparisonPanel" aria-labelledby="reports-title">
    <div className="comparisonToolbar"><h2 id="reports-title">{t("Business reports")}</h2><button disabled={busy} onClick={onClose}>{t("Close")}</button></div>
    <form className="comparisonToolbar" onSubmit={event => { event.preventDefault(); onGenerate(template); }}>
      <label>{t("Template")}{' '}<select value={template} onChange={event => setTemplate(event.target.value)}>
        {Object.entries(templates).map(([id, label]) => <option key={id} value={id}>{t(label)}</option>)}
      </select></label>
      <button disabled={busy || selected < (template === 'comparison' ? 2 : 1) || selected > 10}>{t("Generate draft")}</button>
    </form>
    <p className="muted">{t("Select up to ten current, published documents. Local mode assembles excerpts. A configured model writes a cited narrative.")}</p>
    {reports.length > 0 && <ul className="reportCards" aria-label={t('Recent reports')}>
      {reports.slice(0, 3).map(report => <li key={report.id}>
        <button type="button" disabled={busy} aria-current={draft?.id === report.id ? 'true' : undefined} onClick={() => onOpen(report.id)}>
          <bdi>{report.title}</bdi><small>{t(templates[report.template])}</small>
        </button>
      </li>)}
    </ul>}
    {reports.length > 3 && <label>{t("Open saved draft")}{' '}<select value={draft?.id ?? ''} disabled={busy}
      onChange={event => { if (event.target.value) onOpen(Number(event.target.value)); }}>
      <option value="">{t("Choose a draft")}</option>
      {reports.map(report => <option key={report.id} value={report.id}>{report.title}</option>)}
    </select></label>}
    {draft && <Editor key={draft.id} draft={draft} busy={busy} onSave={onSave} onExport={onExport} onDelete={onDelete} />}
  </section>;
}
