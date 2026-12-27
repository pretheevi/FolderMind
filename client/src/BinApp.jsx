import BinList from './BinList';
import { dropPlace } from './dragDrop';
import PixelIcon from './PixelIcon';
import { IconButton } from './ui';

// The Bin in a window of its own
export default function BinApp({ files }) {
  const count = files.binned.items.length;
  return (
    <div className="flex-1 min-h-0 flex flex-col">
      <div className="shrink-0 p-1 flex items-center gap-1">
        <button type="button" disabled={!count} onClick={files.emptyBin} className="btn h-7 mr-auto px-2 flex items-center gap-2 text-sm cursor-pointer disabled:opacity-40 disabled:cursor-default">
          <PixelIcon icon="empty" /> Empty the Bin
        </button>
        <IconButton icon="refresh" label="Refresh" onClick={files.reload} />
      </div>
      <div {...dropPlace('bin', files)} className="sunken flex-1 min-h-0 mx-1 overflow-y-auto py-1 text-[13px]">
        <BinList files={files} />
      </div>
      <p aria-live="polite" className="status m-1 px-2 py-0.5 text-[11px] truncate text-[var(--text-2)]">
        {files.done || `${count} ${count === 1 ? 'item' : 'items'}`}
      </p>
    </div>
  );
}
