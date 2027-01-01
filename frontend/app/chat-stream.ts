import { interfaceLocale } from './interface-copy';
import { translateFeature } from './interface-language';

type Update = { type: 'claim'; text: string } | { type: 'status'; stage: 'retrieving' | 'generating' | 'verifying' };

const providerErrors = {
  provider_credentials: 'The selected provider rejected its credentials. Ask an administrator to check its configuration.',
  provider_model_unavailable: 'The selected provider model is unavailable. Choose another model to retry.',
  provider_quota: 'The selected provider reached its quota. Wait or choose another model to retry.',
  provider_connection: 'The selected provider could not be reached. Try again.',
  document_index_missing: 'A selected document needs reindexing. Open Documents and retry indexing, or ask a workspace manager.',
  index_unavailable: 'The document index is temporarily unavailable. Try again later.',
  provider_budget_exceeded: 'The workspace reached its external AI budget.',
  provider_budget_configuration: 'The external AI budget could not be verified. Try again later.',
} as const;

function streamError(status: number, code?: unknown, retryAfter?: string | null, requestId?: string | null) {
  const locale = interfaceLocale(document.documentElement.lang);
  const message = status === 401 ? 'Your session ended. Sign in to continue.'
    : status === 403 ? 'This workspace has not enabled provider processing.'
    : status === 409 || status === 404 ? 'Access or document availability changed. Refresh and try again.'
    : status === 422 ? 'Check the selected documents and model.'
    : status === 429 ? 'The workspace reached its request limit.'
    : status === 503 ? 'The service may still be starting. Wait briefly, then try again.'
    : status === 504 ? 'The AI provider timed out. You can retry.'
    : 'The response was interrupted. You can retry.';
  const known = typeof code === 'string' && Object.hasOwn(providerErrors, code) ? code as keyof typeof providerErrors : undefined;
  const seconds = retryAfter && /^\d{1,7}$/.test(retryAfter) ? Number(retryAfter) : 0;
  const guidance = status === 429 && seconds > 0
    ? ' ' + translateFeature(locale, 'Try again in {seconds} seconds.').replace('{seconds}', new Intl.NumberFormat(locale).format(seconds)) : '';
  const reference = requestId && /^[a-f\d-]{36}$/i.test(requestId) && status >= 500
    ? ' ' + translateFeature(locale, 'Request ID: {id}').replace('{id}', requestId) : '';
  return Object.assign(new Error(translateFeature(locale, known ? providerErrors[known] : message) + guidance + reference),
    { status, code: known, requestId: requestId && /^[a-f\d-]{36}$/i.test(requestId) ? requestId : undefined });
}

export async function requestChatStream<T>(token: string, workspace: string, turn: object, signal: AbortSignal, update: (event: Update) => void): Promise<T> {
  const response = await fetch('/api/chat/stream', {
    method: 'POST',
    headers: {
      Accept: 'application/json, application/x-ndjson',
      'Content-Type': 'application/json',
      Authorization: 'Bearer ' + token,
      'X-Interface-Locale': interfaceLocale(document.documentElement.lang),
      ...(workspace ? { 'X-Organization-Id': workspace } : {}),
    },
    body: JSON.stringify(turn),
    signal,
    cache: 'no-store',
  }).catch(() => {
    signal.throwIfAborted();
    throw streamError(502);
  });
  const requestId = response.headers.get('X-Request-Id');
  const interrupted = () => streamError(502, undefined, undefined, requestId);
  if (!response.ok) throw streamError(response.status, undefined, response.headers.get('Retry-After'), requestId);
  if (!response.body || !response.headers.get('content-type')?.startsWith('application/x-ndjson')) throw interrupted();

  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let pending = '';
  let completed = false;
  try {
    while (!signal.aborted) {
      const { done, value } = await reader.read().catch(() => {
        signal.throwIfAborted();
        throw interrupted();
      });
      signal.throwIfAborted();
      if (done) break;
      pending += value;
      let boundary = pending.indexOf('\n');
      while (boundary >= 0) {
        let event;
        try { event = JSON.parse(pending.slice(0, boundary)); }
        catch { throw interrupted(); }
        pending = pending.slice(boundary + 1);
        if (!event || typeof event !== 'object' || Array.isArray(event)) throw interrupted();
        if (event.type === 'error') {
          throw streamError(Number.isInteger(event.status) && event.status >= 400 && event.status < 600 ? event.status : 502,
            event.code, undefined, requestId);
        }
        if (event.type === 'final') {
          if (!event.answer || typeof event.answer.answer !== 'string' || !Number.isSafeInteger(event.answer.conversation_id)
            || !Number.isSafeInteger(event.answer.assistant_message_id)) throw interrupted();
          completed = true;
          return event.answer as T;
        }
        if (event.type === 'claim' && typeof event.text === 'string') update(event);
        else if (event.type === 'status' && ['retrieving', 'generating', 'verifying'].includes(event.stage)) update(event);
        else if (event.type !== 'heartbeat') throw interrupted();
        boundary = pending.indexOf('\n');
      }
      if (pending.length > 131072) throw interrupted();
    }
    signal.throwIfAborted();
    throw interrupted();
  } finally {
    if (!completed) await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}

