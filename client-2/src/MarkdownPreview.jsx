import { useEffect, useRef, useState } from 'react';
import Markdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { fileUrl } from './api';

const PLUGINS = [remarkGfm]; // tables, task lists and strikethrough

const COMPONENTS = {
  // a relative link points at a file this app cannot find, so it stays plain text
  a: ({ href, children }) =>
    /^(https?:|mailto:)/i.test(href ?? '') ? (
      <a href={href} target="_blank" rel="noreferrer">{children}</a>
    ) : (
      <span>{children}</span>
    ),
  // not loaded, so opening a document never contacts another server
  img: ({ alt }) => <em>[Image{alt ? `: ${alt}` : ''}]</em>,
  // a wide table scrolls on its own instead of widening the page
  table: ({ children }) => (
    <div className="markdown-table">
      <table>{children}</table>
    </div>
  ),
};

// headings are compared by their letters and digits, without any formatting
const letters = (text) => text.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, '');

// A Markdown file as a formatted page, or as the text it was written in
export default function MarkdownPreview({ file, target, source = false }) {
  const [state, setState] = useState({ text: null, error: '' });
  const page = useRef(null);

  useEffect(() => {
    const controller = new AbortController();
    fetch(fileUrl(file.id), { signal: controller.signal })
      .then((res) => {
        if (!res.ok) throw new Error(`Could not load the file (${res.status}).`);
        return res.text();
      })
      .then((text) => setState({ text, error: '' }))
      .catch((err) => {
        if (err.name !== 'AbortError') setState({ text: null, error: err.message });
      });
    return () => controller.abort();
  }, [file.id]);

  // go to the heading of a search result
  useEffect(() => {
    if (!target?.heading || !page.current) return;
    const heading = [...page.current.querySelectorAll('h1, h2, h3, h4, h5, h6')]
      .find((h) => letters(h.textContent) === letters(target.heading));
    heading?.scrollIntoView({ block: 'start' });
    heading?.animate([{ background: 'var(--selected)' }, { background: 'transparent' }], 2500);
  }, [target, state.text]);

  if (state.error) return <p className="m-0 p-8 text-center text-xs text-[var(--danger)]">{state.error}</p>;
  if (state.text === null) return <p className="m-0 p-8 text-center text-xs text-[var(--text-3)]">Loading…</p>;
  if (!state.text.trim()) return <p className="m-0 p-8 text-center text-xs text-[var(--text-3)]">This file is empty.</p>;

  return (
    <div tabIndex={0} className="h-full overflow-auto">
      {source ? (
        <pre className="m-0 px-6 py-4 text-xs leading-relaxed whitespace-pre-wrap break-words">{state.text}</pre>
      ) : (
        <article ref={page} className="markdown">
          <Markdown remarkPlugins={PLUGINS} components={COMPONENTS}>{state.text}</Markdown>
        </article>
      )}
    </div>
  );
}
