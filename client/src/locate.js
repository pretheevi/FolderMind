import { api, itemsPath } from './api';

// The file and its folders, as the explorer knows them
export async function locate({ file_id, file_name, folder_path }) {
  const path = [];
  try {
    for (const name of folder_path.split('/').filter(Boolean)) {
      const { folders } = await api(itemsPath(path.at(-1)?.id));
      const folder = folders.find((f) => f.name === name);
      if (!folder) break;
      path.push(folder);
    }
    const { files } = await api(itemsPath(path.at(-1)?.id));
    const file = files.find((f) => f.id === file_id);
    if (file) return { file, path };
  } catch {
    // the file can still be shown from what the search returned
  }
  return { file: { id: file_id, display_name: file_name, index_status: 'ready' }, path: [] };
}
