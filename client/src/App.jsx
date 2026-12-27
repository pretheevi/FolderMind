import { useState } from 'react';
import AppWindow from './AppWindow';
import { DesktopIcons, Taskbar } from './Desktop';
import FileExplorer from './FileExplorer';
import PixelIcon from './PixelIcon';
import RagApp from './RagApp';
import { useTheme } from './theme';
import { useFiles } from './useFiles';
import { useTabs } from './useTabs';
import folders from './icons/folder-pink.png';
import workspace from './icons/workspace.png';

const APPS = [
  { id: 'rag', title: 'FolderMind RAG', icon: workspace },
  { id: 'files', title: 'File Explorer', icon: folders },
];

// The desktop: icons that open apps, and a taskbar with the ones that are open
export default function App() {
  const [theme, toggleTheme] = useTheme();
  const [windows, setWindows] = useState([]); // { id, minimized, turn }; the highest turn is on top
  const [searching, setSearching] = useState(() => window.innerWidth >= 1024);
  const tabs = useTabs();
  const files = useFiles(tabs.onChange);

  const activeId = windows.filter((w) => !w.minimized).sort((a, b) => b.turn - a.turn)[0]?.id ?? null;

  const show = (id) =>
    setWindows((all) => {
      const top = { id, minimized: false, turn: Math.max(0, ...all.map((w) => w.turn)) + 1 };
      return all.some((w) => w.id === id) ? all.map((w) => (w.id === id ? top : w)) : [...all, top];
    });
  const minimize = (id) => setWindows((all) => all.map((w) => (w.id === id ? { ...w, minimized: true } : w)));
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
  const open = windows.map((w) => APPS.find((app) => app.id === w.id));

  return (
    <div className="desktop h-dvh flex flex-col">
      <main className="relative flex-1 min-h-0">
        <DesktopIcons apps={APPS} covered={!!activeId} onOpen={show} />
        {open.map(({ id, title, icon }) => (
          <AppWindow
            key={id}
            title={title}
            icon={icon}
            active={id === activeId}
            tools={id === 'rag' && searchButton}
            onMinimize={() => minimize(id)}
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
