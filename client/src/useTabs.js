import { useCallback, useState } from 'react';

// The open files. One tab may be temporary (italic): the next single click replaces it.
export function useTabs() {
  const [{ tabs, activeId }, setView] = useState({ tabs: [], activeId: null });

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
        return { activeId, tabs: tabs.map((t) => (t.file.id === change.id ? { ...t, path: change.path } : t)) };
      }
      const { file } = change;
      const stale = tabs.some(
        (t) => t.file.id === file.id &&
          (t.file.display_name !== file.display_name || t.file.index_status !== file.index_status ||
            t.file.content_hash !== file.content_hash),
      );
      return stale ? { activeId, tabs: tabs.map((t) => (t.file.id === file.id ? { ...t, file } : t)) } : view;
    });
  }, []);

  const show = (id) => setView((v) => ({ ...v, activeId: id }));
  const clear = () => setView({ tabs: [], activeId: null });

  return { tabs, activeId, open, close, pin, show, clear, onChange };
}
