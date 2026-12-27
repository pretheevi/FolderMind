import { useEffect, useState } from 'react';
import { fileUrl } from './api';

// The text of a stored file: null until it has loaded. A project file that changes on
// disk is loaded again; until then the old text stays.
export function useFileText({ id: fileId, content_hash: version }) {
  const [state, setState] = useState({ text: null, error: '' });

  useEffect(() => {
    const controller = new AbortController();
    fetch(fileUrl(fileId), { signal: controller.signal })
      .then((res) => {
        if (!res.ok) throw new Error(`Could not load the file (${res.status}).`);
        return res.text();
      })
      .then((text) => setState({ text, error: '' }))
      .catch((err) => {
        if (!controller.signal.aborted) setState({ text: null, error: err.message });
      });
    return () => controller.abort();
  }, [fileId, version]);

  return state;
}
