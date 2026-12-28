const API_URL = 'http://127.0.0.1:8000/api';

export async function api(path, { method = 'GET', body, signal } = {}) {
  const isJson = body && !(body instanceof FormData);
  const res = await fetch(`${API_URL}${path}`, {
    method,
    signal,
    headers: isJson ? { 'Content-Type': 'application/json' } : undefined,
    body: isJson ? JSON.stringify(body) : body,
  });
  if (!res.ok) {
    const detail = await res.json().then((data) => data.detail).catch(() => null);
    const reason = typeof detail === 'string' ? `: ${detail}` : '';
    throw new Error(`${method} ${path} failed (${res.status})${reason}`);
  }
  return res.status === 204 ? null : res.json();
}

export const fileUrl = (fileId) => `${API_URL}/files/${fileId}/content`;
export const pictureUrl = (picture) => `${API_URL}/files/${picture.file_id}/pictures/${picture.picture_id}`;
export const itemsPath = (folderId) => (folderId ? `/items?folder_id=${folderId}` : '/items');
export const inProject = (path) => path.some((folder) => folder.project_id);
export const isProject = (item) => !!item.project_id && item.project_id === item.id;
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
