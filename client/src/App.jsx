import { useState } from 'react';
import AppWindow from './AppWindow';
import BinApp from './BinApp';
import { DesktopIcons, Taskbar } from './Desktop';
import { dropPlace } from './dragDrop';
import FileExplorer from './FileExplorer';
import PixelIcon from './PixelIcon';
import RagApp from './RagApp';
import { useTheme } from './theme';
import { useFiles } from './useFiles';
import { useTabs } from './useTabs';
import bin from './icons/recycle-bin.png';
import folders from './icons/folder-pink.png';
import workspace from './icons/workspace.png';

// an app opens at full size, unless it has a `size`
const APPS = [
  { id: 'rag', title: 'FolderMind RAG', icon: workspace },
  { id: 'files', title: 'File Explorer', icon: folders },
  { id: 'bin', title: 'Bin', icon: bin, size: { w: 560, h: 420 } },
];

// The desktop: icons that open apps, and a taskbar with the ones that are open
export default function App() {
  const [theme, toggleTheme] = useTheme();
  const [windows, setWindows] = useState([]); // { id, minimized, maximized, turn }; the highest turn is on top
  const [searching, setSearching] = useState(() => window.innerWidth >= 1024);
  const tabs = useTabs();
  const files = useFiles(tabs.onChange);

  const visible = windows.filter((w) => !w.minimized);
  const activeId = visible.toSorted((a, b) => b.turn - a.turn)[0]?.id ?? null;
  const isCovered = (turn) => visible.some((w) => w.maximized && w.turn > turn);

  const show = (id) =>
    setWindows((all) => {
      const top = { minimized: false, turn: Math.max(0, ...all.map((w) => w.turn)) + 1 };
      return all.some((w) => w.id === id)
        ? all.map((w) => (w.id === id ? { ...w, ...top } : w))
        : [...all, { id, maximized: !APPS.find((app) => app.id === id).size, ...top }];
    });
  const change = (id, values) => setWindows((all) => all.map((w) => (w.id === id ? { ...w, ...values } : w)));
  const minimize = (id) => change(id, { minimized: true });
  const close = (id) => {
    setWindows((all) => all.filter((w) => w.id !== id));
    if (id === 'rag') tabs.clear();
  };

  const openFile = (file, path) => {
    tabs.open(file, path, true);
    show('rag');
  };

  const content = {
    rag: <RagApp files={files} tabs={tabs} searching={searching} onCloseSearch={() => setSearching(false)} />,
    files: <FileExplorer files={files} onOpenFile={openFile} />,
    bin: <BinApp files={files} />,
  };
  const searchButton = (
    <button
      type="button"
      aria-pressed={searching}
      onClick={() => setSearching(!searching)}
      className={`btn h-6 px-2 flex items-center gap-2 text-sm text-[var(--text)] cursor-pointer ${searching ? 'pressed' : ''}`}
    >
      <PixelIcon icon="search" size={16} />
      Search
    </button>
  );
  const open = windows.map((w) => ({ ...w, ...APPS.find((app) => app.id === w.id) }));

  return (
    <div className="desktop h-dvh flex flex-col">
      {/* clip, not hidden: focus in a window partly off the desktop must not scroll it */}
      <main className="relative isolate flex-1 min-h-0 overflow-clip">
        <DesktopIcons apps={APPS} counts={{ bin: files.binned.items.length }} drops={{ bin: dropPlace('bin', files) }} covered={isCovered(0)} onOpen={show} />
        {open.map(({ id, title, icon, size, turn, minimized, maximized }) => (
          <AppWindow
            key={id}
            title={title}
            icon={icon}
            order={APPS.findIndex((app) => app.id === id)}
            size={size}
            turn={turn}
            active={id === activeId}
            minimized={minimized}
            maximized={maximized}
            covered={isCovered(turn)}
            tools={id === 'rag' && searchButton}
            onActivate={() => show(id)}
            onMinimize={() => minimize(id)}
            onMaximize={(value) => change(id, { maximized: value })}
            onClose={() => close(id)}
          >
            {content[id]}
          </AppWindow>
        ))}
      </main>
      <Taskbar
        windows={open}
        activeId={activeId}
        theme={theme}
        onToggleTheme={toggleTheme}
        onSelect={(id) => (id === activeId ? minimize(id) : show(id))}
      />
    </div>
  );
}
