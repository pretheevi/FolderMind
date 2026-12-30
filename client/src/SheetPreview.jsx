import { useEffect, useState } from 'react';
import { api } from './api';
import { noteSheet } from './shownSheet';

const PAGE = 100;

const Message = ({ children, error }) => (
  <p className={`m-0 p-8 text-center text-xs ${error ? 'text-[var(--danger)]' : 'text-[var(--text-3)]'}`}>{children}</p>
);

// One sheet as a table, loading more rows as you scroll down
function SheetTable({ fileId, sheet, warnings }) {
  const [page, setPage] = useState({ columns: [], rows: [], total: null, error: '' });
  const [busy, setBusy] = useState(false);
  const url = `/files/${fileId}/sheets/${sheet.position}/rows?limit=${PAGE}`;

  useEffect(() => {
    api(url)
      .then((data) => setPage({ ...data, error: '' }))
      .catch((err) => setPage({ columns: [], rows: [], total: 0, error: err.message }));
  }, [url]);

  const more = () => {
    if (busy || page.rows.length >= page.total) return;
    setBusy(true);
    api(`${url}&offset=${page.rows.length}`)
      .then((data) => setPage((p) => ({ ...p, rows: [...p.rows, ...data.rows], error: '' })))
      .catch((err) => setPage((p) => ({ ...p, error: err.message })))
      .finally(() => setBusy(false));
  };

  const onScroll = (e) => {
    const box = e.currentTarget;
    if (box.scrollHeight - box.scrollTop - box.clientHeight < 300) more();
  };

  const header = sheet.header_rows?.length
    ? `Header row${sheet.header_rows.length > 1 ? 's' : ''} ${sheet.header_rows.join(' and ')}`
    : 'No header row found';

  return (
    <div className="h-full min-h-0 flex flex-col">
      <div className="shrink-0 px-3 py-1 text-[11px] text-[var(--text-3)] border-b border-[var(--border)]">
        {header}
        {page.total !== null && ` · ${page.rows.length} of ${page.total} rows`}
        {sheet.hidden && ' · Hidden sheet'}
        {warnings.length > 0 && (
          <details className="inline-block ml-2 align-top">
            <summary className="cursor-pointer text-[var(--folder)]">
              {warnings.length} warning{warnings.length > 1 ? 's' : ''}
            </summary>
            <ul className="m-0 pl-4 max-h-24 overflow-y-auto">
              {warnings.map((w) => <li key={w}>{w}</li>)}
            </ul>
          </details>
        )}
      </div>

      <div onScroll={onScroll} className="flex-1 min-h-0 overflow-auto">
        {page.error && <Message error>{page.error}</Message>}
        {page.total === null && <Message>Loading…</Message>}
        {page.total === 0 && !page.error && <Message>This sheet has no data rows.</Message>}
        {page.rows.length > 0 && (
          <table className="border-separate border-spacing-0 text-xs">
            <thead>
              <tr>
                <th className="sticky top-0 left-0 z-20 px-2 py-1.5 bg-[var(--surface-2)] border-r border-b border-[var(--border)]">#</th>
                {page.columns.map((name, i) => (
                  <th
                    key={i}
                    className="sticky top-0 z-10 px-2 py-1.5 min-w-28 max-w-80 text-left align-bottom font-semibold bg-[var(--surface-2)] border-r border-b border-[var(--border)]"
                  >
                    {name}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {page.rows.map((row) => (
                <tr key={row.row} className="hover:bg-[var(--hover)]">
                  <td className="sticky left-0 px-2 py-1 text-right tabular-nums text-[var(--text-3)] bg-[var(--surface-2)] border-r border-b border-[var(--border)]">
                    {row.row}
                  </td>
                  {row.values.map((value, i) => (
                    <td key={i} className="px-2 py-1 max-w-80 align-top border-r border-b border-[var(--border)]">
                      <div className="max-h-24 overflow-y-auto whitespace-pre-wrap break-words">{value}</div>
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {page.total !== null && page.rows.length < page.total && (
          <button type="button" onClick={more} disabled={busy} className="btn m-2 px-3 py-1 text-sm cursor-pointer">
            {busy ? 'Loading…' : 'Load more rows'}
          </button>
        )}
      </div>
    </div>
  );
}

export default function SheetPreview({ file, shown }) {
  const [sheets, setSheets] = useState(null);
  const [warnings, setWarnings] = useState([]); // by sheet, in workbook order
  const [active, setActive] = useState(null); // sheet position
  const [error, setError] = useState('');

  useEffect(() => {
    api(`/files/${file.id}/sheets`).then(setSheets).catch((err) => setError(err.message));
    api(`/files/${file.id}/sheet-report`)
      .then((report) => setWarnings(report.sheets.map((s) => s.warnings)))
      .catch(() => {}); // the preview works without them
  }, [file.id]);

  // open on the first sheet that Excel would show
  const current = sheets?.find((s) => s.position === active) ?? sheets?.find((s) => !s.hidden) ?? sheets?.[0];
  const name = current?.name;
  useEffect(() => {
    if (shown && name) noteSheet(file.id, name);
  }, [shown, name, file.id]);

  if (error) return <Message error>{error}</Message>;
  if (!sheets) return <Message>Loading…</Message>;
  if (!sheets.length) {
    return <Message>No saved rows for this file. Delete it and upload it again to preview it.</Message>;
  }

  return (
    <div className="h-full min-h-0 flex flex-col">
      <div className="flex-1 min-h-0">
        <SheetTable key={current.position} fileId={file.id} sheet={current} warnings={warnings[current.position - 1] ?? []} />
      </div>
      <div role="tablist" aria-label="Sheets" className="shrink-0 flex px-1 pb-1 overflow-x-auto bg-[var(--surface-2)] border-t border-[var(--border)]">
        {sheets.map((s) => (
          <button
            key={s.position}
            type="button"
            role="tab"
            aria-selected={s === current}
            onClick={() => setActive(s.position)}
            className={`sheet-tab shrink-0 h-7 px-3 text-xs cursor-pointer ${s === current ? 'active' : 'text-[var(--text-2)]'} ${s.hidden ? 'italic opacity-70' : ''}`}
          >
            {s.name}
          </button>
        ))}
      </div>
    </div>
  );
}
