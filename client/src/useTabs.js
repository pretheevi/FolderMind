import { useCallback, useEffect, useState } from 'react';
import { api, itemsPath } from './api';
import { isIds, recall, remember } from './saved';

const KEY = 'rag.tabs';
const NONE = { tabs: [], activeId: null };
const isTabs = (value) => Array.isArray(value?.tabs) && value.tabs.every((t) => typeof t?.id === 'string' && isIds(t.folders));

// The saved tabs, with their files as they are now. One whose file is no longer in
// its folder is left out. Fails when the server cannot be reached.
async function findTabs({ tabs, activeId }) {
  const listings = new Map();
  const list = (folderId) => {
    if (!listings.has(folderId)) listings.set(folderId, api(itemsPath(folderId)));
    return listings.get(folderId);
  };
  const find = async ({ id, folders, pinned }) => {
    const path = [];
    for (const folderId of folders) {
      const folder = (await list(path.at(-1)?.id)).folders.find((f) => f.id === folderId);
      if (!folder) return null;
      path.push(folder);
    }
    const file = (await list(path.at(-1)?.id)).files.find((f) => f.id === id);
    return file ? { file, path, pinned: !!pinned, unseen: true } : null;
  };
  const found = (await Promise.all(tabs.map(find))).filter(Boolean);
  return { tabs: found, activeId: found.some((t) => t.file.id === activeId) ? activeId : found.at(-1)?.file.id ?? null };
}

// a restored tab loads its file when it is first shown
const showActive = (view) =>
  view.tabs.some((t) => t.unseen && t.file.id === view.activeId)
    ? { ...view, tabs: view.tabs.map((t) => (t.file.id === view.activeId ? { ...t, unseen: false } : t)) }
    : view;

// The open files. One tab may be temporary (italic): the next single click replaces it.
export function useTabs() {
  const [{ tabs, activeId }, setRaw] = useState(NONE);
  const [saved, setSaved] = useState(() => recall(KEY, NONE, isTabs)); // null once they are back
  const setView = useCallback((next) => setRaw((view) => showActive(next(view))), []);

  useEffect(() => {
    if (!saved) return undefined;
    let timer;
    let stopped = false;
    const restore = async () => {
      try {
        const found = saved.tabs.length ? await findTabs(saved) : NONE;
        if (stopped) return;
        // files opened in the meantime stay
        setView((view) => ({
          tabs: [...found.tabs.filter((t) => !view.tabs.some((v) => v.file.id === t.file.id)), ...view.tabs],
          activeId: view.activeId ?? found.activeId,
        }));
        setSaved(null);
      } catch {
        if (!stopped) timer = setTimeout(restore, 3000); // the server may still be starting
      }
    };
    restore();
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [saved, setView]);

  useEffect(() => {
    if (saved) return;
    remember(KEY, { tabs: tabs.map((t) => ({ id: t.file.id, folders: t.path.map((f) => f.id), pinned: t.pinned })), activeId });
  }, [saved, tabs, activeId]);

  const open = (file, path, pinned, target) =>
    setView(({ tabs }) => {
      const tab = { file, path, pinned, target };
      const at = tabs.findIndex((t) => t.file.id === file.id);
      let next;
      if (at >= 0) next = tabs.map((t, i) => (i === at ? { ...t, pinned: t.pinned || pinned, target: target ?? t.target } : t));
      else {
        const temporary = tabs.findIndex((t) => !t.pinned);
        next = temporary >= 0 && !pinned ? tabs.map((t, i) => (i === temporary ? tab : t)) : [...tabs, tab];
      }
      return { tabs: next, activeId: file.id };
    });

  const close = (id) =>
    setView(({ tabs, activeId }) => {
      const at = tabs.findIndex((t) => t.file.id === id);
      const next = tabs.filter((t) => t.file.id !== id);
      return { tabs: next, activeId: activeId === id ? (next[at] ?? next[at - 1])?.file.id ?? null : activeId };
    });

  const pin = (id) =>
    setView((v) => ({ ...v, tabs: v.tabs.map((t) => (t.file.id === id ? { ...t, pinned: true } : t)) }));

  // `useFiles` reports renames, moves and deletes
  const onChange = useCallback((change) => {
    setView((view) => {
      const { tabs, activeId } = view;
      if (change.type === 'delete') {
        const next = tabs.filter((t) => t.file.id !== change.id && !t.path.some((p) => p.id === change.id));
        if (next.length === tabs.length) return view;
        return { tabs: next, activeId: next.some((t) => t.file.id === activeId) ? activeId : next.at(-1)?.file.id ?? null };
      }
      if (change.type === 'move') {
        const moved = (t) => {
          if (t.file.id === change.id) return change.path;
          const at = t.path.findIndex((folder) => folder.id === change.id); // or a folder around it
          return at < 0 ? t.path : [...change.path, ...t.path.slice(at)];
        };
        return { activeId, tabs: tabs.map((t) => ({ ...t, path: moved(t) })) };
      }
      const { file } = change;
      const stale = tabs.some(
        (t) => t.file.id === file.id &&
          (t.file.display_name !== file.display_name || t.file.index_status !== file.index_status ||
            t.file.content_hash !== file.content_hash),
      );
      return stale ? { activeId, tabs: tabs.map((t) => (t.file.id === file.id ? { ...t, file } : t)) } : view;
    });
  }, [setView]);

  const show = (id) => setView((v) => ({ ...v, activeId: id }));
  const clear = () => {
    setSaved(null);
    setView(() => NONE);
  };

  return { tabs, activeId, open, close, pin, show, clear, onChange };
}
