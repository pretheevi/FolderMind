import { useEffect, useState } from 'react';
import { fileUrl } from './api';

const Message = ({ children, error }) => (
  <p className={`m-0 p-8 text-center text-xs ${error ? 'text-[var(--danger)]' : 'text-[var(--text-3)]'}`}>{children}</p>
);

// A PDF in the browser's own viewer, which has zoom, find and print. The server
// sends files as downloads, so the viewer gets a copy from memory.
export default function PdfPreview({ file, target }) {
  const [state, setState] = useState({ url: null, error: '' });
  const [visit, setVisit] = useState({ target, count: 0 });
  if (target !== visit.target) setVisit({ target, count: visit.count + 1 });

  useEffect(() => {
    if (!navigator.pdfViewerEnabled) return undefined;
    const controller = new AbortController();
    let url;
    fetch(fileUrl(file.id), { signal: controller.signal })
      .then((res) => {
        if (!res.ok) throw new Error(`Could not load the file (${res.status}).`);
        return res.arrayBuffer();
      })
      .then((data) => {
        if (controller.signal.aborted) return;
        url = URL.createObjectURL(new Blob([data], { type: 'application/pdf' }));
        setState({ url, error: '' });
      })
      .catch((err) => {
        if (err.name !== 'AbortError') setState({ url: null, error: err.message });
      });
    return () => {
      controller.abort();
      if (url) URL.revokeObjectURL(url);
    };
  }, [file.id]);

  if (!navigator.pdfViewerEnabled) {
    return (
      <Message>
        This browser does not show PDFs. <a href={fileUrl(file.id)} className="underline">Download the file</a>
      </Message>
    );
  }
  if (state.error) return <Message error>{state.error}</Message>;
  if (!state.url) return <Message>Loading…</Message>;
  // the viewer reads the page only when it starts, so each search result starts it anew
  return (
    <iframe
      key={visit.count}
      title={file.display_name}
      src={target?.page ? `${state.url}#page=${target.page}` : state.url}
      className="block size-full border-0"
    />
  );
}
