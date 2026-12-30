import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { X } from 'lucide-react';
import { api, pictureUrl } from './api';
import { drag } from './drag';
import Icon from './Icon';
import { locate } from './locate';
import { useSaved } from './saved';
import { FileIcon } from './ui';

const LIMIT = 5; // matches per request
const NARROWEST = 280;

// The score is how closely a passage fits the question, from 0 to 1. A high one does
// not mean that the answer is in it: 82 of 100 trick questions scored high too. It is
// missing when the server could not use its reranking model. A low score does not
// mean a wrong passage: right ones score low when the question uses other words.
function strength(score) {
  if (score === null) return null;
  if (score >= 0.5) return { label: 'Closely related', color: 'var(--good)' };
  if (score >= 0.02) return { label: 'Possible match', color: 'var(--maybe)' };
  return { label: 'Not sure, check it', color: 'var(--text-3)' };
}

const FILE_LINE = /^File: [^\n]*\n\n/; // the server starts every passage with it
const plain = (text) => text.replace(/\*\*|__/g, '');

// without the file name and headings, which the result shows above the text
function body(text) {
  const rest = text.replace(FILE_LINE, '');
  return plain(rest.replace(/^(#{1,6} [^\n]*\n+)+/, '').trim() || rest);
}

function place({ sheet, row, page, time, heading }) {
  if (sheet) return `${sheet}${row ? `, row ${row}` : ''}`;
  if (page) return `Page ${page}`;
  if (time) return `At ${time}`;
  return heading ? plain(heading) : '';
}

// Each match, with the text just before and after it
function group(chunks) {
  return chunks.flatMap((match, at) => {
    if (!match.is_match) return [];
    const near = (list) => list.filter((c) => c.neighbour_of === match.chunk_id).map((c) => body(c.text));
    return [{ ...match, before: near(chunks.slice(0, at)), after: near(chunks.slice(at + 1)) }];
  });
}

// With `onPick`, one click picks a result and only a double click opens it
const clicks = (result, onOpen, onPick) => (e) => (!onPick || e.detail === 2 ? onOpen(result) : onPick(result));

function Result({ result, onOpen, onPick }) {
  const [more, setMore] = useState(false);
  const match = strength(result.score);
  const text = body(result.text);
  const long = text.length > 280 || text.split('\n').length > 6 || result.before.length > 0 || result.after.length > 0;

  return (
    <li className="result p-2">
      <button
        type="button"
        title={`Open ${result.folder_path}/${result.file_name}`.replace('//', '/')}
        onClick={clicks(result, onOpen, onPick)}
        className="w-full flex items-start gap-2 text-left cursor-pointer hover:underline"
      >
        <FileIcon name={result.file_name} />
        <span className="min-w-0">
          <span className="block text-xs font-bold break-words">{result.file_name}</span>
          <span className="block text-xs text-[var(--text-2)] break-words">{place(result.location)}</span>
        </span>
      </button>
      <div className="mt-1.5 text-xs leading-relaxed whitespace-pre-wrap break-words">
        {more && result.before.map((t, i) => <p key={i} className="m-0 mb-2 text-[var(--text-2)]">{t}</p>)}
        <p className={`m-0 ${more ? '' : 'line-clamp-6'}`}>{text}</p>
        {more && result.after.map((t, i) => <p key={i} className="m-0 mt-2 text-[var(--text-2)]">{t}</p>)}
      </div>
      <div className="mt-1.5 flex items-center gap-2 text-[11px]">
        {match && (
          <span className="flex items-center gap-1.5">
            <span aria-hidden="true" className="dot size-2 border border-[var(--text)]" style={{ background: match.color }} />
            {match.label}
          </span>
        )}
        {long && (
          <button type="button" aria-expanded={more} onClick={() => setMore(!more)} className="ml-auto underline cursor-pointer">
            {more ? 'Show less' : 'Show more'}
          </button>
        )}
      </div>
    </li>
  );
}

// Pictures that look like the question. They have no text to show, so only a small
// version and the name.
function Pictures({ pictures, onOpen, onPick }) {
  return (
    <section aria-label="Pictures" className="result p-2">
      <h3 className="m-0 mb-1.5 text-xs font-bold">Pictures that look like this</h3>
      <ul className="m-0 p-0 list-none grid grid-cols-[repeat(auto-fill,minmax(110px,1fr))] gap-2">
        {pictures.map((p) => (
          <li key={p.picture_id} className="min-w-0">
            <button
              type="button"
              title={`Open ${p.folder_path}/${p.file_name}`.replace('//', '/')}
              onClick={clicks({ ...p, text: '' }, onOpen, onPick)}
              className="w-full text-left cursor-pointer hover:underline"
            >
              <img src={pictureUrl(p)} alt="" loading="lazy" className="block w-full h-20 object-contain bg-[var(--surface-2)] border border-[var(--border)]" />
              <span className="block mt-1 text-[11px] truncate">{p.file_name}</span>
              {place(p.location) && <span className="block text-[11px] text-[var(--text-2)] line-clamp-2 break-words">{place(p.location)}</span>}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

const EMPTY = { asked: null, pictures: [], results: [], seen: [], more: false, error: '' };

// Finds passages in every file. `onOpen(file, path, target)` shows one on the left:
// `target` is its location and its text.
// The File Map also gives `onPick`, `onFound(fileIds)`, `savedAs` for its own width, and
// `children` to show above the results. Without `onClose` it cannot be closed.
export default function SearchWindow({ open, onOpen, onClose, onPick, onFound, savedAs = 'rag.searchWidth', children }) {
  const [question, setQuestion] = useState('');
  const [folder, setFolder] = useState('');
  const [found, setFound] = useState(EMPTY); // `asked` is the search these results answer
  const [busy, setBusy] = useState(false);
  const [width, setWidth] = useSaved(savedAs, 384, Number.isFinite);
  const panel = useRef(null);
  const input = useRef(null);
  const list = useRef(null);
  const request = useRef(null);
  const opening = useRef(0);

  useEffect(() => {
    if (open) input.current.focus();
  }, [open]);
  useEffect(() => () => request.current?.abort(), []);
  useEffect(() => {
    onFound?.([...new Set([...found.pictures, ...found.results].map((r) => r.file_id))]);
  }, [found.pictures, found.results, onFound]);

  useLayoutEffect(() => {
    const box = input.current;
    box.style.height = 'auto';
    if (open) box.style.height = `${box.scrollHeight + 2}px`; // and its border
  }, [open, question, width]);

  // `previous` holds the results so far when asking for more of them
  const run = async (asked, previous = EMPTY) => {
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    setBusy(true);
    setFound({ ...previous, asked, error: '' });
    try {
      const data = await api('/search', {
        method: 'POST',
        signal: controller.signal,
        body: { ...asked, limit: LIMIT, exclude_chunk_ids: previous.seen },
      });
      setFound({
        asked,
        pictures: [...previous.pictures, ...data.pictures], // only the first request has any
        results: [...previous.results, ...group(data.chunks)],
        seen: [...previous.seen, ...data.returned_chunk_ids],
        more: data.more_candidates_available && data.result_count > 0,
        error: '',
      });
    } catch (err) {
      if (err.name === 'AbortError') return; // a newer search took over
      setFound({ ...previous, asked, error: err.message.replace(/^POST \S+ failed \(\d+\): /, '') });
    }
    setBusy(false);
  };

  const submit = (e) => {
    e.preventDefault();
    if (!question.trim()) return;
    list.current.scrollTop = 0;
    run({ question: question.trim(), folder_path: folder.trim() });
  };

  const clear = () => {
    request.current?.abort();
    opening.current += 1; // a file still being looked up is not opened
    setBusy(false);
    setFound(EMPTY);
    setQuestion('');
    setFolder('');
    input.current.focus();
  };

  // drag the left edge; the preview beside it keeps at least 240 pixels
  const resize = (e) => {
    const start = panel.current.offsetWidth;
    const beside = getComputedStyle(panel.current).position !== 'absolute';
    const widest = beside
      ? start + panel.current.previousElementSibling.offsetWidth - 240
      : panel.current.parentElement.offsetWidth * 0.9;
    drag(e, (moved) => setWidth(Math.max(NARROWEST, Math.min(start - moved, widest))));
  };

  const show = async (result) => {
    const turn = ++opening.current;
    const { file, path } = await locate(result);
    if (turn === opening.current) onOpen(file, path, { ...result.location, text: result.text.replace(FILE_LINE, '') }); // only the last click
  };

  const { asked, pictures, results, more, error } = found;
  const unsure = results.length > 0 && results.every((r) => r.score !== null && r.score < 0.02);
  const count = [[pictures.length, 'picture'], [results.length, 'passage']]
    .filter(([n]) => n)
    .map(([n, name]) => `${n} ${name}${n > 1 ? 's' : ''}`)
    .join(' and ');
  const note = busy
    ? 'Searching…'
    : error || (asked && (!count ? 'Nothing found.' : unsure ? 'Not sure these passages answer it. They are the closest.' : `${count}, best first`));

  return (
    <section
      ref={panel}
      aria-label="Search"
      style={{ width, minWidth: NARROWEST }}
      className={`window max-w-[90cqw] min-h-0 flex-col @4xl:relative @max-4xl:absolute @max-4xl:inset-y-2 @max-4xl:right-2 @max-4xl:z-40 @4xl:ml-2 ${open ? 'flex' : 'hidden'}`}
    >
      <div
        role="separator"
        aria-orientation="vertical"
        aria-label="Resize search"
        onPointerDown={resize}
        className="absolute inset-y-0 -left-2 w-2 cursor-col-resize touch-none hover:bg-[var(--pink)]"
      />
      <div className="titlebar">
        <Icon name="search" />
        <h2 className="m-0 mr-auto text-sm font-medium">Search</h2>
        <button type="button" title="Clear the question and results" aria-label="Clear search" onClick={clear} className="btn icon-btn size-5 grid place-items-center text-[var(--text)] cursor-pointer">
          <Icon name="refresh" size={14} />
        </button>
        {onClose && (
          <button type="button" title="Close" aria-label="Close search" onClick={onClose} className="btn icon-btn size-5 grid place-items-center text-[var(--text)] cursor-pointer">
            <X size={12} />
          </button>
        )}
      </div>

      {children}

      <div ref={list} aria-busy={busy} className="sunken flex-1 min-h-0 mx-1 overflow-y-auto">
        {!asked && (
          <p className="m-0 p-6 text-center text-xs leading-relaxed text-[var(--text-2)]">
            Search looks inside your files and shows the passages and pictures that best match your question. {onPick ? 'Click one to find it on the map, double-click to open it.' : 'Click one to open it there.'}
          </p>
        )}
        {pictures.length > 0 && <Pictures pictures={pictures} onOpen={show} onPick={onPick} />}
        <ol className="m-0 p-0 list-none">
          {results.map((r) => <Result key={r.chunk_id} result={r} onOpen={show} onPick={onPick} />)}
        </ol>
        {more && (
          <button type="button" disabled={busy} onClick={() => run(asked, found)} className="btn m-2 px-3 py-1 text-sm cursor-pointer disabled:opacity-40">
            More results
          </button>
        )}
      </div>

      <p role="status" className={`status m-1 px-2 py-0.5 min-h-5 text-[11px] ${error && !busy ? 'text-[var(--danger)]' : 'text-[var(--text-2)]'}`}>
        {note}
      </p>

      <form onSubmit={submit} className="shrink-0 p-1 pt-0 grid grid-cols-[1fr_auto] gap-1">
        {/* grows with the question up to 15 lines, then scrolls */}
        <textarea
          ref={input}
          rows={1}
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) submit(e);
          }}
          placeholder="Ask a question"
          title="Enter searches, Shift+Enter starts a new line"
          aria-label="Question"
          className="sunken col-span-2 max-h-[min(314px,50cqh)] px-2 py-1.5 text-[13px] leading-5 resize-none placeholder:text-[var(--text-3)]"
        />
        <input
          value={folder}
          onChange={(e) => setFolder(e.target.value)}
          placeholder="All folders, or a path such as /Work"
          title="To get a path, right-click a folder and choose Copy path"
          aria-label="Folder to search in"
          className="sunken h-7 min-w-0 px-2 text-xs placeholder:text-[var(--text-3)]"
        />
        <button type="submit" disabled={!question.trim()} className="btn px-3 text-sm cursor-pointer disabled:opacity-40 disabled:cursor-default">
          Search
        </button>
      </form>
    </section>
  );
}
