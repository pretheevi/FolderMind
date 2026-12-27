// Web and email links open in a new tab, links inside the document stay in it,
// and any other kind does nothing. Pictures kept on another server are left out.
export function tame(root) {
  root.querySelectorAll('img:not([src^="data:"])').forEach((image) => image.remove());
  for (const link of root.querySelectorAll('a[href], area[href]')) {
    const href = link.getAttribute('href');
    link.removeAttribute('ping');
    link.removeAttribute('target');
    if (/^(https?:|mailto:)/i.test(href)) link.rel = 'noreferrer';
    else if (!href.startsWith('#')) link.removeAttribute('href');
  }
}
