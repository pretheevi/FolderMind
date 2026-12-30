import AccountApp from './AccountApp';
import { fileUrl } from './api';
import AppWindow from './AppWindow';
import BinApp from './BinApp';
import { DesktopIcons, Taskbar } from './Desktop';
import { dropPlace } from './dragDrop';
import FileExplorer from './FileExplorer';
import FileMapApp from './FileMapApp';
import Icon from './Icon';
import RagApp from './RagApp';
import { forget, useSaved } from './saved';
import { shownSheet } from './shownSheet';
import { useFiles } from './useFiles';
import TestRunnerApp from './TestRunnerApp';
import { useTabs } from './useTabs';
import VideoApp from './VideoApp';

// an app opens at full size, unless it has a `size`
const APPS = [
  { id: 'rag', title: 'FolderMind RAG', icon: 'rag' },
  { id: 'files', title: 'File Explorer', icon: 'files' },
  { id: 'video', title: 'Video Player', icon: 'player', size: { w: 900, h: 560 } },
  { id: 'tests', title: 'Test Runner', icon: 'tests', size: { w: 960, h: 600 } },
  { id: 'map', title: 'File Map', icon: 'map' },
  { id: 'account', title: 'Account', icon: 'account', size: { w: 640, h: 540 } },
  { id: 'bin', title: 'Bin', icon: 'bin', size: { w: 560, h: 420 } },
];

const isWindows = (value) =>
  Array.isArray(value) &&
  value.every((w) => APPS.some((app) => app.id === w?.id) && Number.isFinite(w.turn)) &&
  new Set(value.map((w) => w.id)).size === value.length;

// The desktop: icons that open apps, and a taskbar with the ones that are open
export default function App({ user, onLogOut }) {
  const [windows, setWindows] = useSaved('windows', [], isWindows); // { id, minimized, maximized, turn }; the highest turn is on top
  const [searching, setSearching] = useSaved('searching', window.innerWidth >= 1024, (value) => typeof value === 'boolean');
  const tabs = useTabs();
  const [video, setVideo] = useSaved('video.selected', '', (value) => typeof value === 'string'); // the one in the player
  const playVideo = (file) => {
    setVideo(file.id);
    show('video');
  };
  const [wallpaper, setWallpaper] = useSaved('wallpaper', '', (value) => typeof value === 'string'); // a file id
  // the sheet in the Test Runner: "file id/position", or from a menu "file id#sheet name"
  const [testSheet, setTestSheet] = useSaved('tests.sheet', '', (value) => typeof value === 'string');
  const runTests = (file) => {
    setTestSheet(`${file.id}#${shownSheet(file.id) ?? ''}`); // the sheet seen in the preview
    show('tests');
  };
  const files = { ...useFiles(tabs.onChange), isAdmin: user.role === 'admin', playVideo, runTests, wallpaper, setWallpaper };

  const withIcon = (app) => (app.id === 'bin' && files.binned.items.length ? { ...app, icon: 'binFull' } : app);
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
    forget(id); // it starts afresh next time
    if (id === 'rag') tabs.clear();
    if (id === 'video') setVideo('');
    if (id === 'tests') setTestSheet('');
  };

  const openFile = (file, path, target) => {
    tabs.open(file, path, true, target);
    show('rag');
  };

  const content = {
    rag: <RagApp files={files} tabs={tabs} searching={searching} onCloseSearch={() => setSearching(false)} />,
    files: <FileExplorer files={files} onOpenFile={openFile} />,
    bin: <BinApp files={files} />,
    account: <AccountApp user={user} />,
    map: <FileMapApp files={files} onOpenFile={openFile} />,
    tests: <TestRunnerApp files={files} chosen={testSheet} onChoose={setTestSheet} />,
    video: <VideoApp files={files} selected={video} onSelect={setVideo} />,
  };
  const searchButton = (
    <button
      type="button"
      aria-pressed={searching}
      onClick={() => setSearching(!searching)}
      className={`btn h-6 px-2 flex items-center gap-2 text-sm text-[var(--text)] cursor-pointer ${searching ? 'pressed' : ''}`}
    >
      <Icon name="search" size={16} />
      Search
    </button>
  );
  const open = windows.map((w) => ({ ...w, ...withIcon(APPS.find((app) => app.id === w.id)) }));

  return (
    <div className="desktop h-dvh flex flex-col">
      {/* clip, not hidden: focus in a window partly off the desktop must not scroll it */}
      <main
        className={`relative isolate flex-1 min-h-0 overflow-clip ${wallpaper ? 'wallpaper bg-cover bg-center' : ''}`}
        style={wallpaper ? { backgroundImage: `url("${fileUrl(wallpaper)}")` } : undefined}
      >
        <DesktopIcons apps={APPS.map(withIcon)} counts={{ bin: files.binned.items.length }} drops={{ bin: dropPlace('bin', files) }} covered={isCovered(0)} onOpen={show} />
        {open.map(({ id, title, icon, size, turn, minimized, maximized }) => (
          <AppWindow
            key={id}
            id={id}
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
        user={user}
        onLogOut={onLogOut}
        onRemoveWallpaper={wallpaper ? () => setWallpaper('') : undefined}
        windows={open}
        activeId={activeId}
        onSelect={(id) => (id === activeId ? minimize(id) : show(id))}
      />
    </div>
  );
}
