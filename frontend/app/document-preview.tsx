'use client';

import { useEffect, useRef, useState } from 'react';
import { interfaceCopy, interfaceFormattingLocale, type InterfaceLocale } from './interface-copy';
import { translateFeature } from './interface-language';
import type { FeatureCopyKey } from './interface-feature-copy';

export type DownloadState = 'pending' | FeatureCopyKey;

export function OriginalDownloadButton({ state, locale, download }: {
  state?: DownloadState;
  locale: InterfaceLocale;
  download: () => void;
}) {
  return <>
    <button type="button" aria-disabled={state === 'pending'} aria-busy={state === 'pending'}
      onClick={() => { if (state !== 'pending') download(); }}>
      {translateFeature(locale, state === 'pending' ? 'Downloading original…' : 'Download original')}
    </button>
    {state && state !== 'pending' && <span className="error" role="alert">{translateFeature(locale, state)}</span>}
  </>;
}

type PassageTarget = { id: number; location?: string; excerpt?: string };
export type PreviewTarget = PassageTarget & { related?: { entries: PassageTarget[]; index: number } };
export type Preview = {
  document: { id: number; name: string; version_number: number | null; superseded_at: string | null };
  passages: { position: number; location: string; text: string }[];
  offset: number;
  has_more: boolean;
  matched_position: number | null;
};

function Highlight({ text, excerpt }: { text: string; excerpt?: string }) {
  const start = excerpt ? text.indexOf(excerpt) : -1;
  if (!excerpt || start < 0) return text;
  return <>{text.slice(0, start)}<mark>{excerpt}</mark>{text.slice(start + excerpt.length)}</>;
}

export function DocumentPreview({ target, load, close, locale, downloads, download }: {
  target: PreviewTarget;
  load: (id: number, options: Omit<PreviewTarget, 'id'> & { offset: number }) => Promise<Preview>;
  close: () => void;
  locale: InterfaceLocale;
  downloads: Partial<Record<number, DownloadState>>;
  download: (id: number) => Promise<void>;
}) {
  const copy = interfaceCopy[locale];
  const t = (key: 'Previous citation' | 'Next citation') => translateFeature(locale, key);
  const dialog = useRef<HTMLDialogElement>(null);
  const title = useRef<HTMLHeadingElement>(null);
  const [offset, setOffset] = useState<number | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [error, setError] = useState('');
  const [citationIndex, setCitationIndex] = useState(target.related?.index ?? 0);
  const citation = target.related?.entries[citationIndex] ?? target;

  useEffect(() => {
    const element = dialog.current;
    const opener = document.activeElement;
    element?.showModal();
    title.current?.focus();
    return () => {
      element?.close();
      if (opener instanceof HTMLElement && opener.isConnected) opener.focus();
    };
  }, []);

  useEffect(() => {
    let active = true;
    setPreview(null);
    setError('');
    const options = offset === null
      ? { offset: 0, location: citation.location, excerpt: citation.excerpt }
      : { offset };
    load(citation.id, options)
      .then(result => { if (active) setPreview(result); })
      .catch(reason => { if (active) setError(reason instanceof Error ? reason.message : copy.previewUnavailable); });
    return () => { active = false; };
  }, [citation, offset, load, copy.previewUnavailable]);

  useEffect(() => {
    if (offset !== null && (preview || error)) title.current?.focus();
  }, [offset, preview, error]);

  function moveCitation(index: number) {
    setPreview(null);
    setError('');
    setOffset(null);
    setCitationIndex(index);
  }

  return <dialog className="documentPreview" ref={dialog} aria-labelledby="preview-title"
    onCancel={event => { event.preventDefault(); close(); }}>
    <header>
      <h2 id="preview-title" ref={title} tabIndex={-1}>{copy.preview}</h2>
      <button type="button" onClick={close}>{copy.closePreview}</button>
    </header>
    <div className="previewPages">
      <OriginalDownloadButton state={downloads[citation.id]} locale={locale} download={() => void download(citation.id)} />
    </div>
    {target.related && target.related.entries.length > 1 && <div className="previewPages">
      <button type="button" disabled={citationIndex === 0} onClick={() => moveCitation(citationIndex - 1)}>{t('Previous citation')}</button>
      <button type="button" disabled={citationIndex === target.related.entries.length - 1}
        onClick={() => moveCitation(citationIndex + 1)}>{t('Next citation')}</button>
    </div>}
    {error && <p role="alert">{error}</p>}
    {!preview && !error && <p role="status">{copy.previewLoading}</p>}
    {preview && <>
      <h3 dir="auto">{preview.document.name}</h3>
      <p>{copy.version} {new Intl.NumberFormat(interfaceFormattingLocale(locale)).format(preview.document.version_number ?? 1)}
        {preview.document.superseded_at ? ' · ' + copy.archived : ''}</p>
      {offset === null && citation.location && preview.matched_position === null && <p role="status">{copy.citationMissing}</p>}
      {!preview.passages.length && <p>{copy.emptyPreview}</p>}
      <ol start={preview.offset + 1}>
        {preview.passages.map(passage => <li key={passage.position}>
          <h4><bdi>{passage.location}</bdi>{passage.position === preview.matched_position ? ' · ' + copy.citationLocation : ''}</h4>
          <p dir="auto"><Highlight text={passage.text} excerpt={passage.position === preview.matched_position ? citation.excerpt : undefined} /></p>
        </li>)}
      </ol>
      <div className="previewPages" aria-label={copy.previewPages}>
        {preview.offset > 0 && <button onClick={() => setOffset(Math.max(0, preview.offset - 8))}>{copy.previousPassages}</button>}
        {preview.has_more && <button onClick={() => setOffset(preview.offset + 8)}>{copy.nextPassages}</button>}
      </div>
    </>}
  </dialog>;
}
