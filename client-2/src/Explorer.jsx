import { useCallback, useEffect, useRef, useState } from 'react';
import { Ellipsis } from 'lucide-react';
import { api, formatDate, formatSize, itemsPath, nameOf } from './api';
import Bin from './Bin';
import PixelIcon from './PixelIcon';
import { FileIcon, IconButton, MenuButton } from './ui';
import bin from './icons/recycle-bin.png';
import computer from './icons/computer.png';
import copy from './icons/copy.png';
import cut from './icons/cut.png';
import folderIcon from './icons/folder.png';
import folderNew from './icons/folder-new.png';
import folderOpen from './icons/folder-pink.png';
import pasteIcon from './icons/paste.png';
import renameIcon from './icons/sticky-note.png';

const ROOT = 'root';
const keyOf = (folderId) => folderId ?? ROOT;

const STATUS = {
  indexing: { color: 'var(--folder)', label: 'Indexing' },
  failed: { color: 'var(--danger)', label: 'Failed' },
};

// The folder tree. `onOpen(file, path, pinned)` shows a file on the right;
// `onChange` tells the tabs that an item was renamed, moved or deleted.
export default function Explorer({ activeId, onOpen, onChange }) {
  const [listings, setListings] = useState({}); // folder id (or root) -> { folders, files, error }
  const [expanded, setExpanded] = useState(() => new Set());
  const [selected, setSelected] = useState(null); // { type, item, path }
  const [menu, setMenu] = useState(null); // { x, y, type, item, path }
  const [clipboard, setClipboard] = useState(null); // { action, type, item }
  const [query, setQuery] = useState('');
  const [progress, setProgress] = useState('');
  const [done, setDone] = useState(''); // what just happened, shown for a while
  const [binned, setBinned] = useState({ items: [], error: '' });
  const fileInput = useRef(null);
  const folderInput = useRef(null);

  // new folders, uploads and pastes go into the selected folder, or beside the selected file
  const target = !selected ? [] : selected.type === 'folder' ? [...selected.path, selected.item] : selected.path;
  const targetId = target.at(-1)?.id ?? null;

  const load = useCallback(async (folderId) => {
    let listing;
    try {
      const { folders = [], files = [] } = await api(itemsPath(folderId));
      listing = { folders, files, error: '' };
    } catch (err) {
      listing = { folders: [], files: [], error: err.message };
    }
    setListings((all) => ({ ...all, [keyOf(folderId)]: listing }));
  }, []);

  // read from a ref, so a reload after a change includes folders opened meanwhile
  const openFolders = useRef(expanded);
  const loadBin = useCallback(
    () => api('/bin')
      .then((items) => setBinned({ items, error: '' }))
      .catch((err) => setBinned({ items: [], error: err.message })),
    [],
  );
  const reload = useCallback(
    () => Promise.all([loadBin(), ...[null, ...openFolders.current].map(load)]),
    [load, loadBin],
  );

  useEffect(() => {
    api(itemsPath(null))
      .then(({ folders = [], files = [] }) =>
        setListings((all) => ({ ...all, [ROOT]: { folders, files, error: '' } })),
      )
      .catch((err) => setListings((all) => ({ ...all, [ROOT]: { folders: [], files: [], error: err.message } })));
    loadBin();
  }, [loadBin]);

  useEffect(() => {
    if (!done) return undefined;
    const timer = setTimeout(() => setDone(''), 6000);
    return () => clearTimeout(timer);
  }, [done]);

  // While any file is indexing, refresh the tree quietly
  const indexing = Object.values(listings).some((l) => l.files.some((f) => f.index_status === 'indexing'));
  useEffect(() => {
    if (!indexing) return undefined;
    const timer = setInterval(reload, 3000);
    return () => clearInterval(timer);
  }, [indexing, reload]);

  // tabs show the latest name and status of their file
  useEffect(() => {
    Object.values(listings).forEach((l) => l.files.forEach((file) => onChange({ type: 'update', file })));
  }, [listings, onChange]);

  useEffect(() => {
    const close = () => setMenu(null);
    const onKey = (e) => e.key === 'Escape' && close();
    window.addEventListener('click', close);
    window.addEventListener('blur', close); // a click inside a preview's frame
    window.addEventListener('keydown', onKey);
    return () => {
      window.removeEventListener('click', close);
      window.removeEventListener('blur', close);
      window.removeEventListener('keydown', onKey);
    };
  }, []);

  const expand = (folderId, open = !openFolders.current.has(folderId)) => {
    const next = new Set(openFolders.current);
    if (open) next.add(folderId);
    else next.delete(folderId);
    openFolders.current = next;
    setExpanded(next);
    if (open) load(folderId);
  };

  // Runs a change, reports failures, then reloads the tree
  const run = async (action) => {
    try {
      await action();
    } catch (err) {
      window.alert(err.message);
    } finally {
      await reload();
    }
  };

  const createFolder = () => {
    const name = window.prompt('New folder name:')?.trim();
    if (!name) return;
    run(() => api('/folders/', { method: 'POST', body: { name, parent_id: targetId } }));
    if (targetId) expand(targetId, true);
  };

  const upload = (e) => {
    const picked = Array.from(e.target.files);
    e.target.value = '';
    if (targetId) expand(targetId, true);
    run(async () => {
      const made = new Map(); // "parent/name" -> folder id
      const failed = [];
      try {
        for (const [index, file] of picked.entries()) {
          setProgress(`Uploading ${index + 1} of ${picked.length}…`);
          // empty for single files, "Folder/Sub/file.txt" for a folder upload
          const dirs = file.webkitRelativePath.split('/').slice(0, -1);
          let parentId = targetId;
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
    run(async () => {
      await api(`/${type}s/${item.id}`, { method: 'DELETE' });
      onChange({ type: 'delete', id: item.id });
      if (clipboard?.item.id === item.id) setClipboard(null);
      if (selected?.item.id === item.id || selected?.path.some((p) => p.id === item.id)) setSelected(null);
      setDone(`Moved "${nameOf(item)}" to the Bin`);
    });
  };

  const restore = (item) =>
    run(async () => {
      const { name } = await api(`/bin/${item.id}/restore`, { method: 'POST' });
      setDone(`Restored "${name}" to ${item.old_path}`);
    });

  // `path` is one item in the Bin, or the whole Bin
  const deleteForGood = (path, question) => {
    if (!window.confirm(`${question}\nThis can't be undone.`)) return;
    run(async () => {
      const { not_deleted: kept } = await api(path, { method: 'DELETE' });
      if (kept.length) throw new Error(`Still in the Bin, because another program is using them:\n${kept.join('\n')}`);
      setDone('Deleted permanently');
    });
  };

  const paste = () => {
    const { action, type, item } = clipboard;
    if (type === 'folder' && target.some((p) => p.id === item.id)) {
      window.alert("A folder can't be moved into itself.");
      return;
    }
    const body = { target_folder_id: targetId };
    if (targetId) expand(targetId, true);
    run(async () => {
      if (action === 'copy') {
        await api(`/files/${item.id}/copy`, { method: 'POST', body });
      } else {
        await api(`/${type}s/${item.id}/move`, { method: 'PATCH', body });
        onChange({ type: 'move', id: item.id, path: target });
        setClipboard(null);
      }
    });
  };

  const openMenu = (e, type = 'empty', item = null, path = []) => {
    e.preventDefault();
    e.stopPropagation();
    setSelected(item ? { type, item, path } : null);
    // keyboard activation has no pointer position, so open beside the button
    const box = e.currentTarget.getBoundingClientRect();
    const [px, py] = e.clientX || e.clientY ? [e.clientX, e.clientY] : [box.right - 192, box.bottom];
    setMenu({
      type,
      item,
      path,
      x: Math.max(8, Math.min(px, window.innerWidth - 200)),
      y: Math.max(8, Math.min(py, window.innerHeight - 190)),
    });
  };

  // Paste this into a question to limit the search to one folder
  const copyPath = ({ item, path }) => {
    const fullPath = '/' + [...path, item].map((p) => p.name).join('/');
    navigator.clipboard.writeText(fullPath).catch(() => window.alert('Could not copy the path.'));
  };

  const needle = query.trim().toLowerCase();
  const matches = (item) => nameOf(item).toLowerCase().includes(needle);
  // only folders that have been opened can be searched by name
  const holdsMatch = (folderId) => {
    const listing = listings[folderId];
    return !!listing && (listing.files.some(matches) || listing.folders.some((f) => matches(f) || holdsMatch(f.id)));
  };

  const renderRow = (type, item, path) => {
    const open = type === 'folder' && (expanded.has(item.id) || (!!needle && holdsMatch(item.id)));
    const status = type === 'file' && STATUS[item.index_status];
    const isCut = clipboard?.action === 'cut' && clipboard.item.id === item.id;
    const isSelected = selected ? selected.item.id === item.id : activeId === item.id;
    const activate = (pinned) => {
      setSelected({ type, item, path });
      if (type === 'file') onOpen(item, path, pinned);
    };
    const details = type === 'file' ? ` · ${formatSize(item.size_bytes)} · ${formatDate(item.created_at)}` : '';

    return (
      <div key={item.id} role="treeitem" aria-expanded={type === 'folder' ? open : undefined}>
        <div
          tabIndex={0}
          title={`${nameOf(item)}${details}`}
          onClick={(e) => {
            e.stopPropagation();
            activate(false);
            if (type === 'folder') expand(item.id);
          }}
          onDoubleClick={() => activate(true)}
          onKeyDown={(e) => {
            if (e.target !== e.currentTarget) return;
            if (e.key === 'Enter') {
              activate(true);
              if (type === 'folder') expand(item.id);
            }
            if (type === 'folder' && e.key === 'ArrowRight') expand(item.id, true);
            if (type === 'folder' && e.key === 'ArrowLeft') expand(item.id, false);
          }}
          onContextMenu={(e) => openMenu(e, type, item, path)}
          style={{ paddingLeft: 8 + path.length * 12 }}
          className={`group h-7 pr-1 flex items-center gap-1.5 text-[13px] cursor-pointer ${
            isSelected ? 'bg-[var(--selected)]' : 'hover:bg-[var(--hover)]'
          } ${isCut ? 'opacity-45' : ''}`}
        >
          {type === 'folder' ? (
            <>
              <span aria-hidden="true" className={`expander ${open ? 'open' : ''}`} />
              <PixelIcon icon={open ? folderOpen : folderIcon} size={20} />
            </>
          ) : (
            <span className="pl-5 flex">
              <FileIcon name={item.display_name} />
            </span>
          )}
          <span className="truncate mr-auto">{nameOf(item)}</span>
          {status && (
            <span
              title={status.label}
              className={`size-2 shrink-0 border border-[var(--text)] ${item.index_status === 'indexing' ? 'animate-pulse' : ''}`}
              style={{ background: status.color }}
            />
          )}
          <button
            type="button"
            aria-label={`Actions for ${nameOf(item)}`}
            onClick={(e) => openMenu(e, type, item, path)}
            className="size-6 shrink-0 grid place-items-center text-[var(--text-2)] opacity-0 group-hover:opacity-100 focus-visible:opacity-100 hover:text-[var(--text)] cursor-pointer"
          >
            <Ellipsis size={14} />
          </button>
        </div>
        {open && <div role="group">{renderChildren(item.id, [...path, item])}</div>}
      </div>
    );
  };

  const renderChildren = (folderId, path) => {
    const listing = listings[keyOf(folderId)];
    const note = (text, error) => (
      <p
        style={{ paddingLeft: 27 + path.length * 12 }}
        className={`m-0 py-1 text-xs ${error ? 'text-[var(--danger)]' : 'text-[var(--text-3)]'}`}
      >
        {text}
      </p>
    );
    if (!listing) return note('Loading…');
    if (listing.error) return note(listing.error, true);
    const folders = needle ? listing.folders.filter((f) => matches(f) || holdsMatch(f.id)) : listing.folders;
    const files = needle ? listing.files.filter(matches) : listing.files;
    if (!folders.length && !files.length) return note(needle ? 'No match' : 'Empty');
    return (
      <>
        {folders.map((f) => renderRow('folder', f, path))}
        {files.map((f) => renderRow('file', f, path))}
      </>
    );
  };

  const where = '/' + target.map((p) => p.name).join('/');

  return (
    <div className="window h-full min-h-0 flex flex-col select-none">
      <div className="titlebar">
        <PixelIcon icon={computer} size={18} />
        <h2 className="m-0 truncate text-sm font-medium">Explorer</h2>
      </div>
      <div className="shrink-0 p-1 flex flex-wrap items-center gap-1 border-b border-[var(--bevel-dark)]">
        {clipboard && <IconButton icon={pasteIcon} label={`Paste into ${where}`} onClick={paste} />}
        <IconButton icon={folderNew} label={`New folder in ${where}`} onClick={createFolder} />
        <IconButton icon="upload" label={`Upload files to ${where}`} disabled={!!progress} onClick={() => fileInput.current.click()} />
        <IconButton icon="folderUp" label={`Upload folder to ${where}`} disabled={!!progress} onClick={() => folderInput.current.click()} />
        <IconButton icon="refresh" label="Refresh" onClick={reload} />
      </div>

      <input
        type="search"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
        placeholder="Filter by name"
        aria-label="Filter by name"
        className="sunken m-1 h-7 shrink-0 px-2 text-xs placeholder:text-[var(--text-3)] select-text"
      />

      <div
        role="tree"
        aria-label="Files"
        onClick={() => setSelected(null)}
        onContextMenu={openMenu}
        className="sunken flex-1 min-h-0 mx-1 overflow-y-auto pt-1 pb-6"
      >
        {renderChildren(null, [])}
      </div>

      <Bin
        {...binned}
        onRestore={restore}
        onDelete={(item) => deleteForGood(`/bin/${item.id}`, `Delete "${item.name}"${item.type === 'folder' ? ' and everything in it' : ''} permanently?`)}
        onEmpty={() => deleteForGood('/bin', `Permanently delete everything in the Bin (${binned.items.length})?`)}
      />

      <p aria-live="polite" className="status m-1 px-2 py-0.5 text-[11px] truncate text-[var(--text-2)]">
        {progress || done || `Uploads go to ${where}`}
      </p>

      <input ref={fileInput} type="file" multiple hidden onChange={upload} />
      <input ref={folderInput} type="file" webkitdirectory="" hidden onChange={upload} />

      {menu && (
        <div
          className="window fixed z-50 w-48 text-xs"
          style={{ top: menu.y, left: menu.x }}
        >
          {menu.type === 'empty' ? (
            <>
              <MenuButton icon={folderNew} onClick={createFolder}>New folder</MenuButton>
              <MenuButton icon="upload" onClick={() => fileInput.current.click()}>Upload files</MenuButton>
              <MenuButton icon="folderUp" onClick={() => folderInput.current.click()}>Upload folder</MenuButton>
              {clipboard && (
                <MenuButton icon={pasteIcon} onClick={paste}>Paste "{nameOf(clipboard.item)}"</MenuButton>
              )}
            </>
          ) : (
            <>
              {menu.type === 'folder' ? (
                <>
                  <MenuButton icon="link" onClick={() => copyPath(menu)}>Copy path</MenuButton>
                  {clipboard && (
                    <MenuButton icon={pasteIcon} onClick={paste}>Paste "{nameOf(clipboard.item)}"</MenuButton>
                  )}
                </>
              ) : (
                <MenuButton icon={copy} onClick={() => setClipboard({ ...menu, action: 'copy' })}>Copy</MenuButton>
              )}
              <MenuButton icon={cut} onClick={() => setClipboard({ ...menu, action: 'cut' })}>Cut</MenuButton>
              <MenuButton icon={renameIcon} onClick={() => rename(menu)}>Rename</MenuButton>
              <MenuButton icon={bin} danger onClick={() => remove(menu)}>Move to Bin</MenuButton>
            </>
          )}
        </div>
      )}
    </div>
  );
}
