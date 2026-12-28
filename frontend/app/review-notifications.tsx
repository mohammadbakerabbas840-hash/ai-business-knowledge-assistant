'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { interfaceFormattingLocale } from './interface-copy';

export type NotificationTarget = { review_id: number | null; document_id: number | null; conversation_id: number | null;
  conversation_owned?: boolean; shared_snapshot?: boolean; action: string };
type Item = NotificationTarget & { id: number; read_at: string | null; created_at: string };
type Inbox = { data: Item[]; unread: number; next_before: number | null; enabled: boolean; mentions_enabled: boolean;
  activity_enabled: boolean; account_scope: boolean };
type Request = <T>(path: string, method?: string, body?: object) => Promise<T>;

const messages = {
  en: { unread: 'Unread notifications', bell: 'Notifications', center: 'Notification center', open: 'Open notification center', loading: 'Loading notifications…',
    empty: 'No notifications.', close: 'Close', read: 'Mark as read', readAll: 'Mark all as read', older: 'Older notifications',
    enabled: 'Receive new review notifications', mentions_enabled: 'Receive new mention notifications',
    error: 'Could not load or update notifications.', retry: 'Refresh', mention: 'You were mentioned in a discussion',
    assigned: 'You were assigned a review', deadline_changed: 'A review deadline changed', in_progress: 'A review started',
    approved: 'A reviewer approved', changes_requested: 'A reviewer requested changes', rejected: 'A reviewer rejected a review',
    canceled: 'A review was canceled', completed: 'A review was completed', comment: 'A review has a new comment',
    overdue: 'A review is overdue', update: 'Workspace activity', activity_enabled: 'Receive other workspace activity notifications',
    discussion_posted: 'A discussion has a new post', discussion_replied: 'A discussion has a new reply',
    discussion_edited: 'A discussion post was edited', discussion_resolved: 'A discussion was resolved', discussion_reopened: 'A discussion was reopened',
    share_granted: 'A conversation was shared with you', share_updated: 'A shared conversation was updated', share_revoked: 'A conversation share ended',
    document_access_granted: 'You were given access to a document', document_access_revoked: 'Your access to a document ended',
    invitation_received: 'You received a workspace invitation. Use the code from the owner to accept it.',
    invitation_accepted: 'A workspace invitation was accepted', member_added: 'You were added to this workspace',
    member_role_changed: 'Your workspace role changed', member_removed: 'Your membership in a workspace ended',
    document_uploaded: 'Your upload was received', document_indexed: 'A document finished indexing', document_index_failed: 'A document could not be indexed',
    document_retry_completed: 'A document finished indexing after a retry', document_version_indexed: 'A document version finished indexing',
    document_version_published: 'A document version was published' },
  ar: { unread: 'الإشعارات غير المقروءة', bell: 'الإشعارات', center: 'مركز الإشعارات', open: 'فتح مركز الإشعارات', loading: 'جارٍ تحميل الإشعارات…',
    empty: 'لا توجد إشعارات.', close: 'إغلاق', read: 'وضع علامة مقروء', readAll: 'وضع علامة مقروء على الكل',
    older: 'الإشعارات الأقدم', enabled: 'تلقي إشعارات المراجعة الجديدة', mentions_enabled: 'تلقي إشعارات الإشارات الجديدة',
    error: 'تعذّر تحميل الإشعارات أو تحديثها.', retry: 'تحديث', mention: 'أشار إليك أحد الأعضاء في مناقشة',
    assigned: 'أُسندت إليك مراجعة', deadline_changed: 'تغيّر الموعد النهائي لمراجعة', in_progress: 'بدأت مراجعة',
    approved: 'وافق مراجع', changes_requested: 'طلب مراجع تعديلات', rejected: 'رفض مراجع مراجعة',
    canceled: 'أُلغيت مراجعة', completed: 'اكتملت مراجعة', comment: 'تعليق جديد على مراجعة',
    overdue: 'تجاوزت مراجعة موعدها النهائي', update: 'نشاط مساحة العمل', activity_enabled: 'تلقي إشعارات أنشطة مساحة العمل الأخرى',
    discussion_posted: 'أُضيف منشور جديد إلى مناقشة', discussion_replied: 'أُضيف رد جديد إلى مناقشة',
    discussion_edited: 'عُدّل منشور في مناقشة', discussion_resolved: 'حُلّت مناقشة', discussion_reopened: 'أُعيد فتح مناقشة',
    share_granted: 'شُوركت معك محادثة', share_updated: 'حُدّثت محادثة مشتركة', share_revoked: 'انتهت مشاركة محادثة',
    document_access_granted: 'مُنحت صلاحية الوصول إلى مستند', document_access_revoked: 'انتهت صلاحية وصولك إلى مستند',
    invitation_received: 'تلقيت دعوة إلى مساحة عمل. استخدم الرمز الذي أرسله المالك لقبولها.',
    invitation_accepted: 'قُبلت دعوة إلى مساحة العمل', member_added: 'أُضفت إلى مساحة العمل',
    member_role_changed: 'تغيّر دورك في مساحة العمل', member_removed: 'انتهت عضويتك في مساحة عمل',
    document_uploaded: 'تم استلام الملف المرفوع', document_indexed: 'اكتملت فهرسة مستند', document_index_failed: 'تعذّرت فهرسة مستند',
    document_retry_completed: 'اكتملت فهرسة مستند بعد إعادة المحاولة', document_version_indexed: 'اكتملت فهرسة إصدار من مستند',
    document_version_published: 'نُشر إصدار من مستند' },
};

export function ReviewNotifications({ request, onOpen, locale = 'en', overviewTarget }: {
  request: Request; onOpen: (target: NotificationTarget) => void; locale?: 'en' | 'ar'; overviewTarget?: HTMLElement | null;
}) {
  const [inbox, setInbox] = useState<Inbox | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(false);
  const [centerOpen, setCenterOpen] = useState(false);
  const bell = useRef<HTMLDetailsElement>(null);
  const center = useRef<HTMLDialogElement>(null);
  const pending = useRef(false);
  const copy = messages[locale];
  const formattingLocale = interfaceFormattingLocale(locale);
  const number = new Intl.NumberFormat(formattingLocale);
  const date = new Intl.DateTimeFormat(formattingLocale, { dateStyle: 'medium', timeStyle: 'short' });

  const refresh = useCallback(async (before?: number, mutation?: () => Promise<unknown>) => {
    if (pending.current) return;
    pending.current = true;
    setLoading(true);
    setError(false);
    try {
      await mutation?.();
      const result = await request<Inbox>('/review-notifications' + (before ? '?before=' + before : ''));
      setInbox(current => before && current ? { ...result, data: [...current.data, ...result.data] } : result);
    } catch {
      setInbox(null);
      setError(true);
    } finally {
      pending.current = false;
      setLoading(false);
    }
  }, [request]);

  useEffect(() => { void refresh(); }, [refresh]);

  function openNotification(target: NotificationTarget) {
    center.current?.close();
    bell.current?.removeAttribute('open');
    onOpen(target);
  }

  function list(limit?: number) {
    if (loading && !limit) return <p role="status">{copy.loading}</p>;
    if (error) return <><p role="alert">{copy.error}</p><button type="button" onClick={() => void refresh()}>{copy.retry}</button></>;
    if (!inbox) return <p role="status">{copy.loading}</p>;
    if (!inbox.data.length) return <p>{copy.empty}</p>;
    return <ul>{inbox.data.slice(0, limit).map(item => {
      const label = Object.hasOwn(copy, item.action) ? copy[item.action as keyof typeof copy] : copy.update;
      const link = item.review_id !== null || item.document_id !== null || item.conversation_id !== null || item.action === 'invitation_received';
      return <li key={item.id}>
        {link ? <button type="button" onClick={() => openNotification(item)}>{label}</button> : <span>{label}</span>}{' '}
        <time dateTime={item.created_at.replace(' ', 'T') + 'Z'}>{date.format(new Date(item.created_at.replace(' ', 'T') + 'Z'))}</time>{' '}
        {!limit && item.read_at === null && <button type="button" disabled={loading}
          onClick={() => void refresh(undefined, () => request('/review-notifications/read', 'PATCH', { id: item.id }))}>{copy.read}</button>}
      </li>;
    })}</ul>;
  }

  return <>
    {overviewTarget && createPortal(list(3), overviewTarget)}
    <details className="profileMenu" ref={bell} onToggle={event => { if (event.currentTarget.open) void refresh(); }}>
      <summary>{copy.bell}{inbox?.unread ? ' (' + number.format(inbox.unread) + ')' : ''}</summary>
      <div>{list(5)}<button type="button" onClick={() => {
        center.current?.showModal(); setCenterOpen(true); bell.current?.removeAttribute('open'); void refresh();
      }}>{copy.open}</button></div>
    </details>
    <dialog ref={center} className="documentPreview" aria-labelledby="review-inbox-title" dir={locale === 'ar' ? 'rtl' : 'ltr'}
      onClose={() => { setCenterOpen(false); bell.current?.querySelector('summary')?.focus(); }}>
      <h2 id="review-inbox-title">{copy.center}</h2>
      <button type="button" autoFocus onClick={() => center.current?.close()}>{copy.close}</button>
      {centerOpen && <>
        {inbox && <p>{!inbox.account_scope && (['enabled', 'mentions_enabled', 'activity_enabled'] as const).map(preference => <label key={preference}>
          <input type="checkbox" checked={inbox[preference]} disabled={loading} onChange={event => {
            const enabled = event.currentTarget.checked;
            void refresh(undefined, () => request('/review-notifications/preferences', 'PUT', { [preference]: enabled }));
          }} /> {copy[preference]}{' '}</label>)}
        <button type="button" disabled={loading || !inbox.unread}
          onClick={() => void refresh(undefined, () => request('/review-notifications/read', 'PATCH', { all: true }))}>{copy.readAll}</button></p>}
        <span className="visuallyHidden" role="status">{inbox && <>{copy.unread} {number.format(inbox.unread)}</>}</span>
        {list()}
        {inbox?.next_before && <button type="button" disabled={loading} onClick={() => void refresh(inbox.next_before ?? undefined)}>{copy.older}</button>}
      </>}
    </dialog>
  </>;
}
