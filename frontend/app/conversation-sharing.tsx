'use client';

import { formatInterfaceDate, useFeatureCopy } from './interface-language';

import { useRef, useState } from 'react';

type Thread = { id: number; title: string };
type Recipient = { id: number; name: string; shared_at: string | null };
type ShareEvent = { id: number; recipient_id: number; action: 'granted' | 'revoked' | 'updated'; created_at: string };
type Page<T> = { data: T[]; last_page: number };
export type SharedThread = Thread & { messages: { id: number; role: string; content: string; sources?: {
  id: number; name?: string; document_id: string; location: string; excerpt: string;
}[] | null }[] };

export function ConversationSharing({ conversation, request, openOwned, exportSnapshot, initialSnapshot, openDiscussion }: {
  conversation: number | null;
  request: <T>(path: string, method?: string, body?: object) => Promise<T>;
  openOwned: (id: number) => void;
  exportSnapshot: (snapshot: SharedThread) => void;
  initialSnapshot: SharedThread | null;
  openDiscussion: (thread: Thread) => void;
}) {
  const { t, date, number } = useFeatureCopy();
  const [incoming, setIncoming] = useState<Page<Thread> | null>(null);
  const [outgoing, setOutgoing] = useState<Page<Thread> | null>(null);
  const [outgoingPage, setOutgoingPage] = useState(1);
  const [recipients, setRecipients] = useState<Page<Recipient> | null>(null);
  const [events, setEvents] = useState<Page<ShareEvent> | null>(null);
  const [eventPage, setEventPage] = useState(1);
  const [opened, setOpened] = useState<SharedThread | null>(initialSnapshot);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('');
  const [query, setQuery] = useState('');
  const [sharedQuery, setSharedQuery] = useState('');
  const [submittedSharedQuery, setSubmittedSharedQuery] = useState('');
  const [page, setPage] = useState(1);
  const [memberPage, setMemberPage] = useState(1);
  const shareDialog = useRef<HTMLDialogElement>(null);
  const [managing, setManaging] = useState(false);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError('');
    setNotice('');
    try { await action(); }
    catch (reason) { setError(reason instanceof Error ? reason.message : t("This request could not be completed.")); }
    finally { setBusy(false); }
  }

  const shares = '/conversations/' + conversation + '/shares';
  async function loadMembers(number: number) {
    const result = await request<Page<Recipient>>(shares + '?' + new URLSearchParams({ q: query.trim(), page: String(number) }));
    setRecipients(result);
    setMemberPage(number);
  }

  function loadIncoming(number: number, term = submittedSharedQuery) {
    void run(async () => {
      setOpened(null);
      setIncoming(null);
      setIncoming(await request<Page<Thread>>('/shared-conversations?' + new URLSearchParams({ page: String(number), q: term })));
      setPage(number);
      setSubmittedSharedQuery(term);
    });
  }

  async function loadHistory(number: number) {
    setEvents(await request<Page<ShareEvent>>('/conversations/' + conversation + '/share-history?page=' + number));
    setEventPage(number);
  }

  function loadOutgoing(number: number) {
    void run(async () => {
      setOutgoing(await request<Page<Thread>>('/outgoing-conversation-shares?page=' + number));
      setOutgoingPage(number);
    });
  }

  return <section className="comparisonPanel" aria-label={t("Conversation sharing")} aria-busy={busy}>
    <h2>{t("Shared with me")}</h2>
    <form className="comparisonToolbar" onSubmit={event => { event.preventDefault(); loadIncoming(1, sharedQuery.trim()); }}>
      <label>{t("Search shared conversation titles")}<input value={sharedQuery} maxLength={100} disabled={busy}
        onChange={event => setSharedQuery(event.target.value)} /></label>
      <button disabled={busy}>{t("Search shared conversations")}</button>
    </form>
    {incoming?.data.length === 0 && <p>{t("No shared conversations are available.")}</p>}
    {incoming?.data.map(item => <button type="button" key={item.id} disabled={busy} dir="auto" onClick={() => void run(async () => {
      setOpened(null);
      setOpened(await request<SharedThread>('/shared-conversations/' + item.id));
    })}>{item.title}</button>)}
    {incoming && page > 1 && <button type="button" disabled={busy} onClick={() => loadIncoming(page - 1)}>{t("Previous shared conversations")}</button>}
    {incoming && page < incoming.last_page && <button type="button" disabled={busy} onClick={() => loadIncoming(page + 1)}>{t("Next shared conversations")}</button>}
    {opened && <section aria-label={t("Shared conversation")}>
      <h3 dir="auto">{opened.title}</h3>
      <p>{t("Read-only snapshot")}</p>
      <button type="button" onClick={() => setOpened(null)}>{t("Close shared conversation")}</button>
      <button type="button" disabled={busy} onClick={() => openDiscussion(opened)}>{t("Discuss shared conversation")}</button>
      <button type="button" disabled={busy} onClick={() => void run(async () => {
        const id = opened.id;
        setOpened(null);
        const snapshot = await request<SharedThread>('/shared-conversations/' + id);
        exportSnapshot(snapshot);
        setOpened(snapshot);
        setNotice(t("Shared conversation exported."));
      })}>{t("Export shared conversation")}</button>
      {opened.messages.map(message => <article key={message.id}>
        <strong>{message.role === 'user' ? (t("Question")) : (t("Assistant"))}</strong>
        <p dir="auto">{message.content}</p>
        {message.sources?.map(source => <details key={source.id}>
          <summary dir="auto">[{source.id}] {source.name ?? (t("Document") + " ") + source.document_id} · {source.location}</summary>
          <p dir="auto">{source.excerpt}</p>
        </details>)}
      </article>)}
    </section>}
    <h2>{t("Shared by me")}</h2>
    <button type="button" disabled={busy} onClick={() => loadOutgoing(1)}>{t("Load conversations I shared")}</button>
    {outgoing?.data.length === 0 && <p>{t("You have no active conversation shares.")}</p>}
    {outgoing?.data.map(item => <button type="button" key={item.id} disabled={busy} dir="auto"
      onClick={() => openOwned(item.id)}>{item.title}</button>)}
    {outgoing && outgoingPage > 1 && <button type="button" disabled={busy} onClick={() => loadOutgoing(outgoingPage - 1)}>{t("Previous outgoing conversations")}</button>}
    {outgoing && outgoingPage < outgoing.last_page && <button type="button" disabled={busy} onClick={() => loadOutgoing(outgoingPage + 1)}>{t("Next outgoing conversations")}</button>}
    {conversation !== null && <>
      <button type="button" disabled={busy} onClick={() => {
        setManaging(true); setError(''); setNotice(''); shareDialog.current?.showModal();
      }}>{t("Manage sharing for current conversation")}</button>
      <dialog className="documentPreview" ref={shareDialog} aria-labelledby="share-dialog-title" onClose={() => setManaging(false)}>
      <h2 id="share-dialog-title">{t("Share current conversation")}</h2>
      <button type="button" onClick={() => shareDialog.current?.close()}>{t("Close sharing")}</button>
      <p>{t("Members need access to every source. Sharing includes the current messages.")}</p>
      <form className="comparisonToolbar" onSubmit={event => {
        event.preventDefault();
        void run(() => loadMembers(1));
      }}>
        <label>{t("Find a workspace member")}<input value={query} maxLength={100} disabled={busy} onChange={event => setQuery(event.target.value)} /></label>
        <button disabled={busy}>{t("Find members")}</button>
      </form>
      {recipients?.data.length === 0 && <p>{t("No matching workspace members.")}</p>}
      {recipients?.data.map(member => <div className="comparisonToolbar" key={member.id}>
        <bdi>{member.name}</bdi>
        {member.shared_at && <span>{t("Shared")}</span>}
        <button type="button" disabled={busy} onClick={() => void run(async () => {
          await request(shares + '/' + member.id, member.shared_at ? 'DELETE' : 'PUT');
          await loadMembers(memberPage);
          if (events) await loadHistory(1);
          setNotice(member.shared_at ? t("Sharing revoked.") : t("Conversation shared."));
        })}>{member.shared_at ? (t("Revoke access for") + " ") : (t("Share with") + " ")}{member.name}</button>
        {member.shared_at && <button type="button" disabled={busy} onClick={() => void run(async () => {
          await request(shares + '/' + member.id, 'PUT', { refresh: true });
          if (events) await loadHistory(1);
          setNotice(t("The shared snapshot is up to date."));
        })}>{t("Update snapshot for")}{' '}<bdi>{member.name}</bdi></button>}
      </div>)}
      {recipients && memberPage > 1 && <button type="button" disabled={busy} onClick={() => void run(() => loadMembers(memberPage - 1))}>{t("Previous members")}</button>}
      {recipients && memberPage < recipients.last_page && <button type="button" disabled={busy} onClick={() => void run(() => loadMembers(memberPage + 1))}>{t("Next members")}</button>}
      <button type="button" disabled={busy} onClick={() => void run(() => loadHistory(1))}>{t("View sharing history")}</button>
      {events && <section aria-label={t("Sharing history")}>
        {!events.data.length && <p>{t("No sharing events yet.")}</p>}
        <ul>{events.data.map(event => <li key={event.id}>{{ granted: t("Granted to"), revoked: t("Revoked for"), updated: t("Updated for") }[event.action]}
          {' '}{t("member #")}<bdi>{number.format(event.recipient_id)}</bdi>{' · '}
          <time dateTime={event.created_at}>{formatInterfaceDate(date, event.created_at)}</time></li>)}</ul>
        {eventPage > 1 && <button type="button" disabled={busy} onClick={() => void run(() => loadHistory(eventPage - 1))}>{t("Previous events")}</button>}
        {eventPage < events.last_page && <button type="button" disabled={busy} onClick={() => void run(() => loadHistory(eventPage + 1))}>{t("Next events")}</button>}
      </section>}
      {busy && <p role="status">{t("Working…")}</p>}
      {notice && <p role="status">{notice}</p>}
      {error && <p role="alert">{error}</p>}
      </dialog>
    </>}
    {!managing && <>
      {busy && <p role="status">{t("Working…")}</p>}
      {notice && <p role="status">{notice}</p>}
      {error && <p role="alert">{error}</p>}
    </>}
  </section>;
}
