import { useEffect, useRef, useState } from 'react';
import { formatDate, formatSize, inProject, isLocked, isProject, isProjects, isShared, nameOf, takes } from './api';
import BinList from './BinList';
import { dragItem, dropPlace } from './dragDrop';
import ItemMenu from './ItemMenu';
import Icon from './Icon';
import { isIds, recall, remember } from './saved';
import { FileIcon, IconButton, Message } from './ui';
import UploadInputs from './UploadInputs';
import { listingOf, livePath } from './useFiles';
import { useMenu } from './useMenu';

const HOME = { path: [], bin: false };
const STATUS = { indexing: 'Indexing', failed: 'Indexing failed', skipped: 'Not searched' };

// One big icon. A click selects it, and a double-click, a tap or Enter opens it.
function Tile({ name, icon, title, note, selected, faded, dragging, onSelect, onOpen, onMenu }) {
  return (
    <li>
      <button
        {...dragging}
        type="button"
        title={title}
        aria-pressed={selected}
        onClick={(e) => {
          e.stopPropagation();
          onSelect();
          if (e.nativeEvent.pointerType === 'touch') onOpen();
        }}
        onDoubleClick={onOpen}
        onKeyDown={(e) => {
          if (e.key !== 'Enter') return;
          e.preventDefault();
          onOpen();
        }}
        onContextMenu={onMenu}
        className={`tile w-full h-full p-2 flex flex-col items-center gap-1.5 text-center cursor-pointer ${selected ? 'selected' : ''} ${faded ? 'opacity-45' : ''}`}
      >
        {icon}
        <span className="w-full text-xs leading-snug line-clamp-3 break-words">{name}</span>
        {note && <span className="text-[11px] text-[var(--text-2)]">{note}</span>}
      </button>
    </li>
  );
}

// The last place before a refresh. Its folders get their names from the server.
function firstTrail() {
  const { folders, bin } = recall('files.place', { folders: [], bin: false }, (value) => isIds(value?.folders));
  if (bin) return [HOME, { path: [], bin: true }];
  return folders.length ? [HOME, { path: folders.map((id) => ({ id })), bin: false }] : [HOME];
}

// Every folder in a window of its own, one at a time. `onOpenFile(file, path)`
// shows a file in the other app.
export default function FileExplorer({ files, onOpenFile }) {
  const { listings, watch, load, clipboard } = files;
  const [trail, setTrail] = useState(firstTrail); // places visited; the last one is shown
  const [selectedId, setSelectedId] = useState(null);
  const [menu, openMenu] = useMenu();
  const fileInput = useRef(null);
  const folderInput = useRef(null);

  const place = trail.at(-1);
  const path = livePath(listings, place.path);
  const folderId = path.at(-1)?.id ?? null;
  const listing = listingOf(listings, folderId);

  const shownIds = path.map((f) => f.id).join();
  useEffect(() => {
    watch('window', shownIds ? shownIds.split(',') : []);
    return () => watch('window', []);
  }, [watch, shownIds]);
  useEffect(() => {
    remember('files.place', { folders: shownIds ? shownIds.split(',') : [], bin: place.bin });
  }, [shownIds, place.bin]);

  const go = (next) => {
    setSelectedId(null);
    setTrail((all) => [...all, next]);
    if (next.path.length) load(next.path.at(-1).id);
  };
  const back = () => {
    const before = trail.at(-2);
    setSelectedId(null);
    setTrail(trail.slice(0, -1));
    if (before.path.length) load(before.path.at(-1).id);
  };
  const open = ({ type, item }) => {
    if (type === 'folder') go({ path: [...path, item], bin: false });
    else onOpenFile(item, path);
  };

  const actions = {
    open,
    newFolder: () => files.createFolder(path),
    uploadFiles: () => fileInput.current.click(),
    uploadFolder: () => folderInput.current.click(),
    // on a folder's own menu, paste goes into that folder
    paste: () => files.paste(menu?.type === 'folder' ? [...path, menu.item] : path),
    remove: (entry) => files.remove(entry),
  };

  // only known for folders that have been opened
  const isEmpty = (id) => {
    const inside = listings[id];
    return !!inside && !inside.error && !inside.folders.length && !inside.files.length;
  };
  const tile = (type, item) => (
    <Tile
      key={item.id}
      name={nameOf(item)}
      title={type === 'file' ? `${nameOf(item)} · ${formatSize(item.size_bytes)} · ${formatDate(item.created_at)}` : nameOf(item)}
      icon={type === 'folder' ? <Icon name={isProject(item) || isProjects(item) ? 'project' : isEmpty(item.id) ? 'folderEmpty' : 'folderOpen'} size={48} /> : <FileIcon name={nameOf(item)} size={48} />}
      note={STATUS[item.index_status]}
      selected={selectedId === item.id}
      faded={clipboard?.action === 'cut' && clipboard.item.id === item.id}
      dragging={{
        ...dragItem({ type, item, path }),
        ...(type === 'folder' && dropPlace([...path, item], files)),
      }}
      onSelect={() => setSelectedId(item.id)}
      onOpen={() => open({ type, item })}
      onMenu={(e) => {
        setSelectedId(item.id);
        openMenu(e, type, item, path);
      }}
    />
  );

  const locked = isLocked(path);
  const canPaste = clipboard && takes(path, clipboard);
  const count = place.bin ? files.binned.items.length : listing ? listing.folders.length + listing.files.length : 0;
  const crumb = 'px-1.5 h-full max-w-48 truncate hover:bg-[var(--hover)] cursor-pointer';

  return (
    <div className="flex-1 min-h-0 flex flex-col select-none">
      <div className="shrink-0 p-1 flex flex-wrap items-center gap-1">
        <IconButton icon="back" label="Back" disabled={trail.length < 2} onClick={back} />
        <IconButton
          icon="up"
          label="Up one folder"
          disabled={!path.length && !place.bin}
          onClick={() => go({ path: place.bin ? [] : path.slice(0, -1), bin: false })}
        />
        <nav aria-label="Folder path" className="sunken h-7 min-w-48 flex-1 flex items-center overflow-x-auto text-[13px] whitespace-nowrap">
          <button type="button" onClick={() => go(HOME)} {...dropPlace([], files)} className={`${crumb} shrink-0 flex items-center gap-1.5`}>
            <Icon name="computer" /> My files
          </button>
          {place.bin && <span className="px-1.5">› Bin</span>}
          {!place.bin && path.map((folder, i) => (
            <span key={folder.id} className="h-full flex items-center">
              ›
              <button type="button" onClick={() => go({ path: path.slice(0, i + 1), bin: false })} {...dropPlace(path.slice(0, i + 1), files)} className={crumb}>
                {folder.name ?? '…'}
              </button>
            </span>
          ))}
        </nav>
        {place.bin ? (
          <button type="button" disabled={!count} onClick={files.emptyBin} className="btn h-7 px-2 flex items-center gap-2 text-sm cursor-pointer disabled:opacity-40 disabled:cursor-default">
            <Icon name="empty" /> Empty the Bin
          </button>
        ) : (
          <>
            {canPaste && <IconButton icon="paste" label={`Paste "${nameOf(clipboard.item)}" here`} onClick={actions.paste} />}
            <IconButton icon="folderNew" label="New folder" disabled={locked} onClick={actions.newFolder} />
            <IconButton icon="upload" label="Upload files" disabled={locked || !!files.progress} onClick={actions.uploadFiles} />
            <IconButton icon="folderUp" label="Upload folder" disabled={locked || !!files.progress} onClick={actions.uploadFolder} />
            {files.isAdmin && (!path.length || isProjects(path.at(-1)) || (path.length === 1 && isShared(path[0]))) && <IconButton icon="project" label="Add a project" disabled={!!files.progress} onClick={files.addProject} />}
          </>
        )}
        <IconButton icon="refresh" label="Refresh" onClick={files.reload} />
      </div>

      <div
        onClick={() => setSelectedId(null)}
        onContextMenu={place.bin || (inProject(path) && !canPaste) ? undefined : openMenu}
        {...dropPlace(place.bin ? 'bin' : path, files)}
        className="sunken flex-1 min-h-0 mx-1 overflow-y-auto p-2"
      >
        {place.bin && <div className="max-w-2xl text-[13px]"><BinList files={files} /></div>}
        {!place.bin && !listing && <Message>Loading…</Message>}
        {!place.bin && listing?.error && <Message error>{listing.error}</Message>}
        {!place.bin && listing && !listing.error && (
          <>
            <ul aria-label="Folder contents" className="m-0 p-0 list-none grid grid-cols-[repeat(auto-fill,minmax(7rem,1fr))] gap-1">
              {listing.folders.map((folder) => tile('folder', folder))}
              {listing.files.map((file) => tile('file', file))}
              {!path.length && (
                <Tile
                  name="Bin"
                  title="Deleted files and folders"
                  icon={<Icon name={files.binned.items.length ? 'binFull' : 'bin'} size={48} />}
                  note={files.binned.items.length > 0 && `${files.binned.items.length} inside`}
                  selected={selectedId === 'bin'}
                  dragging={dropPlace('bin', files)}
                  onSelect={() => setSelectedId('bin')}
                  onOpen={() => go({ path: [], bin: true })}
                  onMenu={(e) => {
                    e.preventDefault(); // the Bin cannot be renamed, moved or deleted
                    e.stopPropagation();
                  }}
                />
              )}
            </ul>
            {!count && path.length > 0 && <Message>{isProjects(path.at(-1)) ? 'No projects yet.' : 'This folder is empty.'}{!inProject(path) && ' Right-click to add something.'}</Message>}
          </>
        )}
      </div>

      <p aria-live="polite" className="status m-1 px-2 py-0.5 text-[11px] truncate text-[var(--text-2)]">
        {files.progress || files.done || files.projectState(place.bin ? [] : path) || `${count} ${count === 1 ? 'item' : 'items'}`}
      </p>
      <UploadInputs fileInput={fileInput} folderInput={folderInput} onPick={(picked) => files.upload(picked, path)} />
      <ItemMenu menu={menu} files={files} on={actions} path={path} />
    </div>
  );
}
