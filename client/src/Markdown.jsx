// Small Markdown renderer for chat answers: headings, nested lists, bold,
// italic, inline code and code blocks. Builds React elements, never raw HTML.

const INLINE = /(`[^`]+`|\*\*.+?\*\*|\*[^*\s](?:[^*]*[^*\s])?\*)/g;
const ITEM = /^(\s*)([*+-]|\d+\.)\s+(.*)$/;
const HEADING = /^#{1,6}\s+(.*)$/;

function inline(text) {
  return text.split(INLINE).map((part, i) => {
    if (i % 2 === 0) return part;
    if (part.startsWith('`')) {
      return (
        <code key={i} className="px-1 py-0.5 rounded bg-[var(--bg-hover)] font-mono text-[0.9em]">
          {part.slice(1, -1)}
        </code>
      );
    }
    if (part.startsWith('**')) {
      return <strong key={i} className="font-semibold">{inline(part.slice(2, -2))}</strong>;
    }
    return <em key={i}>{inline(part.slice(1, -1))}</em>;
  });
}

// Turns consecutive list lines into nested lists, based on indentation.
function renderList(items, key) {
  const { indent, ordered } = items[0];
  const rows = [];
  for (const item of items) {
    if (item.indent > indent && rows.length) rows.at(-1).children.push(item);
    else rows.push({ ...item, children: [] });
  }
  const Tag = ordered ? 'ol' : 'ul';
  return (
    <Tag key={key} className={`pl-5 space-y-1 ${ordered ? 'list-decimal' : 'list-disc'}`}>
      {rows.map((row, i) => (
        <li key={i}>
          {inline(row.text)}
          {row.children.length > 0 && <div className="mt-1">{renderList(row.children, 0)}</div>}
        </li>
      ))}
    </Tag>
  );
}

export default function Markdown({ text = '' }) {
  const lines = text.replace(/\r\n/g, '\n').split('\n');
  const blocks = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];
    const key = blocks.length;

    if (!line.trim()) {
      i++;
    } else if (line.trim().startsWith('```')) {
      const code = [];
      for (i++; i < lines.length && !lines[i].trim().startsWith('```'); i++) code.push(lines[i]);
      i++;
      blocks.push(
        <pre key={key} className="p-3 rounded-lg overflow-x-auto bg-[var(--bg-chat)] font-mono text-xs">
          {code.join('\n')}
        </pre>,
      );
    } else if (HEADING.test(line)) {
      blocks.push(<h3 key={key} className="font-semibold text-base">{inline(line.match(HEADING)[1])}</h3>);
      i++;
    } else if (ITEM.test(line)) {
      const items = [];
      for (; i < lines.length && ITEM.test(lines[i]); i++) {
        const [, space, marker, content] = lines[i].match(ITEM);
        items.push({ indent: space.length, ordered: /\d/.test(marker), text: content });
      }
      blocks.push(renderList(items, key));
    } else {
      const paragraph = [line];
      for (
        i++;
        i < lines.length && lines[i].trim() && !ITEM.test(lines[i]) &&
        !HEADING.test(lines[i]) && !lines[i].trim().startsWith('```');
        i++
      ) paragraph.push(lines[i]);
      blocks.push(<p key={key} className="whitespace-pre-wrap">{inline(paragraph.join('\n'))}</p>);
    }
  }

  return <div className="space-y-2 leading-relaxed">{blocks}</div>;
}
