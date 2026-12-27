import LockedFrame from './LockedFrame';
import { tame } from './tame';

const CSS = 'html { background: #fff; color: #000; } body { font-family: Tahoma, Verdana, sans-serif; }';

// what can run, load or lead elsewhere; the frame blocks most of it anyway, but
// not a "refresh" that leaves the page
const REMOVED = 'script, base, link, meta, iframe, frame, object, embed';

async function draw(frame, response) {
  const file = new DOMParser().parseFromString(await response.text(), 'text/html');
  file.querySelectorAll(REMOVED).forEach((element) => element.remove());
  file.querySelectorAll('img:not([src^="data:"])').forEach((image) =>
    image.replaceWith(image.alt ? `[Image: ${image.alt}]` : '[Image]'));
  tame(file);
  return () => {
    for (const { name, value } of file.documentElement.attributes) frame.documentElement.setAttribute(name, value);
    frame.head.append(...file.head.childNodes);
    frame.body.replaceWith(file.body);
  };
}

export default function HtmlPreview({ file, target }) {
  return <LockedFrame file={file} target={target} css={CSS} draw={draw} headings="h1, h2, h3, h4, h5, h6" />;
}
