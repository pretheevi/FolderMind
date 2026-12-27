import { lazy, Suspense, useCallback, useState } from 'react';
import { X } from 'lucide-react';
import CsvPreview from './CsvPreview';
import Explorer from './Explorer';
import { indentJson, indentXml } from './format';
import HtmlPreview from './HtmlPreview';
import JsonText from './JsonText';
import OriginalPreview from './OriginalPreview';
import PdfPreview from './PdfPreview';
import SearchWindow from './SearchWindow';
import SheetPreview from './SheetPreview';
import TextPreview from './TextPreview';
import PixelIcon from './PixelIcon';
import { useTheme } from './theme';
import { FileIcon } from './ui';
import heart from './icons/heart.png';
import workspace from './icons/workspace.png';

// loaded on first use
const MarkdownPreview = lazy(() => import('./MarkdownPreview'));
const WordPreview = lazy(() => import('./WordPreview'));

const note = (text) => <p className="m-0 p-8 text-center text-xs text-[var(--text-3)]">{text}</p>;

// the cleaned rows exist only once indexing has finished
function Cleaned({ file }) {
  if (file.index_status === 'indexing') return note('The cleaned rows appear when indexing finishes.');
  if (file.index_status === 'failed') return note('Indexing failed, so there are no cleaned rows.');
  return <SheetPreview file={file} />;
}

const source = { id: 'source', label: 'Source', title: 'The file as it was written', show: (file) => <TextPreview file={file} /> };

// The ways to look at each kind of file. The first one opens by default, and can
// go to the `target` of a search result: a sheet and row, a page, a
// heading, or else its text.
const VIEWS = {
  xlsx: [
    { id: 'original', label: 'Original', title: 'Your file as you uploaded it', show: (file, target) => <OriginalPreview file={file} target={target} /> },
    { id: 'cleaned', label: 'Cleaned', title: 'The rows that search and the AI use', show: (file) => <Cleaned file={file} /> },
  ],
  md: [
    { id: 'formatted', label: 'Preview', title: 'The formatted page', show: (file, target) => <MarkdownPreview file={file} target={target} /> },
    { id: 'source', label: 'Source', title: 'The Markdown as it was written', show: (file) => <MarkdownPreview file={file} source /> },
  ],
  pdf: [{ id: 'original', show: (file, target) => <PdfPreview file={file} target={target} /> }],
  docx: [{ id: 'original', show: (file, target) => <WordPreview file={file} target={target} /> }],
  txt: [{ id: 'original', show: (file, target) => <TextPreview file={file} target={target} /> }],
  csv: [
    { id: 'table', label: 'Table', title: 'The rows as a table', show: (file, target) => <CsvPreview file={file} target={target} /> },
    source,
  ],
  json: [
    { id: 'indented', label: 'Preview', title: 'On indented lines', show: (file, target) => <TextPreview file={file} target={target} format={indentJson} Text={JsonText} /> },
    { ...source, show: (file) => <TextPreview file={file} Text={JsonText} /> },
  ],
  xml: [
    { id: 'indented', label: 'Preview', title: 'On indented lines', show: (file, target) => <TextPreview file={file} target={target} format={indentXml} /> },
    source,
  ],
  html: [
    { id: 'page', label: 'Preview', title: 'The page, without scripts or anything from other sites', show: (file, target) => <HtmlPreview file={file} target={target} /> },
    source,
  ],
};

function Preview({ file, target }) {
  const views = VIEWS[file.display_name.split('.').pop().toLowerCase()];
  const [chosen, setChosen] = useState(null);
  const [seen, setSeen] = useState(() => new Set()); // load a view only when asked for
  const [reached, setReached] = useState(target);
  if (target !== reached) {
    setReached(target);
    setChosen(null); // the first view is the one that can go there
  }
  if (!views) return note('No preview yet for this kind of file.');
  const view = views.some((v) => v.id === chosen) ? chosen : views[0].id;

  return (
    <div className="h-full min-h-0 flex flex-col">
      {views.length > 1 && (
        <div className="shrink-0 flex gap-1 px-1 py-1 bg-[var(--surface-2)] border-b border-[var(--border)]">
          {views.map((v) => (
            <button
              key={v.id}
              type="button"
              title={v.title}
              aria-pressed={view === v.id}
              onClick={() => {
                setChosen(v.id);
                setSeen((all) => new Set(all).add(view).add(v.id));
              }}
              className={`btn px-3 py-0.5 text-sm cursor-pointer ${view === v.id ? 'pressed' : ''}`}
            >
              {v.label}
            </button>
          ))}
        </div>
      )}
      {views.filter((v) => v.id === view || seen.has(v.id)).map((v) => (
        <div key={v.id} className={view === v.id ? 'flex-1 min-h-0' : 'hidden'}>
          <Suspense fallback={note('Loading…')}>{v.show(file, target)}</Suspense>
        </div>
      ))}
    </div>
  );
}

export default function App() {
  // one tab may be temporary (italic): the next single click replaces it
  const [{ tabs, activeId }, setView] = useState({ tabs: [], activeId: null });
  const [width, setWidth] = useState(260);
  const [theme, toggleTheme] = useTheme();

  const [searching, setSearching] = useState(() => window.innerWidth >= 1024);

  const open = (file, path, pinned, target) =>
    setView(({ tabs }) => {
      const tab = { file, path, pinned, target };
      const at = tabs.findIndex((t) => t.file.id === file.id);
      let next;
      if (at >= 0) next = tabs.map((t, i) => (i === at ? { ...t, pinned: t.pinned || pinned, target: target ?? t.target } : t));
      else {
        const temporary = tabs.findIndex((t) => !t.pinned);
        next = temporary >= 0 && !pinned ? tabs.map((t, i) => (i === temporary ? tab : t)) : [...tabs, tab];
      }
      return { tabs: next, activeId: file.id };
    });

  const close = (id) =>
    setView(({ tabs, activeId }) => {
      const at = tabs.findIndex((t) => t.file.id === id);
      const next = tabs.filter((t) => t.file.id !== id);
      return { tabs: next, activeId: activeId === id ? (next[at] ?? next[at - 1])?.file.id ?? null : activeId };
    });

  const pin = (id) =>
    setView((v) => ({ ...v, tabs: v.tabs.map((t) => (t.file.id === id ? { ...t, pinned: true } : t)) }));

  // the explorer reports renames, moves and deletes
  const onChange = useCallback((change) => {
    setView((view) => {
      const { tabs, activeId } = view;
      if (change.type === 'delete') {
        const next = tabs.filter((t) => t.file.id !== change.id && !t.path.some((p) => p.id === change.id));
        if (next.length === tabs.length) return view;
        return { tabs: next, activeId: next.some((t) => t.file.id === activeId) ? activeId : next.at(-1)?.file.id ?? null };
      }
      if (change.type === 'move') {
        return { activeId, tabs: tabs.map((t) => (t.file.id === change.id ? { ...t, path: change.path } : t)) };
      }
      const { file } = change;
      const stale = tabs.some(
        (t) => t.file.id === file.id &&
          (t.file.display_name !== file.display_name || t.file.index_status !== file.index_status),
      );
      return stale ? { activeId, tabs: tabs.map((t) => (t.file.id === file.id ? { ...t, file } : t)) } : view;
    });
  }, []);

  const resize = (e) => {
    e.preventDefault();
    e.currentTarget.setPointerCapture(e.pointerId); // else a preview's frame would take the pointer
    const move = (event) => setWidth(Math.max(180, Math.min(event.clientX - 8, window.innerWidth - 240)));
    const stop = () => {
      window.removeEventListener('pointermove', move);
      window.removeEventListener('pointerup', stop);
    };
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', stop);
  };

  const active = tabs.find((t) => t.file.id === activeId)?.file;

  return (
    <div className="desktop h-dvh flex flex-col">
      <header className="menubar h-9 shrink-0 px-3 flex items-center gap-2">
        <PixelIcon icon={heart} size={20} />
        <h1 className="m-0 text-lg font-medium">FolderMind</h1>
        <button
          type="button"
          aria-pressed={searching}
          onClick={() => setSearching(!searching)}
          className={`btn ml-auto h-7 px-2 flex items-center gap-2 text-sm cursor-pointer ${searching ? 'pressed' : ''}`}
        >
          <PixelIcon icon="search" />
          Search
        </button>
        <button type="button" onClick={toggleTheme} className="btn h-7 px-2 flex items-center gap-2 text-sm cursor-pointer">
          <PixelIcon icon={theme === 'dark' ? 'sun' : 'moon'} />
          {theme === 'dark' ? 'Light mode' : 'Dark mode'}
        </button>
      </header>

      <div className="relative flex-1 min-h-0 flex p-2">
        <aside style={{ width }} className="shrink-0 min-h-0 max-w-[60vw]">
          <Explorer activeId={activeId} onOpen={open} onChange={onChange} />
        </aside>
        <div
          role="separator"
          aria-orientation="vertical"
          aria-label="Resize explorer"
          onPointerDown={resize}
          className="w-2 shrink-0 cursor-col-resize hover:bg-[var(--pink)]"
        />

        <main className="window flex-1 min-w-0 lg:min-w-60 min-h-0 flex flex-col">
          <div className="titlebar pink">
            {active ? <FileIcon name={active.display_name} size={18} /> : <PixelIcon icon={workspace} size={18} />}
            <h2 className="m-0 truncate text-sm font-medium">Preview</h2>
            {active && <span className="truncate text-xs">{active.display_name}</span>}
          </div>
          <div role="tablist" aria-label="Open files" className="h-9 shrink-0 pt-1 px-1 flex overflow-x-auto overflow-y-hidden">
            {tabs.map(({ file, pinned }) => (
              <div
                key={file.id}
                onAuxClick={(e) => e.button === 1 && close(file.id)}
                className={`tab shrink-0 max-w-64 flex items-center ${file.id === activeId ? 'active' : 'text-[var(--text-2)]'}`}
              >
                <button
                  type="button"
                  role="tab"
                  aria-selected={file.id === activeId}
                  title={file.display_name}
                  onClick={() => setView((v) => ({ ...v, activeId: file.id }))}
                  onDoubleClick={() => pin(file.id)}
                  className="h-full min-w-0 pl-3 flex items-center gap-2 text-xs cursor-pointer"
                >
                  <FileIcon name={file.display_name} />
                  <span className={`truncate ${pinned ? '' : 'italic'}`}>{file.display_name}</span>
                </button>
                <button
                  type="button"
                  aria-label={`Close ${file.display_name}`}
                  onClick={() => close(file.id)}
                  className="mx-1 size-6 grid place-items-center text-[var(--text-2)] hover:bg-[var(--hover)] hover:text-[var(--text)] cursor-pointer"
                >
                  <X size={13} />
                </button>
              </div>
            ))}
          </div>

          <div className="sunken flex-1 min-h-0 mx-1 mb-1 overflow-hidden">
            {!tabs.length && (
              <div className="h-full grid place-content-center justify-items-center gap-3 p-8">
                <PixelIcon icon={workspace} size={68} />
                <p className="pixel m-0 text-center text-base text-[var(--text-2)]">
                  Click a file to preview it. Double-click to keep its tab open.
                </p>
              </div>
            )}
            {/* hidden tabs stay mounted, so they keep their sheet and scroll position */}
            {tabs.map(({ file, target }) => (
              <div key={file.id} className={file.id === activeId ? 'h-full' : 'hidden'}>
                <Preview file={file} target={target} />
              </div>
            ))}
          </div>
        </main>

        <SearchWindow
          open={searching}
          onOpen={(file, path, location) => open(file, path, false, { ...location })}
          onClose={() => setSearching(false)}
        />
      </div>
    </div>
  );
}
