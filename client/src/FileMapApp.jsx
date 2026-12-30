import { useEffect, useRef, useState } from 'react';
import { api } from './api';
import { kindOf } from './fileKinds';
import { LINE_ICONS } from './Icon';
import { locate } from './locate';
import SearchWindow from './SearchWindow';
import { FileIcon, IconButton, Message } from './ui';

const SIZE = 1000; // the map's own units
const COLOURS = ['#6cb6ff', '#ffb45e', '#7ee2a8', '#ff7eb6', '#c6a0ff', '#ffe66d', '#5eead4', '#ff8a80'];
const OTHER = '#c9d1e0';

// the top folder a file is in, and for a project its name. "Shared Space" is left out, or
// nearly every file would have one colour.
const groupOf = (file) => {
  const [top, second] = file.folder_path.replace(/^\/Shared Space/, '').split('/').filter(Boolean);
  return top === 'Projects' && second ? second : top ?? '/';
};
const at = (file) => ({ x: 40 + file.x * (SIZE - 80), y: 40 + file.y * (SIZE - 80) });

// faint stars behind the files, the same every time
const SKY = Array.from({ length: 220 }, (_, i) => ({ x: (i * 7919) % SIZE, y: (i * 104729) % 997, r: i % 9 === 0 ? 1.4 : 0.7 }));

// Every file as its icon, near the files that mean something alike. `onOpenFile(file, path)`
// shows one in the RAG app.
export default function FileMapApp({ files, onOpenFile }) {
  const [map, setMap] = useState(null);
  const [error, setError] = useState('');
  const [chosen, setChosen] = useState('');
  const [hits, setHits] = useState([]); // the files the search returned
  const [missing, setMissing] = useState(''); // a result that has no star
  const [view, setView] = useState({ x: 0, y: 0, zoom: 1 });
  const [scale, setScale] = useState(0.6); // pixels of the screen for one unit of the map
  const svg = useRef(null);
  const [asked, setAsked] = useState(0); // counts up to ask for the map again
  const { binned, reload } = files;

  useEffect(() => {
    const controller = new AbortController();
    api('/file-map', { signal: controller.signal })
      .then((found) => {
        setMap(found);
        setError('');
      })
      .catch((err) => !controller.signal.aborted && setError(err.message));
    return () => controller.abort();
  }, [binned, asked]); // on opening, after a delete or Refresh, and while the server updates it

  useEffect(() => {
    if (!map?.updating) return undefined;
    const timer = setTimeout(() => setAsked((n) => n + 1), 5000);
    return () => clearTimeout(timer);
  }, [map]);

  useEffect(() => {
    const watch = new ResizeObserver(([entry]) => {
      const { width, height } = entry.contentRect;
      if (width && height) setScale(Math.min(width, height) / SIZE);
    });
    watch.observe(svg.current);
    return () => watch.disconnect();
  }, []);

  // a point of the screen, in the map's units
  const here = (e) => {
    const point = new DOMPoint(e.clientX, e.clientY).matrixTransform(svg.current.getScreenCTM().inverse());
    return { x: point.x, y: point.y };
  };

  const zoomAt = (point, factor) =>
    setView((v) => {
      const zoom = Math.max(0.5, Math.min(v.zoom * factor, 30));
      const by = zoom / v.zoom;
      return { zoom, x: point.x - (point.x - v.x) * by, y: point.y - (point.y - v.y) * by };
    });

  // not React's onWheel, which cannot stop the page from scrolling
  useEffect(() => {
    const element = svg.current;
    const wheel = (e) => {
      e.preventDefault();
      zoomAt(here(e), e.deltaY < 0 ? 1.2 : 1 / 1.2);
    };
    element.addEventListener('wheel', wheel, { passive: false });
    return () => element.removeEventListener('wheel', wheel);
  }, []);

  const pan = (e) => {
    if (e.button !== 0 || e.target.closest('[data-star]')) return;
    let last = here(e);
    const move = (event) => {
      const now = here(event);
      const dx = now.x - last.x;
      const dy = now.y - last.y;
      last = now;
      setView((v) => ({ ...v, x: v.x + dx, y: v.y + dy }));
    };
    const stop = () => {
      window.removeEventListener('pointermove', move);
      window.removeEventListener('pointerup', stop);
    };
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', stop);
  };

  const all = map?.files ?? [];
  const byId = new Map(all.map((f) => [f.id, f]));
  const sizes = all.reduce((counts, f) => counts.set(groupOf(f), (counts.get(groupOf(f)) ?? 0) + 1), new Map());
  const groups = [...sizes.keys()].sort((a, b) => sizes.get(b) - sizes.get(a));
  const colourOf = (file) => COLOURS[groups.indexOf(groupOf(file))] ?? OTHER;
  const star = byId.get(chosen);
  const near = star ? star.near.map((n) => ({ ...n, file: byId.get(n.id) })).filter((n) => n.file) : [];
  // a chosen file is shown with the files connected to it on the map; the search has no
  // part in that. Without one, the files the search returned are shown.
  const returned = new Set(hits.filter((id) => byId.has(id)));
  const lit = new Set(star ? [star.id, ...near.map((n) => n.id)] : returned);
  const brightness = (file) => (lit.has(file.id) || !lit.size ? 1 : returned.has(file.id) ? 0.6 : 0.2);

  // so many pixels of the screen, in the map's units at this zoom
  const px = (n) => n / (scale * view.zoom);
  const iconSize = (file) => px(12 * Math.min(Math.sqrt(view.zoom), 2.5) * (file.id === chosen ? 2.6 : lit.has(file.id) ? 1.6 : 1));
  // the chosen file and its closest are drawn over the others, the chosen one on top
  const rank = (file) => (file.id === chosen ? 2 : lit.has(file.id) ? 1 : 0);
  const drawn = [...all].sort((a, b) => rank(a) - rank(b));

  const openFile = async (file) => {
    try {
      const found = await locate({ file_id: file.id, file_name: file.name, folder_path: file.folder_path });
      onOpenFile(found.file, found.path);
    } catch (err) {
      setError(err.message);
    }
  };

  // choose a file and bring it and its connected files to the middle of the screen
  const show = (file) => {
    setChosen(file.id);
    setMissing('');
    const points = [file, ...file.near.map((n) => byId.get(n.id)).filter(Boolean)].map(at);
    const middle = at(file);
    const reach = Math.max(...points.map((p) => Math.max(Math.abs(p.x - middle.x), Math.abs(p.y - middle.y))), 1);
    const zoom = Math.max(2, Math.min((SIZE * 0.4) / reach, 10));
    setView({ zoom, x: SIZE / 2 - middle.x * zoom, y: SIZE / 2 - middle.y * zoom });
  };

  const pick = (result) => {
    const file = byId.get(result.file_id);
    if (file) show(file);
    else {
      setChosen('');
      setMissing(`${result.file_name} is not on the map yet.`);
    }
  };

  const showAll = () => {
    setChosen('');
    setView({ x: 0, y: 0, zoom: 1 });
  };

  return (
    <div className="flex-1 min-h-0 flex flex-col">
      <div className="shrink-0 p-1 flex items-center justify-end gap-1">
        <button type="button" onClick={showAll} className="btn h-7 px-2 text-sm cursor-pointer">Show all</button>
        <IconButton icon="refresh" label="Refresh" onClick={reload} />
      </div>
      <div className="@container relative flex-1 min-h-0 flex px-1">
        <div className="relative flex-1 min-w-0 bg-[#0b1020] overflow-hidden">
          <svg ref={svg} viewBox={`0 0 ${SIZE} ${SIZE}`} onPointerDown={pan} className="size-full touch-none cursor-grab select-none">
            <g transform={`translate(${view.x} ${view.y}) scale(${view.zoom})`}>
              {SKY.map((s, i) => <circle key={i} cx={s.x} cy={s.y} r={s.r / view.zoom} fill="#fff" opacity="0.25" />)}
              {near.map((n) => (
                <line key={n.id} x1={at(star).x} y1={at(star).y} x2={at(n.file).x} y2={at(n.file).y} stroke="#fff" opacity="0.5" strokeWidth={1 / view.zoom} />
              ))}
              {drawn.map((file) => {
                const { x, y } = at(file);
                const size = iconSize(file);
                const Shape = LINE_ICONS[kindOf(file.name)];
                return (
                  <g key={file.id} data-star onClick={(e) => (e.detail === 2 ? openFile(file) : (setMissing(''), setChosen(file.id)))} className="cursor-pointer" opacity={brightness(file)}>
                    <title>{`${file.folder_path}/${file.name}`.replace('//', '/')}</title>
                    <circle cx={x} cy={y} r={size * 0.75} fill={colourOf(file)} opacity={file.id === chosen ? 0.4 : 0.14} />
                    {file.id === chosen && <circle cx={x} cy={y} r={size * 0.75} fill="none" stroke="#fff" strokeWidth={px(2)} />}
                    <Shape x={x - size / 2} y={y - size / 2} width={size} height={size} color={colourOf(file)} strokeWidth={2} />
                  </g>
                );
              })}
              {drawn.filter((file) => lit.has(file.id)).map((file) => {
                const { x, y } = at(file);
                const main = file.id === chosen;
                return (
                  <text
                    key={file.id} x={x} y={y - iconSize(file) * 0.75 - px(6)} textAnchor="middle" pointerEvents="none"
                    fontSize={px(main ? 18 : 13)} fontWeight={main ? 700 : 500} fill="#fff"
                    stroke="#0b1020" strokeWidth={px(main ? 5 : 4)} strokeLinejoin="round" paintOrder="stroke"
                  >
                    {file.name}
                  </text>
                );
              })}
            </g>
          </svg>
          <ul aria-label="Folders" className="absolute left-2 bottom-2 m-0 p-2 list-none max-h-[45%] overflow-y-auto rounded bg-black/50 text-[11px] text-white">
            {groups.slice(0, COLOURS.length).map((group, i) => (
              <li key={group} className="flex items-center gap-1.5">
                <span className="size-2 rounded-full" style={{ background: COLOURS[i] }} />
                {group} ({sizes.get(group)})
              </li>
            ))}
            {groups.length > COLOURS.length && <li className="flex items-center gap-1.5"><span className="size-2 rounded-full" style={{ background: OTHER }} />Others</li>}
          </ul>
          {!map && !error && <div className="absolute inset-0 grid place-items-center text-sm text-white">Loading…</div>}
          {map && !all.length && (
            <div className="absolute inset-0 grid place-items-center text-sm text-white">
              {map.updating ? 'The server is making the first map…' : 'No indexed files yet.'}
            </div>
          )}
        </div>
        <SearchWindow open savedAs="map.searchWidth" onOpen={onOpenFile} onPick={pick} onFound={setHits}>
          {missing && <p className="m-0 mx-2 mb-1 text-xs text-[var(--text-2)]">{missing}</p>}
          {star && (
            <section aria-label="Connected files" className="sunken shrink-0 max-h-[45%] overflow-y-auto mx-1 mb-1">
              <div className="p-2">
                <div className="flex items-start gap-2">
                  <FileIcon name={star.name} size={32} />
                  <div className="min-w-0 flex-1">
                    <p className="m-0 text-sm font-semibold leading-snug break-words">{star.name}</p>
                    <p className="m-0 text-xs text-[var(--text-2)] break-words">{star.folder_path}</p>
                  </div>
                </div>
                <div className="mt-2 flex gap-1.5">
                  <button type="button" onClick={() => openFile(star)} className="btn h-7 px-3 text-sm cursor-pointer">Open</button>
                  <button type="button" onClick={() => setChosen('')} className="btn h-7 px-3 text-sm cursor-pointer">Close</button>
                </div>
                <h3 className="mt-3 mb-1 text-xs font-semibold text-[var(--text-2)]">Connected files</h3>
                <ul className="m-0 p-0 list-none">
                  {near.map((n) => (
                    <li key={n.id} className="border-t border-current/15">
                      <button type="button" title={n.file.folder_path} onClick={(e) => (e.detail === 2 ? openFile(n.file) : show(n.file))} className="w-full py-1.5 flex items-start gap-2 text-left text-[13px] cursor-pointer hover:underline">
                        <FileIcon name={n.file.name} size={18} />
                        <span className="min-w-0 flex-1 break-words">{n.file.name}</span>
                        <span className="shrink-0 font-semibold tabular-nums">{Math.round(n.score * 100)}%</span>
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            </section>
          )}
        </SearchWindow>
      </div>
      {error && <Message error>{error}</Message>}
      <p aria-live="polite" className="status m-1 px-2 py-0.5 text-[11px] truncate text-[var(--text-2)]">
        {map ? `${all.length} files · scroll to zoom, drag to move, click a file to see its connections, double-click to open${map.not_shown ? ` · ${map.not_shown} without text are not shown` : ''}${map.updating ? ' · files changed, the map is being updated' : ''}` : ''}
      </p>
    </div>
  );
}
