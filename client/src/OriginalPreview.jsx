import { memo, useEffect, useRef, useState } from 'react';
import { fileUrl } from './api';
import { noteSheet } from './shownSheet';
import { columnLetters, readWorkbook } from './workbook';

const PAGE = 200; // rows drawn at a time

const Message = ({ children, error }) => (
  <p className={`m-0 p-8 text-center text-xs ${error ? 'text-[var(--danger)]' : 'text-[var(--text-3)]'}`}>{children}</p>
);

const HEAD = 'bg-[#f3f3f3] text-[#444] font-normal border-r border-b border-[#c8c8c8]';

function SheetPicture({ picture }) {
  const image = useRef(null);
  useEffect(() => {
    const url = URL.createObjectURL(new Blob([picture.data], { type: picture.type }));
    image.current.src = url;
    return () => URL.revokeObjectURL(url);
  }, [picture]);
  const { left, top, width, height } = picture;
  return <img ref={image} alt="Picture in this sheet" className="absolute z-[5] max-w-none" style={{ left, top, width, height }} />;
}

// Always black on white, like Excel, whatever the app's theme
const Grid = memo(function Grid({ sheet, goTo, onSelect }) {
  const [count, setCount] = useState(PAGE);
  const [selected, setSelected] = useState('');
  const box = useRef(null);
  // a hidden row is not drawn, so go to the place where it would be
  const at = goTo?.row ? sheet.rows.findIndex((r) => r.number >= goTo.row) : -1;
  const shown = Math.max(count, at + 50);

  useEffect(() => {
    if (at >= 0) box.current?.querySelector(`[data-at="${at}"]`)?.scrollIntoView({ block: 'center', inline: 'start' });
  }, [at, goTo]);

  const onScroll = (e) => {
    const { scrollHeight, scrollTop, clientHeight } = e.currentTarget;
    if (shown < sheet.rows.length && scrollHeight - scrollTop - clientHeight < 400) {
      setCount(shown + PAGE);
    }
  };

  const select = (cell) => {
    setSelected(cell.address);
    onSelect(cell);
  };

  if (!sheet.rows.length) return <Message>This sheet is empty.</Message>;

  return (
    <div ref={box} onScroll={onScroll} className="h-full overflow-auto bg-white text-black [color-scheme:light]">
      <table
        className="table-fixed border-separate border-spacing-0 text-[11pt] leading-tight font-[Calibri,Carlito,sans-serif]"
        style={{ width: 44 + sheet.columns.reduce((sum, c) => sum + c.width, 0) }}
      >
        <colgroup>
          <col style={{ width: 44 }} />
          {sheet.columns.map((c) => <col key={c.number} style={{ width: c.width }} />)}
        </colgroup>
        <thead>
          <tr>
            <th className={`sticky top-0 left-0 z-30 ${HEAD}`} />
            {sheet.columns.map((c) => (
              <th key={c.number} className={`sticky top-0 z-20 h-5 text-xs ${HEAD}`}>{columnLetters(c.number)}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {sheet.rows.slice(0, shown).map((row, i) => (
            <tr key={row.number} data-at={i} style={{ height: row.height }}>
              <th className={`sticky left-0 z-10 text-xs ${HEAD} ${row.number === goTo?.row ? 'found' : ''}`}>{row.number}</th>
              {row.cells.map((cell, place) => (
                <td
                  key={cell.column}
                  rowSpan={cell.rowSpan}
                  colSpan={cell.colSpan}
                  onClick={() => select(cell)}
                  style={{
                    borderRight: '1px solid #d4d4d4',
                    borderBottom: '1px solid #d4d4d4',
                    verticalAlign: 'bottom',
                    ...cell.style,
                    whiteSpace: cell.wrap ? 'pre-wrap' : 'pre',
                    overflow: cell.spills || (place === 0 && row.pictures) ? 'visible' : 'hidden',
                  }}
                  className={`px-1 break-words cursor-cell ${place === 0 && row.pictures ? 'relative' : ''} ${row.number === goTo?.row ? 'found' : ''} ${
                    selected === cell.address ? 'outline-2 -outline-offset-2 outline-[#107c41]' : ''
                  }`}
                >
                  {cell.text}
                  {place === 0 && row.pictures?.map((p, n) => <SheetPicture key={n} picture={p} />)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
});

function Workbook({ fileId, sheets, target, shown }) {
  // open on the first sheet that Excel would show
  const [active, setActive] = useState(() => Math.max(0, sheets.findIndex((s) => !s.hidden)));
  const [cell, setCell] = useState(null);
  const [reached, setReached] = useState(null);
  if (target && target !== reached) {
    setReached(target);
    const at = sheets.findIndex((s) => s.name === target.sheet);
    if (at >= 0) {
      setActive(at);
      setCell(null);
    }
  }
  const { name } = sheets[active];
  useEffect(() => {
    if (shown) noteSheet(fileId, name);
  }, [shown, name, fileId]);
  const sheet = sheets[active].read();
  const goTo = target?.sheet === sheets[active].name ? target : null;
  const hint = goTo?.row && !sheet.rows.some((r) => r.number === goTo.row)
    ? `Row ${goTo.row} is hidden in this Excel file. "Cleaned" shows hidden rows too.`
    : 'Click a cell to read all of it';

  return (
    <div className="h-full min-h-0 flex flex-col">
      {/* the formula bar shows all of a cell that the grid cuts off */}
      <div className="shrink-0 flex gap-3 px-3 py-1 text-xs border-b border-[var(--border)]">
        <span className="w-14 shrink-0 font-semibold tabular-nums">{cell?.address}</span>
        <span className="flex-1 min-w-0 max-h-20 overflow-y-auto whitespace-pre-wrap break-words">
          {cell ? cell.formula || cell.text : <span className="text-[var(--text-3)]">{hint}</span>}
        </span>
      </div>
      <div className="flex-1 min-h-0">
        <Grid key={active} sheet={sheet} goTo={goTo} onSelect={setCell} />
      </div>
      <div role="tablist" aria-label="Sheets" className="shrink-0 flex px-1 pb-1 overflow-x-auto bg-[var(--surface-2)] border-t border-[var(--border)]">
        {sheets.map((s, i) => (
          <button
            key={s.name}
            type="button"
            role="tab"
            aria-selected={i === active}
            onClick={() => {
              setActive(i);
              setCell(null);
            }}
            className={`sheet-tab shrink-0 h-7 px-3 text-xs cursor-pointer ${i === active ? 'active' : 'text-[var(--text-2)]'} ${s.hidden ? 'italic opacity-70' : ''}`}
          >
            {s.name}
          </button>
        ))}
      </div>
    </div>
  );
}

// The file as it was uploaded, drawn from the stored .xlsx
export default function OriginalPreview({ file, target, shown }) {
  const [state, setState] = useState({ sheets: null, error: '' });

  useEffect(() => {
    const controller = new AbortController();
    fetch(fileUrl(file.id), { signal: controller.signal })
      .then((res) => {
        if (!res.ok) throw new Error(`Could not load the file (${res.status}).`);
        return res.arrayBuffer();
      })
      .then(readWorkbook)
      .then((sheets) => setState({ sheets, error: '' }))
      .catch((err) => {
        if (err.name !== 'AbortError') setState({ sheets: null, error: err.message });
      });
    return () => controller.abort();
  }, [file.id]);

  if (state.error) return <Message error>{state.error}</Message>;
  if (!state.sheets) return <Message>Loading…</Message>;
  return <Workbook fileId={file.id} sheets={state.sheets} target={target} shown={shown} />;
}
