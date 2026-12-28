import { listingOf } from './useFiles';

// Comments and instructions are skipped; the rest is a tag, CDATA or text
const PIECES = /<!--[\s\S]*?-->|<\?[\s\S]*?\?>|<!\[CDATA\[[\s\S]*?\]\]>|<(?:"[^"]*"|'[^']*'|[^'">])*>|[^<]+/g;
const VALUES = /([\w:.-]+)\s*=\s*(?:"([^"]*)"|'([^']*)')/g;
const NAMED = { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'" };

const decode = (text) =>
  text.replace(/&(?:#x([\da-f]{1,6})|#(\d{1,7})|(amp|lt|gt|quot|apos));/gi, (all, hex, number, name) => {
    if (name) return NAMED[name.toLowerCase()];
    const code = hex ? parseInt(hex, 16) : Number(number);
    return code <= 0x10ffff ? String.fromCodePoint(code) : all;
  });

// Everything that could be a link: attribute values and the text of elements, whole
// and word by word, as { start, end, value }. Namespaces look like links, but are names.
export function findCandidates(text) {
  const found = [];
  const add = (from, raw) => {
    const start = from + raw.length - raw.trimStart().length;
    const whole = raw.trim();
    if (!whole) return;
    // CDATA often holds HTML, so its brackets and quotes end a word too
    const words = [...whole.matchAll(/[^\s<>"']+/g)].map((word) => {
      const bare = word[0].replace(/[),.;]+$/, '');
      return { start: start + word.index, end: start + word.index + bare.length, value: decode(bare) };
    });
    found.push({ start, end: start + whole.length, value: decode(whole), words });
  };
  for (const piece of text.matchAll(PIECES)) {
    const [part] = piece;
    if (part.startsWith('<![CDATA[')) add(piece.index + 9, part.slice(9, -3));
    else if (part.startsWith('<!') || part.startsWith('<?')) continue;
    else if (!part.startsWith('<')) add(piece.index, part);
    else {
      for (const attribute of part.matchAll(VALUES)) {
        if (/^xmlns(:|$)/.test(attribute[1])) continue;
        const value = attribute[2] ?? attribute[3];
        add(piece.index + attribute.index + attribute[0].length - value.length - 1, value);
      }
    }
  }
  return found;
}

// The address of a web link, or null. Nothing else, such as "javascript:", becomes a link.
export function webAddress(value) {
  return /^https?:\/\/[^\s/]/i.test(value) && URL.canParse(value) ? value : null;
}

// The uploaded file that a value such as "images/moon.png" names, seen from the folder
// `path`, or null. Each folder it looks in is added to `visited`: one that has not
// been loaded yet can still turn out to hold the file.
export function linkedFile(listings, path, value, visited) {
  let name = value.replace(/[?#].*$/s, '');
  if (!name || /^([a-z][a-z\d+.-]*:|[\\/])/i.test(name)) return null;
  try {
    name = decodeURIComponent(name);
  } catch {
    // a "%" that is part of the name
  }
  const parts = name.split('/');
  const last = parts.pop();
  const folders = [...path];
  for (const part of parts) {
    if (part === '.' || part === '') continue;
    if (part === '..') {
      if (!folders.pop()) return null;
      continue;
    }
    visited.add(folders.at(-1)?.id ?? null);
    const next = listingOf(listings, folders.at(-1)?.id)?.folders.find((f) => f.name === part);
    if (!next) return null;
    folders.push(next);
  }
  visited.add(folders.at(-1)?.id ?? null);
  const file = listingOf(listings, folders.at(-1)?.id)?.files.find((f) => f.display_name === last);
  return file ? { file, path: folders } : null;
}

// The links in a text, in order, and the folders that were looked in
export function resolveLinks(candidates, listings, path, ownId) {
  const visited = new Set();
  const known = new Map(); // the same value is often repeated
  const resolve = ({ start, end, value }) => {
    if (!known.has(value)) {
      const web = webAddress(value);
      const local = web ? null : linkedFile(listings, path, value, visited);
      known.set(value, web ? { web } : local && local.file.id !== ownId ? { local } : null);
    }
    const link = known.get(value);
    return link && { start, end, ...link };
  };
  const links = candidates.flatMap((candidate) => {
    const whole = resolve(candidate);
    return whole ? [whole] : candidate.words.map(resolve).filter(Boolean);
  });
  return { links, visited: [...visited] };
}
