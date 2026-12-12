import { useEffect, useRef, useState } from 'react';
import { useFeatureCopy } from './interface-language';

export type PaletteAction = { id: string; group: string; label: string; icon: string; run: () => void };

export function CommandPalette({ actions, close }: { actions: PaletteAction[]; close: () => void }) {
  const { t } = useFeatureCopy();
  const dialog = useRef<HTMLDialogElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const [query, setQuery] = useState('');
  const [active, setActive] = useState(0);
  const matches = actions.filter(action => `${action.label} ${action.group}`.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()));
  const index = Math.min(active, matches.length - 1);

  useEffect(() => {
    const element = dialog.current;
    const previous = document.activeElement;
    element?.showModal();
    input.current?.focus();
    return () => { element?.close(); if (previous instanceof HTMLElement && previous.isConnected) previous.focus(); };
  }, []);

  function select(action: PaletteAction) {
    dialog.current?.close();
    close();
    action.run();
  }

  return <dialog className="commandPalette" ref={dialog} aria-labelledby="palette-title" onCancel={event => { event.preventDefault(); close(); }}>
    <div className="paletteHeading"><h2 id="palette-title">{t('Quick navigation')}</h2><button type="button" onClick={close}>{t('Close')}</button></div>
    <label className="visuallyHidden" htmlFor="palette-input">{t('Find an action or recent conversation')}</label>
    <input id="palette-input" ref={input} type="search" role="combobox" autoComplete="off" dir="auto" value={query}
      placeholder={t('Find an action or recent conversation')} aria-expanded="true" aria-controls="palette-results"
      aria-activedescendant={index < 0 ? undefined : 'palette-' + matches[index].id}
      onChange={event => { setQuery(event.currentTarget.value); setActive(0); }} onKeyDown={event => {
        if (!matches.length || event.nativeEvent.isComposing) return;
        if (event.key === 'Enter') { event.preventDefault(); select(matches[index]); }
        if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
          event.preventDefault();
          const next = (index + (event.key === 'ArrowDown' ? 1 : matches.length - 1)) % matches.length;
          setActive(next);
          document.getElementById('palette-' + matches[next].id)?.scrollIntoView({ block: 'nearest' });
        }
      }} />
    <div id="palette-results" role="listbox" aria-label={t('Quick navigation')}>
      {[...new Set(matches.map(action => action.group))].map(group => <div key={group} role="group" aria-label={group}>
        <div className="paletteGroup" aria-hidden="true">{group}</div>
        {matches.filter(action => action.group === group).map(action => <div role="option" id={'palette-' + action.id} key={action.id}
          aria-selected={matches[index]?.id === action.id} onMouseDown={event => event.preventDefault()} onClick={() => select(action)}>
          <span className="actionIcon" aria-hidden="true">{action.icon}</span><bdi>{action.label}</bdi>
        </div>)}
      </div>)}
    </div>
    {!matches.length && <p role="status">{t('No matching actions.')}</p>}
  </dialog>;
}
