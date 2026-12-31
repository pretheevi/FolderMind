import { useCallback, useEffect, useRef, useState } from 'react';
import { api, describeProject, itemsPath, nameOf, isShared, SHARED_ID } from './api';
import { ask } from './ask';

const ROOT = 'root';
const keyOf = (folderId) => folderId ?? ROOT;
export const listingOf = (listings, folderId) => listings[keyOf(folderId)];

// The folders of `path` as they are now. It ends where one was moved or deleted.
export function livePath(listings, path) {
  const live = [];
  for (const folder of path) {
    const listing = listingOf(listings, live.at(-1)?.id);
    const known = listing && !listing.error;
    const found = known ? listing.folders.find((f) => f.id === folder.id) : folder;
    if (!found) break;
    live.push(found);
  }
  return live;
}

// Folders, files and the Bin, and everything that can be done with them. Every
// window uses the same ones, so a change in one shows in all. `onChange` tells the
// tabs that an item was updated, moved or deleted. A `target` is a list of folders,
// from the root to the one that receives something.
// not worth sending: the server does not keep them
const NOT_SENT = ['.git', 'node_modules', 'venv', '.venv', '__pycache__', 'dist', 'build', 'target'];

export function useFiles(onChange) {
  const [listings, setListings] = useState({}); // folder id (or root) -> { folders, files, error }
  const [binned, setBinned] = useState({ items: [], error: '' });
  const [projects, setProjects] = useState([]);
  const [clipboard, setClipboard] = useState(null); // { action, type, item }
  const [progress, setProgress] = useState('');
  const [done, setDone] = useState(''); // what just happened, shown for a while
  const revisions = useRef(''); // of the projects, as last seen
  const watched = useRef({}); // window -> ids of the folders it shows

  const load = useCallback(async (folderId) => {
    let listing;
    try {
      const { folders = [], files = [] } = await api(itemsPath(folderId));
      listing = { folders, files, error: '' };
    } catch (err) {
      listing = { folders: [], files: [], error: err.message };
    }
    setListings((all) => ({ ...all, [keyOf(folderId)]: listing }));
  }, []);

  const loadBin = useCallback(
    () => api('/bin')
      .then((items) => setBinned({ items, error: '' }))
      .catch((err) => setBinned({ items: [], error: err.message })),
    [],
  );

  // true when a project has changed since the last call
  const loadProjects = useCallback(async () => {
    try {
      const all = await api('/projects');
      const now = all.map((p) => `${p.id} ${p.revision}`).join();
      const changed = now !== revisions.current;
      revisions.current = now;
      setProjects(all);
      return changed;
    } catch {
      return false; // the folder list shows that the server is not there
    }
  }, []);

  const reload = useCallback(
    () => Promise.all([loadBin(), loadProjects(), ...[...new Set([null, ...Object.values(watched.current).flat()])].map(load)]),
    [load, loadBin, loadProjects],
  );

  // a window says which folders it shows, so that they stay up to date
  const watch = useCallback((window, folderIds) => {
    watched.current[window] = folderIds;
  }, []);

  useEffect(() => {
    // after the first drawing, which shows "Loading…"
    const first = setTimeout(reload);
    return () => clearTimeout(first);
  }, [reload]);

  // While any file is indexing, refresh quietly
  const indexing = Object.values(listings).some((l) => l.files.some((f) => f.index_status === 'indexing'));
  useEffect(() => {
    if (!indexing) return undefined;
    const timer = setInterval(reload, 3000);
    return () => clearInterval(timer);
  }, [indexing, reload]);

  // Project files are edited outside this app, so look for changes while it is visible
  const following = projects.length > 0;
  useEffect(() => {
    if (!following) return undefined;
    const timer = setInterval(async () => {
      if (!document.hidden && (await loadProjects())) reload();
    }, 3000);
    return () => clearInterval(timer);
  }, [following, loadProjects, reload]);

  // tabs show the latest name and status of their file
  useEffect(() => {
    Object.values(listings).forEach((l) => l.files.forEach((file) => onChange({ type: 'update', file })));
  }, [listings, onChange]);

  useEffect(() => {
    if (!done) return undefined;
    const timer = setTimeout(() => setDone(''), 6000);
    return () => clearTimeout(timer);
  }, [done]);

  // Runs a change, reports failures, then reloads. True when it worked.
  const run = async (action) => {
    try {
      await action();
      return true;
    } catch (err) {
      window.alert(err.message);
      return false;
    } finally {
      await reload();
    }
  };

  const createFolder = async (target) => {
    const name = (await ask('New folder name:'))?.trim();
    if (!name) return false;
    return run(() => api('/folders/', { method: 'POST', body: { name, parent_id: target.at(-1)?.id ?? null } }));
  };

  const upload = async (picked, target) => {
    if (!picked.length) return;
    await run(async () => {
      const made = new Map(); // "parent/name" -> folder id
      const failed = [];
      try {
        for (const [index, file] of picked.entries()) {
          setProgress(`Uploading ${index + 1} of ${picked.length}…`);
          // empty for single files, "Folder/Sub/file.txt" for a folder upload
          const dirs = file.folders ?? file.webkitRelativePath.split('/').slice(0, -1);
          let parentId = target.at(-1)?.id ?? null;
          for (const name of dirs) {
            const key = `${parentId}/${name}`;
            if (!made.has(key)) {
              const listing = await api(itemsPath(parentId));
              const found =
                listing.folders.find((f) => f.name === name) ??
                (await api('/folders/', { method: 'POST', body: { name, parent_id: parentId } }));
              made.set(key, found.id);
            }
            parentId = made.get(key);
          }
          const body = new FormData();
          // without the third argument, folder uploads send "Folder/Sub/file" as the name
          body.append('file', file, file.name);
          if (parentId) body.append('folder_id', parentId);
          // one unsupported file must not stop the rest of a folder
          await api('/files/upload', { method: 'POST', body }).catch((err) =>
            failed.push(`${file.name}: ${err.message}`),
          );
        }
      } finally {
        setProgress('');
      }
      if (failed.length) throw new Error(`Not uploaded:\n${failed.join('\n')}`);
    });
  };

  const rename = async ({ type, item }) => {
    const name = (await ask(`Rename ${type}:`, nameOf(item)))?.trim();
    if (name && name !== nameOf(item)) {
      run(() => api(`/${type}s/${item.id}/rename`, { method: 'PATCH', body: { name } }));
    }
  };

  const remove = ({ type, item }) =>
    run(async () => {
      await api(`/${type}s/${item.id}`, { method: 'DELETE' });
      onChange({ type: 'delete', id: item.id });
      if (clipboard?.item.id === item.id) setClipboard(null);
      setDone(`Moved "${nameOf(item)}" to the Bin`);
    });

  const move = async ({ type, item }, target) => {
    if (type === 'folder' && target.some((p) => p.id === item.id)) {
      window.alert("A folder can't be moved into itself.");
      return;
    }
    await run(async () => {
      await api(`/${type}s/${item.id}/move`, { method: 'PATCH', body: { target_folder_id: target.at(-1)?.id ?? null } });
      onChange({ type: 'move', id: item.id, path: target });
      if (clipboard?.item.id === item.id) setClipboard(null);
      setDone(`Moved "${nameOf(item)}" to /${target.map((p) => p.name).join('/')}`);
    });
  };

  const paste = async (target) => {
    const { action, item } = clipboard;
    if (action === 'cut') await move(clipboard, target);
    else {
      const body = { target_folder_id: target.at(-1)?.id ?? null };
      await run(() => api(`/files/${item.id}/copy`, { method: 'POST', body }));
    }
  };

  // Paste this into a question to limit the search to one folder
  const copyPath = ({ item, path }) => {
    const fullPath = '/' + [...path, item].map((p) => p.name).join('/');
    navigator.clipboard.writeText(fullPath).catch(() => window.alert('Could not copy the path.'));
  };

  const restore = (item) =>
    run(async () => {
      const { name } = await api(`/bin/${item.id}/restore`, { method: 'POST' });
      setDone(`Restored "${name}" to ${item.old_path}`);
    });

  // `path` is one item in the Bin, or the whole Bin
  const deleteForGood = (path, question) => {
    if (!window.confirm(`${question}\nThis can't be undone.`)) return;
    run(async () => {
      const { not_deleted: kept } = await api(path, { method: 'DELETE' });
      if (kept.length) throw new Error(`Still in the Bin, because another program is using them:\n${kept.join('\n')}`);
      setDone('Deleted permanently');
    });
  };
  const deleteBinned = (item) =>
    deleteForGood(`/bin/${item.id}`, `Delete "${item.name}"${item.type === 'folder' ? ' and everything in it' : ''} permanently?`);
  const emptyBin = () => deleteForGood('/bin', `Permanently delete everything in the Bin (${binned.items.length})?`);

  // The folder's files are sent one by one, then the server makes a project of them
  const sendProject = async (chosen, shared) => {
    const all = [...chosen].map((file) => ({ file, parts: file.webkitRelativePath.split('/') }));
    const name = all[0].parts[0];
    const files = all.filter(({ parts }) => !parts.some((part) => NOT_SENT.includes(part)));
    setProgress(`Uploading ${name}…`);
    await run(async () => {
      let upload;
      try {
        upload = (await api('/projects/uploads', { method: 'POST', body: { name, shared } })).id;
        for (const [at, { file, parts }] of files.entries()) {
          setProgress(`Uploading ${name}: ${at + 1} of ${files.length} files…`);
          const path = encodeURIComponent(parts.slice(1).join('/'));
          await api(`/projects/uploads/${upload}/files?path=${path}`, { method: 'PUT', body: file });
        }
        await api(`/projects/uploads/${upload}/finish`, { method: 'POST' });
        upload = undefined;
        setDone(`Added the project "${name}" to ${shared ? 'Shared Space' : 'My Space'}`);
      } finally {
        setProgress('');
        if (upload) api(`/projects/uploads/${upload}`, { method: 'DELETE' }).catch(() => {});
      }
    });
  };
  // `path` is the place it was asked from: in Shared Space it is for everyone
  const addProject = (path) => {
    const shared = Array.isArray(path) && isShared(path[0]);
    const input = document.createElement('input');
    input.type = 'file';
    input.webkitdirectory = true;
    input.onchange = () => input.files.length && sendProject(input.files, shared);
    input.click();
  };
  const shareProject = (item) => {
    if (!window.confirm(`Move the project "${item.name}" into Shared Space?\nEveryone will see it.`)) return;
    run(async () => {
      await api(`/folders/${item.id}/move`, { method: 'PATCH', body: { target_folder_id: SHARED_ID } });
      onChange({ type: 'delete', id: item.id }); // it is at another place now
      setDone(`Moved the project "${item.name}" into Shared Space`);
    });
  };
  const refreshProject = (item) => run(() => api(`/projects/${item.id}/refresh`, { method: 'POST' }));
  const removeProject = (item) => {
    if (!window.confirm(`Remove the project "${item.name}" from FolderMind?\nThe files that were uploaded are deleted from the server.`)) return;
    run(async () => {
      await api(`/projects/${item.id}`, { method: 'DELETE' });
      onChange({ type: 'delete', id: item.id });
      setDone(`Removed the project "${item.name}"`);
    });
  };
  // the state of the project that a list of folders is in, or ''
  const projectState = (path) => {
    const project = projects.find((p) => p.id === path.find((folder) => folder.project_id)?.project_id);
    return project ? describeProject(project) : '';
  };

  return {
    addProject, shareProject, refreshProject, removeProject, projectState,
    listings, binned, clipboard, setClipboard, progress, done, load, reload, watch,
    createFolder, upload, rename, remove, move, paste, copyPath, restore, deleteBinned, emptyBin,
  };
}
