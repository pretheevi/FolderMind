import { useEffect, useRef, useState } from 'react';
import { Ellipsis } from 'lucide-react';
import { formatDate, formatSize, isLocked, isProject, isProjects, nameOf, takes } from './api';
import Bin from './Bin';
import { dragItem, dropPlace } from './dragDrop';
import ItemMenu from './ItemMenu';
import Icon from './Icon';
import { isIds, recall, remember } from './saved';
import { FileIcon, IconButton } from './ui';
import UploadInputs from './UploadInputs';
import { listingOf, livePath } from './useFiles';
import { useMenu } from './useMenu';

const STATUS = {
  indexing: { color: 'var(--maybe)', label: 'Indexing' },
  failed: { color: 'var(--danger)', label: 'Failed' },
};

// The open folders that still exist, or null while that is not known
function openFolders(listings, expanded) {
  const open = [];
  const visit = (folderId) => {
    const listing = listingOf(listings, folderId);
    if (!listing) return !expanded.has(folderId) && folderId !== null;
    if (folderId && expanded.has(folderId)) open.push(folderId);
    return !listing.error && listing.folders.every((folder) => visit(folder.id));
  };
  return visit(null) ? open : null;
}

// The folder tree. `onOpen(file, path, pinned)` shows a file on the right.
export default function Explorer({ files, activeId, onOpen }) {
  const { listings, clipboard, progress, done, load, reload, watch } = files;
  const [expanded, setExpanded] = useState(() => new Set(recall('rag.folders', [], isIds)));
  const [selected, setSelected] = useState(null); // { type, item, path }
  const [menu, openMenu] = useMenu();
  const [query, setQuery] = useState('');
  const fileInput = useRef(null);
  const folderInput = useRef(null);

  // new folders, uploads and pastes go into the selected folder, or beside the selected file
  const target = livePath(
    listings,
    !selected ? [] : selected.type === 'folder' ? [...selected.path, selected.item] : selected.path,
  );

  useEffect(() => {
    watch('tree', [...expanded]);
    return () => watch('tree', []);
  }, [watch, expanded]);

  useEffect(() => {
    const open = openFolders(listings, expanded);
    if (open) remember('rag.folders', open);
  }, [listings, expanded]);

  const expand = (folderId, open = !expanded.has(folderId)) => {
    setExpanded((all) => {
      const next = new Set(all);
      if (open) next.add(folderId);
      else next.delete(folderId);
      return next;
    });
    if (open) load(folderId);
  };
  const showTarget = () => target.length && expand(target.at(-1).id, true);

  const upload = (picked) => {
    showTarget();
    files.upload(picked, target);
  };
  const actions = {
    newFolder: () => files.createFolder(target).then((made) => made && showTarget()),
    uploadFiles: () => fileInput.current.click(),
    uploadFolder: () => folderInput.current.click(),
    paste: () => {
      showTarget();
      files.paste(target);
    },
    remove: (entry) =>
      files.remove(entry).then((removed) => {
        const gone = (s) => s && (s.item.id === entry.item.id || s.path.some((p) => p.id === entry.item.id));
        if (removed) setSelected((s) => (gone(s) ? null : s));
      }),
  };
  const showMenu = (e, type = 'empty', item = null, path = []) => {
    setSelected(item ? { type, item, path } : null);
    openMenu(e, type, item, path);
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
      // a drop on anything inside a folder goes into that folder
      <div
        key={item.id}
        role="treeitem"
        aria-expanded={type === 'folder' ? open : undefined}
        {...(type === 'folder' && dropPlace([...path, item], files))}
      >
        <div
          {...dragItem({ type, item, path })}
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
          onContextMenu={(e) => showMenu(e, type, item, path)}
          style={{ paddingLeft: 8 + path.length * 12 }}
          className={`tree-row group h-7 pr-1 flex items-center gap-1.5 text-[13px] cursor-pointer ${
            isSelected ? 'bg-[var(--selected)]' : 'hover:bg-[var(--hover)]'
          } ${isCut ? 'opacity-45' : ''}`}
        >
          {type === 'folder' ? (
            <>
              <span aria-hidden="true" className={`expander ${open ? 'open' : ''}`} />
              <Icon name={isProject(item) || isProjects(item) ? 'project' : open ? 'folderOpen' : 'folder'} size={20} />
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
              className={`dot size-2 shrink-0 border border-[var(--text)] ${item.index_status === 'indexing' ? 'animate-pulse' : ''}`}
              style={{ background: status.color }}
            />
          )}
          <button
            type="button"
            aria-label={`Actions for ${nameOf(item)}`}
            onClick={(e) => showMenu(e, type, item, path)}
            className="size-6 shrink-0 grid place-items-center text-[var(--text-2)] opacity-0 group-hover:opacity-100 focus-visible:opacity-100 hover:text-[var(--text)] cursor-pointer"
          >
            <Ellipsis size={14} />
          </button>
        </div>
        {open && <div role="group" className="tree-group" style={{ '--line': `${13 + path.length * 12}px` }}>{renderChildren(item.id, [...path, item])}</div>}
      </div>
    );
  };

  const renderChildren = (folderId, path) => {
    const listing = listingOf(listings, folderId);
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
    const shown = needle ? listing.files.filter(matches) : listing.files;
    if (!folders.length && !shown.length) return note(needle ? 'No match' : 'Empty');
    return (
      <>
        {folders.map((f) => renderRow('folder', f, path))}
        {shown.map((f) => renderRow('file', f, path))}
      </>
    );
  };

  const locked = isLocked(target);
  const where = '/' + target.map((p) => p.name).join('/');

  return (
    <div className="window h-full min-h-0 flex flex-col select-none">
      <div className="titlebar">
        <Icon name="computer" size={18} />
        <h2 className="m-0 truncate text-sm font-medium">Explorer</h2>
      </div>
      <div className="shrink-0 p-1 flex flex-wrap items-center gap-1 border-b border-[var(--bevel-dark)]">
        {clipboard && takes(target, clipboard) && <IconButton icon="paste" label={`Paste into ${where}`} onClick={actions.paste} />}
        <IconButton icon="folderNew" label={`New folder in ${where}`} disabled={locked} onClick={actions.newFolder} />
        <IconButton icon="upload" label={`Upload files to ${where}`} disabled={locked || !!progress} onClick={actions.uploadFiles} />
        <IconButton icon="folderUp" label={`Upload folder to ${where}`} disabled={locked || !!progress} onClick={actions.uploadFolder} />
        <IconButton icon="project" label="Add a project to My Space" disabled={!!progress} onClick={() => files.addProject()} />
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
        onContextMenu={showMenu}
        {...dropPlace([], files)}
        className="sunken flex-1 min-h-0 mx-1 overflow-y-auto pt-1 pb-6"
      >
        {renderChildren(null, [])}
      </div>

      <Bin files={files} />

      <p aria-live="polite" className="status m-1 px-2 py-0.5 text-[11px] truncate text-[var(--text-2)]">
        {progress || done || files.projectState(target) || (locked ? 'Projects are kept here' : `Uploads go to ${where}`)}
      </p>

      <UploadInputs fileInput={fileInput} folderInput={folderInput} onPick={upload} />
      <ItemMenu menu={menu} files={files} on={actions} />
    </div>
  );
}
