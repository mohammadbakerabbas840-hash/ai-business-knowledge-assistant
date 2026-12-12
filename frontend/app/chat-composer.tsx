import { useEffect, useRef, useState, type FormEvent, type RefObject } from 'react';
import type { FeatureCopyKey } from './interface-feature-copy';

type Translate = (key: FeatureCopyKey) => string;
export const supportedFiles = '.pdf,.docx,.csv,.txt,.xlsx,.pptx,.md,.markdown';

export type ChatAttachment = {
  key: string; name: string; status: string; error?: string; progress?: number;
  remove: () => void; retry?: () => void;
};

export function ChatComposer({ question, input, attachButton, busy, streaming, blocked, hint, attachments, canUpload, t, onChange, onSubmit, onUpload, onSources, onStop }: {
  question: string; input: RefObject<HTMLTextAreaElement | null>; busy: boolean; streaming: boolean;
  attachButton: RefObject<HTMLButtonElement | null>;
  blocked: boolean; hint?: string; attachments: ChatAttachment[]; canUpload: boolean; t: Translate;
  onChange: (value: string) => void; onSubmit: (event: FormEvent<HTMLFormElement>) => void;
  onUpload: (files: File[]) => void; onSources: () => void; onStop: () => void;
}) {
  const picker = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  useEffect(() => {
    const element = input.current;
    if (!element) return;
    element.style.height = 'auto';
    element.style.height = `${Math.min(element.scrollHeight, 180)}px`;
  }, [question, input]);

  return <form className={'composer knowledgeComposer' + (dragging ? ' isDragging' : '')} onSubmit={onSubmit}
    onDragOver={event => {
      if (!event.dataTransfer.types.includes('Files')) return;
      event.preventDefault();
      if (canUpload && !busy) setDragging(true);
    }} onDragLeave={event => {
      if (!(event.relatedTarget instanceof Node) || !event.currentTarget.contains(event.relatedTarget)) setDragging(false);
    }} onDrop={event => {
      if (!event.dataTransfer.files.length) return;
      event.preventDefault();
      setDragging(false);
      if (canUpload && !busy) onUpload(Array.from(event.dataTransfer.files));
    }}>
    <label className="visuallyHidden" htmlFor="question">{t('Your question')}</label>
    {attachments.length > 0 && <ul className="attachmentList" aria-label={t('Attached sources')}>
      {attachments.map(item => <li className="attachmentChip" key={item.key}>
        <div><bdi>{item.name}</bdi><span className="attachmentStatus" role="status">{item.status}</span>
          {item.progress !== undefined && <progress max={100} value={item.progress} aria-label={t('Upload progress')} />}
          {item.error && <span className="attachmentError" dir="auto">{item.error}</span>}
        </div>
        {item.retry && <button type="button" className="chipControl" disabled={busy} onClick={item.retry}>{t('Retry')}</button>}
        <button type="button" className="chipControl" disabled={busy} onClick={() => { item.remove(); input.current?.focus(); }}
          aria-label={t('Remove attachment') + ' ' + item.name}>×</button>
      </li>)}
    </ul>}
    <textarea id="question" ref={input} dir="auto" rows={2} maxLength={4000} value={question} disabled={streaming}
      onChange={event => onChange(event.target.value)} placeholder={t('Ask anything about your documents…')}
      onKeyDown={event => {
        if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing || event.nativeEvent.keyCode === 229) return;
        event.preventDefault();
        if (!busy && !blocked && question.trim()) event.currentTarget.form?.requestSubmit();
      }} />
    <div className="composerFooter">
      <div className="composerTools">
        {canUpload && <><input hidden type="file" multiple accept={supportedFiles} ref={picker} onChange={event => {
          const files = Array.from(event.currentTarget.files ?? []);
          event.currentTarget.value = '';
          if (files.length) onUpload(files);
        }} /><button type="button" ref={attachButton} disabled={busy} onClick={() => picker.current?.click()}>
          <span className="navIcon" aria-hidden="true" data-icon="↥" />{t('Attach documents')}</button></>}
        <button type="button" disabled={busy} onClick={onSources}><span className="navIcon" aria-hidden="true" data-icon="▤" />{t('Sources')}</button>
      </div>
      {streaming ? <button className="primary" type="button" onClick={onStop}>{t('Stop generation')}</button>
        : <button className="primary sendQuestion" disabled={busy || blocked || !question.trim()}>
          <span>{t('Send question')}</span><span className="navIcon" aria-hidden="true" data-icon="↑" /></button>}
    </div>
    {blocked && <p className="composerHint" role="status">{hint ?? t('Wait for the selected documents to become available or remove them before sending.')}</p>}
  </form>;
}

export type PickerDocument = { id: number; name: string; folder?: string | null; knowledge_base_id?: number | null };

export function SourcePicker({ documents, bases, selected, loading, label, canSelect, onSelect, close, t, number }: {
  documents: PickerDocument[]; bases: { id: number; name: string }[]; selected: number[]; loading: boolean;
  label: (id: number) => string; canSelect: (id: number) => boolean; onSelect: (id: number, checked: boolean) => void;
  close: () => void; t: Translate; number: Intl.NumberFormat;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const searchInput = useRef<HTMLInputElement>(null);
  const [search, setSearch] = useState('');
  const [base, setBase] = useState('');
  const [folder, setFolder] = useState('');
  useEffect(() => {
    const element = dialog.current;
    const opener = window.document.activeElement;
    element?.showModal();
    searchInput.current?.focus();
    return () => {
      element?.close();
      if (opener instanceof HTMLElement && opener.isConnected) opener.focus();
    };
  }, []);
  const inBase = documents.filter(item => !base || String(item.knowledge_base_id) === base);
  const folders = [...new Set(inBase.flatMap(item => item.folder ? [item.folder] : []))].sort();
  const visible = inBase.filter(item => (!folder || item.folder === folder) && item.name.toLocaleLowerCase().includes(search.trim().toLocaleLowerCase()));

  return <dialog ref={dialog} className="sourcePicker" aria-labelledby="chat-sources-title"
    onCancel={event => { event.preventDefault(); close(); }}>
    <header><div><h2 id="chat-sources-title">{t('Choose sources')}</h2><p>{t('Select ready documents for this question.')}</p></div>
      <button type="button" onClick={close}>{t('Close')}</button></header>
    <div className="sourceFilters">
      <label>{t('Find documents')}<input ref={searchInput} type="search" dir="auto" value={search} onChange={event => setSearch(event.target.value)} /></label>
      {bases.length > 0 && <label>{t('Knowledge base')}<select value={base} onChange={event => { setBase(event.target.value); setFolder(''); }}>
        <option value="">{t('All documents')}</option>{bases.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
      </select></label>}
      {folders.length > 0 && <label>{t('Folder')}<select value={folder} onChange={event => setFolder(event.target.value)}>
        <option value="">{t('All folders')}</option>{folders.map(item => <option key={item}>{item}</option>)}
      </select></label>}
    </div>
    {loading && <p role="status">{t('Loading documents…')}</p>}
    {!loading && !visible.length && <p>{t('No documents in this view.')}</p>}
    <ul className="sourceChoices">{visible.map(item => <li key={item.id}>
      <label><input type="checkbox" checked={selected.includes(item.id)} disabled={!selected.includes(item.id) && !canSelect(item.id)}
        onChange={event => onSelect(item.id, event.target.checked)} />
        <span className="fileType" aria-hidden="true">{item.name.split('.').at(-1)?.toUpperCase().slice(0, 8)}</span>
        <bdi>{item.name}</bdi><small>{label(item.id)}</small></label>
    </li>)}</ul>
    <footer><span>{number.format(selected.length)} {t('selected')}</span>
      <button className="primary" type="button" onClick={close}>{t('Done')}</button></footer>
  </dialog>;
}
