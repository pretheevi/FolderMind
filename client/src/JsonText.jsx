import { memo } from 'react';

// a name is a string with ":" after it; spaces, commas and ":" keep the text colour
const PARTS = /("[^"\\]*(?:\\.[^"\\]*)*")(?=\s*:)|("[^"\\]*(?:\\.[^"\\]*)*")|(-?\d[\d.eE+-]*)|(true|false|null)|([{}])|([[\]])/g;
const KINDS = ['name', 'string', 'number', 'word', 'brace', 'bracket'];
const LONGEST = 1_000_000;

// The part of a JSON text from `start` to `end`, in colour. It is read from the
// beginning, because a search mark can start or end inside a string.
function JsonText({ text, start, end }) {
  if (text.length > LONGEST) {
    return (
      <>
        {start === 0 && <span className="block mb-3 select-none text-[var(--text-3)]">This file is too large to show in colour.</span>}
        {text.slice(start, end)}
      </>
    );
  }
  const shown = [];
  let at = start;
  for (const part of text.matchAll(PARTS)) {
    const from = Math.max(part.index, start);
    const to = Math.min(part.index + part[0].length, end);
    if (from >= end) break;
    if (to <= start) continue;
    if (from > at) shown.push(text.slice(at, from));
    const kind = KINDS[part.slice(1).findIndex((group) => group !== undefined)];
    shown.push(<span key={from} className={`json-${kind}`}>{text.slice(from, to)}</span>);
    at = to;
  }
  if (at < end) shown.push(text.slice(at, end));
  return shown;
}

export default memo(JsonText);
