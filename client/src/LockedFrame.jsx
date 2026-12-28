import { useEffect, useState } from 'react';
import { fileUrl } from './api';
import { goToHeading } from './heading';
import { Message } from './ui';

// The sandbox runs no scripts, and the policy loads nothing from other servers,
// whatever the file contains.
const page = (css) => `<!doctype html>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy"
  content="default-src 'none'; img-src data:; font-src data:; style-src 'unsafe-inline'">
<base target="_blank">
<style>${css}</style>
<body></body>`;

// the frame shares the address of this app, so a "#" link would load the app in it
function followInside(e) {
  const href = e.target.closest?.('a[href^="#"], area[href^="#"]')?.getAttribute('href');
  if (!href) return;
  e.preventDefault();
  const name = decodeURIComponent(href.slice(1));
  const doc = e.target.ownerDocument;
  (doc.getElementById(name) ?? doc.getElementsByName(name)[0])?.scrollIntoView();
}

// A document in a frame of its own. `draw(frame, response)` puts the file into the
// frame's document, and `fit(frame)` runs after that and when the size changes.
// Neither may change between renders. `headings` selects what a search result can go to.
export default function LockedFrame({ file, target, css, draw, fit, headings }) {
  const [frame, setFrame] = useState(null); // the frame's document, once it is ready
  const [state, setState] = useState({ ready: false, error: '' });

  useEffect(() => {
    if (!frame) return undefined;
    const controller = new AbortController();
    const refit = () => fit?.(frame);
    const show = async () => {
      const res = await fetch(fileUrl(file.id), { signal: controller.signal });
      if (!res.ok) throw new Error(`Could not load the file (${res.status}).`);
      const put = await draw(frame, res);
      if (controller.signal.aborted) return;
      put();
      refit();
      setState({ ready: true, error: '' });
    };
    show().catch((err) => {
      if (!controller.signal.aborted) setState({ ready: false, error: err.message });
    });
    frame.addEventListener('click', followInside);
    frame.defaultView.addEventListener('resize', refit);
    return () => {
      controller.abort();
      frame.removeEventListener('click', followInside);
      frame.defaultView?.removeEventListener('resize', refit);
    };
  }, [file.id, frame, draw, fit]);

  useEffect(() => {
    if (state.ready && target?.heading) goToHeading(frame.querySelectorAll(headings), target.heading, getComputedStyle(document.documentElement).getPropertyValue('--paper-mark'));
  }, [target, state.ready, frame, headings]);

  return (
    <div className="h-full">
      {!state.ready && <Message error={!!state.error}>{state.error || 'Loading…'}</Message>}
      <iframe
        title={file.display_name}
        srcDoc={page(css)}
        sandbox="allow-same-origin allow-popups allow-popups-to-escape-sandbox"
        onLoad={(e) => setFrame(e.currentTarget.contentDocument)}
        className={`block w-full border-0 ${state.ready ? 'h-full' : 'h-0'}`}
      />
    </div>
  );
}
