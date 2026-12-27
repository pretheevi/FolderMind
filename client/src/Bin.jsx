import { useState } from 'react';
import BinList from './BinList';
import { dropPlace } from './dragDrop';
import PixelIcon from './PixelIcon';
import { IconButton } from './ui';
import bin from './icons/recycle-bin.png';

// The Bin below the folder tree, opened by a click
export default function Bin({ files }) {
  const [open, setOpen] = useState(false);
  const count = files.binned.items.length;

  return (
    <section aria-label="Bin" {...dropPlace('bin', files)} className="sunken shrink-0 mx-1 mt-1 text-[13px]">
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
          {count > 0 && <span className="text-xs text-[var(--text-2)]">({count})</span>}
        </button>
        <IconButton icon="empty" label="Empty the Bin" disabled={!count} onClick={files.emptyBin} />
      </div>
      {open && (
        <div className="max-h-48 overflow-y-auto border-t border-[var(--border)] py-0.5">
          <BinList files={files} />
        </div>
      )}
    </section>
  );
}
