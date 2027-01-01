'use client';

import { formatInterfaceDate, useFeatureCopy } from './interface-language';
import type { FeatureCopyKey } from './interface-feature-copy';

import { useEffect, useRef, useState } from 'react';

export type ReviewSubject = { type: 'document' | 'conversation'; id: number; name: string };
type Review = { id: number; type: ReviewSubject['type']; subject_id: number; title: string; state: string; revision: number;
  deadline: string | null; overdue: boolean; updated_at: string };
type Member = { id: number; name: string };
type Detail = Review & {
  can_manage: boolean; my_state: string | null; reviewers: (Member & { state: string })[];
  events: { id: number; actor_id: number | null; reviewer_id: number | null; action: string; explanation: string | null;
    deadline: string | null; created_at: string }[];
  next_event_before: number | null;
};
type ReviewPage = { data: Review[]; next_before: number | null };
type Request = <T>(path: string, method?: string, body?: object) => Promise<T>;

const labels: Record<string, FeatureCopyKey> = {
  pending: 'Pending review', in_progress: 'In progress', approved: 'Approved', changes_requested: 'Changes requested',
  rejected: 'Rejected', canceled: 'Canceled', completed: 'Completed', comment: 'Comment', requested: 'Review requested',
  assigned: 'Reviewer assigned', reviewer_removed: 'Reviewer removed', deadline_changed: 'Deadline changed',
  overdue: 'Overdue',
};

function localDeadline(value: string | null) {
  if (!value) return '';
  const date = new Date(value);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}

export function WorkspaceReviews({ subject, request, onDiscuss, initialId }: {
  subject: ReviewSubject | null; request: Request; onDiscuss: (subject: ReviewSubject, requester: boolean) => void;
  initialId: number | null;
}) {
  const { t, date, number } = useFeatureCopy();
  const dateLabel = (value: string) => formatInterfaceDate(date, value);
  const statusLabel = (value: string) => labels[value] ? t(labels[value]) : value;
  const [scope, setScope] = useState<'assigned' | 'requested'>(subject ? 'requested' : 'assigned');
  const [list, setList] = useState<ReviewPage | null>(null);
  const [detail, setDetail] = useState<Detail | null>(null);
  const [editing, setEditing] = useState(!!subject);
  const [selected, setSelected] = useState<Member[]>([]);
  const [matches, setMatches] = useState<Member[] | null>(null);
  const [term, setTerm] = useState('');
  const [deadline, setDeadline] = useState('');
  const [explanation, setExplanation] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const dialog = useRef<HTMLDialogElement>(null);
  const subjectForForm = detail ? { type: detail.type, id: detail.subject_id, name: detail.title } : subject;
  const closed = detail && ['canceled', 'completed'].includes(detail.state);

  useEffect(() => {
    if (initialId === null) return;
    let current = true;
    setBusy(true);
    void request<Detail>('/reviews/' + initialId).then(record => {
      if (!current) return;
      setDetail(record);
      setDeadline(localDeadline(record.deadline));
      setSelected(record.reviewers);
    }).catch(() => {
      if (current) setError(t("This review is unavailable."));
    }).finally(() => {
      if (current) setBusy(false);
    });
    return () => { current = false; };
  }, [initialId, request]);

  useEffect(() => {
    const element = dialog.current;
    if (editing || detail) {
      if (element && !element.open) element.showModal();
    } else if (element?.open) {
      element.close();
      // A request opened from another view has lost its original trigger.
      if (document.activeElement === document.body) document.getElementById('workspace-heading')?.focus();
    }
  }, [editing, detail]);

  async function run(action: () => Promise<void>) {
    setError('');
    setBusy(true);
    try { await action(); }
    catch (problem) {
      if (problem instanceof Error && 'status' in problem && [401, 403, 404].includes(Number(problem.status))) {
        setDetail(null);
        setEditing(false);
        setList(null);
      }
      setError(problem instanceof Error ? problem.message : t("The review request failed."));
    } finally { setBusy(false); }
  }

  async function load(kind: typeof scope, before?: number) {
    const page = await request<ReviewPage>('/reviews?' + new URLSearchParams({ scope: kind, ...(before ? { before: String(before) } : {}) }));
    setList(previous => before && previous ? { ...page, data: [...previous.data, ...page.data] } : page);
  }

  async function open(id: number) {
    const record = await request<Detail>('/reviews/' + id);
    setDetail(record);
    setExplanation('');
    setDeadline(localDeadline(record.deadline));
    setSelected(record.reviewers);
    setMatches(null);
    setTerm('');
  }

  function close() {
    setDetail(null);
    setEditing(false);
    setError('');
  }

  async function decide(action: string) {
    if (!detail) return;
    await request('/reviews/' + detail.id + '/decisions', 'POST', {
      action, revision: detail.revision, explanation: explanation.trim() || null,
    });
    await open(detail.id);
    await load(scope);
  }

  return <section className="comparisonPanel" aria-label={t("Workspace reviews")}>
    <div className="comparisonToolbar">
      {(['assigned', 'requested'] as const).map(kind => <button key={kind} type="button" disabled={busy}
        aria-pressed={scope === kind} onClick={() => void run(async () => {
          setScope(kind); setList(null); await load(kind);
        })}>{kind === 'assigned' ? (t("My assigned reviews")) : (t("Reviews requested by me"))}</button>)}
      {subject && <button type="button" disabled={busy} onClick={() => {
        setSelected([]); setMatches(null); setTerm(''); setDeadline(''); setEditing(true);
      }}>{t("Request review for")}{' '}<bdi>{subject.name}</bdi></button>}
    </div>
    {!detail && !editing && error && <p role="alert">{error}</p>}
    {busy && !detail && !editing && <p role="status">{t("Loading reviews…")}</p>}
    {list?.data.length === 0 && <p>{t("No reviews in this list.")}</p>}
    {list && <ul>{list.data.map(item => <li key={item.id}>
      <button type="button" disabled={busy} onClick={() => void run(() => open(item.id))}><bdi>{item.title}</bdi></button>
      {' '}{statusLabel(item.state)}{item.overdue ? (" " + t("· Overdue")) : ''}
      {item.deadline && <>{' '}{t("· Due")}{' '}<time dateTime={item.deadline}>{dateLabel(item.deadline)}</time></>}
    </li>)}</ul>}
    {list?.next_before && <button type="button" disabled={busy} onClick={() => void run(() => load(scope, list.next_before!))}>{t("Load more reviews")}</button>}

    <dialog className="documentPreview" ref={dialog} aria-labelledby="workspace-review-dialog-title"
      onCancel={event => { event.preventDefault(); if (!busy) close(); }}>
      <header>
        <h2 id="workspace-review-dialog-title">{editing && !detail ? (t("Request a review")) : (t("Review details"))}</h2>
        <button type="button" disabled={busy} onClick={close}>{t("Close review")}</button>
      </header>
      {subjectForForm && <p dir="auto">{subjectForForm.name}</p>}
      {error && <p role="alert">{error}</p>}
      {busy && <p role="status">{t("Working…")}</p>}
      {editing && subjectForForm && <form onSubmit={event => {
        event.preventDefault();
        void run(async () => {
          const payload = { reviewer_ids: selected.map(member => member.id), ...(!detail || deadline !== localDeadline(detail.deadline)
            ? { deadline: deadline ? new Date(deadline).toISOString() : null } : {}) };
          const record = detail
            ? await request<Review>('/reviews/' + detail.id + '/assignments', 'PUT', { ...payload, revision: detail.revision })
            : await request<Review>('/reviews', 'POST', { ...payload, type: subjectForForm.type, subject_id: subjectForForm.id });
          setEditing(false);
          setScope('requested');
          await open(record.id);
          await load('requested');
        });
      }}>
        <label>{t("Find eligible reviewers")}{' '}<input value={term} maxLength={100} onChange={event => {
          setTerm(event.target.value); setMatches(null);
        }} /></label>
        <button type="button" disabled={busy || term.trim().length < 2} onClick={() => void run(async () => {
          const prefix = subjectForForm.type === 'document' ? 'documents' : 'conversations';
          setMatches(await request<Member[]>('/' + prefix + '/' + subjectForForm.id + '/comments/mentions?' + new URLSearchParams({ q: term.trim() })));
        })}>{t("Find reviewers")}</button>
        {matches?.length === 0 && <p role="status">{t("No eligible reviewers match.")}</p>}
        {matches && <ul>{matches.map(member => <li key={member.id}><button type="button" disabled={busy || selected.length >= 10 || selected.some(item => item.id === member.id)}
          onClick={() => setSelected(items => [...items, member])}>{t("Add")}{' '}<bdi>{member.name}</bdi></button></li>)}</ul>}
        <ul aria-label={t("Selected reviewers")}>{selected.map(member => <li key={member.id}>
          <button type="button" disabled={busy} onClick={() => setSelected(items => items.filter(item => item.id !== member.id))}>{t("Remove")}{' '}<bdi>{member.name}</bdi></button>
        </li>)}</ul>
        <label>{t("Deadline (optional)")}{' '}<input type="datetime-local" value={deadline} onChange={event => setDeadline(event.target.value)} /></label>
        <button disabled={busy || selected.length === 0}>{detail ? (t("Save assignments")) : (t("Send review request"))}</button>
      </form>}
      {detail && !editing && <>
        <p role="status">{statusLabel(detail.state)}{detail.overdue ? (" " + t("· Overdue")) : ''}</p>
        {detail.deadline && <p>{t("Due")}{' '}<time dateTime={detail.deadline}>{dateLabel(detail.deadline)}</time></p>}
        <ul aria-label={t("Assigned reviewers")}>{detail.reviewers.map(member => <li key={member.id}><bdi>{member.name}</bdi> · {statusLabel(member.state)}</li>)}</ul>
        <button type="button" disabled={busy} onClick={() => {
          const target = { type: detail.type, id: detail.subject_id, name: detail.title };
          close();
          onDiscuss(target, detail.can_manage);
        }}>{t("Open discussion")}</button>
        {!closed && <>
          {detail.can_manage && <button type="button" disabled={busy} onClick={() => setEditing(true)}>{t("Edit reviewers or deadline")}</button>}
          <label>{t("Reviewer comment or decision explanation")}{' '}<textarea value={explanation} dir="auto" maxLength={3000} onChange={event => setExplanation(event.target.value)} /></label>
          <div className="comparisonToolbar">
            <button type="button" disabled={busy || !explanation.trim()} onClick={() => void run(() => decide('comment'))}>{t("Post review comment")}</button>
            {detail.my_state === 'pending' && <button type="button" disabled={busy} onClick={() => void run(() => decide('in_progress'))}>{t("Start review")}</button>}
            {detail.my_state && ['pending', 'in_progress'].includes(detail.my_state) && <>
              <button type="button" disabled={busy} onClick={() => void run(() => decide('approved'))}>{t("Approve")}</button>
              <button type="button" disabled={busy || !explanation.trim()} onClick={() => void run(() => decide('changes_requested'))}>{t("Request changes")}</button>
              <button type="button" disabled={busy || !explanation.trim()} onClick={() => void run(() => decide('rejected'))}>{t("Reject")}</button>
            </>}
            {detail.can_manage && <>
              <button type="button" disabled={busy || detail.state !== 'approved'} onClick={() => void run(() => decide('completed'))}>{t("Complete review")}</button>
              <button type="button" disabled={busy} onClick={() => {
                if (window.confirm(t("Cancel this review?"))) void run(() => decide('canceled'));
              }}>{t("Cancel review")}</button>
            </>}
          </div>
        </>}
        <h3>{t("Review history")}</h3>
        <ol className="reviewTimeline">{detail.events.map(event => <li key={event.id}>
          {statusLabel(event.action)} · <time>{dateLabel(event.created_at)}</time>
          {event.reviewer_id && ' · ' + t('Reviewer #') + ' ' + number.format(event.reviewer_id)}
          {event.deadline && ' · ' + t('Due') + ' ' + dateLabel(event.deadline)}
          {event.explanation && <p dir="auto">{event.explanation}</p>}
        </li>)}</ol>
        {detail.next_event_before && <button type="button" disabled={busy} onClick={() => void run(async () => {
          const more = await request<Detail>('/reviews/' + detail.id + '?before_event=' + detail.next_event_before);
          setDetail({ ...more, events: [...detail.events, ...more.events] });
        })}>{t("Load older review history")}</button>}
      </>}
    </dialog>
  </section>;
}
