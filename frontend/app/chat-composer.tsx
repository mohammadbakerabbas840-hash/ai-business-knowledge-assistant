import { useEffect, useRef, useState, type FormEvent, type RefObject } from 'react';
import type { FeatureCopyKey } from './interface-feature-copy';
import { modelProvider, type ModelPickerEntry } from './chat-models';
import { useFeatureCopy } from './interface-language';

type Translate = (key: FeatureCopyKey) => string;
export const supportedFiles = '.pdf,.docx,.csv,.txt,.xlsx,.pptx,.md,.markdown';

export type ChatAttachment = {
  key: string; name: string; status: string; error?: string; progress?: number;
  bytes?: number; activity?: boolean; ready?: boolean;
  remove: () => void; retry?: () => void; retryLabel?: string;
};

export function FileMark({ name }: { name: string }) {
  const format = name.split('.').at(-1)?.toLowerCase();
  const icons: Record<string, string> = { pdf: 'PDF', docx: 'W', xlsx: 'X', csv: 'CSV', pptx: 'P', txt: 'TXT', md: 'MD', markdown: 'MD' };
  const icon = format && Object.hasOwn(icons, format) ? icons[format] : '▤';
  return <span className="fileMark" data-format={format} aria-hidden="true">{icon}</span>;
}

type ComposerModels = {
  options: ModelPickerEntry[]; value: string; unavailable: boolean; defaultLabel: string; status?: string;
  onChange: (value: string) => void; onRetry?: () => void;
};

export function ChatComposer({ question, input, attachButton, busy, streaming, blocked, hint, attachments, canUpload, models, t, onChange, onSubmit, onUpload, onSources, onStop }: {
  question: string; input: RefObject<HTMLTextAreaElement | null>; busy: boolean; streaming: boolean;
  attachButton: RefObject<HTMLButtonElement | null>;
  blocked: boolean; hint?: string; attachments: ChatAttachment[]; canUpload: boolean; t: Translate;
  models: ComposerModels;
  onChange: (value: string) => void; onSubmit: (event: FormEvent<HTMLFormElement>) => void;
  onUpload: (files: File[]) => void; onSources: (opener: HTMLButtonElement) => void; onStop: () => void;
}) {
  const picker = useRef<HTMLInputElement>(null);
  const { number } = useFeatureCopy();
  const [dragging, setDragging] = useState(false);
  const modelGroups = [
    { label: t('Local models'), options: models.options.filter(model => modelProvider(model.id) === 'local') },
    { label: t('External models'), options: models.options.filter(model => modelProvider(model.id) !== 'local') },
  ];
  const providerIcon = models.value && !models.unavailable ? { openai: '✳', gemini: '✦', local: '▤' }[modelProvider(models.value)] : '◇';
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
        <FileMark name={item.name} />
        <div><bdi>{item.name}</bdi><span className={'attachmentStatus' + (item.activity ? ' activityLabel' : '')} role="status">
          {item.ready && <span aria-hidden="true">✓ </span>}{item.status}</span>
          {item.bytes !== undefined && <small className="fileSize">{number.format(Math.ceil(item.bytes / 1024))}{' '}{t('KB')}</small>}
          {item.progress !== undefined && <progress max={100} value={item.progress} aria-label={t('Upload progress')} />}
          {item.error && <span className="attachmentError" dir="auto">{item.error}</span>}
        </div>
        {item.retry && <button type="button" className="chipControl" disabled={busy} onClick={item.retry}>{item.retryLabel ?? t('Retry')}</button>}
        <button type="button" className="chipControl" disabled={busy} onClick={() => { item.remove(); input.current?.focus(); }}
          aria-label={t('Remove attachment') + ' ' + item.name}>×</button>
      </li>)}
    </ul>}
    <textarea id="question" ref={input} dir="auto" rows={2} maxLength={4000} value={question} disabled={streaming}
      onChange={event => onChange(event.target.value)} placeholder={t('Ask anything about your documents…')}
      onKeyDown={event => {
        if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing || event.nativeEvent.keyCode === 229) return;
        event.preventDefault();
        if (!busy && !blocked && !models.unavailable && question.trim()) event.currentTarget.form?.requestSubmit();
      }} />
    <div className="composerFooter">
      <div className="composerTools">
        {canUpload && <><input hidden type="file" multiple accept={supportedFiles} ref={picker} onChange={event => {
          const files = Array.from(event.currentTarget.files ?? []);
          event.currentTarget.value = '';
          if (files.length) onUpload(files);
        }} /><button type="button" ref={attachButton} disabled={busy} title={t('Choose or drop documents')} onClick={() => picker.current?.click()}>
          <span className="navIcon" aria-hidden="true" data-icon="↥" />{t('Attach documents')}</button></>}
        <button type="button" disabled={busy} onClick={event => onSources(event.currentTarget)}><span className="navIcon" aria-hidden="true" data-icon="▤" />{t('Sources')}</button>
      </div>
      <div className="composerSubmit">
        <label className="composerModel">
          <span className="visuallyHidden">{t('Model')}</span>
          <span className="navIcon" aria-hidden="true" data-icon={providerIcon} />
          <select dir="auto" value={models.value} onChange={event => {
            const value = event.currentTarget.value;
            if (!value || models.options.some(model => model.id === value && model.available)) models.onChange(value);
          }}
            disabled={streaming} aria-describedby={models.status ? 'composer-model-status' : undefined}>
            <option value="">{models.defaultLabel}</option>
            {modelGroups.map(({ label, options }) => options.length > 0 && <optgroup key={label} label={label}>
              {options.map(model => <option key={model.id} value={model.id} dir="auto" disabled={!model.available}>
                {model.id === 'local-excerpts' ? t('Local excerpts') : model.label}{!model.available && ' · ' + t('Unavailable')}
              </option>)}
            </optgroup>)}
          </select>
        </label>
      {streaming ? <button className="primary" type="button" onClick={onStop}>{t('Stop generation')}</button>
        : <button className="primary sendQuestion" disabled={busy || blocked || models.unavailable || !question.trim()}>
          <span>{t('Send question')}</span><span className="navIcon" aria-hidden="true" data-icon="↑" /></button>}
      </div>
    </div>
    {models.status && <div className="composerModelStatus">
      <p id="composer-model-status" className="composerHint" role="status">{models.status}</p>
      {models.onRetry && <button type="button" disabled={streaming} onClick={models.onRetry}>{t('Retry loading models')}</button>}
    </div>}
    {(blocked || hint) && <p className="composerHint" role={blocked ? 'status' : undefined}>{hint ?? t('Wait for the selected documents to become available or remove them before sending.')}</p>}
  </form>;
}

export type PickerDocument = { id: number; name: string; folder?: string | null; knowledge_base_id?: number | null };

export function SourcePicker({ opener, documents, bases, selected, loading, label, canSelect, onSelect, close, t, number }: {
  opener: HTMLButtonElement;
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
    element?.showModal();
    searchInput.current?.focus();
    return () => element?.close();
  }, []);

  function dismiss() {
    dialog.current?.close();
    if (opener.isConnected) opener.focus();
    close();
  }
  const inBase = documents.filter(item => !base || String(item.knowledge_base_id) === base);
  const folders = [...new Set(inBase.flatMap(item => item.folder ? [item.folder] : []))].sort();
  const visible = inBase.filter(item => (!folder || item.folder === folder) && item.name.toLocaleLowerCase().includes(search.trim().toLocaleLowerCase()));

  return <dialog ref={dialog} className="sourcePicker" aria-labelledby="chat-sources-title"
    onCancel={event => { event.preventDefault(); dismiss(); }}>
    <header><div><h2 id="chat-sources-title">{t('Choose sources')}</h2><p>{t('Select ready documents for this question.')}</p></div>
      <button type="button" onClick={dismiss}>{t('Close')}</button></header>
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
      <button className="primary" type="button" onClick={dismiss}>{t('Done')}</button></footer>
  </dialog>;
}
