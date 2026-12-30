import { lazy, Suspense, useState } from 'react';
import CsvPreview from './CsvPreview';
import { indentJson, indentXml } from './format';
import { fileUrl } from './api';
import HtmlPreview from './HtmlPreview';
import JsonText from './JsonText';
import OriginalPreview from './OriginalPreview';
import PdfPreview from './PdfPreview';
import RecordingPreview from './RecordingPreview';
import SheetPreview from './SheetPreview';
import TextPreview from './TextPreview';
import XmlPreview from './XmlPreview';

// loaded on first use
const MarkdownPreview = lazy(() => import('./MarkdownPreview'));
const WordPreview = lazy(() => import('./WordPreview'));

const note = (text) => <p className="m-0 p-8 text-center text-xs text-[var(--text-3)]">{text}</p>;

// the cleaned rows exist only once indexing has finished
function Cleaned({ file, shown }) {
  if (file.index_status === 'indexing') return note('The cleaned rows appear when indexing finishes.');
  if (file.index_status === 'failed') return note('Indexing failed, so there are no cleaned rows.');
  return <SheetPreview file={file} shown={shown} />;
}

const source = { id: 'source', label: 'Source', title: 'The file as it was written', show: (file) => <TextPreview file={file} /> };

// The ways to look at each kind of file. The first one opens by default, and can
// go to the `target` of a search result: a sheet and row, a page, a
// time, a heading, or else its text. `place` is what a view with links to other files needs.
const VIEWS = {
  xlsx: [
    { id: 'original', label: 'Original', title: 'Your file as you uploaded it', show: (file, target, { shown }) => <OriginalPreview file={file} target={target} shown={shown} /> },
    { id: 'cleaned', label: 'Cleaned', title: 'The rows that search and the AI use', show: (file, target, { shown }) => <Cleaned file={file} shown={shown} /> },
  ],
  md: [
    { id: 'formatted', label: 'Preview', title: 'The formatted page', show: (file, target) => <MarkdownPreview file={file} target={target} /> },
    { id: 'source', label: 'Source', title: 'The Markdown as it was written', show: (file) => <MarkdownPreview file={file} source /> },
  ],
  pdf: [{ id: 'original', show: (file, target) => <PdfPreview file={file} target={target} /> }],
  docx: [{ id: 'original', show: (file, target) => <WordPreview file={file} target={target} /> }],
  txt: [{ id: 'original', show: (file, target) => <TextPreview file={file} target={target} /> }],
  csv: [
    { id: 'table', label: 'Table', title: 'The rows as a table', show: (file, target) => <CsvPreview file={file} target={target} /> },
    source,
  ],
  json: [
    { id: 'indented', label: 'Preview', title: 'On indented lines', show: (file, target) => <TextPreview file={file} target={target} format={indentJson} Text={JsonText} /> },
    { ...source, show: (file) => <TextPreview file={file} Text={JsonText} /> },
  ],
  xml: [
    { id: 'indented', label: 'Preview', title: 'On indented lines', show: (file, target, place) => <XmlPreview file={file} target={target} format={indentXml} {...place} /> },
    { ...source, show: (file, target, place) => <XmlPreview file={file} {...place} /> },
  ],
  html: [
    { id: 'page', label: 'Preview', title: 'The page, without scripts or anything from other sites', show: (file, target) => <HtmlPreview file={file} target={target} /> },
    source,
  ],
};

const picture = [{
  id: 'picture',
  show: (file) => (
    <div className="h-full overflow-auto grid place-items-center p-6">
      <img key={file.content_hash} src={`${fileUrl(file.id)}?v=${file.content_hash}`} alt={file.display_name} className="max-w-full" />
    </div>
  ),
}];
for (const ext of ['png', 'jpg', 'jpeg', 'gif', 'webp', 'ico', 'svg']) VIEWS[ext] = picture;

const recording = (Player) => [{ id: 'recording', show: (file, target) => <RecordingPreview key={file.content_hash} file={file} target={target} Player={Player} /> }];
for (const ext of ['mp3', 'm4a', 'wav', 'ogg', 'opus', 'flac', 'aac']) VIEWS[ext] = recording('audio');
for (const ext of ['mp4', 'm4v', 'mov', 'webm', 'mkv']) VIEWS[ext] = recording('video');

const LARGEST_TEXT = 2 * 1024 * 1024;
// these load once, so a new version on disk needs a new preview
const LOADED_ONCE = ['xlsx', 'pdf', 'docx'];

// A file in the view that suits its type. Any other type, such as code, is shown as text.
export default function Preview({ file, target, ...place }) {
  const ext = file.display_name.split('.').pop().toLowerCase();
  const views = VIEWS[ext] ?? VIEWS.txt;
  const version = LOADED_ONCE.includes(ext) ? file.content_hash : '';
  const [chosen, setChosen] = useState(null);
  const [seen, setSeen] = useState(() => new Set()); // load a view only when asked for
  const [reached, setReached] = useState(target);
  if (target !== reached) {
    setReached(target);
    setChosen(null); // the first view is the one that can go there
  }
  if (views === VIEWS.txt && file.size_bytes > LARGEST_TEXT) return note('This file is too large to preview.');
  const view = views.some((v) => v.id === chosen) ? chosen : views[0].id;

  return (
    <div className="h-full min-h-0 flex flex-col">
      {views.length > 1 && (
        <div className="shrink-0 flex gap-1 px-1 py-1 bg-[var(--surface-2)] border-b border-[var(--border)]">
          {views.map((v) => (
            <button
              key={v.id}
              type="button"
              title={v.title}
              aria-pressed={view === v.id}
              onClick={() => {
                setChosen(v.id);
                setSeen((all) => new Set(all).add(view).add(v.id));
              }}
              className={`btn px-3 py-0.5 text-sm cursor-pointer ${view === v.id ? 'pressed' : ''}`}
            >
              {v.label}
            </button>
          ))}
        </div>
      )}
      {views.filter((v) => v.id === view || seen.has(v.id)).map((v) => (
        <div key={`${v.id} ${version}`} className={view === v.id ? 'flex-1 min-h-0' : 'hidden'}>
          <Suspense fallback={note('Loading…')}>{v.show(file, target, { ...place, shown: view === v.id })}</Suspense>
        </div>
      ))}
    </div>
  );
}
