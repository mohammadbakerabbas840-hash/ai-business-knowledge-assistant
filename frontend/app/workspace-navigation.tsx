import { interfaceCopy, type InterfaceLocale } from './interface-copy';
import { useState } from 'react';

export type WorkspaceView = 'overview' | 'chat' | 'history' | 'search' | 'documents' | 'comparison' | 'reports' | 'spreadsheet' | 'analytics' | 'feedback' | 'administration' | 'reviews';

const groups: { label: 'workspace' | 'knowledge' | 'intelligence' | 'management'; links: WorkspaceView[] }[] = [
  { label: 'workspace', links: ['overview', 'chat', 'history', 'search'] },
  { label: 'knowledge', links: ['documents', 'comparison'] },
  { label: 'intelligence', links: ['reports', 'spreadsheet'] },
  { label: 'management', links: ['analytics', 'feedback', 'administration', 'reviews'] },
];
const icons: Record<WorkspaceView, string> = { overview: '⌂', chat: '✧', history: '☰', search: '⌕', reviews: '✓',
  documents: '▤', comparison: '▣', reports: '▧', spreadsheet: '▥', analytics: '◫', feedback: '◈', administration: '◎' };

export function WorkspaceNavigation({ view, canReview, organization, onNavigate, busy, locale, compact }: {
  view: WorkspaceView; canReview: boolean; organization: boolean; onNavigate: (view: WorkspaceView) => void; busy: boolean;
  locale: InterfaceLocale; compact: boolean;
}) {
  const copy = interfaceCopy[locale];
  const [collapsed, setCollapsed] = useState<string[]>([]);
  return <nav className="workspaceNav" aria-label={copy.nav}>
    {groups.map(group => {
      const hidden = !compact && collapsed.includes(group.label);
      return <section key={group.label} aria-label={copy[group.label]}>
      <button type="button" className="navGroupToggle" aria-expanded={!hidden} aria-controls={'nav-group-' + group.label}
        onClick={() => setCollapsed(items => items.includes(group.label) ? items.filter(label => label !== group.label) : [...items, group.label])}>
        {copy[group.label]}<span aria-hidden="true">{hidden ? '+' : '−'}</span>
      </button>
      <div id={'nav-group-' + group.label} hidden={hidden}>
      {group.links.filter(id => (canReview || !['analytics', 'feedback'].includes(id)) && (organization || id !== 'reviews')).map(id =>
        <button key={id} type="button" disabled={busy} aria-current={view === id ? 'page' : undefined} onClick={() => onNavigate(id)}
          title={copy[id]}>
          <span className="navIcon" aria-hidden="true" data-icon={icons[id]} /><span className="navLabel">{copy[id]}</span></button>)}
      </div>
    </section>;
    })}
  </nav>;
}

