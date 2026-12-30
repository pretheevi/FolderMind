import { drag } from './drag';

// The bar between two panels. `onWidth` gets the new width of the panel on its left, or
// with `after` on its right. The other panels keep at least 240 pixels.
export default function Splitter({ label, after, onWidth }) {
  const start = (e) => {
    const bar = e.currentTarget;
    const panel = after ? bar.nextElementSibling : bar.previousElementSibling;
    const width = panel.offsetWidth;
    const widest = bar.parentElement.offsetWidth - 240;
    drag(e, (moved) => onWidth(Math.max(160, Math.min(width + (after ? -moved : moved), widest))));
  };
  return (
    <div
      role="separator"
      aria-orientation="vertical"
      aria-label={label}
      onPointerDown={start}
      className="w-1.5 shrink-0 touch-none cursor-col-resize hover:bg-[var(--pink)]"
    />
  );
}
