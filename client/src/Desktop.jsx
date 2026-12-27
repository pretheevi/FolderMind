import { useEffect, useRef, useState } from 'react';
import PixelIcon from './PixelIcon';
import heart from './icons/heart.png';

// `drops` holds what makes an icon receive files, and `counts` a number to show beside a name, by app id.
// Double-click, tap or Enter opens an app, as on a real desktop
export function DesktopIcons({ apps, counts, drops, covered, onOpen }) {
  const [selected, setSelected] = useState(null);
  return (
    <div inert={covered} onClick={() => setSelected(null)} className="absolute inset-0 p-4">
      <ul aria-label="Apps" className="m-0 p-0 list-none flex flex-col items-start gap-4">
        {apps.map(({ id, title, icon }) => (
          <li key={id}>
            <button
              {...drops[id]}
              type="button"
              title={`Double-click to open ${title}`}
              onClick={(e) => {
                e.stopPropagation();
                setSelected(id);
                if (e.nativeEvent.pointerType === 'touch') onOpen(id);
              }}
              onDoubleClick={() => onOpen(id)}
              onKeyDown={(e) => {
                if (e.key !== 'Enter') return;
                e.preventDefault();
                onOpen(id);
              }}
              className={`desktop-icon w-28 p-1 flex flex-col items-center gap-1.5 cursor-pointer ${selected === id ? 'selected' : ''}`}
            >
              <PixelIcon icon={icon} size={64} />
              <span className="label px-1.5 py-0.5 text-sm leading-tight">
                {title}{counts[id] > 0 && ` (${counts[id]})`}
              </span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

function Clock() {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(timer);
  }, []);
  return (
    <time title={now.toLocaleDateString(undefined, { dateStyle: 'full' })} className="status shrink-0 px-2 py-0.5 text-xs tabular-nums">
      {now.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' })}
    </time>
  );
}

// `windows` are the open apps; a click brings one up, or minimizes the one on top
export function Taskbar({ windows, activeId, theme, onToggleTheme, onSelect }) {
  // a file held over a button brings its window up, to drop the file there
  const waiting = useRef(null);
  const wait = (id) => {
    clearTimeout(waiting.current);
    if (id !== activeId) waiting.current = setTimeout(() => onSelect(id), 500);
  };
  const stop = () => clearTimeout(waiting.current);

  return (
    <footer className="menubar h-10 shrink-0 px-2 flex items-center gap-2">
      <PixelIcon icon={heart} size={20} />
      <h1 className="m-0 mr-1 text-lg font-medium max-sm:hidden">FolderMind</h1>
      <nav aria-label="Open apps" className="min-w-0 flex-1 flex gap-1">
        {windows.map(({ id, title, icon }) => (
          <button
            key={id}
            type="button"
            title={title}
            aria-pressed={id === activeId}
            onClick={() => onSelect(id)}
            onDragEnter={() => wait(id)}
            onDragLeave={(e) => !e.currentTarget.contains(e.relatedTarget) && stop()}
            onDrop={stop}
            className={`btn h-7 min-w-0 w-44 px-2 flex items-center gap-2 text-sm cursor-pointer ${id === activeId ? 'pressed' : ''}`}
          >
            <PixelIcon icon={icon} size={18} />
            <span className="truncate">{title}</span>
          </button>
        ))}
      </nav>
      <button type="button" onClick={onToggleTheme} className="btn h-7 shrink-0 px-2 flex items-center gap-2 text-sm cursor-pointer">
        <PixelIcon icon={theme === 'dark' ? 'sun' : 'moon'} />
        <span className="max-sm:sr-only">{theme === 'dark' ? 'Light mode' : 'Dark mode'}</span>
      </button>
      <Clock />
    </footer>
  );
}
