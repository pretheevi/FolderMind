import { useEffect, useRef, useState } from 'react';
import {
  ArrowUp,
  ChevronRight,
  ClipboardPaste,
  Copy,
  Ellipsis,
  File,
  FileCode,
  FileSpreadsheet,
  FileText,
  Folder,
  FolderPlus,
  FolderUp,
  Link2,
  Pencil,
  Scissors,
  Search,
  Trash2,
  Upload,
} from 'lucide-react';

const API_URL = 'http://127.0.0.1:8000/api';

async function api(path, { method = 'GET', body, signal } = {}) {
  const isJson = body && !(body instanceof FormData);
  const res = await fetch(`${API_URL}${path}`, {
    method,
    signal,
    headers: isJson ? { 'Content-Type': 'application/json' } : undefined,
    body: isJson ? JSON.stringify(body) : body,
  });
  if (!res.ok) {
    const detail = await res.json().then((data) => data.detail).catch(() => null);
    const reason = typeof detail === 'string' ? `: ${detail}` : '';
    throw new Error(`${method} ${path} failed (${res.status})${reason}`);
  }
  return res.status === 204 ? null : res.json();
}

const itemsPath = (folderId) => (folderId ? `/items?folder_id=${folderId}` : '/items');
const nameOf = (item) => item.name ?? item.display_name;

const KINDS = [
  { ext: ['pdf'], icon: FileText, color: 'var(--kind-pdf)' },
  { ext: ['xlsx', 'csv'], icon: FileSpreadsheet, color: 'var(--kind-sheet)' },
  { ext: ['docx', 'txt', 'md'], icon: FileText, color: 'var(--kind-doc)' },
  { ext: ['html', 'json', 'xml'], icon: FileCode, color: 'var(--kind-code)' },
];

function FileIcon({ name }) {
  const ext = name.split('.').pop().toLowerCase();
  const kind = KINDS.find((k) => k.ext.includes(ext));
  const Icon = kind?.icon ?? File;
  return <Icon size={16} className="shrink-0" style={{ color: kind?.color ?? 'var(--kind-other)' }} />;
}

const STATUS = {
  indexing: { color: 'var(--folder)', label: 'Indexing' },
  ready: { color: 'var(--accent)', label: 'Ready' },
  failed: { color: 'var(--danger)', label: 'Failed' },
};

function Status({ value }) {
  const status = STATUS[value];
  if (!status) return null;
  return (
    <span className="inline-flex items-center gap-1.5 text-xs text-[var(--text-2)]">
      <span
        className={`size-1.5 rounded-full ${value === 'indexing' ? 'animate-pulse' : ''}`}
        style={{ background: status.color }}
      />
      {status.label}
    </span>
  );
}

function formatSize(bytes) {
  if (!bytes) return '';
  if (bytes < 1024 * 1024) return `${Math.ceil(bytes / 1024)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

const formatDate = (value) =>
  value
    ? new Date(value).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: '2-digit' })
    : '';

const COLUMNS =
  'grid items-center gap-2 grid-cols-[minmax(0,1fr)_76px_64px_28px] md:grid-cols-[minmax(0,1fr)_96px_80px_96px_28px]';

function ToolButton({ icon: Icon, label, primary, ...props }) {
  return (
    <button
      type="button"
      title={label}
      aria-label={label}
      className={`h-8 px-2.5 inline-flex items-center gap-1.5 rounded-md text-xs font-medium cursor-pointer disabled:opacity-40 disabled:cursor-default ${
        primary
          ? 'bg-[var(--accent)] text-[var(--on-accent)] hover:bg-[var(--accent-hover)]'
          : 'text-[var(--text-2)] enabled:hover:bg-[var(--hover)] enabled:hover:text-[var(--text)]'
      }`}
      {...props}
    >
      <Icon size={15} />
      <span className="hidden sm:inline">{label}</span>
    </button>
  );
}

function MenuButton({ icon: Icon, children, danger, onClick }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`w-full px-3 py-1.5 flex items-center gap-2.5 hover:bg-[var(--hover)] cursor-pointer ${danger ? 'text-[var(--danger)]' : ''}`}
    >
      <Icon size={14} /> <span className="truncate">{children}</span>
    </button>
  );
}

export default function App() {
  const [path, setPath] = useState([]); // breadcrumb trail, empty = root
  const [data, setData] = useState({ url: null, folders: [], files: [], error: '' });
  const [version, setVersion] = useState(0); // bump to reload
  const [menu, setMenu] = useState(null); // { x, y, type, item }
  const [clipboard, setClipboard] = useState(null); // { action, type, item }
  const [selected, setSelected] = useState(null);
  const [query, setQuery] = useState('');
  const [progress, setProgress] = useState('');
  const fileInput = useRef(null);
  const folderInput = useRef(null);

  const folderId = path.at(-1)?.id ?? null;
  const url = itemsPath(folderId);
  const loading = data.url !== url;
  const matches = (item) => nameOf(item).toLowerCase().includes(query.trim().toLowerCase());
  const folders = loading ? [] : data.folders.filter(matches);
  const files = loading ? [] : data.files.filter(matches);
  const totalSize = files.reduce((sum, f) => sum + (f.size_bytes || 0), 0);

  useEffect(() => {
    const controller = new AbortController();
    api(url, { signal: controller.signal })
      .then(({ folders = [], files = [] }) => setData({ url, folders, files, error: '' }))
      .catch((err) => {
        if (err.name !== 'AbortError') setData({ url, folders: [], files: [], error: err.message });
      });
    return () => controller.abort();
  }, [url, version]);

  // While any file is indexing, refresh the list quietly
  const indexing = !loading && data.files.some((f) => f.index_status === 'indexing');
  useEffect(() => {
    if (!indexing) return undefined;
    let stale = false;
    const timer = setInterval(() => {
      api(url)
        .then(({ folders = [], files = [] }) => {
          if (!stale) setData({ url, folders, files, error: '' });
        })
        .catch(console.error);
    }, 3000);
    return () => {
      stale = true;
      clearInterval(timer);
    };
  }, [indexing, url]);

  useEffect(() => {
    const close = () => setMenu(null);
    const onKey = (e) => e.key === 'Escape' && close();
    window.addEventListener('click', close);
    window.addEventListener('keydown', onKey);
    return () => {
      window.removeEventListener('click', close);
      window.removeEventListener('keydown', onKey);
    };
  }, []);

  const goTo = (nextPath) => {
    setPath(nextPath);
    setQuery('');
    setSelected(null);
  };

  // Runs a change, reports failures, then reloads the list
  const run = async (action) => {
    try {
      await action();
    } catch (err) {
      window.alert(err.message);
    } finally {
      setVersion((v) => v + 1);
    }
  };

  const createFolder = () => {
    const name = window.prompt('New folder name:')?.trim();
    if (name) run(() => api('/folders/', { method: 'POST', body: { name, parent_id: folderId } }));
  };

  const upload = (e) => {
    const picked = Array.from(e.target.files);
    e.target.value = '';
    run(async () => {
      const made = new Map(); // "parent/name" -> folder id
      const failed = [];
      try {
        for (const [index, file] of picked.entries()) {
          setProgress(`Uploading ${index + 1} of ${picked.length}…`);
          // empty for single files, "Folder/Sub/file.txt" for a folder upload
          const dirs = file.webkitRelativePath.split('/').slice(0, -1);
          let parentId = folderId;
          for (const name of dirs) {
            const key = `${parentId}/${name}`;
            if (!made.has(key)) {
              const listing = await api(itemsPath(parentId));
              const found =
                listing.folders.find((f) => f.name === name) ??
                (await api('/folders/', { method: 'POST', body: { name, parent_id: parentId } }));
              made.set(key, found.id);
            }
            parentId = made.get(key);
          }
          const body = new FormData();
          // without the third argument, folder uploads send "Folder/Sub/file" as the name
          body.append('file', file, file.name);
          if (parentId) body.append('folder_id', parentId);
          // one unsupported file must not stop the rest of a folder
          await api('/files/upload', { method: 'POST', body }).catch((err) =>
            failed.push(`${file.name}: ${err.message}`),
          );
        }
      } finally {
        setProgress('');
      }
      if (failed.length) throw new Error(`Not uploaded:\n${failed.join('\n')}`);
    });
  };

  const rename = ({ type, item }) => {
    const name = window.prompt(`Rename ${type}:`, nameOf(item))?.trim();
    if (name && name !== nameOf(item)) {
      run(() => api(`/${type}s/${item.id}/rename`, { method: 'PATCH', body: { name } }));
    }
  };

  const remove = ({ type, item }) => {
    if (!window.confirm(`Delete "${nameOf(item)}" permanently?`)) return;
    run(async () => {
      await api(`/${type}s/${item.id}`, { method: 'DELETE' });
      if (clipboard?.item.id === item.id) setClipboard(null);
    });
  };

  const paste = () => {
    const { action, type, item } = clipboard;
    if (type === 'folder' && path.some((p) => p.id === item.id)) {
      window.alert("A folder can't be moved into itself.");
      return;
    }
    const body = { target_folder_id: folderId };
    run(async () => {
      if (action === 'copy') {
        await api(`/files/${item.id}/copy`, { method: 'POST', body });
      } else {
        await api(`/${type}s/${item.id}/move`, { method: 'PATCH', body });
        setClipboard(null);
      }
    });
  };

  const openMenu = (e, type = 'empty', item = null) => {
    e.preventDefault();
    e.stopPropagation();
    if (item) setSelected(item.id);
    // keyboard activation has no pointer position, so open beside the button
    const box = e.currentTarget.getBoundingClientRect();
    const [px, py] = e.clientX || e.clientY ? [e.clientX, e.clientY] : [box.right - 192, box.bottom];
    setMenu({
      type,
      item,
      x: Math.max(8, Math.min(px, window.innerWidth - 200)),
      y: Math.max(8, Math.min(py, window.innerHeight - 190)),
    });
  };

  // Paste this into a question to limit the search to one folder
  const copyPath = (target) => {
    const fullPath = '/' + [...path, target].map((p) => p.name).join('/');
    navigator.clipboard.writeText(fullPath).catch(() => window.alert('Could not copy the path.'));
  };

  const renderRow = (type, item) => {
    const isCut = clipboard?.action === 'cut' && clipboard.item.id === item.id;
    const open = type === 'folder' ? () => goTo([...path, item]) : undefined;
    return (
      <div
        key={item.id}
        role="row"
        tabIndex={0}
        onClick={() => setSelected(item.id)}
        onDoubleClick={open}
        onKeyDown={(e) => e.key === 'Enter' && e.target === e.currentTarget && open?.()}
        onContextMenu={(e) => openMenu(e, type, item)}
        className={`${COLUMNS} h-9 px-3 text-[13px] cursor-default border-b border-[var(--border)]/60 ${
          selected === item.id ? 'bg-[var(--selected)]' : 'hover:bg-[var(--hover)]'
        } ${isCut ? 'opacity-45' : ''}`}
      >
        <span className="flex items-center gap-2 min-w-0">
          {type === 'folder' ? (
            <Folder size={16} className="shrink-0 text-[var(--folder)] fill-current/25" />
          ) : (
            <FileIcon name={item.display_name} />
          )}
          <span className="truncate" title={nameOf(item)}>{nameOf(item)}</span>
        </span>
        <span className="flex">{type === 'file' && <Status value={item.index_status} />}</span>
        <span className="text-xs text-right tabular-nums text-[var(--text-3)]">{formatSize(item.size_bytes)}</span>
        <span className="hidden md:block text-xs text-right text-[var(--text-3)]">{formatDate(item.created_at)}</span>
        <button
          type="button"
          aria-label={`Actions for ${nameOf(item)}`}
          onClick={(e) => openMenu(e, type, item)}
          className="size-7 grid place-items-center rounded-md text-[var(--text-3)] hover:text-[var(--text)] hover:bg-[var(--surface)] cursor-pointer"
        >
          <Ellipsis size={15} />
        </button>
      </div>
    );
  };

  const message = loading
    ? 'Loading…'
    : data.error
      ? data.error
      : !folders.length && !files.length
        ? query
          ? 'Nothing matches that name.'
          : 'This folder is empty. Upload files or create a folder.'
        : '';

  return (
    <div className="h-dvh p-0 sm:p-4 flex justify-center">
      <main className="w-full max-w-4xl h-full flex flex-col overflow-hidden bg-[var(--surface)] sm:rounded-xl sm:border border-[var(--border)] sm:shadow-lg select-none">
        <header className="h-12 px-3 flex items-center gap-2 border-b border-[var(--border)]">
          <Folder size={18} className="text-[var(--accent)] fill-current/25" />
          <h1 className="m-0 mr-auto text-sm font-semibold">FolderMind</h1>
          <ToolButton icon={FolderPlus} label="New folder" onClick={createFolder} />
          <ToolButton icon={FolderUp} label="Upload folder" disabled={!!progress} onClick={() => folderInput.current.click()} />
          <ToolButton icon={Upload} label="Upload files" primary disabled={!!progress} onClick={() => fileInput.current.click()} />
        </header>

        <div className="h-10 px-2 flex items-center gap-2 border-b border-[var(--border)] bg-[var(--surface-2)]">
          <ToolButton icon={ArrowUp} label="Up" disabled={!path.length} onClick={() => goTo(path.slice(0, -1))} />
          <nav aria-label="Folder path" className="flex-1 min-w-0 flex items-center gap-0.5 overflow-x-auto text-xs text-[var(--text-2)]">
            {[{ id: null, name: 'Home' }, ...path].map((crumb, i) => (
              <span key={crumb.id ?? 'home'} className="flex items-center gap-0.5 shrink-0">
                {i > 0 && <ChevronRight size={13} className="opacity-50" />}
                <button
                  type="button"
                  onClick={() => goTo(path.slice(0, i))}
                  className={`px-1.5 py-1 rounded max-w-40 truncate cursor-pointer hover:bg-[var(--hover)] ${i === path.length ? 'text-[var(--text)] font-medium' : ''}`}
                >
                  {crumb.name}
                </button>
              </span>
            ))}
          </nav>
          {clipboard && <ToolButton icon={ClipboardPaste} label="Paste" onClick={paste} />}
          <label className="relative shrink-0">
            <Search size={13} className="absolute left-2 top-1/2 -translate-y-1/2 text-[var(--text-3)]" />
            <input
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Filter by name"
              aria-label="Filter by name"
              className="h-7 w-32 sm:w-48 pl-7 pr-2 rounded-md text-xs bg-[var(--surface)] border border-[var(--border)] placeholder:text-[var(--text-3)] select-text"
            />
          </label>
        </div>

        <div className={`${COLUMNS} h-8 px-3 text-[11px] font-medium uppercase tracking-wide text-[var(--text-3)] border-b border-[var(--border)]`}>
          <span>Name</span>
          <span>Status</span>
          <span className="text-right">Size</span>
          <span className="hidden md:block text-right">Added</span>
          <span />
        </div>

        <div role="table" aria-label="Folder contents" onContextMenu={openMenu} className="flex-1 min-h-0 overflow-y-auto">
          {folders.map((f) => renderRow('folder', f))}
          {files.map((f) => renderRow('file', f))}
          {message && (
            <p className={`p-8 text-center text-xs ${data.error && !loading ? 'text-[var(--danger)]' : 'text-[var(--text-3)]'}`}>
              {message}
            </p>
          )}
        </div>

        <footer className="h-8 px-3 flex items-center justify-between text-[11px] text-[var(--text-3)] border-t border-[var(--border)] bg-[var(--surface-2)]">
          <span>
            {folders.length} folder{folders.length === 1 ? '' : 's'} · {files.length} file{files.length === 1 ? '' : 's'}
            {totalSize > 0 && ` · ${formatSize(totalSize)}`}
          </span>
          <span aria-live="polite" className="text-[var(--accent)]">{progress}</span>
        </footer>

        <input ref={fileInput} type="file" multiple hidden onChange={upload} />
        <input ref={folderInput} type="file" webkitdirectory="" hidden onChange={upload} />
      </main>

      {menu && (
        <div
          className="fixed z-50 w-48 py-1 rounded-lg text-xs bg-[var(--surface)] border border-[var(--border)] shadow-xl"
          style={{ top: menu.y, left: menu.x }}
        >
          {menu.type === 'empty' ? (
            <>
              <MenuButton icon={FolderPlus} onClick={createFolder}>New folder</MenuButton>
              <MenuButton icon={Upload} onClick={() => fileInput.current.click()}>Upload files</MenuButton>
              <MenuButton icon={FolderUp} onClick={() => folderInput.current.click()}>Upload folder</MenuButton>
              {clipboard && (
                <MenuButton icon={ClipboardPaste} onClick={paste}>Paste "{nameOf(clipboard.item)}"</MenuButton>
              )}
            </>
          ) : (
            <>
              {menu.type === 'folder' ? (
                <MenuButton icon={Link2} onClick={() => copyPath(menu.item)}>Copy path</MenuButton>
              ) : (
                <MenuButton icon={Copy} onClick={() => setClipboard({ ...menu, action: 'copy' })}>Copy</MenuButton>
              )}
              <MenuButton icon={Scissors} onClick={() => setClipboard({ ...menu, action: 'cut' })}>Cut</MenuButton>
              <MenuButton icon={Pencil} onClick={() => rename(menu)}>Rename</MenuButton>
              <MenuButton icon={Trash2} danger onClick={() => remove(menu)}>Delete</MenuButton>
            </>
          )}
        </div>
      )}
    </div>
  );
}
