// JSON on indented lines. Only the spacing changes: reading and rewriting the
// values would round long numbers and drop repeated names.
export function indentJson(text) {
  let depth = 0;
  const line = () => `\n${'  '.repeat(depth)}`;
  const parts = text.match(/"[^"\\]*(?:\\.[^"\\]*)*"|[{}[\],:]|[^\s{}[\],:"]+/g) ?? [];
  return parts
    .map((part, i) => {
      if (part === '{' || part === '[') {
        depth += 1;
        return /[}\]]/.test(parts[i + 1]?.[0]) ? part : part + line();
      }
      if (part === '}' || part === ']') {
        depth -= 1;
        return /^[{[]$/.test(parts[i - 1]) ? part : line() + part;
      }
      if (part === ',') return part + line();
      return part === ':' ? ': ' : part;
    })
    .join('');
}

// XML with each element on its own line. Elements that hold text stay as they
// are, because spaces are part of the text there.
export function indentXml(text) {
  const doc = new DOMParser().parseFromString(text, 'application/xml');
  if (doc.querySelector('parsererror')) return text;
  const indent = (element, depth) => {
    const nodes = [...element.childNodes];
    const isText = (node) => node.nodeType === Node.TEXT_NODE || node.nodeType === Node.CDATA_SECTION_NODE;
    if (!element.children.length || element.getAttribute('xml:space') === 'preserve') return;
    if (nodes.some((node) => isText(node) && node.data.trim())) return;
    nodes.filter(isText).forEach((node) => node.remove());
    for (const node of [...element.childNodes]) {
      node.before(`\n${'  '.repeat(depth + 1)}`);
      if (node.nodeType === Node.ELEMENT_NODE) indent(node, depth + 1);
    }
    element.append(`\n${'  '.repeat(depth)}`);
  };
  indent(doc.documentElement, 0);
  const write = new XMLSerializer();
  const first = text.match(/^\s*<\?xml[^>]*\?>/)?.[0].trim();
  const rest = [...doc.childNodes].map((node) => write.serializeToString(node));
  return [...(first ? [first] : []), ...rest].join('\n');
}

// The rows of a CSV file. A value in quotes may hold commas, lines and "" for ".
export function readCsv(text) {
  const rows = [];
  let row = [];
  const cell = /(?:"([^"]*(?:""[^"]*)*)"|([^,\r\n]*))(,|\r\n|\r|\n|$)/y;
  while (cell.lastIndex < text.length || row.length) {
    const found = cell.exec(text);
    if (!found) throw new Error('This file is not valid CSV.');
    row.push(found[1] === undefined ? found[2] : found[1].replaceAll('""', '"'));
    if (found[3] === ',') continue;
    if (row.length > 1 || row[0] || found[1] !== undefined) rows.push(row); // not a blank line
    row = [];
    if (!found[3]) break;
  }
  return rows;
}
