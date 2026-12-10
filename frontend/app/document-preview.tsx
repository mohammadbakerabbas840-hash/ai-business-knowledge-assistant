'use client';

import { useEffect, useRef, useState } from 'react';
import { interfaceCopy, interfaceFormattingLocale, type InterfaceLocale } from './interface-copy';

export type PreviewTarget = { id: number; location?: string; excerpt?: string };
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

export function DocumentPreview({ target, load, close, locale }: {
  target: PreviewTarget;
  load: (id: number, options: Omit<PreviewTarget, 'id'> & { offset: number }) => Promise<Preview>;
  close: () => void;
  locale: InterfaceLocale;
}) {
  const copy = interfaceCopy[locale];
  const dialog = useRef<HTMLDialogElement>(null);
  const title = useRef<HTMLHeadingElement>(null);
  const [offset, setOffset] = useState<number | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [error, setError] = useState('');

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
      ? { offset: 0, location: target.location, excerpt: target.excerpt }
      : { offset };
    load(target.id, options)
      .then(result => { if (active) setPreview(result); })
      .catch(reason => { if (active) setError(reason instanceof Error ? reason.message : copy.previewUnavailable); });
    return () => { active = false; };
  }, [target, offset, load, copy.previewUnavailable]);

  useEffect(() => {
    if (offset !== null && (preview || error)) title.current?.focus();
  }, [offset, preview, error]);

  return <dialog className="documentPreview" ref={dialog} aria-labelledby="preview-title"
    onCancel={event => { event.preventDefault(); close(); }}>
    <header>
      <h2 id="preview-title" ref={title} tabIndex={-1}>{copy.preview}</h2>
      <button type="button" onClick={close}>{copy.closePreview}</button>
    </header>
    {error && <p role="alert">{error}</p>}
    {!preview && !error && <p role="status">{copy.previewLoading}</p>}
    {preview && <>
      <h3 dir="auto">{preview.document.name}</h3>
      <p>{copy.version} {new Intl.NumberFormat(interfaceFormattingLocale(locale)).format(preview.document.version_number ?? 1)}
        {preview.document.superseded_at ? ' · ' + copy.archived : ''}</p>
      {offset === null && target.location && preview.matched_position === null && <p role="status">{copy.citationMissing}</p>}
      {!preview.passages.length && <p>{copy.emptyPreview}</p>}
      <ol start={preview.offset + 1}>
        {preview.passages.map(passage => <li key={passage.position}>
          <h4><bdi>{passage.location}</bdi>{passage.position === preview.matched_position ? ' · ' + copy.citationLocation : ''}</h4>
          <p dir="auto"><Highlight text={passage.text} excerpt={passage.position === preview.matched_position ? target.excerpt : undefined} /></p>
        </li>)}
      </ol>
      <div className="previewPages" aria-label={copy.previewPages}>
        {preview.offset > 0 && <button onClick={() => setOffset(Math.max(0, preview.offset - 8))}>{copy.previousPassages}</button>}
        {preview.has_more && <button onClick={() => setOffset(preview.offset + 8)}>{copy.nextPassages}</button>}
      </div>
    </>}
  </dialog>;
}
