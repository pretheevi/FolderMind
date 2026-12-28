import { useEffect, useRef } from 'react';
import { X } from 'lucide-react';
import { drag } from './drag';
import Icon from './Icon';
import { useSaved } from './saved';

const BUTTON = 'btn icon-btn size-6 shrink-0 grid place-items-center text-[var(--text)] cursor-pointer';
const NARROWEST = 380;
const LOWEST = 280;
const REACHABLE = 80; // this much of a window always stays on the desktop

// where each edge and corner can be grabbed
const EDGES = {
  n: 'inset-x-0 -top-1 h-2 cursor-ns-resize',
  s: 'inset-x-0 -bottom-1 h-2 cursor-ns-resize',
  w: 'inset-y-0 -left-1 w-2 cursor-ew-resize',
  e: 'inset-y-0 -right-1 w-2 cursor-ew-resize',
  nw: '-top-1 -left-1 size-3 cursor-nwse-resize',
  se: '-bottom-1 -right-1 size-3 cursor-nwse-resize',
  ne: '-top-1 -right-1 size-3 cursor-nesw-resize',
  sw: '-bottom-1 -left-1 size-3 cursor-nesw-resize',
};

// The size and place of a window that does not fill the desktop; each opens a bit lower
const firstBox = (order, size) => {
  const w = size?.w ?? Math.max(NARROWEST, Math.round(window.innerWidth * 0.7));
  const h = size?.h ?? Math.max(LOWEST, Math.round(window.innerHeight * 0.75));
  return { x: Math.max(0, Math.min(140 + order * 48, window.innerWidth - w)), y: 24 + order * 40, w, h };
};

const isBox = (value) => ['x', 'y', 'w', 'h'].every((side) => Number.isFinite(value?.[side]));

// The frame of an app: move it by the title bar, resize it by its edges. A minimized
// window stays loaded, so it comes back from the taskbar as it was. `covered` is true
// below a maximized window. `tools` are extra buttons in the title bar.
export default function AppWindow({
  id, title, icon, order, size, turn, active, minimized, maximized, covered, tools,
  onActivate, onMinimize, onMaximize, onClose, children,
}) {
  const frame = useRef(null);
  const [box, setBox] = useSaved(`${id}.box`, firstBox(order, size), isBox);

  useEffect(() => {
    if (active && !frame.current.contains(document.activeElement)) frame.current.focus();
  }, [active]);

  const now = () => {
    const { offsetLeft: x, offsetTop: y, offsetWidth: w, offsetHeight: h, offsetParent: desk } = frame.current;
    return { x, y, w, h, deskW: desk.clientWidth, deskH: desk.clientHeight };
  };

  const move = (e) => {
    if (e.button !== 0 || e.target.closest('button')) return;
    const { x, y, deskW } = now();
    // a maximized window comes loose when it is dragged, with its title bar under the pointer
    let loose = !maximized;
    const from = loose ? { x, y } : { x: e.clientX - Math.min(box.w, deskW) * (e.clientX / deskW), y: 0 };
    drag(e, (dx, dy) => {
      if (!loose) {
        if (Math.hypot(dx, dy) < 6) return;
        loose = true;
        onMaximize(false);
      }
      setBox((b) => ({ ...b, x: from.x + dx, y: Math.max(0, from.y + dy) }));
    });
  };

  const resize = (e) => {
    if (e.button !== 0) return;
    const { edge } = e.currentTarget.dataset;
    const { x, y, w, h, deskW, deskH } = now();
    drag(e, (dx, dy) => {
      const next = { x, y, w, h };
      if (edge.includes('e')) next.w = Math.max(NARROWEST, Math.min(w + dx, deskW));
      if (edge.includes('s')) next.h = Math.max(LOWEST, Math.min(h + dy, deskH));
      // the opposite edge stays where it is
      if (edge.includes('w')) {
        next.w = Math.max(NARROWEST, Math.min(w - dx, deskW));
        next.x = x + w - next.w;
      }
      if (edge.includes('n')) {
        next.h = Math.max(LOWEST, Math.min(h - dy, y + h, deskH));
        next.y = y + h - next.h;
      }
      setBox(next);
    });
  };

  // the browser may get smaller later, so the limits are kept in the style
  const place = {
    width: `min(${box.w}px, 100%)`,
    height: `min(${box.h}px, 100%)`,
    left: `clamp(${REACHABLE - box.w}px, ${box.x}px, 100% - ${REACHABLE}px)`,
    top: `clamp(0px, ${box.y}px, 100% - 2.25rem)`,
  };
  const sizeLabel = maximized ? 'Restore' : 'Maximize';

  return (
    <section
      ref={frame}
      tabIndex={-1}
      aria-label={title}
      inert={covered}
      onPointerDownCapture={() => !active && onActivate()}
      style={{ zIndex: turn, ...(maximized ? {} : place) }}
      className={`window app-window absolute flex-col ${active ? 'active' : ''} ${maximized ? 'inset-0' : ''} ${minimized ? 'hidden' : 'flex'}`}
    >
      <div className="titlebar tall select-none touch-none" onPointerDown={move} onDoubleClick={(e) => !e.target.closest('button') && onMaximize(!maximized)}>
        <Icon name={icon} size={20} />
        <h2 className="m-0 mr-auto truncate text-base font-medium">{title}</h2>
        {tools}
        <button type="button" title="Minimize to the taskbar" aria-label={`Minimize ${title}`} onClick={onMinimize} className={BUTTON}>
          <Icon name="minimize" size={14} />
        </button>
        <button type="button" title={sizeLabel} aria-label={`${sizeLabel} ${title}`} onClick={() => onMaximize(!maximized)} className={BUTTON}>
          <Icon name={maximized ? 'unmaximize' : 'maximize'} size={14} />
        </button>
        <button type="button" title="Close" aria-label={`Close ${title}`} onClick={onClose} className={BUTTON}>
          <X size={14} />
        </button>
      </div>
      {children}
      {!maximized && Object.entries(EDGES).map(([edge, look]) => (
        <div key={edge} data-edge={edge} onPointerDown={resize} className={`absolute z-50 touch-none ${look}`} />
      ))}
    </section>
  );
}
