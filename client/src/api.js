// the app's own address, which passes it on to the server (vite.config.js), so the
// login cookie goes with every request, pictures and videos too
const API_URL = '/api';
export const SIGNED_OUT = 'foldermind-signed-out';

export async function api(path, { method = 'GET', body, signal } = {}) {
  const isJson = body && !(body instanceof FormData) && !(body instanceof Blob);
  const res = await fetch(`${API_URL}${path}`, {
    method,
    signal,
    headers: isJson ? { 'Content-Type': 'application/json' } : undefined,
    body: isJson ? JSON.stringify(body) : body,
  });
  if (!res.ok) {
    const detail = await res.json().then((data) => data.detail).catch(() => null);
    const reason = typeof detail === 'string' ? `: ${detail}` : '';
    if (res.status === 401 && !path.startsWith('/auth/')) window.dispatchEvent(new Event(SIGNED_OUT));
    const error = new Error(`${method} ${path} failed (${res.status})${reason}`);
    error.detail = typeof detail === 'string' ? detail : undefined;
    throw error;
  }
  return res.status === 204 ? null : res.json();
}

export const fileUrl = (fileId) => `${API_URL}/files/${fileId}/content`;
export const folderZipUrl = (folderId) => `${API_URL}/folders/${folderId}/download`;
export const isVideo = (name) => /\.(mp4|m4v|mov|webm|mkv)$/i.test(name);
export const isImage = (name) => /\.(png|jpe?g|webp|gif)$/i.test(name);
export const testExportUrl = (fileId, position) => `${API_URL}/test-runs/${fileId}/sheets/${position}/export`;
export const pictureUrl = (picture) => `${API_URL}/files/${picture.file_id}/pictures/${picture.picture_id}`;
export const itemsPath = (folderId) => (folderId ? `/items?folder_id=${folderId}` : '/items');
export const inProject = (path) => path.some((folder) => folder.project_id);
export const isProject = (item) => !!item.project_id && item.project_id === item.id;
// The fixed folder that holds all projects, see db/projects.py
export const isProjects = (item) => item?.id === '00000000-0000-0000-0000-0000000c0de5' || !!item?.holds_projects;
// The fixed folder that everyone reads and only editors and admins change, see db/spaces.py
export const isShared = (item) => item?.id === '00000000-0000-0000-0000-000000005a4e';
const isHome = (item) => !!item.owner_id && !item.parent_id; // a My Space
let role = 'member';
export const setRole = (value) => {
  role = value;
};
// Whether the user may change what is at this place: their own, or any as an editor
export const mayChange = (path) => role !== 'member' || !isShared(path[0]);
export const SHARED_ID = '00000000-0000-0000-0000-000000005a4e';
export const mayShare = () => role !== 'member';
// Where no folders can be made and nothing uploaded: the top, the folder of projects and,
// for a member, all of Shared Space. The server refuses these too.
export const isLocked = (path) =>
  !path.length || inProject(path) || isProjects(path.at(-1)) || (role === 'member' && isShared(path[0]));
// Whether a file or folder can be moved or copied to a place. Projects take only files.
export const takes = (path, { type }) => !isLocked(path) || (type === 'file' && inProject(path));
// Whether an item can be moved or deleted. In projects only files can.
export const isMovable = ({ type, item }) =>
  (type === 'file' || !item.project_id) && !isProjects(item) && !isShared(item) && !isHome(item);
export const nameOf = (item) => item.name ?? item.display_name;

export function formatSize(bytes) {
  if (!bytes) return '';
  if (bytes < 1024 * 1024) return `${Math.ceil(bytes / 1024)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

// What a project is doing, in one line
export function describeProject({ name, status, error, files, waiting, last_update: last, media_waiting: media, media_problem: problem }) {
  if (error) return `${name}: ${error}`;
  if (status === 'indexing') return `${name}: reading, ${waiting} of ${files} files left`;
  if (media) {
    const left = `${media} with pictures or sound still to read`;
    return problem ? `${name}: ${left}. ${problem}` : `${name}: text is up to date, ${left}`;
  }
  const count = last?.chunks ? ` · last change: ${last.embedded} of ${last.chunks} parts embedded` : '';
  return `${name} is up to date · ${files} files${count}`;
}

export const formatDate = (value) =>
  value
    ? new Date(value).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: '2-digit' })
    : '';
