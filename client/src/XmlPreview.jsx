import { createContext, memo, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { fileUrl } from './api';
import TextPreview from './TextPreview';
import { findCandidates, resolveLinks } from './xmlLinks';

const LONGEST = 1_000_000; // characters; looking for links in more would make the page slow
const LinkContext = createContext(null);

function Link({ link, children, onOpen }) {
  if (link.web) {
    return (
      <a href={link.web} target="_blank" rel="noreferrer" title={`Open ${link.web} in a new browser tab`} className="link web">
        {children}
      </a>
    );
  }
  const { file, path } = link.local;
  return (
    <a
      href={fileUrl(file.id)}
      title={`Open ${['', ...path.map((f) => f.name), file.display_name].join('/')}`}
      onClick={(e) => {
        e.preventDefault();
        onOpen(file, path);
      }}
      className="link"
    >
      {children}
    </a>
  );
}

// The part of an XML text from `start` to `end`, with its links
const XmlText = memo(function XmlText({ text, start, end }) {
  const { file, path, listings, onVisit, onOpen } = useContext(LinkContext);
  const candidates = useMemo(() => (text.length > LONGEST ? [] : findCandidates(text)), [text]);
  const { links, visited } = useMemo(
    () => resolveLinks(candidates, listings, path, file.id),
    [candidates, listings, path, file.id],
  );
  const places = visited.map((id) => id ?? '').join();
  useEffect(() => onVisit(places), [onVisit, places]);

  const shown = [];
  let at = start;
  for (const link of links) {
    const from = Math.max(link.start, start);
    const to = Math.min(link.end, end);
    if (from >= to) continue;
    if (from > at) shown.push(text.slice(at, from));
    shown.push(<Link key={from} link={link} onOpen={onOpen}>{text.slice(from, to)}</Link>);
    at = to;
  }
  if (at < end) shown.push(text.slice(at, end));
  return shown;
});

// An XML file as text. Web addresses open in the browser, and names of files that are
// also in FolderMind open here. Nothing is fetched from the web.
export default function XmlPreview({ file, target, format, path, files, onOpen }) {
  const { listings, load, watch } = files;
  const [places, setPlaces] = useState(''); // ids of the folders its links point into

  // load those folders, and keep them up to date
  useEffect(() => {
    const window = `links ${file.id}`;
    const ids = places.split(',').filter(Boolean);
    ids.forEach(load);
    watch(window, ids);
    return () => watch(window, []);
  }, [file.id, places, load, watch]);

  // `onOpen` is a new function on every drawing, which must not draw a long text again
  const opener = useRef(onOpen);
  useEffect(() => {
    opener.current = onOpen;
  });
  const links = useMemo(
    () => ({ file, path, listings, onVisit: setPlaces, onOpen: (...linked) => opener.current(...linked) }),
    [file, path, listings],
  );
  return (
    <LinkContext value={links}>
      <TextPreview file={file} target={target} format={format} Text={XmlText} />
    </LinkContext>
  );
}
