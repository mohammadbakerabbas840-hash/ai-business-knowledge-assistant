import { useFeatureCopy } from './interface-language';
import { useState } from 'react';

type Passage = { document_id: string; position: number; location: string; text: string; name: string };
export type SearchRequest = {
  query: string; mode: 'keyword' | 'vector' | 'hybrid'; page: number;
  file_type?: string; from?: string; to?: string; knowledge_base_id?: string;
};

export type SearchResults = {
  passages: Passage[];
  has_more: boolean;
  documents: { id: number; name: string; folder: string | null; status: string }[];
  knowledge_bases: { id: number; name: string; department: string | null }[];
  conversations: { id: number; title: string }[];
  shared_conversations?: { id: number; title: string; unresolved_discussions: number | null }[];
  reports: { id: number; title: string }[];
};

export type SearchKind = 'documents' | 'knowledge_bases' | 'conversations' | 'shared_conversations' | 'reports';

export function WorkspaceSearch({ results, submitted, recent, busy, bases, semantic, onSearch, onOpen, onPreview, onClose }: {
  results: SearchResults | null;
  submitted: SearchRequest | null;
  recent: string[];
  busy: boolean;
  bases: { id: number; name: string }[];
  semantic: boolean;
  onSearch: (request: SearchRequest) => void;
  onOpen: (kind: SearchKind, id: number) => void;
  onPreview: (passage: Passage) => void;
  onClose: () => void;
}) {
  const { t, number } = useFeatureCopy();
  const status = new Map([['ready', t('Ready')], ['pending', t('Pending')], ['processing', t('Processing')],
    ['failed', t('Failed')], ['deleting', t('Deleting')]]);
  const [query, setQuery] = useState(submitted?.query ?? '');
  const [mode, setMode] = useState<SearchRequest['mode']>(semantic ? submitted?.mode ?? 'keyword' : 'keyword');
  const groups = results && [
    { kind: 'documents' as const, title: t("Documents"), items: results.documents.map(item => ({ id: item.id, label: item.name, detail: item.folder ?? status.get(item.status) ?? null })) },
    { kind: 'knowledge_bases' as const, title: t("Knowledge bases"), items: results.knowledge_bases.map(item => ({ id: item.id, label: item.name, detail: item.department })) },
    { kind: 'conversations' as const, title: t('Conversations'), items: results.conversations.map(item => ({ id: item.id, label: item.title, detail: null })) },
    { kind: 'shared_conversations' as const, title: t("Shared conversations"), items: (results.shared_conversations ?? []).map(item => ({
      id: item.id, label: item.title, detail: item.unresolved_discussions == null ? null : number.format(item.unresolved_discussions) + ' ' + t('unresolved discussions'),
    })) },
    { kind: 'reports' as const, title: t('Reports'), items: results.reports.map(item => ({ id: item.id, label: item.title, detail: null })) },
  ];
  const matches = groups?.filter(group => group.items.length) ?? [];
  return <section className="comparisonPanel" aria-labelledby="workspace-search-title">
    <div className="comparisonToolbar"><h2 id="workspace-search-title">{t("Workspace search")}</h2>
      <button type="button" disabled={busy} onClick={onClose}>{t("Close")}</button></div>
    <form className="comparisonToolbar" onSubmit={event => {
      event.preventDefault();
      const form = new FormData(event.currentTarget);
      const optional = Object.fromEntries(['file_type', 'from', 'to', 'knowledge_base_id']
        .map(field => [field, form.get(field)]).filter(([, value]) => value));
      onSearch({ ...optional, query: query.trim(), mode: semantic ? mode : 'keyword', page: 1 });
    }}>
      <label>{t("Search term")}{' '}<input id="workspace-search-input" value={query} onChange={event => setQuery(event.target.value)} dir="auto" minLength={2} maxLength={120} list="recent-searches" required /></label>
      <datalist id="recent-searches">{recent.map(term => <option key={term} value={term} />)}</datalist>
      <label>{t("Search mode")}{' '}<select value={mode} onChange={event => setMode(event.target.value as SearchRequest['mode'])}>
        <option value="keyword">{t("Keyword")}</option>
        {semantic && <><option value="vector">{t("Semantic")}</option><option value="hybrid">{t("Hybrid")}</option></>}
      </select></label>
      <label>{t("File type")}{' '}<select name="file_type" defaultValue={submitted?.file_type ?? ''}><option value="">{t("All types")}</option>
        {['pdf', 'docx', 'txt', 'csv', 'xlsx', 'pptx', 'md'].map(type => <option value={type} key={type}>{type.toUpperCase()}</option>)}
      </select></label>
      <label>{t("Knowledge base")}{' '}<select name="knowledge_base_id" defaultValue={submitted?.knowledge_base_id ?? ''}><option value="">{t("All knowledge bases")}</option>
        {bases.map(base => <option value={base.id} key={base.id}>{base.name}</option>)}
      </select></label>
      <label>{t("Uploaded from")}{' '}<input type="date" name="from" defaultValue={submitted?.from} /></label>
      <label>{t("Uploaded to")}{' '}<input type="date" name="to" defaultValue={submitted?.to} /></label>
      <button disabled={busy || query.trim().length < 2}>{t("Search")}</button>
    </form>
    <div role="status">
      {busy ? <p>{t("Searching authorized content…")}</p> : results && (
        !matches.length && !results.passages.length ? <p>{t("No matching items in this workspace.")}</p>
          : <span className="visuallyHidden">{t("Search results displayed")} {number.format(
            matches.reduce((total, group) => total + group.items.length, results.passages.length)
          )}</span>
      )}
    </div>
    {results && submitted && results.passages.length > 0 && <section>
      <h3>{t("Matching passages")}</h3>
      <ul className="workspaceSearchResults">{results.passages.map(passage => <li key={passage.document_id + ':' + passage.position}>
        <button type="button" disabled={busy} onClick={() => onPreview(passage)} dir="auto">{passage.name} · {passage.location}</button>
        <p dir="auto">{highlight(passage.text, submitted.query)}</p>
      </li>)}</ul>
      {submitted.page > 1 && <button disabled={busy} onClick={() => onSearch({ ...submitted, page: submitted.page - 1 })}>{t("Previous passages")}</button>}
      {results.has_more && <button disabled={busy} onClick={() => onSearch({ ...submitted, page: submitted.page + 1 })}>{t("Next passages")}</button>}
    </section>}
    {matches.map(group => <section key={group.kind}>
      <h3>{group.title}</h3>
      <ul className="workspaceSearchResults">{group.items.map(item => <li key={item.id}>
        <button type="button" disabled={busy} dir="auto" onClick={() => onOpen(group.kind, item.id)}>
          {item.label}{item.detail && <small>{item.detail}</small>}
        </button>
      </li>)}</ul>
    </section>)}
  </section>;
}

function highlight(text: string, query: string) {
  const words = [...new Set(query.match(/[\p{L}\p{N}]{2,}/gu))].sort((a, b) => b.length - a.length);
  if (!words.length) return text;
  const pattern = new RegExp('(' + words.join('|') + ')', 'giu');
  return text.split(pattern).map((part, index) => index % 2 ? <mark key={index}>{part}</mark> : part);
}
