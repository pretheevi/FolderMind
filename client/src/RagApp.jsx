import { X } from 'lucide-react';
import { drag } from './drag';
import Explorer from './Explorer';
import Icon from './Icon';
import Preview from './Preview';
import { useSaved } from './saved';
import SearchWindow from './SearchWindow';
import { FileIcon } from './ui';

// Find, search and read files: the folder tree, the open files and the search window
export default function RagApp({ files, tabs: view, searching, onCloseSearch }) {
  const { tabs, activeId, open, close, pin, show } = view;
  const [width, setWidth] = useSaved('rag.treeWidth', 260, Number.isFinite);

  const resize = (e) => {
    const start = e.currentTarget.previousElementSibling.offsetWidth;
    const widest = e.currentTarget.parentElement.offsetWidth - 240;
    drag(e, (moved) => setWidth(Math.max(180, Math.min(start + moved, widest))));
  };

  // the file with the link keeps its tab
  const openLink = (from) => (file, path) => {
    pin(from);
    open(file, path, false);
  };

  const active = tabs.find((t) => t.file.id === activeId)?.file;

  // the panels fit the size of this window, not of the browser
  return (
    <div className="[container-type:size] relative flex-1 min-h-0 flex p-2">
      <aside style={{ width }} className="shrink-0 min-h-0 max-w-[60cqw] @4xl:max-w-[calc(100cqw-36rem)]">
        <Explorer files={files} activeId={activeId} onOpen={open} />
      </aside>
      <div
        role="separator"
        aria-orientation="vertical"
        aria-label="Resize explorer"
        onPointerDown={resize}
        className="w-2 shrink-0 cursor-col-resize hover:bg-[var(--pink)]"
      />

      <section aria-label="Preview" className="window flex-1 min-w-0 @4xl:min-w-60 min-h-0 flex flex-col">
        <div className="titlebar pink">
          {active ? <FileIcon name={active.display_name} size={18} /> : <Icon name="rag" size={18} />}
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
                onClick={() => show(file.id)}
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
              <Icon name="rag" size={68} />
              <p className="pixel m-0 text-center text-base text-[var(--text-2)]">
                Click a file to preview it. Double-click to keep its tab open.
              </p>
            </div>
          )}
          {/* hidden tabs stay mounted, so they keep their sheet and scroll position */}
          {tabs.map(({ file, path, target, unseen }) => (
            <div key={file.id} className={file.id === activeId ? 'h-full' : 'hidden'}>
              {!unseen && <Preview file={file} target={target} path={path} files={files} onOpen={openLink(file.id)} />}
            </div>
          ))}
        </div>
      </section>

      <SearchWindow
        open={searching}
        onOpen={(file, path, location) => open(file, path, false, { ...location })}
        onClose={onCloseSearch}
      />
    </div>
  );
}
