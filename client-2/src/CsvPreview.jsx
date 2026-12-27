import { useEffect, useMemo, useRef, useState } from 'react';
import { readCsv } from './format';
import { findPassage } from './passage';
import { Message } from './ui';
import { useFileText } from './useFileText';

const PAGE = 100;

// The place of the row a passage came from, which the server writes as
// "Header: value" lines
function rowOf(headers, rows, passage) {
  const texts = rows.map((row) => row.map((value, i) => `${headers[i]}: ${value}`).join('\n'));
  const whole = texts.findIndex((text) => text.trim() === passage.trim());
  if (whole >= 0) return whole;
  const found = findPassage(texts.join('\n'), passage);
  if (!found) return -1;
  let end = 0;
  return texts.findIndex((text) => (end += text.length + 1) > found[0]);
}

function Table({ headers, rows, target }) {
  const at = useMemo(() => (target?.text ? rowOf(headers, rows, target.text) : -1), [headers, rows, target]);
  // only some rows are drawn: from a little before the found one, and more on scrolling
  const first = Math.max(0, at - 20);
  const [range, setRange] = useState({ first, from: first, to: first + PAGE });
  if (range.first !== first) setRange({ first, from: first, to: first + PAGE });
  const marked = useRef(null);

  useEffect(() => {
    marked.current?.scrollIntoView({ block: 'center' });
  }, [at, target]);

  const more = () => setRange((r) => ({ ...r, to: Math.min(r.to + PAGE, rows.length) }));
  const onScroll = (e) => {
    const box = e.currentTarget;
    if (range.to < rows.length && box.scrollHeight - box.scrollTop - box.clientHeight < 300) more();
  };

  return (
    <div className="h-full min-h-0 flex flex-col">
      <p className="m-0 shrink-0 px-3 py-1 text-[11px] text-[var(--text-3)] border-b border-[var(--border)]">
        {rows.length} {rows.length === 1 ? 'row' : 'rows'}, {headers.length} {headers.length === 1 ? 'column' : 'columns'}
      </p>
      <div tabIndex={0} onScroll={onScroll} className="flex-1 min-h-0 overflow-auto">
        {range.from > 0 && (
          <button
            type="button"
            onClick={() => setRange((r) => ({ ...r, from: Math.max(0, r.from - PAGE) }))}
            className="btn m-2 px-3 py-1 text-sm cursor-pointer"
          >
            Show earlier rows
          </button>
        )}
        <table className="border-separate border-spacing-0 text-xs">
          <thead>
            <tr>
              <th className="sticky top-0 left-0 z-20 px-2 py-1.5 bg-[var(--surface-2)] border-r border-b border-[var(--border)]">#</th>
              {headers.map((name) => (
                <th
                  key={name}
                  className="sticky top-0 z-10 px-2 py-1.5 min-w-20 max-w-80 text-left align-bottom font-semibold bg-[var(--surface-2)] border-r border-b border-[var(--border)]"
                >
                  {name}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.slice(range.from, range.to).map((row, i) => {
              const index = range.from + i;
              return (
                <tr
                  key={index}
                  ref={index === at ? marked : null}
                  className={index === at ? 'bg-[var(--selected)]' : 'hover:bg-[var(--hover)]'}
                >
                  <td className="sticky left-0 px-2 py-1 text-right tabular-nums text-[var(--text-3)] bg-[var(--surface-2)] border-r border-b border-[var(--border)]">
                    {index + 1}
                  </td>
                  {row.map((value, column) => (
                    <td key={column} className="px-2 py-1 max-w-80 align-top border-r border-b border-[var(--border)]">
                      <div className="max-h-24 overflow-y-auto whitespace-pre-wrap break-words">{value}</div>
                    </td>
                  ))}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export default function CsvPreview({ file, target }) {
  const { text, error } = useFileText(file.id);
  const read = useMemo(() => {
    if (text === null) return null;
    try {
      const [headers, ...rows] = readCsv(text);
      return { headers, rows };
    } catch (err) {
      return { error: err.message };
    }
  }, [text]);

  if (error || read?.error) return <Message error>{error || read.error}</Message>;
  if (!read) return <Message>Loading…</Message>;
  return <Table headers={read.headers} rows={read.rows} target={target} />;
}
