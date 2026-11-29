import { Fragment, type ReactNode } from 'react';

function inline(text: string) {
  return text.split(/(`[^`\n]+`|\*\*[^*\n]+\*\*)/).map((part, index) =>
    part.startsWith('`') && part.endsWith('`') ? <code key={index}>{part.slice(1, -1)}</code>
      : part.startsWith('**') && part.endsWith('**') ? <strong key={index}>{part.slice(2, -2)}</strong>
        : <Fragment key={index}>{part}</Fragment>);
}

const listItem = /^\s*(?:([-+*])|([0-9]+)\.)\s+(.+)$/;
const separator = /^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$/;
const cells = (line: string) => line.trim().replace(/^\||\|$/g, '').split('|').map(cell => cell.trim());

export function ResearchText({ text }: { text: string }) {
  const lines = text.replace(/\r\n?/g, '\n').split('\n');
  const blocks: ReactNode[] = [];
  let index = 0;
  while (index < lines.length) {
    const start = index;
    const line = lines[index++];
    if (!line.trim()) continue;
    if (/^\s*```[\w+-]*\s*$/.test(line)) {
      const code = [];
      while (index < lines.length && !/^\s*```\s*$/.test(lines[index])) code.push(lines[index++]);
      if (index < lines.length) index++;
      blocks.push(<pre key={start}><code>{code.join('\n')}</code></pre>);
    } else if (line.includes('|') && separator.test(lines[index] ?? '')) {
      const headers = cells(line);
      const rows = [];
      index++;
      while (index < lines.length && lines[index].includes('|') && lines[index].trim()) rows.push(cells(lines[index++]));
      blocks.push(<div className="research-table" tabIndex={0} role="region" aria-label="Answer table" key={start}>
        <table><thead><tr>{headers.map((cell, i) => <th scope="col" key={i}>{inline(cell)}</th>)}</tr></thead>
          <tbody>{rows.map((row, i) => <tr key={i}>{headers.map((_, j) => <td key={j}>{inline(row[j] ?? '')}</td>)}</tr>)}</tbody>
        </table></div>);
    } else if (listItem.test(line)) {
      const first = line.match(listItem)!;
      const List = first[2] ? 'ol' : 'ul';
      const entries = [first[3]];
      let next = lines[index]?.match(listItem);
      while (next && Boolean(next[2]) === Boolean(first[2])) {
        entries.push(next[3]);
        next = lines[++index]?.match(listItem);
      }
      blocks.push(<List key={start}>{entries.map((entry, i) => <li key={i}>{inline(entry)}</li>)}</List>);
    } else if (/^#{1,6} /.test(line)) {
      blocks.push(<h3 key={start}>{inline(line.replace(/^#{1,6} /, ''))}</h3>);
    } else {
      blocks.push(<p key={start}>{inline(line)}</p>);
    }
  }
  return <div className="research-text">{blocks}</div>;
}
