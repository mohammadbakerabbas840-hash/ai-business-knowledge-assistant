'use client';

import { FormEvent, useCallback, useEffect, useRef, useState } from 'react';
import dynamic from 'next/dynamic';
import { DocumentPreview, OriginalDownloadButton, type DownloadState, type Preview, type PreviewTarget } from './document-preview';
import { requestChatStream } from './chat-stream';
import type { SpreadsheetResult } from './spreadsheet-workspace';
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
import { ChatComposer, FileMark, SourcePicker, supportedFiles, type ChatAttachment } from './chat-composer';
import { chatModelOptions, chatModelPickerEntries, modelProvider, parseChatModels, type Model } from './chat-models';
import { AnswerContent } from './answer-content';
import { CommandPalette, type PaletteAction } from './command-palette';
import { interfaceCopy, interfaceFormattingLocale, interfaceLocale, type InterfaceLocale } from './interface-copy';
import { InterfaceLanguage, translateFeature, translateInterfaceValue, useFeatureCopy } from './interface-language';
import type { FeatureCopyKey } from './interface-feature-copy';

const SpreadsheetWorkspace = dynamic(() => import('./spreadsheet-workspace').then(module => module.SpreadsheetWorkspace), {
  loading: function SpreadsheetLoading() {
    const { t } = useFeatureCopy();
    return <p className="loadingSkeleton" role="status"><span className="visuallyHidden">{t('Loading…')}</span></p>;
  },
});

type ProviderPolicy = { allows_provider_processing?: boolean; provider_daily_budget_microusd?: number | null };
type User = { id: number; name: string; email: string; locale?: InterfaceLocale } & ProviderPolicy;
type Organization = { id: string; name: string; role: 'owner' | 'manager' | 'member'; daily_chat_limit?: number | null;
  provider_model?: string | null; provider_allowed_models?: string[] | null } & ProviderPolicy;
type KnowledgeBase = { id: number; name: string; department: string | null; requires_approval: boolean };
type Member = { id: number; name: string; role: Organization['role'] };
type Document = {
  id: number;
  index_compatibility?: 'compatible' | 'reindex_required' | 'unknown';
  name: string;
  status: 'pending' | 'processing' | 'ready' | 'failed' | 'deleting';
  screening_state?: 'pending' | 'clean' | 'infected' | 'unverified' | 'scanner_failed';
  screening_eligible?: boolean;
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
type Conversation = { id: number; title: string; updated_at?: string; preferred_model?: string | null };
type Source = { id: number; document_id: string; name?: string; location: string; excerpt: string };
type Message = { id?: number; role: string; content: string; sources?: Source[] | null; model?: string; latency_ms?: number; usage?: { total_tokens?: number } };
type Page<T> = { data: T[]; last_page: number };
type PendingUpload = { key: string; file: File; progress?: number; error?: string };
const fileKey = (file: File) => JSON.stringify([file.name, file.size, file.lastModified]);
const missingOriginal = 'The original document is unavailable. Re-upload the same file to recover it.';
const downloadErrors: Record<string, FeatureCopyKey> = {
  original_missing: missingOriginal,
  storage_permission: 'Private document storage denied access. Contact an administrator.',
  storage_unavailable: 'Private document storage is temporarily unavailable. Try again.',
  integrity_mismatch: 'The stored document failed the integrity check. Contact an administrator.',
};
const documentPrompts = ['Summarize the selected documents.', 'Extract the key facts from the selected documents.'] satisfies FeatureCopyKey[];

function attachmentFilename(disposition: string): string | undefined {
  if (!/^attachment(?:;|$)/i.test(disposition)) return;
  const encoded = /;\s*filename\*=utf-8''([^;]+)/i.exec(disposition);
  if (encoded) {
    try { return decodeURIComponent(encoded[1].trim()); } catch { /* Use the supplied ASCII fallback. */ }
  }
  const plain = /;\s*filename=(?:"((?:[^"\\]|\\.)*)"|([^;]+))/i.exec(disposition);
  return plain?.[1]?.replace(/\\(.)/g, '$1') ?? plain?.[2]?.trim();
}

async function api<T>(path: string, token = '', method = 'GET', body?: FormData | object, organization = '', binary: boolean | 'original' = false,
  onProgress?: (percent: number) => void, signal?: AbortSignal): Promise<T> {
  const headers: Record<string, string> = { Accept: 'application/json' };
  const locale = interfaceLocale(document.documentElement.lang);
  const copy = interfaceCopy[locale];
  headers['X-Interface-Locale'] = locale;
  if (token) headers.Authorization = 'Bearer ' + token;
  if (organization) headers['X-Organization-Id'] = organization;
  if (body && !(body instanceof FormData)) headers['Content-Type'] = 'application/json';
  const response = await (onProgress && body instanceof FormData ? new Promise<Response>((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open(method, '/api' + path);
    request.timeout = 120_000;
    for (const [name, value] of Object.entries(headers)) request.setRequestHeader(name, value);
    request.upload.onprogress = event => { if (event.lengthComputable) onProgress(Math.round(100 * event.loaded / event.total)); };
    request.onload = () => resolve(new Response(request.responseText, { status: request.status }));
    request.onerror = request.ontimeout = () => reject(new Error(copy.unavailable));
    request.send(body);
  }) : fetch('/api' + path, { method, headers, signal, cache: binary === 'original' ? 'no-store' : undefined,
    body: body instanceof FormData ? body : body ? JSON.stringify(body) : undefined }))
    .catch(() => { throw new Error(copy.unavailable); });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    const storageError = ['original_missing', 'storage_permission', 'storage_unavailable', 'integrity_mismatch'].includes(error?.code);
    const message = response.status === 401 && token ? translateFeature(locale, 'Your session ended. Sign in to continue.')
      : response.status >= 500 && !storageError ? copy.unavailable : typeof error?.message === 'string' ? error.message : copy.requestFailed;
    throw Object.assign(new Error(message), { status: response.status, code: storageError ? error.code as string : undefined });
  }
  if (binary === 'original') {
    const filename = attachmentFilename(response.headers.get('Content-Disposition') ?? '');
    if (response.status !== 200 || !filename || response.headers.get('Content-Type')?.split(';')[0] !== 'application/octet-stream') {
      throw new Error(copy.requestFailed);
    }
    return { filename, file: await response.blob() } as T;
  }
  if (response.status === 204) return undefined as T;
  return binary ? (await response.blob()) as T : response.json();
}

async function allPages<T>(path: string, token: string, organization: string, signal?: AbortSignal) {
  const load = (url: string) => api<Page<T>>(url, token, 'GET', undefined, organization, false, undefined, signal);
  const first = await load(path);
  const records = [...first.data];
  for (let page = 2; page <= first.last_page; page++) {
    records.push(...(await load(path + (path.includes('?') ? '&' : '?') + 'page=' + page)).data);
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
  const documentStatusText = (doc: Document) => {
    if (doc.status === 'deleting') return documentStatusLabel[doc.status];
    if (doc.screening_state === 'infected') return t('Rejected by malware screening');
    if (doc.screening_state === 'scanner_failed') return t('Malware screening failed');
    if (doc.screening_eligible === false && doc.status === 'ready') return t('Malware screening required');
    if (doc.status === 'ready' && doc.index_compatibility === 'reindex_required') return t('Reindex required');
    if (doc.status === 'ready' && doc.index_compatibility === 'unknown') return t('Index status unavailable');
    if (doc.status === 'ready' && doc.screening_state === 'unverified') return t('Ready for synthetic testing (unverified)');
    return documentStatusLabel[doc.status];
  };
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
  const [recentReports, setRecentReports] = useState<ReportSummary[]>([]);
  const [notificationOverview, setNotificationOverview] = useState<HTMLDivElement | null>(null);
  const [reportDraft, setReportDraft] = useState<ReportDraft | null>(null);
  const [view, setView] = useState<WorkspaceView>('overview');
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [compactNavigation, setCompactNavigation] = useState(false);
  const [gridDocuments, setGridDocuments] = useState(false);
  const [documentFolder, setDocumentFolder] = useState('');
  const [canJump, setCanJump] = useState(false);
  const [copiedTurn, setCopiedTurn] = useState<number | null>(null);
  const [navigationOpen, setNavigationOpen] = useState(true);
  const [sourcePickerOpener, setSourcePickerOpener] = useState<HTMLButtonElement | null>(null);
  const [chatUploads, setChatUploads] = useState<PendingUpload[]>([]);
  const [onboardingDismissed, setOnboardingDismissed] = useState(true);
  const [documentSearch, setDocumentSearch] = useState('');
  const [documentStatus, setDocumentStatus] = useState('');
  const [documentSort, setDocumentSort] = useState<'recent' | 'name'>('recent');
  const [versionHistory, setVersionHistory] = useState<{ documentId: number; versions: Document[] } | null>(null);
  const [previewTarget, setPreviewTarget] = useState<PreviewTarget | null>(null);
  const [downloadStates, setDownloadStates] = useState<Partial<Record<number, DownloadState>>>({});
  const activeDownloads = useRef(new Map<number, AbortController>());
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
  const [models, setModels] = useState<Model[] | null>(null);
  const [model, setModel] = useState('');
  const [unavailableModel, setUnavailableModel] = useState('');
  const [modelCatalogRevision, setModelCatalogRevision] = useState(0);
  const [pendingQuestion, setPendingQuestion] = useState('');
  const [pendingRegeneration, setPendingRegeneration] = useState(false);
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
  const followThread = useRef(true);
  const fileInput = useRef<HTMLInputElement>(null);
  const revisionInput = useRef<HTMLInputElement>(null);
  const recoveryInput = useRef<HTMLInputElement>(null);
  const recoveryTarget = useRef<number | null>(null);
  const revisionTarget = useRef<number | null>(null);
  const composer = useRef<HTMLTextAreaElement>(null);
  const attachButton = useRef<HTMLButtonElement>(null);
  const viewHeading = useRef<HTMLHeadingElement>(null);
  const menuButton = useRef<HTMLButtonElement>(null);
  const requestLock = useRef(false);
  const pendingDocumentIds = useRef<number[]>([]);
  const activeToken = useRef('');
  const activeOrganization = useRef('');

  function switchWorkspace(id: string) {
    setReviewLink(null);
    activeChat.current?.abort('workspace_changed');
    for (const download of activeDownloads.current.values()) download.abort();
    activeDownloads.current.clear();
    setDownloadStates({});
    retryTurn.current = null;
    activeOrganization.current = id;
    setOrganization(id);
    setModel('');
    setUnavailableModel('');
    setComparison(null);
    setAnalytics(null);
    setFeedback(null);
    setReports(null);
    setRecentReports([]);
    setReportDraft(null);
    setView('overview');
    setSourcePickerOpener(null);
    setChatUploads([]);
    setDocumentSearch('');
    setDocumentStatus('');
    setDocumentFolder('');
    setPaletteOpen(false);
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
    setModels(null);
    setModel('');
  }

  function report(reason: unknown) {
    if (reason instanceof Error && 'status' in reason && reason.status === 401) clearSession();
    setError(reason instanceof Error ? translateInterfaceValue(locale, reason.message) : copy.unexpected);
  }

  async function downloadOriginal(id: number) {
    if (activeDownloads.current.has(id)) return;
    const controller = new AbortController();
    activeDownloads.current.set(id, controller);
    setDownloadStates(current => ({ ...current, [id]: 'pending' }));
    let error: DownloadState | undefined;
    try {
      const { filename, file } = await api<{ filename: string; file: Blob }>(
        '/documents/' + id + '/download', token, 'GET', undefined, organization, 'original', undefined, controller.signal);
      if (!controller.signal.aborted) downloadFile(filename, file);
    } catch (reason) {
      if (!controller.signal.aborted) {
        const failure = reason as { status?: number; code?: string };
        if (failure.status === 401) report(reason);
        else error = (failure.code && downloadErrors[failure.code]) || (failure.status === 403 || failure.status === 404
          ? 'This document is no longer available to you.' : 'Could not download the original. Try again.');
      }
    } finally {
      if (activeDownloads.current.get(id) === controller) {
        activeDownloads.current.delete(id);
        setDownloadStates(current => ({ ...current, [id]: error }));
      }
    }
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
      if (event.key === 'Escape' && navigationOpen && window.matchMedia('(max-width: 700px)').matches
          && !document.querySelector('dialog[open]')) {
        setNavigationOpen(false);
        menuButton.current?.focus();
        return;
      }
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k' && !requestLock.current
          && !document.querySelector('dialog[open]')) {
        event.preventDefault();
        setPaletteOpen(true);
      }
    }
    window.addEventListener('keydown', keyboard);
    return () => window.removeEventListener('keydown', keyboard);
  }, [user, navigationOpen]);

  useEffect(() => {
    if (copiedTurn === null) return;
    const timeout = window.setTimeout(() => setCopiedTurn(null), 1700);
    return () => window.clearTimeout(timeout);
  }, [copiedTurn]);

  useEffect(() => {
    setCanJump(false);
    setCopiedTurn(null);
  }, [conversation, view]);

  useEffect(() => {
    if (!token) return;
    let mounted = true;
    const commit = <T,>(setter: (value: T) => void) => (value: T) => {
      if (mounted && activeToken.current === token && activeOrganization.current === organization) setter(value);
    };
    setLibraryLoading(true);
    void Promise.allSettled([
      allPages<Document>('/documents?verify_index=1', token, organization).then(commit(setDocuments)).catch(commit(report)),
      allPages<KnowledgeBase>('/knowledge-bases', token, organization).then(commit(setBases)).catch(commit(report)),
    ]).then(() => commit(setLibraryLoading)(false));
    api<Organization[]>('/organizations', token).then(commit(setOrganizations)).catch(commit(report));
    api<Page<ReportSummary>>('/reports', token, 'GET', undefined, organization)
      .then(result => commit(setRecentReports)(result.data.slice(0, 4)))
      .catch(reason => { if (reason instanceof Error && 'status' in reason && reason.status === 401) commit(report)(reason); });
    return () => { mounted = false; };
  }, [token, organization]);

  useEffect(() => {
    if (!token) return;
    let active = true;
    api<unknown>('/models', token).then(parseChatModels).then(options => {
      if (active && activeToken.current === token) setModels(options);
    }).catch(reason => {
      if (!active || activeToken.current !== token) return;
      setModels([]);
      if (reason instanceof Error && 'status' in reason && reason.status === 401) report(reason);
    });
    return () => { active = false; };
  }, [token, modelCatalogRevision]);

  const modelPreferenceKey = user ? 'knowledge-model:' + user.id + ':' + (organization || 'personal') : '';
  useEffect(() => {
    if (!modelPreferenceKey) return;
    try { setModel(localStorage.getItem(modelPreferenceKey) ?? ''); }
    catch { setModel(''); }
  }, [modelPreferenceKey]);

  function chooseModel(id: string) {
    setModel(id);
    if (!modelPreferenceKey) return;
    try {
      if (id) localStorage.setItem(modelPreferenceKey, id);
      else localStorage.removeItem(modelPreferenceKey);
    } catch { /* The in-memory choice remains available for this session. */ }
  }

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
    pendingDocumentIds.current = documents.filter(doc => doc.status === 'pending' || doc.status === 'processing').map(doc => doc.id);
  }, [documents]);
  useEffect(() => {
    if (!token || !indexing) return;
    const controller = new AbortController();
    const active = () => !controller.signal.aborted && activeToken.current === token && activeOrganization.current === organization;
    let offset = 0;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      try {
        const ids = pendingDocumentIds.current;
        if (!requestLock.current && ids.length) {
          offset %= ids.length;
          const batch = [...ids.slice(offset), ...ids.slice(0, offset)].slice(0, 3);
          offset += batch.length;
          const records = await Promise.all(batch.map(async id => {
            try {
              return [id, await api<Document>('/documents/' + id + '?verify_index=1', token, 'GET', undefined, organization, false, undefined, controller.signal)] as const;
            } catch (reason) {
              if (reason instanceof Error && 'status' in reason && (reason.status === 403 || reason.status === 404)) return [id, null] as const;
              throw reason;
            }
          }));
          if (!active() || requestLock.current) return;
          if (records.some(([, doc]) => doc?.status === 'ready' && doc.supersedes_id && doc.publication_state === 'published')) {
            const refreshed = await allPages<Document>('/documents?verify_index=1', token, organization, controller.signal);
            if (active() && !requestLock.current) setDocuments(refreshed);
          } else {
            const status = new Map(records);
            setDocuments(items => items.flatMap(item => status.has(item.id) ? status.get(item.id) ?? [] : item));
          }
        }
      } catch (reason) {
        if (active()) report(reason);
      } finally {
        if (active()) timer = setTimeout(poll, 4500);
      }
    };
    timer = setTimeout(poll, 4500);
    return () => { controller.abort(); clearTimeout(timer); };
  }, [token, indexing, organization]);

  useEffect(() => {
    if (followThread.current && (messages.length || pendingQuestion)) messageEnd.current?.scrollIntoView({ block: 'nearest' });
  }, [messages, pendingQuestion, provisional]);

  useEffect(() => {
    if (user) setOnboardingDismissed(localStorage.getItem('knowledge-onboarding:' + user.id) === 'dismissed');
  }, [user]);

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

  const ready = selected.filter(id => documents.some(doc => doc.id === id && doc.status === 'ready' && doc.screening_eligible !== false
    && doc.index_compatibility !== 'reindex_required' && doc.index_compatibility !== 'unknown'));
  const hasArchivedSelection = documents.some(doc => !!doc.superseded_at && selected.includes(doc.id));
  const today = new Date().toISOString().slice(0, 10);
  const hasUnavailableSelection = documents.some(doc => selected.includes(doc.id)
    && (doc.publication_state === 'draft' || (doc.expires_on && doc.expires_on < today)));
  const needsSources = selected.length === 0 && documentPrompts.some(prompt => question.trim() === t(prompt));
  const chatBlocked = needsSources || selected.length !== ready.length || hasArchivedSelection || hasUnavailableSelection || chatUploads.length > 0;
  const isUsableSource = (doc: Document) => doc.status === 'ready' && !doc.superseded_at
    && doc.screening_eligible !== false
    && doc.index_compatibility !== 'reindex_required' && doc.index_compatibility !== 'unknown'
    && doc.publication_state !== 'draft' && (!doc.expires_on || doc.expires_on >= today);
  const visibleDocuments = documents.filter(doc => (!baseFilter || String(doc.knowledge_base_id) === baseFilter)
    && (!documentFolder || doc.folder === documentFolder)
    && (!doc.superseded_at || showPrevious || selected.includes(doc.id))
    && (!documentStatus || doc.status === documentStatus)
    && [doc.name, doc.folder, ...(doc.tags ?? [])].some(value => value?.toLocaleLowerCase().includes(documentSearch.trim().toLocaleLowerCase())))
    .sort((a, b) => documentSort === 'name' ? a.name.localeCompare(b.name) : b.id - a.id);
  const documentFolders = [...new Set(documents.flatMap(doc => doc.folder ? [doc.folder] : []))].sort((a, b) => a.localeCompare(b));

  function openEvidence(sources: NonNullable<Message['sources']>, id: number) {
    const index = sources.findIndex(item => item.id === id);
    if (index < 0) return;
    const entries = sources.map(source => ({ id: Number(source.document_id), location: source.location, excerpt: source.excerpt }));
    setPreviewTarget({ ...entries[index], related: { entries, index } });
  }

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
    followThread.current = true;
    setConversation(result.id);
    setModel(result.preferred_model ?? '');
    setSearchSnapshot(null);
    setRenaming(false);
    setMessages(result.messages);
    setTopics(result.recent_topics);
    setQuestion('');
    setView('chat');
    requestAnimationFrame(() => viewHeading.current?.focus());
  }

  function newConversation() {
    if (requestLock.current) return;
    navigate('chat');
    retryTurn.current = null;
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
      setSelected(isUsableSource(document) ? [document.id] : []);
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
      const summaries = reports ?? await allPages<ReportSummary>('/reports', token, organization);
      setReports([report, ...summaries.filter(item => item.id !== id)]);
      setReportDraft(report);
      setView('reports');
    }
    requestAnimationFrame(() => viewHeading.current?.focus());
  }

  function validateUpload(files: File[]) {
    if (files.length > 5) throw new Error(t('Choose up to five files at a time.'));
    if (files.some(file => file.size > 10 * 1024 * 1024)) throw new Error(t('Files must be 10 MB or smaller.'));
    if (files.some(file => !supportedFiles.split(',').some(extension => file.name.toLowerCase().endsWith(extension)))) {
      throw new Error(t('Choose a supported document format.'));
    }
  }

  async function uploadDocument(file: File, { supersedes, recovery, baseId = baseFilter, onProgress }: {
    supersedes?: number; recovery?: number; baseId?: string; onProgress?: (percent: number) => void;
  } = {}) {
    const body = new FormData();
    body.append('file', file);
    if (recovery !== undefined) body.append('recover_id', String(recovery));
    else if (supersedes !== undefined) body.append('supersedes_id', String(supersedes));
    else {
      if (organization && restrictUploads) body.append('restricted', '1');
      if (baseId) body.append('knowledge_base_id', baseId);
    }
    const record = await api<Document>('/documents', token, 'POST', body, organization, false, onProgress);
    if (activeToken.current === token && activeOrganization.current === organization) {
      setDocuments(current => [record, ...current.filter(doc => doc.id !== record.id)]);
    }
    return record;
  }

  function upload(files: File[], supersedes?: number) {
    void run('upload', async () => {
      validateUpload(files);
      let submitted = 0;
      try {
        for (const file of files) {
          await uploadDocument(file, { supersedes });
          submitted++;
        }
      } finally {
        if (submitted) setNotice(t('Documents submitted. Check their indexing status in the library.'));
      }
    });
  }

  function attach(files: File[], retryKey?: string) {
    void run('chat-upload', async () => {
      validateUpload(files);
      const queued = [...new Map(files.map(file => [fileKey(file), file])).entries()]
        .filter(([key]) => key === retryKey || !chatUploads.some(item => item.key === key));
      if (selected.length + chatUploads.filter(item => item.key !== retryKey).length + queued.length > 20) {
        throw new Error(t('Select up to 20 documents.'));
      }
      setChatUploads(current => [...current.filter(item => item.key !== retryKey), ...queued.map(([key, file]) => ({ key, file }))]);
      for (const [key, file] of queued) {
        const update = (updateItem: Partial<PendingUpload>) => setChatUploads(items => items.map(item => item.key === key ? { ...item, ...updateItem } : item));
        try {
          update({ progress: 0 });
          const record = await uploadDocument(file, { baseId: '', onProgress: progress => update({ progress }) });
          if (activeToken.current !== token || activeOrganization.current !== organization) return;
          setSelected(ids => ids.includes(record.id) ? ids : [...ids, record.id]);
          setChatUploads(items => items.filter(item => item.key !== key));
        } catch (reason) {
          if (reason instanceof Error && 'status' in reason && reason.status === 401) throw reason;
          update({ error: reason instanceof Error ? reason.message : copy.unexpected });
        }
      }
    });
  }

  function retryIndex(id: number) {
    void run('retry-' + id, async () => {
      try {
        const updated = await api<Document>('/documents/' + id + '/retry', token, 'POST', undefined, organization);
        setDocuments(current => current.map(record => record.id === updated.id ? updated : record));
      } catch (reason) {
        if (reason instanceof Error && reason.message === missingOriginal) {
          setDocuments(current => current.map(doc => doc.id === id ? { ...doc, status: 'failed', error: missingOriginal } : doc));
        }
        throw reason;
      }
    });
  }

  function reuploadOriginal(id: number) {
    recoveryTarget.current = id;
    recoveryInput.current?.click();
  }

  function ask(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    sendQuestion(question.trim());
  }

  function sendQuestion(text: string, regenerateMessageId?: number) {
    const regenerating = regenerateMessageId !== undefined;
    if (!text || (regenerating ? conversation === null : chatBlocked) || modelChoiceBlocked || providerConsentBlocked || requestLock.current) return;
    followThread.current = true;
    const fromHome = view === 'overview';
    if (fromHome) {
      setConversation(null);
      setMessages([]);
      setTopics([]);
      setRenaming(false);
      setView('chat');
    }
    void run('chat', async () => {
      const controller = new AbortController();
      const turn = { ...(regenerating ? { regenerate_message_id: regenerateMessageId } : { question: text, document_ids: ready }),
        conversation_id: fromHome ? null : conversation,
        ...(selectedModel ? { model: selectedModel } : {}) };
      const signature = JSON.stringify(turn);
      if (retryTurn.current?.signature !== signature) retryTurn.current = { signature, id: crypto.randomUUID() };
      activeChat.current = controller;
      setProvisional([]);
      setChatStage(ready.length ? 'retrieving' : 'generating');
      setPendingRegeneration(regenerating);
      setPendingQuestion(text);
      try {
        const reply = await requestChatStream<Omit<Message, 'role' | 'content'> & { conversation_id: number; assistant_message_id: number; answer: string }>(
          token, organization, { ...turn, client_turn_id: retryTurn.current.id }, controller.signal, update => {
            if (update.type === 'claim') setProvisional(items => [...items, update.text]);
            else setChatStage(update.stage);
          });
        setConversation(reply.conversation_id);
        setMessages(current => current.some(message => message.id === reply.assistant_message_id) ? current : [
          ...current, ...(regenerating ? [] : [{ role: 'user', content: text }]),
          { id: reply.assistant_message_id, role: 'assistant', content: reply.answer, sources: reply.sources,
            model: reply.model, latency_ms: reply.latency_ms, usage: reply.usage },
        ]);
        const topic = text.replace(/\s+/g, ' ').slice(0, 160);
        setTopics(current => [...new Set([...current, topic])].slice(-4));
        if (!regenerating) setQuestion('');
        retryTurn.current = null;
        setHistoryReload(value => value + 1);
      } catch (reason) {
        if (!controller.signal.aborted) {
          const modelUnavailable = reason instanceof Error && 'code' in reason && reason.code === 'provider_model_unavailable';
          const indexMissing = reason instanceof Error && 'code' in reason && reason.code === 'document_index_missing';
          if (indexMissing) void allPages<Document>('/documents?verify_index=1', token, organization).then(items => {
            if (activeToken.current === token && activeOrganization.current === organization) setDocuments(items);
          }).catch(() => {});
          if (modelUnavailable && selectedModel) setUnavailableModel(selectedModel);
          if (!indexMissing && reason instanceof Error && 'status' in reason && (modelUnavailable || [403, 409, 422].includes(Number(reason.status)))) {
            setModelCatalogRevision(value => value + 1);
            if (organization) void api<Organization[]>('/organizations', token).then(items => {
              if (activeToken.current === token && activeOrganization.current === organization) setOrganizations(items);
            }).catch(() => {});
          }
          throw reason;
        }
        const origin = controller.signal.reason === 'user_stop' ? 'user_stop' : 'workspace_changed';
        console.info('knowledge.chat_client_cancelled', { origin });
        if (origin === 'user_stop') setNotice(regenerating ? t('Generation stopped. You can regenerate again.')
          : t("Generation stopped. You can send the question again."));
      } finally {
        activeChat.current = null;
        setPendingQuestion('');
        setPendingRegeneration(false);
        setProvisional([]);
      }
    });
  }

  const languagePicker = <label>{copy.language} <select value={locale} disabled={!!busy}
    onChange={event => changeLocale(interfaceLocale(event.currentTarget.value))}>
    <option value="en" lang="en">English</option><option value="ar" lang="ar">العربية</option>
  </select></label>;

  if (loading) return <main className="authShell" data-theme={dark ? 'dark' : 'light'}><p role="status">{copy.opening}</p></main>;
  if (!user) return <main className="authShell" data-theme={dark ? 'dark' : 'light'}>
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
  const catalog = models ?? [];
  const providerModels = catalog.filter(option => modelProvider(option.id) !== 'local');
  const providerAllowed = !!(organization ? current?.allows_provider_processing : user?.allows_provider_processing);
  const providerConsentBlocked = providerModels.length > 0 && !providerAllowed;
  const selectableModels = chatModelOptions(catalog, { allowed: providerAllowed, pinned: current?.provider_model, allowlist: current?.provider_allowed_models })
    .filter(option => option.id !== unavailableModel);
  const modelPickerEntries = chatModelPickerEntries(catalog, selectableModels, {
    selected: model, pinned: current?.provider_model, allowlist: current?.provider_allowed_models,
  });
  const selectedModel = selectableModels.some(option => option.id === model) ? model : '';
  const noApprovedModel = providerAllowed && providerModels.length > 0 && selectableModels.length === 0;
  const modelChoiceBlocked = (model !== '' && !selectedModel) || noApprovedModel;
  const pinnedModel = current?.provider_model && providerModels.length > 0 && current.allows_provider_processing
    ? modelPickerEntries.find(option => option.id === current.provider_model && option.available) : undefined;
  const defaultModelLabel = pinnedModel ? t('Default model') + ' · ' + pinnedModel.label : t('Default model');
  const catalogUnavailable = models !== null && catalog.length === 0;
  const modelStatus = models === null ? t('Loading models…') : catalogUnavailable ? t('No models could be loaded. Retry loading models or choose Default.')
    : noApprovedModel ? t('The workspace model is unavailable.')
    : modelChoiceBlocked ? t('The selected model is unavailable. Choose a model or select Default to continue.')
    : providerConsentBlocked ? t('Provider models are disabled for this workspace.')
    : current?.provider_model && providerModels.length && !pinnedModel ? t('The workspace model is unavailable.')
    : catalog.some(option => modelProvider(option.id) === 'local') && providerModels.length === 0
      ? t('External models are unavailable in local mode.')
      : modelPickerEntries.some(option => !option.available)
        ? t('Unavailable models may be restricted by workspace policy or unavailable from the provider.') : undefined;
  const mayManage = !organization || current?.role === 'owner' || current?.role === 'manager';
  const memberPath = '/organizations/' + organization + '/members';
  const libraryVisible = view === 'documents';
  const processingUpdates = documents.filter(doc => ['pending', 'processing', 'failed'].includes(doc.status));
  const removeSource = (id: number) => setSelected(ids => ids.filter(value => value !== id));
  const attachments: ChatAttachment[] = [
    ...chatUploads.map(item => ({ key: item.key, name: item.file.name, bytes: item.file.size,
      activity: !item.error,
      status: item.error ? t('Upload failed') : item.progress === undefined ? t('Waiting to upload') : t('Uploading…'),
      error: item.error, progress: item.error ? undefined : item.progress,
      remove: () => setChatUploads(items => items.filter(entry => entry.key !== item.key)),
      retry: item.error ? () => attach([item.file], item.key) : undefined })),
    ...selected.map(id => {
      const doc = documents.find(item => item.id === id);
      return { key: 'document-' + id, name: doc?.name ?? t('Document'),
        activity: doc?.status === 'pending' || doc?.status === 'processing' || busy === 'retry-' + id,
        ready: doc?.status === 'ready' && isUsableSource(doc),
        status: busy === 'retry-' + id ? t('Retrying…') : doc ? documentStatusText(doc) : t('Unavailable'),
        error: doc?.error ? translateInterfaceValue(locale, doc.error) : undefined,
        remove: () => removeSource(id),
        retryLabel: doc?.error === missingOriginal ? t('Re-upload original') : undefined,
        retry: mayManage && doc?.status === 'failed'
          ? () => doc.error === missingOriginal ? reuploadOriginal(id) : retryIndex(id) : undefined };
    }),
  ];
  const composeQuestion = <ChatComposer question={question} input={composer} attachButton={attachButton} busy={!!busy || libraryLoading}
    streaming={busy === 'chat'} blocked={chatBlocked || providerConsentBlocked} hint={needsSources ? t('Choose or attach a source for this prompt.')
      : chatBlocked ? undefined
      : selected.length > 0 ? t('Document mode. Answers use the selected sources.')
      : catalog.length > 0 && selectableModels.every(option => modelProvider(option.id) === 'local')
        ? t('General writing and questions require an available AI model. Select a document to use Local excerpts.')
        : t('General mode. No workspace documents are used.')}
    attachments={attachments} canUpload={mayManage} t={t}
    models={{ options: modelPickerEntries, value: model, unavailable: modelChoiceBlocked, defaultLabel: defaultModelLabel, status: modelStatus, onChange: chooseModel,
      onRetry: catalogUnavailable ? () => { setModels(null); setModelCatalogRevision(revision => revision + 1); } : undefined }}
    onChange={setQuestion} onSubmit={ask} onUpload={attach} onSources={setSourcePickerOpener}
    onStop={() => activeChat.current?.abort('user_stop')} />;
  const startPrompt = (prompt: FeatureCopyKey) => {
    setQuestion(t(prompt));
    if (view !== 'chat') navigate('chat');
    requestAnimationFrame(() => composer.current?.focus());
  };
  const quickActions: { icon: string; title: FeatureCopyKey; detail: FeatureCopyKey; action: () => void }[] = [
    { icon: '✧', title: 'Ask AI', detail: 'Get an answer with citations.', action: () => { navigate('chat'); requestAnimationFrame(() => composer.current?.focus()); } },
    ...(mayManage ? [{ icon: '↥', title: 'Upload documents' as const, detail: 'Attach files and start indexing.' as const, action: () => attachButton.current?.click() }] : []),
    { icon: '▤', title: 'Summarize a file', detail: 'Pull out the main points.', action: () => startPrompt('Summarize the selected documents.') },
    { icon: '▣', title: 'Compare documents', detail: 'Review differences side by side.', action: () => navigate('comparison') },
    { icon: '▥', title: 'Analyze data', detail: 'Calculate and chart spreadsheet results.', action: () => navigate('spreadsheet') },
    { icon: '▧', title: 'Generate a report', detail: 'Draft a report from workspace sources.', action: () => navigate('reports') },
    { icon: '⌕', title: 'Search the knowledge base', detail: 'Find documents and conversations.', action: () => navigate('search') },
  ];
  const paletteActions: PaletteAction[] = [
    ...quickActions.map(item => ({ id: item.title.replace(/ /g, '-'), group: t('Quick actions'), label: t(item.title), icon: item.icon,
      run: item.title === 'Upload documents' ? () => {
        if (view === 'overview' || view === 'chat') attachButton.current?.click();
        else if (view === 'documents') fileInput.current?.click();
        else navigate('documents');
      } : item.action })),
    { id: 'new', group: copy.workspace, label: t('New conversation'), icon: '+', run: newConversation },
    ...(['documents', 'history', 'administration'] as const).map(id => ({
      id, group: copy.workspace, label: copy[id], icon: '▤', run: () => navigate(id),
    })),
    { id: 'theme', group: copy.workspace, label: copy.darkMode, icon: '◐', run: () => {
      localStorage.setItem('knowledge-theme', dark ? 'light' : 'dark');
      setDark(!dark);
    } },
    ...(!historySearch ? history.slice(0, 6).map(item => ({
      id: 'recent-' + item.id, group: t('Recent conversations'), label: item.title, icon: '◷',
      run: () => void run('history', () => openConversation(item.id)),
    })) : []),
  ];
  return <InterfaceLanguage.Provider value={locale}><div className={'workspace productWorkspace' + (!navigationOpen ? ' navigationClosed' : '') + (compactNavigation ? ' navigationCompact' : '')}
    data-theme={dark ? 'dark' : 'light'}>
    <a className="skipToContent" href="#workspace-heading">{copy.skip}</a>
    <header><div className="headerStart"><button type="button" ref={menuButton} onClick={() => {
      setNavigationOpen(!navigationOpen);
      if (!navigationOpen && window.matchMedia('(max-width: 700px)').matches) requestAnimationFrame(() => {
        document.querySelector<HTMLButtonElement>('#workspace-sidebar .sidebarNew:not(:disabled)')?.focus();
      });
    }}
      aria-controls="workspace-sidebar" aria-expanded={navigationOpen}>{copy.menu}</button><Brand locale={locale} /></div>
      <div className="account"><button type="button" disabled={!!busy} aria-haspopup="dialog" aria-keyshortcuts="Control+K Meta+K"
        onClick={() => setPaletteOpen(true)}>{copy.search} <kbd dir="ltr">Ctrl K</kbd></button>
        <ReviewNotifications key={user.id + ':' + organization} request={requestReview} locale={locale} overviewTarget={notificationOverview}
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
          <form onSubmit={event => {
            event.preventDefault();
            const fields = new FormData(event.currentTarget);
            const budget = fields.get('budget');
            void run('provider-policy', async () => {
              const result = await api<ProviderPolicy>('/user/provider-policy', token, 'PUT', {
                allows_provider_processing: fields.has('allow_provider'),
                provider_daily_budget_microusd: budget ? Math.round(Number(budget) * 1_000_000) : null,
              });
              setUser(previous => previous ? { ...previous, ...result } : previous);
            });
          }}>
            <label><input type="checkbox" name="allow_provider" defaultChecked={user.allows_provider_processing} />{t('Allow external AI processing for Personal')}</label>
            <small>{t('External AI can receive your questions and authorized document content.')}</small>
            <label>{t('Daily external AI budget (USD)')}<input type="number" name="budget" min="0" max="1000" step="0.000001"
              defaultValue={user.provider_daily_budget_microusd == null ? '' : user.provider_daily_budget_microusd / 1_000_000} /></label>
            <button disabled={!!busy}>{t('Save provider policy')}</button>
          </form>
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
      <button type="button" className="sidebarDensity" onClick={() => setCompactNavigation(value => !value)}
        aria-pressed={compactNavigation} title={t('Compact navigation')} aria-label={t('Compact navigation')}><span aria-hidden="true">◧</span></button>
      <button type="button" className="primary sidebarNew" disabled={!!busy} onClick={newConversation}><span aria-hidden="true">＋</span> {t('New conversation')}</button>
      <label className="workspaceSelect">{copy.workspace}
        <select value={organization} disabled={!!busy} onChange={event => switchWorkspace(event.target.value)}>
          <option value="">{copy.personal}</option>
          {organizations.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
        </select>
      </label>
      <WorkspaceNavigation view={view} canReview={mayManage} organization={!!organization} onNavigate={navigate}
        busy={!!busy} locale={locale} compact={compactNavigation} />
      {!historySearch && history.length > 0 && <section className="sidebarRecent"><h2>{t('Recent conversations')}</h2>
        {history.slice(0, 4).map(item => <button type="button" key={item.id} className="historyItem" disabled={!!busy}
          aria-current={conversation === item.id ? 'true' : undefined} onClick={() => void run('history', () => openConversation(item.id))}>
          <bdi>{item.title}</bdi></button>)}
      </section>}
    </aside>
    <main className={'chat workspaceMain view-' + view} id="workspace-content">
      <div className="chatTitle"><div><p className="workspaceName" dir="auto">{current?.name ?? copy.personalWorkspace}</p>
        <h1 id="workspace-heading" ref={viewHeading} tabIndex={-1}>{copy[view]}</h1></div>
        {view === 'chat' && <div className="chatActions">
          {!navigationOpen && <button type="button" disabled={!!busy} onClick={newConversation}>{t("New conversation")}</button>}
          {conversation !== null && <button type="button" disabled={!!busy} aria-expanded={renaming}
            onClick={() => setRenaming(value => !value)}>{t("Rename conversation")}</button>}
        </div>}
      </div>
      {error && <p className="error" role="alert">{error}</p>}
      {notice && <p className="notice" role="status">{notice}</p>}
      {view === 'overview' && <div className="overview">
        <section className="overviewWelcome homeHero">
          <span className="mark large" aria-hidden="true">✦</span>
          <h2>{t('Welcome,')}{' '}<bdi>{user.name}</bdi></h2>
          <p>{t('Ask a question, review its sources, or manage your workspace documents.')}</p>
          {composeQuestion}
        </section>
        <section className="homeActions" aria-label={t('Quick actions')}>{quickActions.map(item => <button key={item.title} type="button"
          disabled={!!busy || (item.title === 'Upload documents' && libraryLoading)} onClick={item.action}>
          <span className="actionIcon" aria-hidden="true">{item.icon}</span><span><strong>{t(item.title)}</strong><small>{t(item.detail)}</small></span>
        </button>)}</section>
        {mayManage && !onboardingDismissed && !libraryLoading && documents.length === 0 && <section className="onboardingCard">
          <div><h2>{t('Get started with a document')}</h2><p>{t('Attach a file, wait until it is ready, then ask a question and open a citation to check the answer.')}</p></div>
          <button type="button" onClick={() => {
            localStorage.setItem('knowledge-onboarding:' + user.id, 'dismissed'); setOnboardingDismissed(true);
          }}>{t('Dismiss')}</button>
        </section>}
        {libraryLoading ? <div className="loadingSkeleton" role="status"><span className="visuallyHidden">{t("Loading workspace totals…")}</span></div> : <dl className="overviewMetrics">
          <div><dt>{t("Documents")}</dt><dd>{numeric.format(documents.filter(item => !item.superseded_at).length)}</dd></div>
          <div><dt>{t("Ready to query")}</dt><dd>{numeric.format(documents.filter(item => !item.superseded_at && item.status === 'ready' && item.screening_eligible !== false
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
              <FileMark name={item.name} />
              {item.status === 'ready' && item.screening_eligible !== false ? <button type="button" disabled={!!busy} title={t('Preview document')}
                onClick={() => setPreviewTarget({ id: item.id })}><bdi>{item.name}</bdi></button> : <bdi>{item.name}</bdi>}
              <span className={'status ' + item.status}>{documentStatusText(item)}</span>
            </li>)}</ul> : <p className="muted">{t("Upload a document and wait for it to become ready before asking a question.")}</p>}
          <button type="button" disabled={!!busy} onClick={() => navigate('documents')}>{t("View documents")}</button>
          </section>
          <section><h2>{t('Recent reports')}</h2>
            {(reports ?? recentReports).length > 0 ? <ul>{(reports ?? recentReports).slice(0, 4).map(item => <li key={item.id}>
              <button type="button" disabled={!!busy} onClick={() => void run('open-report', () => openSearchResult('reports', item.id))}><bdi>{item.title}</bdi></button>
            </li>)}</ul> : <p className="muted">{t('No reports have been generated yet.')}</p>}
            <button type="button" disabled={!!busy} onClick={() => navigate('reports')}>{copy.reports}</button>
          </section>
          <section><h2>{t('Workspace activity')}</h2><div ref={setNotificationOverview} />
            {processingUpdates.length > 0 && <ul>{processingUpdates.slice(0, 4).map(doc => <li key={doc.id}>
              <bdi>{doc.name}</bdi> <span className={'status ' + doc.status}>{documentStatusText(doc)}</span>
            </li>)}</ul>}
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
            const budget = fields.get('budget');
            const allowedModels = fields.getAll('provider_allowed_models').map(String);
            const providerPolicy = { allows_provider_processing: fields.has('allow_provider'), provider_model: fields.get('provider_model') || null,
              provider_daily_budget_microusd: budget ? Math.round(Number(budget) * 1_000_000) : null,
              ...(providerModels.length > 0 ? { provider_allowed_models: allowedModels.length > 0 ? allowedModels : null } : {}) };
            void run('provider-policy', async () => {
              const result = await api<ProviderPolicy & Pick<Organization, 'provider_model' | 'provider_allowed_models'>>(
                '/organizations/' + organization + '/provider-policy', token, 'PUT', providerPolicy);
              setOrganizations(items => items.map(item => item.id === organization ? { ...item, ...result } : item));
              chooseModel('');
              setUnavailableModel('');
            });
          }}>
            <label><input name="allow_provider" type="checkbox" defaultChecked={current.allows_provider_processing} />{t("Allow AI provider processing")}</label>
            <label>{t("Approved provider model")}<select name="provider_model" defaultValue={current.provider_model ?? ''}>
              <option value="">{t('Use all configured models')}</option>
              {current.provider_model && !providerModels.some(option => option.id === current.provider_model) &&
                <option value={current.provider_model}>{current.provider_model}{' '}{t("(unavailable)")}</option>}
              {providerModels.map(option => <option key={option.id} value={option.id}>{option.label}</option>)}
            </select></label>
            <small>{t('OpenAI processes embeddings. Pin a model to restrict answer generation.')}</small>
            {providerModels.length > 0 && <fieldset>
              <legend>{t('Allowed generation models')}</legend>
              <small>{t('Leave all models unchecked to allow any configured model.')}</small>
              {[...providerModels, ...(current.provider_allowed_models ?? []).filter(id => !providerModels.some(option => option.id === id))
                .map(id => ({ id, label: id + ' ' + t('(unavailable)') }))].map(option => <label key={option.id}>
                  <input name="provider_allowed_models" type="checkbox" value={option.id}
                    defaultChecked={current.provider_allowed_models?.includes(option.id)} /> <bdi>{option.label}</bdi>
                </label>)}
            </fieldset>}
            <label>{t('Daily external AI budget (USD)')}<input type="number" name="budget" min="0" max="1000" step="0.000001"
              defaultValue={current.provider_daily_budget_microusd == null ? '' : current.provider_daily_budget_microusd / 1_000_000} /></label>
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
            <span className="memberIdentity"><span className="memberAvatar" aria-hidden="true">{Array.from(member.name.trim())[0]?.toLocaleUpperCase()}</span>
              <bdi>{member.name}</bdi><span className="status">{memberRoleLabel[member.role]}</span></span>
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
      {!historyLoading && history.map((item, index) => {
        const date = item.updated_at ? new Date(item.updated_at) : null;
        const preceding = history[index - 1]?.updated_at;
        return <div key={item.id}>
          {date && !Number.isNaN(date.getTime()) && (!preceding || new Date(preceding).toDateString() !== date.toDateString()) &&
            <h2 className="historyDate">{new Intl.DateTimeFormat(interfaceFormattingLocale(locale), { dateStyle: 'medium' }).format(date)}</h2>}
          <button dir="auto" className="historyItem" aria-current={conversation === item.id ? 'true' : undefined} disabled={!!busy}
            onClick={() => void run('history', () => openConversation(item.id))}>{item.title}</button>
        </div>;
      })}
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
        <button type="button" disabled={!!busy} onClick={event => setSourcePickerOpener(event.currentTarget)}>{t("Select documents")}</button>
        <button type="button" disabled={!!busy || ready.length < 2 || ready.length > 5}
          onClick={() => void run('compare', async () => setComparison(await requestComparison(ready.map(String))))}>
          {busy === 'compare' ? (t("Comparing…")) : (t("Compare selected documents"))}
        </button>
        <span className="muted">{t("Select 2–5 indexed documents.")}</span>
      </div>}
      {view === 'search' && <WorkspaceSearch key={organization} results={searchResults} submitted={searchSubmitted} recent={searchRecent} busy={!!busy} onClose={() => navigate('overview')}
        bases={bases} semantic={providerModels.length > 0 && providerAllowed}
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
        documents={documents.filter(item => item.status === 'ready' && item.screening_eligible !== false && !item.superseded_at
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
      {view === 'reports' && <div className="comparisonToolbar"><button type="button" disabled={!!busy} onClick={event => setSourcePickerOpener(event.currentTarget)}>{t("Select report sources")}</button></div>}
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
      <div className="thread" role="log" aria-label={t("Conversation")} aria-live="polite" tabIndex={0}
        onScroll={event => {
          const thread = event.currentTarget;
          followThread.current = thread.scrollHeight - thread.clientHeight - thread.scrollTop < 72;
          setCanJump(!followThread.current);
        }}>
        {!messages.length && !pendingQuestion && <div className="welcome">
          <span className="mark large" aria-hidden="true">✦</span><h2>{t('What would you like to explore?')}</h2>
          <p>{t('Ask questions about your documents and open citations to verify the evidence.')}</p>
          <div className="suggestions">{[
            ['Summarize a file', 'Summarize the selected documents.'],
            ['Extract key information', 'Extract the key facts from the selected documents.'],
            ['Company policies', 'What is our annual leave policy?'],
          ].map(([label, prompt]) => <button type="button" key={label} onClick={() => startPrompt(prompt as FeatureCopyKey)}>{t(label as FeatureCopyKey)}</button>)}
            <button type="button" onClick={() => navigate('comparison')}>{t('Compare documents')}</button>
            <button type="button" onClick={() => navigate('spreadsheet')}>{t('Analyze data')}</button>
            <button type="button" onClick={() => navigate('reports')}>{t('Generate a report')}</button>
          </div>
        </div>}
        {messages.map((message, index) => <article className={'message ' + message.role} key={conversation + ':' + index}>
          <strong>{message.role === 'user' ? (t("You")) : (t("Assistant"))}</strong>
          {message.role === 'assistant' ? <AnswerContent text={message.content} citations={message.sources?.map(source => source.id) ?? []}
            onCitation={id => openEvidence(message.sources ?? [], id)} /> : <p dir="auto">{message.content}</p>}
          {message.role === 'assistant' && <button type="button" onClick={async () => {
            try { await navigator.clipboard.writeText(message.content); setCopiedTurn(index); setNotice(t("Response copied.")); }
            catch { setError(t("The clipboard is unavailable in this browser.")); }
          }}>{copiedTurn === index ? <><span aria-hidden="true">✓ </span>{t("Copied")}</> : t("Copy response")}</button>}
          {message.role === 'assistant' && message.id !== undefined && index === messages.length - 1
            && <button type="button" disabled={!!busy || modelChoiceBlocked || providerConsentBlocked} onClick={() => {
              const previous = messages.slice(0, index).reverse().find(item => item.role === 'user');
              if (previous) sendQuestion(previous.content, message.id);
            }}>{t("Regenerate answer")}</button>}
          {message.role === 'user' && <button type="button" disabled={!!busy} onClick={() => {
            setQuestion(message.content); composer.current?.focus();
          }}>{t("Reuse question")}</button>}
          {message.role === 'assistant' && message.model && <small className="responseModel">{t('Model used')}{' '}
            <bdi>{message.model === 'local-excerpts' ? t('Local excerpts') : message.model}</bdi>
            {message.latency_ms !== undefined ? ' · ' + (message.latency_ms / 1000).toFixed(2) + ' s' : ''}
            {message.usage?.total_tokens ? ' · ' + numeric.format(message.usage.total_tokens) + (' ' + t('generation tokens')) : ''}
          </small>}
          {message.role === 'assistant' && message.id !== undefined && conversation !== null && <AnswerFeedback busy={!!busy}
            saved={submittedFeedback.includes(message.id)} onSave={draft => void run('save-feedback', async () => {
              await api('/conversations/' + conversation + '/messages/' + message.id + '/feedback', token, 'PUT', draft, organization);
              setSubmittedFeedback(ids => [...ids, message.id!]);
            })} />}
          {!!message.sources?.length && <section className="sources" aria-label={t('Supporting evidence')}><h3>{t('Supporting evidence')}</h3>{message.sources.map(source => <details key={source.id}>
            <summary>[{source.id}] {source.name || documents.find(doc => String(doc.id) === source.document_id)?.name || (t("Document") + " ") + source.document_id} · {source.location}</summary>
            <p dir="auto">{source.excerpt}</p>
            <button type="button" onClick={async () => {
              try { await navigator.clipboard.writeText(source.excerpt); setNotice(t('Evidence copied.')); }
              catch { setError(t('The clipboard is unavailable in this browser.')); }
            }}>{t('Copy evidence')}</button>
            <button type="button" onClick={() => openEvidence(message.sources ?? [], source.id)}>{t("Open cited passage")}</button>
          </details>)}</section>}
          {index === messages.length - 1 && (message.sources?.length ?? 0) > 0 && selected.length > 0 && !pendingQuestion
            && <div className="followupActions">
              <button type="button" disabled={!!busy} onClick={() => startPrompt('Extract the key facts from the selected documents.')}>{t('Extract key information')}</button>
            </div>}
        </article>)}
        {pendingQuestion && !pendingRegeneration && <article className="message user"><strong>{t("You")}</strong><p dir="auto">{pendingQuestion}</p></article>}
      {pendingQuestion && <section className="message assistant provisionalAnswer" aria-label={t("Provisional answer")}>
        <p role="status" className="activityLabel">{chatStage === 'verifying' ? (t("Verifying the answer and its sources…"))
          : chatStage === 'generating' ? (t("Generating a provisional answer…")) : (t("Finding authorized evidence…"))}</p>
        {provisional.map((claim, index) => <p key={index} dir="auto">{claim}</p>)}
      </section>}
        <div ref={messageEnd} />
      </div>
      {topics.length > 0 && <details className="recentTopics"><summary>{t("Recent topics")}</summary><ul>{topics.map(topic => <li key={topic} dir="auto">{topic}</li>)}</ul></details>}
      <div className="composerDock">
        {canJump && <button type="button" className="jumpToLatest" onClick={() => {
          followThread.current = true;
          setCanJump(false);
          messageEnd.current?.scrollIntoView({ block: 'nearest', behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth' });
        }}>{t('Jump to latest')}</button>}
        {composeQuestion}<p className="composerDisclaimer">{t('Verify generated answers against their sources.')}</p>
      </div>
      </>}
    {libraryVisible && <section className={'library' + (view === 'documents' ? ' fullLibrary' : ' chatLibrary')} id="document-library" aria-label={t("Document library")}>
      <h2>{t("Document library")}</h2>
      <div className="documentFilters">
        <label>{t("Find documents")}<input type="search" value={documentSearch} onChange={event => setDocumentSearch(event.target.value)} /></label>
        <label>{t("Status")}<select value={documentStatus} onChange={event => setDocumentStatus(event.target.value)}>
          <option value="">{t("All statuses")}</option><option value="pending">{t("Pending")}</option><option value="processing">{t("Processing")}</option>
          <option value="ready">{t("Ready")}</option><option value="failed">{t("Failed")}</option><option value="deleting">{t("Deleting")}</option>
        </select></label>
        <button type="button" aria-pressed={gridDocuments} onClick={() => setGridDocuments(value => !value)}>{t("Grid view")}</button>
        <label>{t("Sort")}<select value={documentSort} onChange={event => setDocumentSort(event.target.value === 'name' ? 'name' : 'recent')}>
          <option value="recent">{t("Newest first")}</option><option value="name">{t("Name")}</option>
        </select></label>
        {documentFolders.length > 0 && <label>{t('Filter by folder')}<select value={documentFolder} onChange={event => setDocumentFolder(event.target.value)}>
          <option value="">{t('All folders')}</option>
          {documentFolders.map(folder => <option key={folder} value={folder}>{folder}</option>)}
        </select></label>}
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
      <input type="file" multiple hidden ref={fileInput} accept={supportedFiles} onChange={event => {
        const files = Array.from(event.target.files ?? []);
        event.target.value = '';
        if (files.length) upload(files);
      }} />
      <input type="file" hidden ref={revisionInput} accept={supportedFiles} onChange={event => {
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
      {libraryLoading && <div className="loadingSkeleton" role="status"><span className="visuallyHidden">{t("Loading documents…")}</span></div>}
      {!libraryLoading && !visibleDocuments.length && <p className="muted">{t("No documents in this view.")}</p>}
      {documents.some(doc => doc.superseded_at) && <label className="restrictUploads">
        <input type="checkbox" checked={showPrevious} onChange={event => setShowPrevious(event.target.checked)} />{t("Show previous versions")}</label>}
      <div className={'documentGrid' + (gridDocuments ? ' documentTiles' : '')}>{visibleDocuments.map(doc => <div className="document" key={doc.id}>
        <label><input type="checkbox" disabled={doc.status !== 'ready' || doc.screening_eligible === false || !!busy || (ready.length >= 20 && !selected.includes(doc.id))} checked={selected.includes(doc.id)} onChange={event => setSelected(current => event.target.checked ? [...current, doc.id] : current.filter(id => id !== doc.id))} /><FileMark name={doc.name} /><span dir="auto">{ready.includes(doc.id) ? `${ready.indexOf(doc.id) + 1}. ` : ''}{doc.name}</span></label>
        <span role="status" aria-label={doc.name} className={'status ' + doc.status}>{documentStatusText(doc)}</span>
        {doc.publication_state === 'draft' && <span className="status">{t("Draft")}</span>}
        {doc.expires_on && <span className="status">{doc.expires_on < today ? (t("Expired") + " ") : (t("Expires") + " ")}{doc.expires_on}</span>}
        {(doc.folder || !!doc.tags?.length) && <p className="muted" dir="auto">{[doc.folder, ...(doc.tags ?? [])].filter(Boolean).join(' · ')}</p>}
        {doc.version_series && <span className="status">{t("Version")}{' '}{numeric.format(doc.version_number ?? 1)}{doc.superseded_at ? (" " + t("· Archived")) : ''}</span>}
        {doc.status === 'ready' && doc.screening_eligible !== false && <button type="button" onClick={() => setPreviewTarget({ id: doc.id })}>{t("Preview document")}</button>}
        {doc.status !== 'deleting' && doc.screening_eligible !== false && <OriginalDownloadButton state={downloadStates[doc.id]} locale={locale}
          download={() => void downloadOriginal(doc.id)} />}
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
        {mayManage && doc.status === 'ready' && doc.screening_eligible !== false && doc.publication_state === 'draft' && <button type="button" disabled={!!busy}
          onClick={() => void run('publish', async () => {
            await api('/documents/' + doc.id + '/publish', token, 'POST', undefined, organization);
            setDocuments(await allPages<Document>('/documents?verify_index=1', token, organization));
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
        {mayManage && doc.screening_state !== 'infected' && ['failed', 'ready'].includes(doc.status) && <button type="button" disabled={!!busy}
          onClick={() => doc.error === missingOriginal ? reuploadOriginal(doc.id) : retryIndex(doc.id)}>
          {doc.error === missingOriginal ? t('Re-upload original') : doc.status === 'failed' ? t("Retry indexing") : t("Reindex")}</button>}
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
    <input type="file" hidden ref={recoveryInput} accept={supportedFiles} onChange={event => {
      const file = event.currentTarget.files?.[0];
      const recovery = recoveryTarget.current;
      event.currentTarget.value = '';
      recoveryTarget.current = null;
      if (file && recovery !== null) void run('upload', async () => {
        validateUpload([file]);
        await uploadDocument(file, { recovery });
        setNotice(t('Documents submitted. Check their indexing status in the library.'));
      });
    }} />
    </main>
    {sourcePickerOpener && <SourcePicker opener={sourcePickerOpener} documents={documents.filter(item => !item.superseded_at).sort((a, b) => b.id - a.id)} bases={bases}
      selected={selected} loading={libraryLoading} number={numeric}
      label={id => {
        const doc = documents.find(item => item.id === id);
        return !doc || (doc.status === 'ready' && !isUsableSource(doc) && !doc.index_compatibility) ? t('Unavailable') : documentStatusText(doc);
      }} canSelect={id => selected.length + chatUploads.length < 20 && documents.some(item => item.id === id && isUsableSource(item))}
      onSelect={(id, value) => { if (value) setSelected(ids => ids.includes(id) ? ids : [...ids, id]); else removeSource(id); }}
      close={() => setSourcePickerOpener(null)} t={t} />}
    {paletteOpen && <CommandPalette actions={paletteActions} close={() => setPaletteOpen(false)} />}
    {previewTarget && <DocumentPreview target={previewTarget} load={loadPreview} close={() => setPreviewTarget(null)} locale={locale}
      downloads={downloadStates} download={downloadOriginal} />}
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
