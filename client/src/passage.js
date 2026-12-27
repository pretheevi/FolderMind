// Where a search passage stands in a text, as [start, end], or null. The passage
// can differ from the text: its spacing changes, secrets are masked, and JSON and
// XML are indented and taken apart by the server.
export function findPassage(text, passage) {
  return sameText(text, passage) ?? sameLines(text, passage, bare) ?? sameLines(text, passage, jsonName);
}

// the whole passage, whatever the spacing
function sameText(text, passage) {
  const wanted = passage.replace(/\s+/g, '');
  const at = wanted ? text.replace(/\s+/g, '').indexOf(wanted) : -1;
  if (at < 0) return null;
  let seen = 0;
  let start = -1;
  for (let i = 0; i < text.length; i++) {
    if (/\s/.test(text[i])) continue;
    if (seen === at) start = i;
    seen += 1;
    if (seen === at + wanted.length) return [start, i + 1];
  }
  return null;
}

// a line without its indent, end comma and XML namespaces, which the server renames,
// and with letters such as \u00e9 written out
const bare = (line) =>
  line.replace(/ xmlns(:\w+)?="[^"]*"/g, '').replace(/(<\/?)[\w.-]+:/g, '$1').trim().replace(/,$/, '')
    .replace(/\\u([\da-f]{4})/gi, (_, code) => String.fromCharCode(parseInt(code, 16)));

// only the name of a JSON value, for when the value itself was masked or rewritten
const jsonName = (line) => bare(line).match(/^"(?:[^"\\]|\\.)*":/)?.[0] ?? '';

// the part of the text that shares the most lines with the passage; a line that
// is often in the text counts for less
function sameLines(text, passage, key) {
  const wanted = passage.split('\n').map(key).filter((line) => /[\p{L}\p{N}]/u.test(line));
  const known = new Set(wanted);
  const lines = text.split('\n');
  const shared = lines.map(key).map((line) => (known.has(line) ? line : null));
  const times = new Map();
  shared.forEach((line) => line && times.set(line, (times.get(line) ?? 0) + 1));
  const worth = shared.map((line) => (line ? 1 / times.get(line) : 0));

  const size = passage.split('\n').length;
  let sum = 0;
  let best = 0;
  let from = -1;
  for (let i = 0; i < lines.length; i++) {
    sum += worth[i] - (i >= size ? worth[i - size] : 0);
    if (sum > best + 1e-6) {
      best = sum;
      from = Math.max(0, i - size + 1);
    }
  }
  if (from < 0) return null;
  let to = Math.min(from + size, lines.length) - 1;
  const first = shared.indexOf(wanted[0], from);
  if (first >= 0 && first <= to) from = first; // not a common line just before it
  while (!worth[from]) from += 1;
  while (!worth[to]) to -= 1;
  const start = lines.slice(0, from).reduce((total, line) => total + line.length + 1, 0);
  const length = lines.slice(from, to + 1).join('\n').length;
  return [start, start + length];
}

// A request in an indented Postman collection. Its passage starts with a heading,
// "Postman: Collection > Folder > Request"; each level is indented by 4 more.
export function findRequest(text, heading) {
  const names = heading.replace(/^Postman: /, '').replace(/ \(contents\)$/, '').split(' > ').slice(1);
  let at = 0;
  let line = '';
  for (const [depth, name] of names.entries()) {
    line = `\n${' '.repeat(6 + depth * 4)}"name": ${JSON.stringify(name)}`;
    at = text.indexOf(line, at);
    if (at < 0) return null;
  }
  return names.length ? [at + 1, at + line.length] : null;
}
