'use client';

import { formatInterfaceDate, useFeatureCopy } from './interface-language';

import { useEffect, useRef, useState } from 'react';

type Comment = {
  id: number; body: string | null; author_name: string | null; mine: boolean;
  resolved_at: string | null; created_at: string; updated_at: string; deleted_at: string | null;
  mentions: string[];
};
type ReplyPage = { comments: { data: Comment[]; next_page_url: string | null }; unresolved: number | null };
type Request = <T>(path: string, method?: string, body?: object) => Promise<T>;
type Member = { id: number; name: string };
type History = { data: { id: number; action: 'posted' | 'replied' | 'edited' | 'removed' | 'resolved' | 'reopened';
  created_at: string; comment_id: number }[]; next_page_url: string | null };

export function DiscussionDialog({ path, title, name, canModerate, request, close }: {
  path: string; title: string; name: string; canModerate: boolean; request: Request; close: () => void;
}) {
  const { t } = useFeatureCopy();
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const element = dialog.current;
    const opener = document.activeElement;
    element?.showModal();
    return () => {
      element?.close();
      if (opener instanceof HTMLElement && opener.isConnected) opener.focus();
    };
  }, []);
  return <dialog className="documentPreview" ref={dialog} aria-labelledby="discussion-title" onCancel={event => {
    event.preventDefault(); close();
  }}>
    <header>
      <h2 id="discussion-title">{title}</h2>
      <button type="button" autoFocus onClick={close}>{t("Close discussion")}</button>
    </header>
    <p dir="auto">{name}</p>
    <CommentList path={path} request={request} canModerate={canModerate} />
  </dialog>;
}

function CommentList({ path, parent, request, canModerate, allowPosting = true }: {
  path: string; parent?: number; request: Request; canModerate: boolean; allowPosting?: boolean;
}) {
  const { t, date, number: numberFormat } = useFeatureCopy();
  const [result, setResult] = useState<ReplyPage | null>(null);
  const [number, setNumber] = useState(1);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [draft, setDraft] = useState('');
  const [editing, setEditing] = useState<number | null>(null);
  const [editText, setEditText] = useState('');
  const [expanded, setExpanded] = useState<number | null>(null);
  const [mentionTerm, setMentionTerm] = useState('');
  const [suggestions, setSuggestions] = useState<Member[]>([]);
  const [mentions, setMentions] = useState<Member[]>([]);
  const [events, setEvents] = useState<History | null>(null);
  const [historyPage, setHistoryPage] = useState(1);

  async function load(page: number) {
    const query = new URLSearchParams({ page: String(page), ...(parent ? { parent_id: String(parent) } : {}) });
    setResult(await request<ReplyPage>(path + '?' + query));
    setNumber(page);
  }

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError('');
    try { await action(); }
    catch (problem) {
      const status = problem instanceof Error && 'status' in problem ? problem.status : 0;
      if (status === 401 || status === 403 || status === 404) {
        setResult(null);
        setExpanded(null);
        setEditing(null);
        setEditText('');
        setDraft('');
        setSuggestions([]);
        setMentions([]);
        setEvents(null);
      }
      setError(problem instanceof Error ? problem.message : t("The discussion request failed."));
    } finally { setBusy(false); }
  }

  function loadHistory(page: number) {
    void run(async () => {
      setEvents(await request<History>(path + '/history?page=' + page));
      setHistoryPage(page);
    });
  }

  function update(id: number, method: string, body?: object) {
    void run(async () => {
      await request(path + '/' + id, method, body);
      setEditing(null);
      setEditText('');
      await load(number);
    });
  }

  return <section aria-label={parent ? (t("Replies")) : (t("Discussion threads"))}>
    <button type="button" disabled={busy} onClick={() => void run(() => load(1))}>{parent ? (t("Load replies")) : (t("Load discussion"))}</button>
    {!parent && <button type="button" disabled={busy} onClick={() => loadHistory(1)}>{t("Load discussion history")}</button>}
    {events && <section aria-label={t("Discussion history")}>
      {events.data.length ? <ul>{events.data.map(event => <li key={event.id}>{t("Comment #")}{' '}{numberFormat.format(event.comment_id)}
        {' '}{t(event.action)} · <time>{formatInterfaceDate(date, event.created_at)}</time>
      </li>)}</ul> : <p>{t("No discussion history yet.")}</p>}
      {historyPage > 1 && <button type="button" disabled={busy} onClick={() => loadHistory(historyPage - 1)}>{t("Previous history page")}</button>}
      {events.next_page_url && <button type="button" disabled={busy} onClick={() => loadHistory(historyPage + 1)}>{t("Next history page")}</button>}
    </section>}
    {busy && <p role="status">{t("Working…")}</p>}
    {error && <p role="alert">{error}</p>}
    {!parent && result?.unresolved != null && <p>{numberFormat.format(result.unresolved)}{' '}{t("unresolved")}</p>}
    {result?.comments.data.length === 0 && <p>{parent ? (t("No replies yet.")) : (t("No discussion threads on this page."))}</p>}
    {result?.comments.data.map(comment => <article key={comment.id} className="documentDiscussionComment">
      {comment.deleted_at ? <p>{t("Comment removed.")}</p> : <>
        <p><bdi>{comment.author_name ?? (t("Former member"))}</bdi> · <time>{formatInterfaceDate(date, comment.created_at)}</time></p>
        {editing === comment.id ? <form onSubmit={event => {
          event.preventDefault(); update(comment.id, 'PATCH', { body: editText });
        }}>
          <label>{t("Edit comment")}<textarea value={editText} onChange={event => setEditText(event.target.value)} maxLength={3000} dir="auto" required /></label>
          <button disabled={busy || !editText.trim()}>{t("Save comment")}</button>
          <button type="button" onClick={() => setEditing(null)}>{t("Cancel editing")}</button>
        </form> : <p dir="auto">{comment.body}</p>}
        {comment.mentions.length > 0 && <p>{t("Mentions:")}{' '}{comment.mentions.map((name, index) => <bdi key={index}>{index ? ', ' : ''}@{name}</bdi>)}</p>}
        {comment.mine && <>
          <button type="button" disabled={busy} onClick={() => { setEditing(comment.id); setEditText(comment.body ?? ''); }}>{t("Edit")}</button>
          <button type="button" disabled={busy} onClick={() => {
            if (window.confirm(t("Remove this comment? Replies will remain."))) update(comment.id, 'DELETE');
          }}>{t("Remove")}</button>
        </>}
        {!parent && comment.resolved_at && <span>{' '}{t("Resolved")}</span>}
        {!parent && (comment.mine || canModerate) && <button type="button" disabled={busy}
          onClick={() => update(comment.id, 'PATCH', { resolved: !comment.resolved_at })}>
          {comment.resolved_at ? (t("Reopen thread")) : (t("Resolve thread"))}
        </button>}
      </>}
      {!parent && <button type="button" aria-expanded={expanded === comment.id} disabled={busy}
        onClick={() => setExpanded(expanded === comment.id ? null : comment.id)}>
        {expanded === comment.id ? (t("Hide replies")) : (t("View replies"))}
      </button>}
      {!parent && expanded === comment.id && <CommentList key={comment.id} path={path} parent={comment.id} request={request}
        canModerate={canModerate} allowPosting={!comment.resolved_at && !comment.deleted_at} />}
    </article>)}
    {result && number > 1 && <button type="button" disabled={busy} onClick={() => void run(() => load(number - 1))}>{t("Previous page")}</button>}
    {result?.comments.next_page_url && <button type="button" disabled={busy} onClick={() => void run(() => load(number + 1))}>{t("Next page")}</button>}
    {result && allowPosting && <form onSubmit={event => {
      event.preventDefault();
      void run(async () => {
        await request(path, 'POST', { body: draft, mentions: mentions.map(member => member.id), ...(parent ? { parent_id: parent } : {}) });
        setDraft('');
        setMentions([]);
        setSuggestions([]);
        setMentionTerm('');
        await load(1);
      });
    }}>
      <label>{parent ? (t("Reply")) : (t("Start a discussion"))}<textarea value={draft} onChange={event => setDraft(event.target.value)} maxLength={3000} dir="auto" required /></label>
      <label>{t("Mention a workspace member")}<input value={mentionTerm} maxLength={100} onChange={event => {
        setMentionTerm(event.target.value); setSuggestions([]);
      }} /></label>
      <button type="button" disabled={busy || mentionTerm.trim().length < 2 || mentions.length >= 5} onClick={() => void run(async () => {
        setSuggestions(await request<Member[]>(path + '/mentions?' + new URLSearchParams({ q: mentionTerm.trim() })));
      })}>{t("Find eligible members")}</button>
      {suggestions.length > 0 && <ul aria-label={t("Eligible mentions")}>{suggestions.map(member => <li key={member.id}>
        <button type="button" disabled={busy || mentions.length >= 5 || mentions.some(item => item.id === member.id)} onClick={() => {
          setMentions(items => [...items, member]);
          setSuggestions([]);
          setMentionTerm('');
        }}><bdi>{member.name}</bdi></button>
      </li>)}</ul>}
      {mentions.length > 0 && <ul aria-label={t("Selected mentions")}>{mentions.map(member => <li key={member.id}>
        <button type="button" disabled={busy} onClick={() => setMentions(items => items.filter(item => item.id !== member.id))}>{t("Remove mention of")}{' '}<bdi>{member.name}</bdi>
        </button>
      </li>)}</ul>}
      <button disabled={busy || !draft.trim()}>{parent ? (t("Post reply")) : (t("Post comment"))}</button>
    </form>}
  </section>;
}
