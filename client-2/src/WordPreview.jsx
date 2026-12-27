import { useEffect, useState } from 'react';
import { renderAsync } from 'docx-preview';
import { fileUrl } from './api';
import { goToHeading } from './heading';

// The document is drawn in a frame of its own. Its sandbox runs no scripts, and
// its policy loads nothing from other servers, whatever the file contains.
const FRAME = `<!doctype html>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy"
  content="default-src 'none'; img-src data:; font-src data:; style-src 'unsafe-inline'">
<base target="_blank">
<style>
  body { margin: 0; background: #b9b2ad; }
  .docx-wrapper { padding: 16px !important; background: none !important; }
  .docx-wrapper > section.docx { margin-bottom: 16px !important; }
</style>
<body></body>`;

const OPTIONS = { useBase64URL: true, renderAltChunks: false };

// Web and email links open in a new tab, links inside the document stay in it,
// and any other kind does nothing. Pictures kept on another server are left out.
function tame(root) {
  root.querySelectorAll('img:not([src^="data:"])').forEach((image) => image.remove());
  for (const link of root.querySelectorAll('a[href]')) {
    const href = link.getAttribute('href');
    if (href.startsWith('#')) link.target = '_self';
    else if (/^(https?:|mailto:)/i.test(href)) link.rel = 'noreferrer';
    else link.removeAttribute('href');
  }
}

// shrink the pages to the width of the window, but never enlarge them
function fit(doc) {
  const pages = [...doc.querySelectorAll('section.docx')];
  if (!pages.length || !doc.documentElement.clientWidth) return; // empty, or in a hidden tab
  doc.body.style.zoom = 1;
  const widest = Math.max(...pages.map((page) => page.offsetWidth)) + 32;
  doc.body.style.zoom = Math.min(1, doc.documentElement.clientWidth / widest);
}

export default function WordPreview({ file, target }) {
  const [frame, setFrame] = useState(null); // the frame's document, once it is ready
  const [state, setState] = useState({ ready: false, error: '' });

  useEffect(() => {
    if (!frame) return undefined;
    const controller = new AbortController();
    const refit = () => fit(frame);
    const draw = async () => {
      const res = await fetch(fileUrl(file.id), { signal: controller.signal });
      if (!res.ok) throw new Error(`Could not load the file (${res.status}).`);
      const page = frame.createElement('div');
      const data = await res.arrayBuffer();
      await renderAsync(data, page, null, OPTIONS).catch(() => {
        throw new Error('Could not show this document. The file may be damaged.');
      });
      if (controller.signal.aborted) return;
      tame(page);
      frame.body.replaceChildren(page);
      refit();
      setState({ ready: true, error: '' });
    };
    draw().catch((err) => {
      if (!controller.signal.aborted) setState({ ready: false, error: err.message });
    });
    frame.defaultView.addEventListener('resize', refit);
    return () => {
      controller.abort();
      frame.defaultView?.removeEventListener('resize', refit);
    };
  }, [file.id, frame]);

  useEffect(() => {
    if (state.ready && target?.heading) goToHeading(frame.querySelectorAll('p'), target.heading, '#eabfc6');
  }, [target, state.ready, frame]);

  return (
    <div className="h-full">
      {!state.ready && (
        <p className={`m-0 p-8 text-center text-xs ${state.error ? 'text-[var(--danger)]' : 'text-[var(--text-3)]'}`}>
          {state.error || 'Loading…'}
        </p>
      )}
      <iframe
        title={file.display_name}
        srcDoc={FRAME}
        sandbox="allow-same-origin allow-popups allow-popups-to-escape-sandbox"
        onLoad={(e) => setFrame(e.currentTarget.contentDocument)}
        className={`block w-full border-0 ${state.ready ? 'h-full' : 'h-0'}`}
      />
    </div>
  );
}
