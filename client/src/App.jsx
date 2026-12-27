import { useCallback, useState } from 'react';
import { Folder, X } from 'lucide-react';
import Explorer from './Explorer';
import OriginalPreview from './OriginalPreview';
import SheetPreview from './SheetPreview';
import { FileIcon } from './ui';

const note = (text) => <p className="m-0 p-8 text-center text-xs text-[var(--text-3)]">{text}</p>;

// the cleaned rows exist only once indexing has finished
function Cleaned({ file }) {
  if (file.index_status === 'indexing') return note('The cleaned rows appear when indexing finishes.');
  if (file.index_status === 'failed') return note('Indexing failed, so there are no cleaned rows.');
  return <SheetPreview file={file} />;
}

const VIEWS = [
  { id: 'original', label: 'Original', title: 'Your file as you uploaded it' },
  { id: 'cleaned', label: 'Cleaned', title: 'The rows that search and the AI use' },
];

function Preview({ file }) {
  const [view, setView] = useState('original');
  const [seen, setSeen] = useState(() => new Set(['original'])); // load a view only when asked for
  if (!file.display_name.toLowerCase().endsWith('.xlsx')) return note('No preview yet for this kind of file.');

  return (
    <div className="h-full min-h-0 flex flex-col">
      <div className="shrink-0 flex gap-1 px-2 py-1 border-b border-[var(--border)]">
        {VIEWS.map((v) => (
          <button
            key={v.id}
            type="button"
            title={v.title}
            aria-pressed={view === v.id}
            onClick={() => {
              setView(v.id);
              setSeen((all) => new Set(all).add(v.id));
            }}
            className={`px-2.5 py-0.5 rounded-md text-xs cursor-pointer ${
              view === v.id ? 'bg-[var(--selected)] font-semibold' : 'text-[var(--text-2)] hover:bg-[var(--hover)]'
            }`}
          >
            {v.label}
          </button>
        ))}
      </div>
      {VIEWS.filter((v) => seen.has(v.id)).map((v) => (
        <div key={v.id} className={view === v.id ? 'flex-1 min-h-0' : 'hidden'}>
          {v.id === 'original' ? <OriginalPreview file={file} /> : <Cleaned file={file} />}
        </div>
      ))}
    </div>
  );
}

export default function App() {
  // one tab may be temporary (italic): the next single click replaces it
  const [{ tabs, activeId }, setView] = useState({ tabs: [], activeId: null });
  const [width, setWidth] = useState(260);

  const open = (file, path, pinned) =>
    setView(({ tabs }) => {
      const tab = { file, path, pinned };
      const at = tabs.findIndex((t) => t.file.id === file.id);
      let next;
      if (at >= 0) next = tabs.map((t, i) => (i === at ? { ...t, pinned: t.pinned || pinned } : t));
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
    const move = (event) => setWidth(Math.max(180, Math.min(event.clientX, window.innerWidth - 240)));
    const stop = () => {
      window.removeEventListener('pointermove', move);
      window.removeEventListener('pointerup', stop);
    };
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', stop);
  };

  return (
    <div className="h-dvh flex flex-col bg-[var(--surface)]">
      <header className="h-10 shrink-0 px-3 flex items-center gap-2 border-b border-[var(--border)]">
        <Folder size={17} className="text-[var(--accent)] fill-current/25" />
        <h1 className="m-0 text-sm font-semibold">FolderMind</h1>
      </header>

      <div className="flex-1 min-h-0 flex">
        <aside style={{ width }} className="shrink-0 min-h-0 max-w-[60vw]">
          <Explorer activeId={activeId} onOpen={open} onChange={onChange} />
        </aside>
        <div
          role="separator"
          aria-orientation="vertical"
          aria-label="Resize explorer"
          onPointerDown={resize}
          className="w-1 shrink-0 cursor-col-resize bg-[var(--border)] hover:bg-[var(--accent)]"
        />

        <main className="flex-1 min-w-0 min-h-0 flex flex-col">
          <div role="tablist" aria-label="Open files" className="h-9 shrink-0 flex overflow-x-auto overflow-y-hidden bg-[var(--surface-2)] border-b border-[var(--border)]">
            {tabs.map(({ file, pinned }) => (
              <div
                key={file.id}
                onAuxClick={(e) => e.button === 1 && close(file.id)}
                className={`shrink-0 max-w-64 flex items-center border-r border-[var(--border)] ${
                  file.id === activeId ? 'bg-[var(--surface)] border-t-2 border-t-[var(--accent)]' : 'text-[var(--text-2)]'
                }`}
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
                  className="mx-1 size-6 grid place-items-center rounded text-[var(--text-3)] hover:bg-[var(--hover)] hover:text-[var(--text)] cursor-pointer"
                >
                  <X size={13} />
                </button>
              </div>
            ))}
          </div>

          <div className="flex-1 min-h-0">
            {!tabs.length && (
              <p className="m-0 p-8 text-center text-xs text-[var(--text-3)]">
                Click a file to preview it. Double-click to keep its tab open.
              </p>
            )}
            {/* hidden tabs stay mounted, so they keep their sheet and scroll position */}
            {tabs.map(({ file }) => (
              <div key={file.id} className={file.id === activeId ? 'h-full' : 'hidden'}>
                <Preview file={file} />
              </div>
            ))}
          </div>
        </main>
      </div>
    </div>
  );
}
