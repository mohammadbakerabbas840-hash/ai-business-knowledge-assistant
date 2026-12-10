'use client';

import { FormEvent, useCallback, useEffect, useRef, useState } from 'react';
import { DocumentPreview, type Preview, type PreviewTarget } from './document-preview';
import { requestChatStream } from './chat-stream';
import { SpreadsheetWorkspace, type SpreadsheetResult } from './spreadsheet-workspace';
import { ConversationSharing, type SharedThread } from './conversation-sharing';
import { DiscussionDialog } from './document-discussions';
import { WorkspaceReviews, type ReviewSubject } from './workspace-reviews';
import { ReviewNotifications } from './review-notifications';
import { DocumentComparison, type ComparisonReport } from './document-comparison';
import { WorkspaceAnalytics, type UsageReport } from './workspace-analytics';
import { AnswerFeedback, FeedbackReview, type FeedbackItem } from './feedback';
import { BusinessReports, type ReportDraft, type ReportSummary } from './business-reports';
import { WorkspaceSearch, type SearchKind, type SearchRequest, type SearchResults } from './workspace-search';
import { WorkspaceNavigation, type WorkspaceView } from './workspace-navigation';
import { interfaceCopy, interfaceFormattingLocale, interfaceLocale, type InterfaceLocale } from './interface-copy';
import { InterfaceLanguage, translateFeature, translateInterfaceValue } from './interface-language';
import type { FeatureCopyKey } from './interface-feature-copy';

type User = { id: number; name: string; email: string; locale?: InterfaceLocale };
type Organization = { id: string; name: string; role: 'owner' | 'manager' | 'member'; daily_chat_limit?: number | null; allows_provider_processing?: boolean; provider_model?: string | null };
type KnowledgeBase = { id: number; name: string; department: string | null; requires_approval: boolean };
type Member = { id: number; name: string; role: Organization['role'] };
type Document = {
  id: number;
  name: string;
  status: 'pending' | 'processing' | 'ready' | 'failed' | 'deleting';
  error: string | null;
  restricted?: boolean;
  version_number?: number;
  version_series?: string | null;
  supersedes_id?: number | null;
  superseded_at?: string | null;
  knowledge_base_id?: number | null;
  publication_state?: 'published' | 'draft';
  folder?: string | null;
  tags?: string[] | null;
  expires_on?: string | null;
};
type AccessDraft = { documentId: number; restricted: boolean; users: string };
type Conversation = { id: number; title: string };
type Source = { id: number; document_id: string; name?: string; location: string; excerpt: string };
type Message = { id?: number; role: string; content: string; sources?: Source[] | null; model?: string; latency_ms?: number; usage?: { total_tokens?: number } };
type Page<T> = { data: T[]; last_page: number };
type Model = { id: string; label: string };
const suggestions = ['Summarize the selected documents.', 'Compare the selected documents and cite the differences.', 'ما أهم النقاط في المستندات المحددة؟'];

async function api<T>(path: string, token = '', method = 'GET', body?: FormData | object, organization = '', binary = false): Promise<T> {
  const headers: Record<string, string> = { Accept: 'application/json' };
  const locale = interfaceLocale(document.documentElement.lang);
  const copy = interfaceCopy[locale];
  headers['X-Interface-Locale'] = locale;
  if (token) headers.Authorization = 'Bearer ' + token;
  if (organization) headers['X-Organization-Id'] = organization;
  if (body && !(body instanceof FormData)) headers['Content-Type'] = 'application/json';
  const response = await fetch('/api' + path, { method, headers, body: body instanceof FormData ? body : body ? JSON.stringify(body) : undefined })
    .catch(() => { throw new Error(copy.unavailable); });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    const message = response.status === 401 && token ? translateFeature(locale, 'Your session ended. Sign in to continue.')
      : response.status >= 500 ? copy.unavailable : typeof error?.message === 'string' ? error.message : copy.requestFailed;
    throw Object.assign(new Error(message), { status: response.status });
  }
  if (response.status === 204) return undefined as T;
  return binary ? (await response.blob()) as T : response.json();
}

async function allPages<T>(path: string, token: string, organization: string) {
  const first = await api<Page<T>>(path, token, 'GET', undefined, organization);
  const records = [...first.data];
  for (let page = 2; page <= first.last_page; page++) {
    records.push(...(await api<Page<T>>(path + '?page=' + page, token, 'GET', undefined, organization)).data);
  }
  return records;
}

function downloadFile(filename: string, file: Blob) {
  const url = URL.createObjectURL(file);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function downloadJson(filename: string, data: object) {
  downloadFile(filename, new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }));
}

export default function Workspace() {
  const [token, setToken] = useState('');
  const [user, setUser] = useState<User | null>(null);
  const [locale, setLocale] = useState<InterfaceLocale>('en');
  const copy = interfaceCopy[locale];
  const t = (key: FeatureCopyKey) => translateFeature(locale, key);
  const documentStatusLabel = { pending: copy.pending, processing: copy.processing, failed: copy.failed,
    ready: t('Ready'), deleting: t('Deleting') };
  const numeric = new Intl.NumberFormat(interfaceFormattingLocale(locale));
  const memberRoleLabel = { owner: t('Owner'), manager: t('Manager'), member: t('Member') };

  function applyLocale(language: InterfaceLocale) {
    setLocale(language);
    document.documentElement.lang = language;
    document.documentElement.dir = language === 'ar' ? 'rtl' : 'ltr';
    localStorage.setItem('knowledge-interface-locale', language);
  }

  function changeLocale(language: InterfaceLocale) {
    if (!user) {
      applyLocale(language);
      return;
    }
    void run('locale', async () => {
      const preference = await api<{ locale: InterfaceLocale }>('/user/locale', token, 'PATCH', { locale: language });
      if (activeToken.current === token) applyLocale(preference.locale);
    });
  }
  const [loading, setLoading] = useState(true);
  const [register, setRegister] = useState(false);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState('');
  const [comparison, setComparison] = useState<ComparisonReport | null>(null);
  const [analytics, setAnalytics] = useState<UsageReport | null>(null);
  const [feedback, setFeedback] = useState<FeedbackItem[] | null>(null);
  const [reports, setReports] = useState<ReportSummary[] | null>(null);
  const [reportDraft, setReportDraft] = useState<ReportDraft | null>(null);
  const [view, setView] = useState<WorkspaceView>('overview');
  const [navigationOpen, setNavigationOpen] = useState(true);
  const [showChatLibrary, setShowChatLibrary] = useState(false);
  const [documentSearch, setDocumentSearch] = useState('');
  const [documentStatus, setDocumentStatus] = useState('');
  const [documentSort, setDocumentSort] = useState<'recent' | 'name'>('recent');
  const [versionHistory, setVersionHistory] = useState<{ documentId: number; versions: Document[] } | null>(null);
  const [previewTarget, setPreviewTarget] = useState<PreviewTarget | null>(null);
  const [discussionId, setDiscussionId] = useState<number | null>(null);
  const [reviewSubject, setReviewSubject] = useState<ReviewSubject | null>(null);
  const [reviewLink, setReviewLink] = useState<{ id: number; sequence: number } | null>(null);
  const reviewLinkSequence = useRef(0);
  const [conversationDiscussion, setConversationDiscussion] = useState<{ id: number; title: string; owned: boolean } | null>(null);
  const [searchSnapshot, setSearchSnapshot] = useState<SharedThread | null>(null);
  const [notice, setNotice] = useState('');
  const [searchResults, setSearchResults] = useState<SearchResults | null>(null);
  const [searchSubmitted, setSearchSubmitted] = useState<SearchRequest | null>(null);
  const [searchRecent, setSearchRecent] = useState<string[]>([]);
  const [submittedFeedback, setSubmittedFeedback] = useState<number[]>([]);
  const [documents, setDocuments] = useState<Document[]>([]);
  const [libraryLoading, setLibraryLoading] = useState(true);
  const [showPrevious, setShowPrevious] = useState(false);
  const [bases, setBases] = useState<KnowledgeBase[]>([]);
  const [baseFilter, setBaseFilter] = useState('');
  const [editingMetadata, setEditingMetadata] = useState<number | null>(null);
  const [history, setHistory] = useState<Conversation[]>([]);
  const [selected, setSelected] = useState<number[]>([]);
  const [conversation, setConversation] = useState<number | null>(null);
  const [renaming, setRenaming] = useState(false);
  const [messages, setMessages] = useState<Message[]>([]);
  const [question, setQuestion] = useState('');
  const [models, setModels] = useState<Model[]>([]);
  const [model, setModel] = useState('');
  const [pendingQuestion, setPendingQuestion] = useState('');
  const [provisional, setProvisional] = useState<string[]>([]);
  const [chatStage, setChatStage] = useState('retrieving');
  const activeChat = useRef<AbortController | null>(null);
  const retryTurn = useRef<{ signature: string; id: string } | null>(null);
  const [dark, setDark] = useState(false);
  const [historySearch, setHistorySearch] = useState('');
  const [historyPage, setHistoryPage] = useState(1);
  const [historyLastPage, setHistoryLastPage] = useState(1);
  const [historyReload, setHistoryReload] = useState(0);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [topics, setTopics] = useState<string[]>([]);
  const [organizations, setOrganizations] = useState<Organization[]>([]);
  const [organization, setOrganization] = useState('');
  const requestReview = useCallback(<T,>(path: string, method = 'GET', body?: object) =>
    api<T>(path, token, method, body, organization), [token, organization]);
  const loadPreview = useCallback((id: number, options: Omit<PreviewTarget, 'id'> & { offset: number }) =>
    api<Preview>('/documents/' + id + '/preview', token, 'POST', options, organization), [token, organization]);
  const [members, setMembers] = useState<Member[] | null>(null);
  const [accessDraft, setAccessDraft] = useState<AccessDraft | null>(null);
  const [restrictUploads, setRestrictUploads] = useState(false);
  const [invitation, setInvitation] = useState<{ id: number; token: string; expires_at: string } | null>(null);
  const messageEnd = useRef<HTMLDivElement>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const revisionInput = useRef<HTMLInputElement>(null);
  const revisionTarget = useRef<number | null>(null);
  const composer = useRef<HTMLTextAreaElement>(null);
  const viewHeading = useRef<HTMLHeadingElement>(null);
  const requestLock = useRef(false);
  const activeToken = useRef('');
  const activeOrganization = useRef('');

  function switchWorkspace(id: string) {
    setReviewLink(null);
    activeChat.current?.abort();
    retryTurn.current = null;
    activeOrganization.current = id;
    setOrganization(id);
    setModel('');
    setComparison(null);
    setAnalytics(null);
    setFeedback(null);
    setReports(null);
    setReportDraft(null);
    setView('overview');
    setShowChatLibrary(false);
    setDocumentSearch('');
    setDocumentStatus('');
    setVersionHistory(null);
    setPreviewTarget(null);
    setDiscussionId(null);
    setReviewSubject(null);
    setConversationDiscussion(null);
    setSearchSnapshot(null);
    setNotice('');
    setSearchResults(null);
    setSearchSubmitted(null);
    setSearchRecent([]);
    setSubmittedFeedback([]);
    setMembers(null);
    setAccessDraft(null);
    setRestrictUploads(false);
    setInvitation(null);
    setDocuments([]);
    setLibraryLoading(true);
    setShowPrevious(false);
    setBases([]);
    setBaseFilter('');
    setEditingMetadata(null);
    revisionTarget.current = null;
    setHistory([]);
    setHistoryPage(1);
    setHistoryLastPage(1);
    setSelected([]);
    setConversation(null);
    setRenaming(false);
    setMessages([]);
    setTopics([]);
    setQuestion('');
    setHistorySearch('');
    setError('');
  }

  function clearSession() {
    sessionStorage.removeItem('knowledge-token');
    activeToken.current = '';
    setToken('');
    setUser(null);
    switchWorkspace('');
    setOrganizations([]);
    setModels([]);
    setModel('');
  }

  function report(reason: unknown) {
    if (reason instanceof Error && 'status' in reason && reason.status === 401) clearSession();
    setError(reason instanceof Error ? reason.message : copy.unexpected);
  }

  useEffect(() => {
    applyLocale(interfaceLocale(localStorage.getItem('knowledge-interface-locale')));
    const theme = localStorage.getItem('knowledge-theme');
    if (window.matchMedia('(max-width: 700px)').matches) setNavigationOpen(false);
    const systemTheme = window.matchMedia('(prefers-color-scheme: dark)');
    setDark(theme ? theme === 'dark' : systemTheme.matches);
    const updateTheme = (event: MediaQueryListEvent) => {
      if (!localStorage.getItem('knowledge-theme')) setDark(event.matches);
    };
    systemTheme.addEventListener('change', updateTheme);
    const saved = sessionStorage.getItem('knowledge-token');
    if (!saved) setLoading(false);
    else api<User>('/user', saved).then(account => {
      activeToken.current = saved;
      applyLocale(interfaceLocale(account.locale));
      setUser(account);
      setToken(saved);
    }).catch(report).finally(() => setLoading(false));
    return () => systemTheme.removeEventListener('change', updateTheme);
  }, []);

  useEffect(() => {
    if (!user) return;
    function keyboard(event: KeyboardEvent) {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k' && !requestLock.current
          && !document.querySelector('dialog[open]')) {
        event.preventDefault();
        setView('search');
        requestAnimationFrame(() => window.document.getElementById('workspace-search-input')?.focus());
      }
    }
    window.addEventListener('keydown', keyboard);
    return () => window.removeEventListener('keydown', keyboard);
  }, [user]);

  useEffect(() => {
    if (!token) return;
    let mounted = true;
    const commit = <T,>(setter: (value: T) => void) => (value: T) => {
      if (mounted && activeToken.current === token && activeOrganization.current === organization) setter(value);
    };
    setLibraryLoading(true);
    void Promise.allSettled([
      allPages<Document>('/documents', token, organization).then(commit(setDocuments)).catch(commit(report)),
      allPages<KnowledgeBase>('/knowledge-bases', token, organization).then(commit(setBases)).catch(commit(report)),
    ]).then(() => commit(setLibraryLoading)(false));
    api<Organization[]>('/organizations', token).then(commit(setOrganizations)).catch(commit(report));
    api<Model[]>('/models', token).then(commit(setModels)).catch(commit(report));
    return () => { mounted = false; };
  }, [token, organization]);

  useEffect(() => {
    if (!token) return;
    let active = true;
    setHistoryLoading(true);
    const timer = setTimeout(async () => {
      try {
        const result = await api<Page<Conversation>>('/conversations?' + new URLSearchParams({ q: historySearch.trim() }),
          token, 'GET', undefined, organization);
        if (!active || activeToken.current !== token || activeOrganization.current !== organization) return;
        setHistory(result.data);
        setHistoryPage(1);
        setHistoryLastPage(result.last_page);
      } catch (reason) {
        if (active && activeToken.current === token && activeOrganization.current === organization) report(reason);
      } finally {
        if (active) setHistoryLoading(false);
      }
    }, historySearch ? 250 : 0);
    return () => { active = false; clearTimeout(timer); };
  }, [token, organization, historySearch, historyReload]);

  const indexing = documents.some(doc => ['pending', 'processing'].includes(doc.status));
  useEffect(() => {
    if (!token || !indexing) return;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      try {
        const records = await allPages<Document>('/documents', token, organization);
        if (!stopped && activeToken.current === token && activeOrganization.current === organization) setDocuments(records);
      } catch (reason) {
        if (!stopped && activeToken.current === token && activeOrganization.current === organization) report(reason);
      } finally {
        if (!stopped && activeToken.current === token && activeOrganization.current === organization) {
          timer = setTimeout(poll, 4500);
        }
      }
    };
    timer = setTimeout(poll, 4500);
    return () => { stopped = true; clearTimeout(timer); };
  }, [token, indexing, organization]);

  useEffect(() => { messageEnd.current?.scrollIntoView({ block: 'nearest' }); }, [messages, pendingQuestion]);

  async function run(label: string, action: () => Promise<void>) {
    if (requestLock.current) return;
    requestLock.current = true;
    setBusy(label);
    setError('');
    try { await action(); }
    catch (reason) { report(reason); }
    finally { requestLock.current = false; setBusy(''); }
  }

  function authenticate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const body = Object.fromEntries(new FormData(event.currentTarget));
    void run('auth', async () => {
      const session = await api<{ token: string; user: User }>(register ? '/register' : '/login', '', 'POST',
        register ? { ...body, locale } : body);
      sessionStorage.setItem('knowledge-token', session.token);
      activeToken.current = session.token;
      setToken(session.token);
      setUser(session.user);
      applyLocale(interfaceLocale(session.user.locale));
    });
  }

  const ready = selected.filter(id => documents.some(doc => doc.id === id && doc.status === 'ready'));
  const hasArchivedSelection = documents.some(doc => !!doc.superseded_at && selected.includes(doc.id));
  const today = new Date().toISOString().slice(0, 10);
  const hasUnavailableSelection = documents.some(doc => selected.includes(doc.id)
    && (doc.publication_state === 'draft' || (doc.expires_on && doc.expires_on < today)));
  const visibleDocuments = documents.filter(doc => (!baseFilter || String(doc.knowledge_base_id) === baseFilter)
    && (!doc.superseded_at || showPrevious || selected.includes(doc.id))
    && (!documentStatus || doc.status === documentStatus)
    && [doc.name, doc.folder, ...(doc.tags ?? [])].some(value => value?.toLocaleLowerCase().includes(documentSearch.trim().toLocaleLowerCase())))
    .sort((a, b) => documentSort === 'name' ? a.name.localeCompare(b.name) : b.id - a.id);

  function requestComparison(ids: string[]) {
    return api<ComparisonReport>('/document-comparisons', token, 'POST', { document_ids: ids }, organization);
  }

  function exportComparison(report: ComparisonReport) {
    void run('export-comparison', async () => {
      const updated = await requestComparison(report.documents.map(document => document.id));
      downloadJson('document-comparison.json', updated);
    });
  }

  function loadAnalytics(days: number, exporting = false) {
    void run('analytics', async () => {
      const report = await api<UsageReport>('/analytics?days=' + days, token, 'GET', undefined, organization);
      if (exporting) downloadJson('workspace-analytics.json', report);
      else setAnalytics(report);
    });
  }

  function navigate(next: WorkspaceView) {
    setReviewSubject(null);
    setReviewLink(null);
    if (next !== 'history') setSearchSnapshot(null);
    if (requestLock.current) return;
    setView(next);
    if (window.matchMedia('(max-width: 700px)').matches) setNavigationOpen(false);
    setNotice('');
    setError('');
    requestAnimationFrame(() => viewHeading.current?.focus());
    if (next === 'analytics' && !analytics) loadAnalytics(30);
    if (next === 'feedback' && !feedback) void run('load-feedback', async () => {
      setFeedback(await allPages<FeedbackItem>('/feedback', token, organization));
    });
    if (next === 'reports' && !reports) void run('load-reports', async () => {
      setReports(await allPages<ReportSummary>('/reports', token, organization));
    });
  }

  async function openConversation(id: number) {
    const result = await api<Conversation & { messages: Message[]; recent_topics: string[] }>('/conversations/' + id, token, 'GET', undefined, organization);
    setConversation(result.id);
    setSearchSnapshot(null);
    setRenaming(false);
    setMessages(result.messages);
    setTopics(result.recent_topics);
    setQuestion('');
    setView('chat');
    requestAnimationFrame(() => viewHeading.current?.focus());
  }

  function newConversation() {
    navigate('chat');
    setConversation(null);
    setRenaming(false);
    setMessages([]);
    setTopics([]);
    setQuestion('');
  }

  async function openSearchResult(kind: SearchKind, id: number) {
    if (kind === 'documents') {
      const document = await api<Document>('/documents/' + id, token, 'GET', undefined, organization);
      setDocuments(items => [document, ...items.filter(item => item.id !== document.id)]);
      setBaseFilter('');
      setDocumentSearch('');
      setDocumentStatus('');
      setSelected(document.status === 'ready' ? [document.id] : []);
      if (document.superseded_at) setShowPrevious(true);
      setView('documents');
    } else if (kind === 'knowledge_bases') {
      setBaseFilter(String(id));
      setSelected([]);
      setDocumentSearch('');
      setDocumentStatus('');
      setView('documents');
    } else if (kind === 'conversations') {
      await openConversation(id);
    } else if (kind === 'shared_conversations') {
      const snapshot = await api<SharedThread>('/shared-conversations/' + id, token, 'GET', undefined, organization);
      setSearchSnapshot(snapshot);
      setView('history');
    } else {
      const report = await api<ReportDraft>('/reports/' + id, token, 'GET', undefined, organization);
      setReports(items => [report, ...(items ?? []).filter(item => item.id !== id)]);
      setReportDraft(report);
      setView('reports');
    }
    requestAnimationFrame(() => viewHeading.current?.focus());
  }

  function upload(files: File[], supersedes?: number) {
    void run('upload', async () => {
      if (files.length > 5) throw new Error(t("Choose up to five files at a time."));
      if (files.some(file => file.size > 10 * 1024 * 1024)) throw new Error(t("Files must be 10 MB or smaller."));
      let submitted = 0;
      try {
        for (const file of files) {
          const body = new FormData();
          body.append('file', file);
          if (supersedes !== undefined) body.append('supersedes_id', String(supersedes));
          else {
            if (organization && restrictUploads) body.append('restricted', '1');
            if (baseFilter) body.append('knowledge_base_id', baseFilter);
          }
          const record = await api<Document>('/documents', token, 'POST', body, organization);
          setDocuments(current => [record, ...current.filter(doc => doc.id !== record.id)]);
          submitted++;
        }
      } finally {
        if (submitted) setNotice(submitted === 1
          ? 'One document submitted. Check its indexing status below.'
          : `${submitted} documents submitted. Check their indexing status below.`);
      }
    });
  }

  function ask(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    sendQuestion(question.trim());
  }

  function sendQuestion(text: string) {
    if (!text || hasArchivedSelection || hasUnavailableSelection) return;
    void run('chat', async () => {
      const controller = new AbortController();
      const turn = { question: text, document_ids: ready, conversation_id: conversation, ...(model ? { model } : {}) };
      const signature = JSON.stringify(turn);
      if (retryTurn.current?.signature !== signature) retryTurn.current = { signature, id: crypto.randomUUID() };
      activeChat.current = controller;
      setProvisional([]);
      setChatStage('retrieving');
      setPendingQuestion(text);
      try {
        const reply = await requestChatStream<Omit<Message, 'role' | 'content'> & { conversation_id: number; assistant_message_id: number; answer: string }>(
          token, organization, { ...turn, client_turn_id: retryTurn.current.id }, controller.signal, update => {
            if (update.type === 'claim') setProvisional(items => [...items, update.text]);
            else setChatStage(update.stage);
          });
        setConversation(reply.conversation_id);
        setMessages(current => [...current, { role: 'user', content: text }, { id: reply.assistant_message_id, role: 'assistant', content: reply.answer, sources: reply.sources, model: reply.model, latency_ms: reply.latency_ms, usage: reply.usage }]);
        const topic = text.replace(/\s+/g, ' ').slice(0, 160);
        setTopics(current => [...new Set([...current, topic])].slice(-4));
        setQuestion('');
        retryTurn.current = null;
        setHistoryReload(value => value + 1);
      } catch (reason) {
        if (!controller.signal.aborted) throw reason;
        setNotice(t("Generation stopped. You can send the question again."));
      } finally {
        activeChat.current = null;
        setPendingQuestion('');
        setProvisional([]);
      }
    });
  }

  const languagePicker = <label>{copy.language} <select value={locale} disabled={!!busy}
    onChange={event => changeLocale(interfaceLocale(event.currentTarget.value))}>
    <option value="en" lang="en">English</option><option value="ar" lang="ar">العربية</option>
  </select></label>;

  if (loading) return <main className="authShell"><p role="status">{copy.opening}</p></main>;
  if (!user) return <main className="authShell">
    <section className="authIntro"><Brand locale={locale} /><span className="eyebrow">{copy.company}</span>
      <h1>{copy.heroStart}<br />{copy.heroEnd}</h1><p>{copy.heroDescription}</p>
    </section>
    <section className="authCard">{languagePicker}<h2>{register ? copy.createHeading : copy.signInHeading}</h2>
      {error && <p className="error" role="alert">{error}</p>}
      <form onSubmit={authenticate}>
        {register && <label>{copy.name}<input name="name" dir="auto" autoComplete="name" required maxLength={100} /></label>}
        <label>{copy.email}<input name="email" dir="ltr" type="email" autoComplete="email" required /></label>
        <label>{copy.password}<input name="password" dir="ltr" type="password" autoComplete={register ? 'new-password' : 'current-password'} required minLength={register ? 12 : undefined} /></label>
        {register && <label>{copy.confirmPassword}<input name="password_confirmation" dir="ltr" type="password" autoComplete="new-password" required /></label>}
        <button className="primary" disabled={!!busy}>{busy ? copy.wait : register ? copy.create : copy.signIn}</button>
      </form>
      <button className="link" disabled={!!busy} onClick={() => { setRegister(!register); setError(''); }}>{register ? copy.accountExists : copy.accountNew}</button>
    </section>
  </main>;

  const current = organizations.find(item => item.id === organization);
  const providerModels = models.filter(option => option.id !== 'local-excerpts');
  const pinnedModel = providerModels.length > 0 ? current?.provider_model : null;
  const selectableModels = organization ? models.filter(option => !option.id.startsWith('gemini/')) : models;
  const mayManage = !organization || current?.role === 'owner' || current?.role === 'manager';
  const memberPath = '/organizations/' + organization + '/members';
  const libraryVisible = view === 'documents' || (view === 'chat' && showChatLibrary);
  const processingUpdates = documents.filter(doc => ['pending', 'processing', 'failed'].includes(doc.status));
  return <InterfaceLanguage.Provider value={locale}><div className={'workspace productWorkspace' + (!navigationOpen ? ' navigationClosed' : '')}
    data-theme={dark ? 'dark' : 'light'}>
    <a className="skipToContent" href="#workspace-heading">{copy.skip}</a>
    <header><div className="headerStart"><button type="button" onClick={() => setNavigationOpen(value => !value)}
      aria-controls="workspace-sidebar" aria-expanded={navigationOpen}>{copy.menu}</button><Brand locale={locale} /></div>
      <div className="account"><button type="button" disabled={!!busy} onClick={() => navigate('search')}>{copy.search} <kbd dir="ltr">Ctrl K</kbd></button>
        <ReviewNotifications key={user.id + ':' + organization} request={requestReview} locale={locale}
          onOpen={target => {
            if (requestLock.current) return;
            if (target.review_id !== null) {
              navigate('reviews');
              setReviewLink({ id: target.review_id, sequence: ++reviewLinkSequence.current });
            } else if (target.document_id !== null) {
              if (target.action.startsWith('document_')) navigate('documents');
              else setDiscussionId(target.document_id);
            } else if (target.conversation_id !== null) {
              if (target.shared_snapshot) {
                void run('shared-conversation', async () => {
                  const snapshot = await requestReview<SharedThread>('/shared-conversations/' + target.conversation_id);
                  setSearchSnapshot(snapshot);
                  setView('history');
                });
              } else setConversationDiscussion({ id: target.conversation_id, title: '', owned: !!target.conversation_owned });
            } else if (target.action === 'invitation_received') {
              navigate('administration');
            }
          }} />
        <details className="profileMenu"><summary>{copy.indexing}{processingUpdates.length ? ' (' + new Intl.NumberFormat(interfaceFormattingLocale(locale)).format(processingUpdates.length) + ')' : ''}</summary><div>
          {processingUpdates.length ? <ul>{processingUpdates.slice(0, 5).map(doc => <li key={doc.id}><bdi>{doc.name}</bdi> · {copy[doc.status as 'pending' | 'processing' | 'failed']}</li>)}</ul>
            : <p>{copy.indexingEmpty}</p>}
          <button type="button" disabled={!!busy} onClick={event => {
            event.currentTarget.closest('details')?.removeAttribute('open'); navigate('documents');
          }}>{copy.openLibrary}</button>
        </div></details>
        <details className="profileMenu"><summary><bdi>{user.name}</bdi></summary><div>
          <p><bdi dir="ltr">{user.email}</bdi></p>
          {languagePicker}
          <button type="button" aria-pressed={dark} onClick={() => {
            localStorage.setItem('knowledge-theme', dark ? 'light' : 'dark');
            setDark(!dark);
          }}>{copy.darkMode}</button>
          <button type="button" onClick={() => {
            localStorage.removeItem('knowledge-theme');
            setDark(window.matchMedia('(prefers-color-scheme: dark)').matches);
            setNotice(copy.systemNotice);
          }}>{copy.systemAppearance}</button>
          <button disabled={!!busy} onClick={() => void run('logout', async () => { await api('/logout', token, 'POST'); clearSession(); })}>{copy.signOut}</button>
        </div></details>
      </div>
    </header>
    <aside className="history" id="workspace-sidebar" aria-label={copy.sidebar} hidden={!navigationOpen}>
      <label className="workspaceSelect">{copy.workspace}
        <select value={organization} disabled={!!busy} onChange={event => switchWorkspace(event.target.value)}>
          <option value="">{copy.personal}</option>
          {organizations.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
        </select>
      </label>
      <WorkspaceNavigation view={view} canReview={mayManage} organization={!!organization} onNavigate={navigate} busy={!!busy} locale={locale} />
    </aside>
    <main className="chat" id="workspace-content">
      <div className="chatTitle"><div><p className="workspaceName" dir="auto">{current?.name ?? copy.personalWorkspace}</p>
        <h1 id="workspace-heading" ref={viewHeading} tabIndex={-1}>{copy[view]}</h1></div>
        {view === 'chat' && <div className="chatActions">
          <button type="button" disabled={!!busy} onClick={newConversation}>{t("New conversation")}</button>
          {conversation !== null && <button type="button" disabled={!!busy} aria-expanded={renaming}
            onClick={() => setRenaming(value => !value)}>{t("Rename conversation")}</button>}
          <button type="button" aria-expanded={showChatLibrary} aria-controls="document-library"
            onClick={() => setShowChatLibrary(value => !value)}>{t("Sources")}{ready.length ? ' (' + ready.length + ')' : ''}</button>
        </div>}
      </div>
      {error && <p className="error" role="alert">{error}</p>}
      {notice && <p className="notice" role="status">{notice}</p>}
      {view === 'overview' && <div className="overview">
        <section className="overviewWelcome">
          <div><h2>{t("Welcome,")}{' '}<bdi>{user.name}</bdi></h2><p>{t("Ask a question, review its sources, or manage your workspace documents.")}</p></div>
          <div className="chatActions"><button type="button" className="primary" disabled={!!busy} onClick={() => navigate('chat')}>{t("Open AI Assistant")}</button>
            <button type="button" disabled={!!busy} onClick={() => navigate('documents')}>{mayManage ? (t("Upload documents")) : (t("Browse documents"))}</button></div>
        </section>
        {libraryLoading ? <p role="status">{t("Loading workspace totals…")}</p> : <dl className="overviewMetrics">
          <div><dt>{t("Documents")}</dt><dd>{numeric.format(documents.filter(item => !item.superseded_at).length)}</dd></div>
          <div><dt>{t("Ready to query")}</dt><dd>{numeric.format(documents.filter(item => !item.superseded_at && item.status === 'ready'
            && item.publication_state !== 'draft' && (!item.expires_on || item.expires_on >= today)).length)}</dd></div>
          <div><dt>{t("Processing")}</dt><dd>{numeric.format(documents.filter(item => item.status === 'pending' || item.status === 'processing').length)}</dd></div>
          <div><dt>{t("Knowledge bases")}</dt><dd>{numeric.format(bases.length)}</dd></div>
        </dl>}
        <div className="overviewLists">
          <section><h2>{t("Recent conversations")}</h2>
            {historyLoading ? <p role="status">{t("Loading…")}</p> : history.length && !historySearch ? <ul>{history.slice(0, 5).map(item => <li key={item.id}>
              <button type="button" disabled={!!busy} dir="auto" onClick={() => void run('history', () => openConversation(item.id))}>{item.title}</button>
            </li>)}</ul> : <p className="muted">{t("Start a conversation to see it here.")}</p>}
            <button type="button" disabled={!!busy} onClick={() => { setHistorySearch(''); navigate('history'); }}>{t("View conversations")}</button>
          </section>
          <section><h2>{t("Recently uploaded")}</h2>
            {documents.length ? <ul>{[...documents].sort((a, b) => b.id - a.id).filter(item => !item.superseded_at).slice(0, 5).map(item => <li key={item.id}>
              <span dir="auto">{item.name}</span> <span className={'status ' + item.status}>{documentStatusLabel[item.status]}</span>
            </li>)}</ul> : <p className="muted">{t("Upload a document and wait for it to become ready before asking a question.")}</p>}
            <button type="button" disabled={!!busy} onClick={() => navigate('documents')}>{t("View documents")}</button>
          </section>
        </div>
      </div>}
      {view === 'administration' && <section className="organizationControls settingsPane" aria-label={t("Organization settings")}>
        <p className="muted">{t("Your account ID is")}{' '}{user.id}{t(". Share it with the organization owner.")}</p>
        <form onSubmit={event => {
          event.preventDefault();
          const form = event.currentTarget;
          const tokenValue = new FormData(form).get('invitation');
          void run('accept-invitation', async () => {
            const joined = await api<Organization>('/workspace-invitations/accept', token, 'POST', { token: tokenValue });
            setOrganizations(items => [...items.filter(item => item.id !== joined.id), joined]);
            switchWorkspace(joined.id);
            form.reset();
          });
        }}>
          <label>{t("Invitation code")}<input name="invitation" type="password" autoComplete="off" required minLength={48} maxLength={48} /></label>
          <button disabled={!!busy}>{t("Accept invitation")}</button>
        </form>
        <form onSubmit={event => {
          event.preventDefault();
          const form = event.currentTarget;
          const name = new FormData(form).get('name');
          void run('create-organization', async () => {
            const result = await api<Organization>('/organizations', token, 'POST', { name });
            setOrganizations(items => [...items, result]);
            switchWorkspace(result.id);
            form.reset();
          });
        }}>
          <label>{t("Organization name")}<input name="name" required maxLength={100} /></label>
          <button disabled={!!busy}>{t("Create organization")}</button>
        </form>
        {current?.role === 'owner' && <>
          <form key={current.id + ':provider'} onSubmit={event => {
            event.preventDefault();
            const fields = new FormData(event.currentTarget);
            const policy = { allows_provider_processing: fields.has('allow_provider'), provider_model: fields.get('provider_model') || null };
            void run('provider-policy', async () => {
              const result = await api<Pick<Organization, 'allows_provider_processing' | 'provider_model'>>(
                '/organizations/' + organization + '/provider-policy', token, 'PUT', policy);
              setOrganizations(items => items.map(item => item.id === organization ? { ...item, ...result } : item));
              setModel('');
            });
          }}>
            <label><input name="allow_provider" type="checkbox" defaultChecked={current.allows_provider_processing} />{t("Allow AI provider processing")}</label>
            <label>{t("Approved provider model")}<select name="provider_model" defaultValue={current.provider_model ?? ''}>
              <option value="">{t("Use configured OpenAI models")}</option>
              {current.provider_model && !providerModels.some(option => option.id === current.provider_model) &&
                <option value={current.provider_model}>{current.provider_model}{' '}{t("(unavailable)")}</option>}
              {providerModels.map(option => <option key={option.id} value={option.id}>{option.label}</option>)}
            </select></label>
            <small>{t("OpenAI processes embeddings. Pin a Gemini model here to allow Google to generate answers for this workspace.")}</small>
            <button disabled={!!busy}>{t("Save provider policy")}</button>
          </form>
          <form onSubmit={event => {
            event.preventDefault();
            const form = event.currentTarget;
            const fields = Object.fromEntries(new FormData(form));
            void run('issue-invitation', async () => {
              const issued = await api<{id: number; token: string; expires_at: string}>('/organizations/' + organization + '/invitations',
                token, 'POST', fields);
              setInvitation(issued);
              form.reset();
            });
          }}>
            <label>{t("Invite account ID")}<input name="user_id" inputMode="numeric" pattern="[1-9][0-9]*" required /></label>
            <label>{t("Invitation role")}<select name="role"><option value="member">{t("Member")}</option><option value="manager">{t("Manager")}</option></select></label>
            <button disabled={!!busy}>{t("Create invitation")}</button>
          </form>
          {invitation && <div className="documentAccess">
            <label>{t("One-time code")}<input value={invitation.token} readOnly onFocus={event => event.target.select()} /></label>
            <p className="muted">{t("Share this code privately with the intended account. It expires in 24 hours.")}</p>
            <button disabled={!!busy} onClick={() => void run('revoke-invitation', async () => {
              await api('/organizations/' + organization + '/invitations/' + invitation.id, token, 'DELETE');
              setInvitation(null);
            })}>{t("Revoke invitation")}</button>
            <button type="button" disabled={!!busy} onClick={() => setInvitation(null)}>{t("Hide code")}</button>
          </div>}
          <form key={current.id} onSubmit={event => {
            event.preventDefault();
            const value = String(new FormData(event.currentTarget).get('limit') ?? '');
            void run('update-limit', async () => {
              const result = await api<{ daily_chat_limit: number | null }>('/organizations/' + organization + '/limits', token, 'PUT',
                { daily_chat_limit: value === '' ? null : Number(value) });
              setOrganizations(items => items.map(item => item.id === organization ? { ...item, ...result } : item));
            });
          }}>
            <label>{t("Daily chat limit")}<input name="limit" type="number" min={0} max={100000} defaultValue={current.daily_chat_limit ?? ''} /></label>
            <small>{t("Blank uses the server default. Zero removes the workspace cap.")}</small>
            <button disabled={!!busy}>{t("Save limit")}</button>
          </form>
          <button type="button" disabled={!!busy} onClick={() => void run('members', async () => setMembers(await api<Member[]>(memberPath, token)))}>{t("Load members")}</button>
          <form onSubmit={event => {
            event.preventDefault();
            const form = event.currentTarget;
            const body = Object.fromEntries(new FormData(form));
            void run('save-member', async () => {
              await api(memberPath, token, 'POST', body);
              setMembers(await api<Member[]>(memberPath, token));
              form.reset();
            });
          }}>
            <label>{t("Member account ID")}<input name="user_id" inputMode="numeric" pattern="[1-9][0-9]*" required /></label>
            <label>{t("Role")}<select name="role"><option value="member">{t("Member")}</option><option value="manager">{t("Manager")}</option></select></label>
            <button disabled={!!busy}>{t("Save member")}</button>
          </form>
          {members?.map(member => <div key={member.id} className="member">
            <span><bdi>{member.name}</bdi> · {memberRoleLabel[member.role]}</span>
            {member.role !== 'owner' && <button type="button" disabled={!!busy} onClick={() => void run('remove-member', async () => {
              await api(memberPath + '/' + member.id, token, 'DELETE');
              setMembers(items => items?.filter(item => item.id !== member.id) ?? null);
            })}>{t("Remove")}</button>}
          </div>)}
        </>}
      </section>}
      {view === 'reviews' && organization && <WorkspaceReviews key={organization + ':' + reviewSubject?.type + ':' + reviewSubject?.id + ':' + reviewLink?.sequence}
        subject={reviewSubject} request={requestReview} initialId={reviewSubject ? null : reviewLink?.id ?? null}
        onDiscuss={(subject, owned) => {
          if (subject.type === 'document') setDiscussionId(subject.id);
          else setConversationDiscussion({ id: subject.id, title: subject.name, owned });
        }} />}
      {view === 'history' && <section className="conversationList" aria-label={t("Saved conversations")}>
      <button className="new" disabled={!!busy} onClick={newConversation}>{t("New conversation")}</button>
      <label className="historySearch">{t("Search conversations")}<input type="search" maxLength={120} disabled={busy === 'history-page'} value={historySearch} onChange={event => setHistorySearch(event.target.value)} /></label>
      {historyLoading && <p className="muted" role="status">{t("Loading conversations…")}</p>}
      {!historyLoading && history.length === 0 && <p className="muted">{historySearch ? (t("No matching conversations.")) : (t("Your saved conversations will appear here."))}</p>}
      {!historyLoading && history.map(item => <button dir="auto" className="historyItem" key={item.id} aria-current={conversation === item.id ? 'true' : undefined} disabled={!!busy} onClick={() => void run('history', () => openConversation(item.id))}>{item.title}</button>)}
      {!historyLoading && historyPage < historyLastPage && <button disabled={!!busy} onClick={() => void run('history-page', async () => {
        const page = historyPage + 1;
        const result = await api<Page<Conversation>>('/conversations?' + new URLSearchParams({ q: historySearch.trim(), page: String(page) }),
          token, 'GET', undefined, organization);
        setHistory(current => [...current, ...result.data.filter(item => !current.some(previous => previous.id === item.id))]);
        setHistoryPage(page);
        setHistoryLastPage(result.last_page);
      })}>{t("Load more conversations")}</button>}
      {conversation !== null && <button className="remove" disabled={!!busy} onClick={() => {
        if (!window.confirm(t("Delete this conversation and its messages?"))) return;
        void run('delete-conversation', async () => {
          await api('/conversations/' + conversation, token, 'DELETE', undefined, organization);
          setConversation(null);
          setMessages([]);
          setTopics([]);
          setQuestion('');
          setHistoryReload(value => value + 1);
        });
      }}>{t("Delete current conversation")}</button>}
      {conversation !== null && <button type="button" disabled={!!busy} onClick={() => void run('export-conversation', async () => {
        const result = await api<Conversation & { messages: Message[] }>('/conversations/' + conversation, token, 'GET', undefined, organization);
        downloadJson('conversation.json', { title: result.title, messages: result.messages });
        setNotice(t("Conversation exported."));
      })}>{t("Export current conversation")}</button>}
      {organization && conversation !== null && <button type="button" disabled={!!busy}
        onClick={() => setConversationDiscussion({ id: conversation, title: history.find(item => item.id === conversation)?.title ?? '', owned: true })}>{t("Discuss current conversation")}</button>}
      {organization && conversation !== null && <button type="button" disabled={!!busy} onClick={() => {
        setReviewSubject({ id: conversation, name: history.find(item => item.id === conversation)?.title ?? 'Current conversation', type: 'conversation' });
        setView('reviews');
      }}>{t("Request conversation review")}</button>}
      {organization && <ConversationSharing key={organization + ':' + conversation + ':' + searchSnapshot?.id} conversation={conversation}
        initialSnapshot={searchSnapshot} openDiscussion={thread => setConversationDiscussion({ ...thread, owned: false })}
        openOwned={id => void run('history', () => openConversation(id))}
        exportSnapshot={snapshot => downloadJson('shared-conversation.json', snapshot)}
        request={requestReview} />}
      </section>}
      {view === 'comparison' && <div className="comparisonToolbar">
        <button type="button" disabled={!!busy} onClick={() => navigate('documents')}>{t("Select documents")}</button>
        <button type="button" disabled={!!busy || ready.length < 2 || ready.length > 5}
          onClick={() => void run('compare', async () => setComparison(await requestComparison(ready.map(String))))}>
          {busy === 'compare' ? (t("Comparing…")) : (t("Compare selected documents"))}
        </button>
        <span className="muted">{t("Select 2–5 indexed documents.")}</span>
      </div>}
      {view === 'search' && <WorkspaceSearch key={organization} results={searchResults} submitted={searchSubmitted} recent={searchRecent} busy={!!busy} onClose={() => navigate('overview')}
        bases={bases} semantic={providerModels.length > 0 && (!current || !!current.allows_provider_processing)}
        onSearch={options => void run('workspace-search', async () => {
          setSearchResults(null);
          const result = await api<SearchResults>('/search', token, 'POST', options, organization);
          setSearchSubmitted(options);
          setSearchRecent(items => [options.query, ...items.filter(item => item !== options.query)].slice(0, 8));
          setSearchResults(result);
        })}
        onPreview={passage => setPreviewTarget({ id: Number(passage.document_id), location: passage.location, excerpt: passage.text })}
        onOpen={(kind, id) => void run('open-search-result', () => openSearchResult(kind, id))} />}
      {view === 'comparison' && comparison && <DocumentComparison report={comparison} busy={!!busy} onClose={() => setComparison(null)} onExport={() => exportComparison(comparison)} />}
      {view === 'spreadsheet' && <SpreadsheetWorkspace key={organization}
        documents={documents.filter(item => item.status === 'ready' && !item.superseded_at
          && item.publication_state !== 'draft' && (!item.expires_on || item.expires_on >= today) && /\.(csv|xlsx)$/i.test(item.name))}
        request={(id, options) => api<SpreadsheetResult>('/documents/' + id + '/spreadsheet-analysis', token, 'POST', options, organization)}
        downloadPdf={async (id, options) => {
          const file = await api<Blob>('/documents/' + id + '/spreadsheet-analysis', token, 'POST',
            { ...options, export: 'pdf' }, organization, true);
          downloadFile('spreadsheet-analysis.pdf', file);
        }}
        downloadXlsx={payload => {
          const bytes = Uint8Array.from(atob(payload), character => character.charCodeAt(0));
          downloadFile('spreadsheet-analysis.xlsx', new Blob([bytes], {
            type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
          }));
        }}
        exportResults={result => {
          const cell = (text: string) => '"' + (/^[\s=+@-]/u.test(text) ? "'" + text : text).replaceAll('"', '""') + '"';
          const period = result.analysis?.period;
          const rows = [['Sheet', 'Operation', 'Group', 'Value', 'Source rows',
            ...(period ? ['Interval', 'Date column', 'From', 'To', 'Previous period change (%)'] : [])],
          ...(result.analysis?.results ?? []).map(item => [
            item.source_sheet ?? result.sheet, result.analysis!.operation, item.label, item.value ?? '', item.rows.join(' '),
            ...(period ? [period.interval, period.date_column, period.from ?? '', period.to ?? '', item.previous_period_change_pct ?? ''] : []),
          ])];
          downloadFile('spreadsheet-analysis.csv', new Blob([rows.map(row => row.map(cell).join(',')).join('\r\n')], { type: 'text/csv;charset=utf-8' }));
        }} />}
      {view === 'analytics' && mayManage && analytics && <WorkspaceAnalytics report={analytics} busy={!!busy} onClose={() => navigate('overview')}
        onRange={days => loadAnalytics(days)} onExport={() => loadAnalytics(analytics.days, true)} />}
      {view === 'feedback' && mayManage && feedback && <FeedbackReview items={feedback} busy={!!busy} onClose={() => navigate('overview')}
        onReview={(id, status) => void run('review-feedback', async () => {
          await api('/feedback/' + id, token, 'PATCH', { status }, organization);
          setFeedback(items => items?.filter(item => item.id !== id) ?? null);
        })}
        onExport={() => void run('export-feedback', async () => {
          const candidates = await allPages<object>('/feedback/evaluation-candidates', token, organization);
          downloadJson('evaluation-candidates.json', { candidates });
        })} />}
      {view === 'reports' && <div className="comparisonToolbar"><button type="button" disabled={!!busy} onClick={() => navigate('documents')}>{t("Select report sources")}</button></div>}
      {view === 'reports' && reports && <BusinessReports reports={reports} draft={reportDraft} busy={!!busy}
        selected={hasArchivedSelection || hasUnavailableSelection ? 0 : ready.length}
        onClose={() => { setReportDraft(null); navigate('overview'); }}
        onGenerate={template => void run('generate-report', async () => {
          const draft = await api<ReportDraft>('/reports', token, 'POST', { template, document_ids: ready }, organization);
          setReportDraft(draft);
          setReports(items => [draft, ...(items ?? [])]);
        })}
        onOpen={id => void run('open-report', async () => setReportDraft(await api<ReportDraft>('/reports/' + id, token, 'GET', undefined, organization)))}
        onSave={(title, body) => {
          if (!reportDraft) return;
          void run('save-report', async () => {
            const draft = await api<ReportDraft>('/reports/' + reportDraft.id, token, 'PUT', { title, body }, organization);
            setReportDraft(draft);
            setReports(items => items?.map(item => item.id === draft.id ? draft : item) ?? null);
          });
        }}
        onExport={() => {
          if (!reportDraft) return;
          void run('export-report', async () => downloadFile('business-report.docx',
            await api<Blob>('/reports/' + reportDraft.id + '/docx', token, 'GET', undefined, organization, true)));
        }}
        onDelete={() => {
          if (!reportDraft || !window.confirm(t("Delete this report draft?"))) return;
          void run('delete-report', async () => {
            await api('/reports/' + reportDraft.id, token, 'DELETE', undefined, organization);
            setReports(items => items?.filter(item => item.id !== reportDraft.id) ?? null);
            setReportDraft(null);
          });
        }} />}
      {['analytics', 'feedback', 'reports'].includes(view) && !!busy && <p role="status">{t("Working…")}</p>}
      {view === 'chat' && <>
      {renaming && conversation !== null && <form className="renameConversation" onSubmit={event => {
        event.preventDefault();
        const title = String(new FormData(event.currentTarget).get('title') ?? '').trim();
        if (!title) { setError(t("Enter a title for this conversation.")); return; }
        void run('rename-conversation', async () => {
          const updated = await api<Conversation>('/conversations/' + conversation, token, 'PATCH', { title }, organization);
          setHistory(items => items.map(item => item.id === updated.id ? updated : item));
          setRenaming(false);
          setHistoryReload(value => value + 1);
          setNotice(t("Conversation renamed."));
        });
      }}>
        <label>{t("Conversation title")}<input name="title" dir="auto" required maxLength={100}
          defaultValue={history.find(item => item.id === conversation)?.title ?? ''} /></label>
        <button disabled={!!busy}>{t("Save title")}</button>
        <button type="button" disabled={!!busy} onClick={() => setRenaming(false)}>{t("Cancel")}</button>
      </form>}
      <div className="chatOptions">{pinnedModel ? <span className="model">{t("Workspace model")}{' '}{pinnedModel}</span> : selectableModels.length > 0 && <label className="model">{t("Model")}<select disabled={!!busy} value={model} onChange={event => setModel(event.target.value)}>
        <option value="">{t("Default")}</option>{selectableModels.map(option => <option key={option.id} value={option.id}>{option.label}</option>)}
      </select></label>}</div>
      <div className="thread" role="log" aria-label={t("Conversation")} aria-live="polite">
        {!messages.length && !pendingQuestion && <div className="welcome">
          <span className="mark large" aria-hidden="true">✦</span><h2>{t("What would you like to know?")}</h2>
        <p>{t("Choose sources for a company question. Open a citation under the answer to verify the evidence.")}</p>
          <div className="suggestions">{suggestions.map(prompt => <button key={prompt} dir="auto" onClick={() => { setQuestion(prompt); composer.current?.focus(); }}>{prompt}</button>)}</div>
        </div>}
        {messages.map((message, index) => <article className={'message ' + message.role} key={index}>
          <strong>{message.role === 'user' ? (t("You")) : (t("Assistant"))}</strong>
          <p dir="auto">{message.content}</p>
          {message.role === 'assistant' && <button type="button" onClick={async () => {
            try { await navigator.clipboard.writeText(message.content); setNotice(t("Response copied.")); }
            catch { setError(t("The clipboard is unavailable in this browser.")); }
          }}>{t("Copy response")}</button>}
          {message.role === 'assistant' && index === messages.length - 1 && messages[index - 1]?.role === 'user'
            && <button type="button" disabled={!!busy || hasArchivedSelection || hasUnavailableSelection} onClick={() => {
              retryTurn.current = null;
              const previous = messages[index - 1].content;
              setQuestion(previous);
              sendQuestion(previous);
            }}>{t("Regenerate with selected sources")}</button>}
          {message.role === 'user' && <button type="button" disabled={!!busy} onClick={() => {
            setQuestion(message.content); composer.current?.focus();
          }}>{t("Reuse question")}</button>}
          {message.model && <small>{message.model}{message.latency_ms !== undefined ? ' · ' + (message.latency_ms / 1000).toFixed(2) + ' s' : ''}{message.usage?.total_tokens ? ' · ' + message.usage.total_tokens + (" " + t("generation tokens")) : ''}</small>}
          {message.role === 'assistant' && message.id !== undefined && conversation !== null && <AnswerFeedback busy={!!busy}
            saved={submittedFeedback.includes(message.id)} onSave={draft => void run('save-feedback', async () => {
              await api('/conversations/' + conversation + '/messages/' + message.id + '/feedback', token, 'PUT', draft, organization);
              setSubmittedFeedback(ids => [...ids, message.id!]);
            })} />}
          {!!message.sources?.length && <div className="sources">{message.sources.map(source => <details key={source.id}>
            <summary>[{source.id}] {source.name || documents.find(doc => String(doc.id) === source.document_id)?.name || (t("Document") + " ") + source.document_id} · {source.location}</summary>
            <p dir="auto">{source.excerpt}</p>
            <button type="button" onClick={() => setPreviewTarget({ id: Number(source.document_id), location: source.location, excerpt: source.excerpt })}>{t("Open cited passage")}</button>
          </details>)}</div>}
        </article>)}
        {pendingQuestion && <article className="message user"><strong>{t("You")}</strong><p dir="auto">{pendingQuestion}</p></article>}
        <div ref={messageEnd} />
      </div>
      {pendingQuestion && <section className="message assistant" aria-label={t("Provisional answer")}>
        <p role="status">{chatStage === 'verifying' ? (t("Verifying the answer and its sources…"))
          : chatStage === 'generating' ? (t("Generating a provisional answer…")) : (t("Finding authorized evidence…"))}</p>
        {provisional.map((claim, index) => <p key={index} dir="auto">{claim}</p>)}
      </section>}
      {topics.length > 0 && <details className="recentTopics"><summary>{t("Recent topics")}</summary><ul>{topics.map(topic => <li key={topic} dir="auto">{topic}</li>)}</ul></details>}
      <form className="composer" onSubmit={ask}>
        <label htmlFor="question">{t("Your question")}</label>
        <textarea id="question" ref={composer} dir="auto" rows={3} maxLength={4000} value={question} disabled={busy === 'chat'} onChange={event => setQuestion(event.target.value)} placeholder={t("What is our annual leave policy?")} />
        <div className="composerFooter"><span>{hasArchivedSelection || hasUnavailableSelection ? (t("Chat needs current, published, unexpired documents.")) : ready.length ? ready.length + (" " + t("selected")) : (t("No documents selected"))}</span>
          {busy === 'chat' ? <button type="button" onClick={() => activeChat.current?.abort()}>{t("Stop generation")}</button>
            : <button className="primary" disabled={!!busy || !question.trim() || hasArchivedSelection || hasUnavailableSelection}>{t("Send question")}</button>}
        </div>
      </form>
      </>}
    {libraryVisible && <section className={'library' + (view === 'documents' ? ' fullLibrary' : ' chatLibrary')} id="document-library" aria-label={t("Document library")}>
      <h2>{t("Document library")}</h2>
      <div className="documentFilters">
        <label>{t("Find documents")}<input type="search" value={documentSearch} onChange={event => setDocumentSearch(event.target.value)} /></label>
        <label>{t("Status")}<select value={documentStatus} onChange={event => setDocumentStatus(event.target.value)}>
          <option value="">{t("All statuses")}</option><option value="pending">{t("Pending")}</option><option value="processing">{t("Processing")}</option>
          <option value="ready">{t("Ready")}</option><option value="failed">{t("Failed")}</option><option value="deleting">{t("Deleting")}</option>
        </select></label>
        <label>{t("Sort")}<select value={documentSort} onChange={event => setDocumentSort(event.target.value === 'name' ? 'name' : 'recent')}>
          <option value="recent">{t("Newest first")}</option><option value="name">{t("Name")}</option>
        </select></label>
      </div>
      {bases.length > 0 && <label className="workspaceSelect">{t("Knowledge base")}<select value={baseFilter} disabled={!!busy} onChange={event => { setBaseFilter(event.target.value); setSelected([]); setEditingMetadata(null); }}>
          <option value="">{t("All documents")}</option>
          {bases.map(base => <option key={base.id} value={base.id}>{base.name}{base.department ? ' · ' + base.department : ''}</option>)}
        </select>
      </label>}
      {mayManage && <details className="organizationControls">
        <summary>{t("Manage knowledge bases")}</summary>
        <form key={baseFilter} onSubmit={event => {
          event.preventDefault();
          const form = event.currentTarget;
          const data = new FormData(form);
          void run('knowledge-base', async () => {
            const base = await api<KnowledgeBase>(baseFilter ? '/knowledge-bases/' + baseFilter : '/knowledge-bases', token,
              baseFilter ? 'PUT' : 'POST',
              { name: data.get('name'), department: data.get('department') || null, requires_approval: data.has('approval') }, organization);
            setBases(current => [...current.filter(item => item.id !== base.id), base].sort((a, b) => a.name.localeCompare(b.name)));
            setBaseFilter(String(base.id));
            setSelected([]);
          });
        }}>
          <label>{t("Name")}<input name="name" required maxLength={100} defaultValue={bases.find(base => String(base.id) === baseFilter)?.name} /></label>
          <label>{t("Department")}<input name="department" maxLength={100} defaultValue={bases.find(base => String(base.id) === baseFilter)?.department ?? ''} /></label>
          <label><input type="checkbox" name="approval" defaultChecked={bases.find(base => String(base.id) === baseFilter)?.requires_approval} />{t("Require publication approval")}</label>
          <button disabled={!!busy}>{baseFilter ? (t("Save settings")) : (t("Create knowledge base"))}</button>
          {baseFilter && <button type="button" disabled={!!busy} onClick={() => { setBaseFilter(''); setSelected([]); }}>{t("Create another")}</button>}
        </form>
      </details>}
      {organization && mayManage && <label className="restrictUploads">
        <input type="checkbox" checked={restrictUploads} disabled={!!busy} onChange={event => setRestrictUploads(event.target.checked)} />{t("Restrict new uploads")}</label>}
      <input type="file" multiple hidden ref={fileInput} accept=".pdf,.docx,.csv,.txt,.xlsx,.pptx,.md,.markdown" onChange={event => {
        const files = Array.from(event.target.files ?? []);
        event.target.value = '';
        if (files.length) upload(files);
      }} />
      <input type="file" hidden ref={revisionInput} accept=".pdf,.docx,.csv,.txt,.xlsx,.pptx,.md,.markdown" onChange={event => {
        const file = event.target.files?.[0];
        const target = revisionTarget.current;
        event.target.value = '';
        revisionTarget.current = null;
        if (file && target !== null) upload([file], target);
      }} />
      {mayManage && <button className="upload" type="button" disabled={!!busy} onClick={() => fileInput.current?.click()}
        onDragOver={event => event.preventDefault()}
        onDrop={event => {
          event.preventDefault();
          if (busy) return;
          const files = Array.from(event.dataTransfer.files);
          if (files.length) upload(files);
        }}><strong>{busy === 'upload' ? (t("Uploading…")) : (t("Choose or drop documents"))}</strong><span>{t("Up to five files, 10 MB each. PDF, DOCX, PPTX, XLSX, CSV, TXT, Markdown.")}</span></button>}
      {libraryLoading && <p role="status">{t("Loading documents…")}</p>}
      {!libraryLoading && !visibleDocuments.length && <p className="muted">{t("No documents in this view.")}</p>}
      {documents.some(doc => doc.superseded_at) && <label className="restrictUploads">
        <input type="checkbox" checked={showPrevious} onChange={event => setShowPrevious(event.target.checked)} />{t("Show previous versions")}</label>}
      <div className="documentGrid">{visibleDocuments.map(doc => <div className="document" key={doc.id}>
        <label><input type="checkbox" disabled={doc.status !== 'ready' || !!busy || (ready.length >= 20 && !selected.includes(doc.id))} checked={selected.includes(doc.id)} onChange={event => setSelected(current => event.target.checked ? [...current, doc.id] : current.filter(id => id !== doc.id))} /><span dir="auto">{ready.includes(doc.id) ? `${ready.indexOf(doc.id) + 1}. ` : ''}{doc.name}</span></label>
        <span className={'status ' + doc.status}>{documentStatusLabel[doc.status]}</span>
        {doc.publication_state === 'draft' && <span className="status">{t("Draft")}</span>}
        {doc.expires_on && <span className="status">{doc.expires_on < today ? (t("Expired") + " ") : (t("Expires") + " ")}{doc.expires_on}</span>}
        {(doc.folder || !!doc.tags?.length) && <p className="muted" dir="auto">{[doc.folder, ...(doc.tags ?? [])].filter(Boolean).join(' · ')}</p>}
        {doc.version_series && <span className="status">{t("Version")}{' '}{numeric.format(doc.version_number ?? 1)}{doc.superseded_at ? (" " + t("· Archived")) : ''}</span>}
        {doc.status === 'ready' && <button type="button" onClick={() => setPreviewTarget({ id: doc.id })}>{t("Preview document")}</button>}
        {organization && doc.status === 'ready' && <button type="button" onClick={() => setDiscussionId(doc.id)}>{t("Discuss document")}</button>}
        {organization && doc.status === 'ready' && <button type="button" onClick={() => {
          setReviewSubject({ id: doc.id, name: doc.name, type: 'document' });
          setView('reviews');
        }}>{t("Request document review")}</button>}
        {doc.version_series && <button type="button" disabled={!!busy} aria-expanded={versionHistory?.documentId === doc.id} onClick={() => {
          if (versionHistory?.documentId === doc.id) setVersionHistory(null);
          else void run('versions', async () => {
            const versions = await allPages<Document>('/documents/' + doc.id + '/versions', token, organization);
            setVersionHistory({ documentId: doc.id, versions });
          });
        }}>{t("Version history")}</button>}
        {versionHistory?.documentId === doc.id && <ul aria-label={t("Document versions")}>
          {versionHistory.versions.map(item => <li key={item.id} dir="auto">{t("Version")}{' '}{numeric.format(item.version_number ?? 1)} · <bdi>{item.name}</bdi> · {item.superseded_at ? t("Archived") : documentStatusLabel[item.status]}
          </li>)}
        </ul>}
        {mayManage && doc.status === 'ready' && !doc.superseded_at && doc.publication_state !== 'draft' && <button type="button" disabled={!!busy}
          onClick={() => { revisionTarget.current = doc.id; revisionInput.current?.click(); }}>{t("Upload revision")}</button>}
        {mayManage && doc.status === 'ready' && doc.publication_state === 'draft' && <button type="button" disabled={!!busy}
          onClick={() => void run('publish', async () => {
            await api('/documents/' + doc.id + '/publish', token, 'POST', undefined, organization);
            setDocuments(await allPages<Document>('/documents', token, organization));
          })}>{t("Publish draft")}</button>}
        {mayManage && doc.status !== 'deleting' && <button type="button" disabled={!!busy} onClick={() => setEditingMetadata(doc.id)}>{t("Edit metadata")}</button>}
        {editingMetadata === doc.id && <form className="documentAccess" onSubmit={event => {
          event.preventDefault();
          const data = new FormData(event.currentTarget);
          void run('metadata', async () => {
            const tags = [...new Set(String(data.get('tags') || '').split(',').map(tag => tag.trim()).filter(Boolean))];
            const updated = await api<Document>('/documents/' + doc.id + '/metadata', token, 'PUT',
              { folder: data.get('folder') || null, tags, expires_on: data.get('expires_on') || null }, organization);
            setDocuments(items => items.map(item => item.id === updated.id ? updated : item));
            setEditingMetadata(null);
          });
        }}>
          <label>{t("Folder")}<input name="folder" maxLength={100} defaultValue={doc.folder ?? ''} /></label>
          <label>{t("Tags (comma separated)")}<input name="tags" maxLength={410} defaultValue={doc.tags?.join(', ')} /></label>
          <label>{t("Expiration date")}<input name="expires_on" type="date" defaultValue={doc.expires_on ?? ''} /></label>
          <button disabled={!!busy}>{t("Save metadata")}</button>
          <button type="button" disabled={!!busy} onClick={() => setEditingMetadata(null)}>{t("Cancel")}</button>
        </form>}
        {doc.restricted && <span className="status">{t("Restricted")}</span>}
        {organization && mayManage && doc.status !== 'deleting' && <button type="button" disabled={!!busy}
          onClick={() => void run('load-access', async () => {
            const policy = await api<{ restricted: boolean; user_ids: number[] }>('/documents/' + doc.id + '/access', token, 'GET', undefined, organization);
            setAccessDraft({ documentId: doc.id, restricted: policy.restricted, users: policy.user_ids.join(', ') });
          })}>{t("Manage access")}</button>}
        {accessDraft?.documentId === doc.id && mayManage && <form className="documentAccess" onSubmit={event => {
          event.preventDefault();
          const policy = accessDraft;
          void run('update-access', async () => {
            const ids = policy.restricted ? [...new Set(policy.users.split(',').map(value => value.trim()).filter(Boolean))] : [];
            if (ids.some(id => !/^[1-9][0-9]*$/.test(id))) throw new Error(t("Enter numeric account IDs separated by commas."));
            await api('/documents/' + doc.id + '/access', token, 'PUT', { restricted: policy.restricted, user_ids: ids }, organization);
            setDocuments(items => items.map(item => item.id === doc.id ? { ...item, restricted: policy.restricted } : item));
            setAccessDraft(null);
          });
        }}>
          <label><input type="checkbox" checked={accessDraft.restricted} onChange={event => setAccessDraft({ ...accessDraft, restricted: event.target.checked })} />{t("Restrict to selected members")}</label>
          {accessDraft.restricted && <label>{t("Member account IDs")}<input value={accessDraft.users} onChange={event => setAccessDraft({ ...accessDraft, users: event.target.value })} placeholder="12, 34" /></label>}
          <p className="muted">{t("Owners and managers retain access. Revoking access also hides related conversations.")}</p>
          <button disabled={!!busy}>{t("Save access")}</button>
          <button type="button" disabled={!!busy} onClick={() => setAccessDraft(null)}>{t("Cancel")}</button>
        </form>}
        {doc.error && <p className="muted" dir="auto">{translateInterfaceValue(locale, doc.error)}</p>}
        {mayManage && ['failed', 'ready'].includes(doc.status) && <button type="button" disabled={!!busy} onClick={() => void run('retry', async () => {
          const updated = await api<Document>('/documents/' + doc.id + '/retry', token, 'POST', undefined, organization);
          setDocuments(current => current.map(record => record.id === updated.id ? updated : record));
        })}>{doc.status === 'failed' ? (t("Retry indexing")) : (t("Reindex"))}</button>}
        {mayManage && <button type="button" className="remove" disabled={!!busy} onClick={() => {
          if (!window.confirm(t('Delete {document}? This removes the uploaded file and its index.').replace('{document}', () => `\u2068${doc.name}\u2069`))) return;
          void run('delete', async () => {
            await api('/documents/' + doc.id, token, 'DELETE', undefined, organization);
            setDocuments(current => current.filter(record => record.id !== doc.id));
            setSelected(current => current.filter(id => id !== doc.id));
            setVersionHistory(null);
          });
        }}>{t("Delete")}</button>}
      </div>)}</div>
    </section>}
    </main>
    {previewTarget && <DocumentPreview target={previewTarget} load={loadPreview} close={() => setPreviewTarget(null)} locale={locale} />}
    {discussionId !== null && <DiscussionDialog key={organization + ':' + discussionId}
      path={'/documents/' + discussionId + '/comments'} title={t("Document discussion")} name={documents.find(item => item.id === discussionId)?.name ?? ''}
      canModerate={mayManage} close={() => setDiscussionId(null)}
      request={(path, method = 'GET', body) => api(path, token, method, body, organization)} />}
    {conversationDiscussion && <DiscussionDialog key={organization + ':conversation:' + conversationDiscussion.id}
      path={'/conversations/' + conversationDiscussion.id + '/comments'} title={t("Conversation discussion")} name={conversationDiscussion.title}
      canModerate={conversationDiscussion.owned} close={() => setConversationDiscussion(null)}
      request={(path, method = 'GET', body) => api(path, token, method, body, organization)} />}
  </div></InterfaceLanguage.Provider>;
}

function Brand({ locale }: { locale: InterfaceLocale }) {
  return <div className="brand"><span className="mark" aria-hidden="true">✦</span><span>{interfaceCopy[locale].brand}</span></div>;
}
