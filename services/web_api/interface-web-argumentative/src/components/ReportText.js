import React from 'react';

// Only the report's structural markers are interpreted. All contents remain
// React text nodes: even decoded model output is never inserted as HTML.
const decode = (text) => {
  if (typeof document === 'undefined') return text;
  const node = document.createElement('textarea');
  node.innerHTML = text.replace(/</g, '&lt;');
  return node.value;
};

const inline = (line, keyPrefix) =>
  decode(line).split(/(\*\*[^*]+\*\*)/g).map((part, index) => {
    if (part.length > 4 && part.startsWith('**') && part.endsWith('**')) {
      return <strong key={`${keyPrefix}-${index}`}>{part.slice(2, -2)}</strong>;
    }
    return part;
  });

const cells = (line) => line.trim().replace(/^\||\|$/g, '').split('|').map(cell => cell.trim());
const separator = (line) => /^\s*\|?\s*:?-{3,}/.test(line) && cells(line).every(cell => /^:?-{3,}:?$/.test(cell));

const renderLines = (lines, start = 0, inDetails = false) => {
  const nodes = [];
  let i = start;
  while (i < lines.length) {
    const line = lines[i].trimEnd();
    const key = `report-line-${i}`;
    if (inDetails && line.trim() === '</details>') return [nodes, i + 1];
    if (line.trim() === '<details>' && /^<summary>.*<\/summary>$/.test((lines[i + 1] || '').trim())) {
      const title = lines[i + 1].trim().replace(/^<summary>|<\/summary>$/g, '');
      const [children, next] = renderLines(lines, i + 2, true);
      nodes.push(<details key={key}><summary>{inline(title, key)}</summary>{children}</details>);
      i = next;
      continue;
    }
    if (line.startsWith('<pre>')) {
      const parts = [line.slice(5)];
      while (!parts[parts.length - 1].endsWith('</pre>') && i + 1 < lines.length) parts.push(lines[++i]);
      parts[parts.length - 1] = parts[parts.length - 1].replace(/<\/pre>$/, '');
      const contents = decode(parts.join('\n')).split('\n');
      if (contents.length > 10) {
        const contests = contents.filter(item => item.includes('se contestent sur la même unité')).length;
        nodes.push(<div key={key}><p>{contests ? `${contests} concours détaillé${contests === 1 ? '' : 's'}` : `${contents.length} lignes enregistrées`} :</p><pre>{contents.slice(0, 5).join('\n')}</pre><details><summary>Voir les {contents.length - 5} lignes restantes</summary><pre>{contents.slice(5).join('\n')}</pre></details></div>);
      } else {
        nodes.push(<pre key={key}>{contents.join('\n')}</pre>);
      }
    } else if (line.trim().startsWith('|') && separator(lines[i + 1] || '')) {
      const headings = cells(line);
      i += 2;
      const rows = [];
      while (i < lines.length && lines[i].trim().startsWith('|')) rows.push(cells(lines[i++]));
      nodes.push(<table key={key}><thead><tr>{headings.map((cell, n) => <th key={n}>{inline(cell, `${key}-h${n}`)}</th>)}</tr></thead><tbody>{rows.map((row, n) => <tr key={n}>{row.map((cell, m) => <td key={m}>{inline(cell, `${key}-${n}-${m}`)}</td>)}</tr>)}</tbody></table>);
      continue;
    } else if (!line.trim()) {
      nodes.push(<div key={key} className="report-gap" />);
    } else {
      const heading = line.match(/^(#{1,6})\s+(.*)$/);
      const quote = line.match(/^>\s?(.*)$/);
      const bullet = line.match(/^\s*[-*]\s+(.*)$/);
      if (heading) {
        const Tag = heading[1].length <= 2 ? 'h3' : heading[1].length === 3 ? 'h4' : 'h5';
        nodes.push(<Tag key={key}>{inline(heading[2], key)}</Tag>);
      } else if (quote) {
        nodes.push(<blockquote key={key} className="report-quote">{inline(quote[1], key)}</blockquote>);
      } else if (bullet) {
        nodes.push(<div key={key} className="report-bullet">• {inline(bullet[1], key)}</div>);
      } else {
        nodes.push(<p key={key}>{inline(line, key)}</p>);
      }
    }
    i += 1;
  }
  return [nodes, i];
};

const ReportText = ({ text }) => (
  <div className="report-text" data-testid="report-text">
    {renderLines((text || '').split('\n'))[0]}
  </div>
);

export default ReportText;
