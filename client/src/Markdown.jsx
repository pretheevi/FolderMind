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

// A list runs until a line that is neither an item nor indented under one, so
// notes and code blocks between steps don't restart the numbering.
function readList(lines, start) {
  const [, space, marker] = lines[start].match(ITEM);
  const indent = space.length;
  const ordered = /\d/.test(marker);
  const items = [];
  let i = start;

  while (i < lines.length) {
    const match = lines[i].match(ITEM);
    if (match && match[1].length <= indent) {
      if (match[1].length < indent || /\d/.test(match[2]) !== ordered) break;
      items.push({ text: match[3], body: [] });
    } else if (!lines[i].trim()) {
      // A blank line stays in the list only if the list carries on after it.
      const next = lines.slice(i + 1).find((l) => l.trim());
      if (!next || !(next.search(/\S/) > indent || ITEM.test(next))) break;
      items.at(-1).body.push('');
    } else if (lines[i].search(/\S/) > indent) {
      items.at(-1).body.push(lines[i]);
    } else {
      break;
    }
    i++;
  }

  return { items, ordered, first: ordered ? parseInt(marker, 10) : undefined, end: i };
}

function dedent(body) {
  const indents = body.filter((l) => l.trim()).map((l) => l.search(/\S/));
  const cut = indents.length ? Math.min(...indents) : 0;
  return body.map((l) => l.slice(cut)).join('\n');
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
      const { items, ordered, first, end } = readList(lines, i);
      const Tag = ordered ? 'ol' : 'ul';
      blocks.push(
        <Tag key={key} start={first} className={`pl-5 space-y-1 ${ordered ? 'list-decimal' : 'list-disc'}`}>
          {items.map((item, n) => (
            <li key={n}>
              {inline(item.text)}
              {item.body.length > 0 && (
                <div className="mt-1">
                  <Markdown text={dedent(item.body)} />
                </div>
              )}
            </li>
          ))}
        </Tag>,
      );
      i = end;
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
