import { useState } from 'react';
import { formatDate } from './api';
import PixelIcon from './PixelIcon';
import { FileIcon, IconButton } from './ui';
import bin from './icons/recycle-bin.png';
import folderIcon from './icons/folder.png';

// Deleted files and folders, below the tree. Each can go back or be deleted for good.
export default function Bin({ items, error, onRestore, onDelete, onEmpty }) {
  const [open, setOpen] = useState(false);

  return (
    <section aria-label="Bin" className="sunken shrink-0 mx-1 mt-1 text-[13px]">
      <div className="h-8 pr-0.5 flex items-center">
        <button
          type="button"
          aria-expanded={open}
          onClick={() => setOpen(!open)}
          className="h-full min-w-0 flex-1 pl-2 flex items-center gap-1.5 text-left cursor-pointer hover:bg-[var(--hover)]"
        >
          <span aria-hidden="true" className={`expander ${open ? 'open' : ''}`} />
          <PixelIcon icon={bin} size={20} />
          <span>Bin</span>
          {items.length > 0 && <span className="text-xs text-[var(--text-2)]">({items.length})</span>}
        </button>
        <IconButton icon="empty" label="Empty the Bin" disabled={!items.length} onClick={onEmpty} />
      </div>
      {open && (
        <div className="max-h-48 overflow-y-auto border-t border-[var(--border)] py-0.5">
          {error && <p className="m-0 px-3 py-1 text-xs text-[var(--danger)]">{error}</p>}
          {!error && !items.length && (
            <p className="m-0 px-3 py-1 text-xs text-[var(--text-3)]">The Bin is empty</p>
          )}
          <ul className="m-0 p-0 list-none">
            {items.map((item) => (
              <li
                key={item.id}
                title={`${item.name}\nFrom ${item.old_path} · deleted ${formatDate(item.deleted_at)}`}
                className="pl-2 pr-0.5 py-0.5 flex items-center gap-1.5 hover:bg-[var(--hover)]"
              >
                {item.type === 'folder' ? <PixelIcon icon={folderIcon} size={20} /> : <FileIcon name={item.name} />}
                <span className="min-w-0 mr-auto leading-tight">
                  <span className="block truncate">{item.name}</span>
                  <span className="block truncate text-[11px] text-[var(--text-2)]">{item.old_path}</span>
                </span>
                <IconButton icon="restore" label={`Restore ${item.name} to ${item.old_path}`} onClick={() => onRestore(item)} />
                <IconButton icon="empty" label={`Delete ${item.name} permanently`} onClick={() => onDelete(item)} />
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
