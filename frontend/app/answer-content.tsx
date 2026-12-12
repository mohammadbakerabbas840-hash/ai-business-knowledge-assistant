import { useId, type ReactNode } from 'react';
import { useFeatureCopy } from './interface-language';

type Block = { type: 'paragraph' | 'heading' | 'code' | 'ordered' | 'unordered' | 'table'; lines: string[] };

const fence = /^\s*```(?:[\w+-]+)?\s*$/;
const heading = /^#{1,6}\s+(.+)$/;
const ordered = /^\s*\d+[.)]\s+(.+)$/;
const unordered = /^\s*[-*+]\s+(.+)$/;
const cells = (line: string) => line.trim().replace(/^\||\|$/g, '').split('|').map(cell => cell.trim());

function blocks(text: string): Block[] {
  const input = text.replace(/\r\n/g, '\n').split('\n');
  const result: Block[] = [];
  let code: Block | undefined;
  for (let index = 0; index < input.length; index++) {
    const line = input[index];
    if (fence.test(line)) {
      if (!code) { code = { type: 'code', lines: [] }; result.push(code); }
      else code = undefined;
    } else if (code) code.lines.push(line);
    else if (line.includes('|') && input[index + 1]?.includes('|') && cells(input[index + 1]).every(cell => /^:?-{3,}:?$/.test(cell))) {
      const table: Block = { type: 'table', lines: [line] };
      index++;
      while (input[index + 1]?.trim() && input[index + 1].includes('|')) table.lines.push(input[++index]);
      result.push(table);
    } else if (line.trim()) {
      const title = heading.exec(line);
      const numbered = ordered.exec(line);
      const bullet = unordered.exec(line);
      const type = title ? 'heading' : numbered ? 'ordered' : bullet ? 'unordered' : 'paragraph';
      const value = title?.[1] ?? numbered?.[1] ?? bullet?.[1] ?? line;
      const previous = result.at(-1);
      if (type !== 'heading' && input[index - 1]?.trim() && previous?.type === type) previous.lines.push(value);
      else result.push({ type, lines: [value] });
    }
  }
  return result;
}

export function AnswerContent({ text, citations, onCitation, outline = false }: {
  text: string; citations: number[]; onCitation: (id: number) => void; outline?: boolean;
}) {
  const { t, number } = useFeatureCopy();
  const sectionId = useId();
  function inline(text: string) {
    return text.split(/(\*\*[^*\n]+\*\*|`[^`\n]+`|\[\d+\])/g).map((part, index): ReactNode => {
      if (part.startsWith('**') && part.endsWith('**') && part.length > 4) return <strong key={index}>{part.slice(2, -2)}</strong>;
      if (part.startsWith('`') && part.endsWith('`') && part.length > 2) return <code key={index}>{part.slice(1, -1)}</code>;
      if (/^\[\d+\]$/.test(part) && citations.includes(Number(part.slice(1, -1)))) {
        const id = Number(part.slice(1, -1));
        return <button key={index} className="inlineCitation" type="button" onClick={() => onCitation(id)}
          aria-label={t('Open cited passage') + ' ' + number.format(id)}>[{number.format(id)}]</button>;
      }
      return part;
    });
  }
  const sections = blocks(text);
  const headings = sections.flatMap(({ type, lines }, index) => type === 'heading' ? [{ label: lines[0], index }] : []);
  const previewLength = !outline && text.length > 2400 && sections.length >= 6 ? 4 : sections.length;
  function renderBlock({ type, lines }: Block, index: number) {
    if (type === 'heading') return <h3 key={index} id={sectionId + '-' + index} tabIndex={outline ? -1 : undefined} dir="auto">{inline(lines[0])}</h3>;
    if (type === 'code') return <pre key={index} dir="ltr" tabIndex={0}><code>{lines.join('\n').split(/("[^"\n]*"|'[^'\n]*'|\b(?:const|let|return|import|SELECT|FROM|WHERE|def|class|if|else|for|true|false|null)\b|\b\d+(?:\.\d+)?\b)/g)
      .map((part, token) => token % 2 ? <span key={token}>{part}</span> : part)}</code></pre>;
    if (type === 'ordered' || type === 'unordered') {
      const Tag = type === 'ordered' ? 'ol' : 'ul';
      return <Tag key={index}>{lines.map((line, row) => <li key={row} dir="auto">{inline(line)}</li>)}</Tag>;
    }
    if (type === 'table') {
      const headers = cells(lines[0]);
      return <div className="answerTable" key={index} tabIndex={0} role="region" aria-label={t('Answer table')}><table>
        <thead><tr>{headers.map((title, column) => <th key={column} scope="col" dir="auto">{inline(title)}</th>)}</tr></thead>
        <tbody>{lines.slice(1).map((line, row) => {
          const values = cells(line);
          return <tr key={row}>{headers.map((_, column) => <td key={column} dir="auto">{inline(values[column] ?? '')}</td>)}</tr>;
        })}</tbody>
      </table></div>;
    }
    return <p key={index} dir="auto">{inline(lines.join('\n'))}</p>;
  }
  return <div className="answerContent">
    {outline && headings.length > 1 && <nav className="reportOutline" aria-label={t('Report outline')}><ul>
      {headings.map(item => <li key={item.index}><button type="button" dir="auto" onClick={() => {
        document.getElementById(sectionId + '-' + item.index)?.focus();
      }}>{item.label}</button></li>)}
    </ul></nav>}
    {sections.slice(0, previewLength).map(renderBlock)}
    {previewLength < sections.length && <details><summary>{t('Read full response')}</summary>
      {sections.slice(previewLength).map((section, index) => renderBlock(section, previewLength + index))}
    </details>}
  </div>;
}
