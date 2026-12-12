import { interfaceLocale } from './interface-copy';
import { translateFeature } from './interface-language';

type Update = { type: 'claim'; text: string } | { type: 'status'; stage: 'retrieving' | 'generating' | 'verifying' };

const providerErrors = {
  provider_credentials: 'The selected provider rejected its credentials. Ask an administrator to check its configuration.',
  provider_model_unavailable: 'The selected provider model is unavailable. Choose another model to retry.',
  provider_quota: 'The selected provider reached its quota. Wait or choose another model to retry.',
  provider_connection: 'The selected provider could not be reached. Try again.',
} as const;

function streamError(status: number, code?: unknown, retryAfter?: string | null) {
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
  return Object.assign(new Error(translateFeature(locale, known ? providerErrors[known] : message) + guidance), { status, code: known });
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
  if (!response.ok) throw streamError(response.status, undefined, response.headers.get('Retry-After'));
  if (!response.body || !response.headers.get('content-type')?.startsWith('application/x-ndjson')) throw streamError(502);

  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let pending = '';
  try {
    while (!signal.aborted) {
      const { done, value } = await reader.read().catch(() => {
        signal.throwIfAborted();
        throw streamError(502);
      });
      if (done) break;
      pending += value;
      let boundary = pending.indexOf('\n');
      while (boundary >= 0) {
        let event;
        try { event = JSON.parse(pending.slice(0, boundary)); }
        catch { throw streamError(502); }
        pending = pending.slice(boundary + 1);
        if (event.type === 'error') throw streamError(event.status, event.code);
        if (event.type === 'final') return event.answer as T;
        if (event.type === 'claim' || event.type === 'status') update(event);
        boundary = pending.indexOf('\n');
      }
      if (pending.length > 131072) throw streamError(502);
    }
    signal.throwIfAborted();
    throw streamError(502);
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}

