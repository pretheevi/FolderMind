import { renderAsync } from 'docx-preview';
import LockedFrame from './LockedFrame';
import { tame } from './tame';

const CSS = `
  body { margin: 0; background: #b9b2ad; }
  .docx-wrapper { padding: 16px !important; background: none !important; }
  .docx-wrapper > section.docx { margin-bottom: 16px !important; }`;

const OPTIONS = { useBase64URL: true, renderAltChunks: false };

async function draw(frame, response) {
  const page = frame.createElement('div');
  const data = await response.arrayBuffer();
  await renderAsync(data, page, null, OPTIONS).catch(() => {
    throw new Error('Could not show this document. The file may be damaged.');
  });
  tame(page);
  return () => frame.body.replaceChildren(page);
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
  return <LockedFrame file={file} target={target} css={CSS} draw={draw} fit={fit} headings="p" />;
}
