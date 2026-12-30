import { useEffect, useRef, useState } from 'react';
import { api, testExportUrl } from './api';
import { useSaved } from './saved';
import Splitter from './Splitter';
import { IconButton, Message } from './ui';

const STATUSES = [
  { id: 'PASS', label: 'Pass', color: 'var(--good)' },
  { id: 'FAIL', label: 'Fail', color: 'var(--danger)' },
  { id: 'NA', label: 'NA', color: 'var(--text-3)' },
  { id: 'Not Executed', label: 'Not executed', color: 'transparent' },
];
// what a case shows: a saved result, else what the sheet says
const statusOf = (c) => STATUSES.find((s) => s.id.toLowerCase() === (c.status ?? c.sheet_status).trim().toLowerCase()) ?? STATUSES[3];
const keyOf = (run) => `${run.file_id}/${run.position}`;

const Field = ({ title, text }) => text && (
  <section>
    <h4 className="m-0 mb-1 text-xs text-[var(--text-2)]">{title}</h4>
    <p className="m-0 whitespace-pre-wrap break-words">{text}</p>
  </section>
);

function Case({ test, onSave }) {
  const [note, setNote] = useState(test.note);
  const status = statusOf(test);
  return (
    <div className="p-3 grid gap-3 text-[13px] leading-relaxed select-text">
      <h3 className="m-0 text-sm font-medium">{test.id} · {test.title}</h3>
      {test.fields.map((f) => <Field key={f.name} title={f.name} text={f.text} />)}
      <div role="group" aria-label="Result" className="flex flex-wrap gap-1">
        {STATUSES.map((s) => (
          <button key={s.id} type="button" aria-pressed={status === s} onClick={() => onSave(test, s.id, note)} className={`btn h-7 px-3 text-sm cursor-pointer ${status === s ? 'pressed' : ''}`}>
            {s.label}
          </button>
        ))}
      </div>
      <label className="grid gap-1">
        <span className="text-xs text-[var(--text-2)]">Note (no patient data)</span>
        <textarea
          rows={3}
          maxLength={4000}
          value={note}
          onChange={(e) => setNote(e.target.value)}
          onBlur={() => note !== test.note && onSave(test, status.id, note)}
          className="sunken p-2 text-[13px] resize-y"
        />
      </label>
    </div>
  );
}

// Test cases from the Excel files in FolderMind, run one at a time. `files` tells when to look again.
export default function TestRunnerApp({ files, chosen, onChoose }) {
  const [runs, setRuns] = useState(null);
  const [width, setWidth] = useSaved('tests.listWidth', 280, Number.isFinite);
  const [loaded, setLoaded] = useState({ key: '', cases: [] });
  const [row, setRow] = useState(null);
  const [error, setError] = useState('');
  const saving = useRef(Promise.resolve()); // saves go one after another, so the last one wins
  const { listings, binned } = files;

  useEffect(() => {
    const controller = new AbortController();
    api('/test-runs', { signal: controller.signal })
      .then(setRuns)
      .catch((err) => !controller.signal.aborted && setError(err.message));
    return () => controller.abort();
  }, [listings, binned]);

  // of a file opened from its menu, or of all files, the first sheet written as test cases
  const first = (all) => all?.find((r) => r.has_ids) ?? all?.[0];
  const [fromMenu, sheetName] = chosen.split(/#(.*)/s);
  const ofFile = runs?.filter((r) => r.file_id === fromMenu);
  const asked = runs?.find((r) => keyOf(r) === chosen) ?? ofFile?.find((r) => r.sheet === sheetName) ?? first(ofFile);
  // a file that was opened from its menu but has no saved rows
  const without = chosen.includes('#') && !!runs && !asked;
  const run = asked ?? (without ? undefined : first(runs));
  const key = run ? keyOf(run) : '';

  useEffect(() => {
    if (!key) return undefined;
    const controller = new AbortController();
    const [fileId, position] = key.split('/');
    api(`/test-runs/${fileId}/sheets/${position}`, { signal: controller.signal })
      .then(({ cases }) => {
        setLoaded({ key, cases });
        setError('');
      })
      .catch((err) => !controller.signal.aborted && setError(err.message));
    return () => controller.abort();
  }, [key]);

  const cases = loaded.key === key ? loaded.cases : [];
  const index = Math.max(0, cases.findIndex((c) => c.row === row));
  const test = cases[index];
  const count = (id) => cases.filter((c) => statusOf(c).id === id).length;

  const save = (changed, status, note) => {
    const at = key;
    saving.current = saving.current.then(() => api(`/test-runs/${run.file_id}/sheets/${run.position}/rows/${changed.row}`, { method: 'PUT', body: { status, note } })
      .then((saved) => {
        setLoaded((now) => (now.key === at ? { ...now, cases: now.cases.map((c) => (c.row === saved.row ? saved : c)) } : now));
        setError('');
      })
      .catch((err) => setError(`${changed.id} was not saved. ${err.message}`)));
    return saving.current;
  };

  // after the last save, so that it is in the copy
  const download = () => saving.current.then(() => window.open(testExportUrl(run.file_id, run.position), '_blank'));

  if (runs?.length === 0) return <Message>No sheets yet. Upload an Excel file.</Message>;

  return (
    <div className="flex-1 min-h-0 flex flex-col">
      <div className="shrink-0 p-1 flex items-center gap-1">
        <select aria-label="Test case sheet" value={key} onChange={(e) => onChoose(e.target.value)} className="sunken h-7 min-w-0 flex-1 px-1 text-[13px]">
          {without && <option value="">Choose a sheet</option>}
          {runs?.map((r) => (
            <option key={keyOf(r)} value={keyOf(r)}>{`${r.file_name} › ${r.sheet} (${r.folder_path})`}</option>
          ))}
        </select>
        <button type="button" disabled={!run} onClick={download} className="btn h-7 px-2 text-sm whitespace-nowrap cursor-pointer disabled:opacity-40">
          Download results
        </button>
        <IconButton icon="refresh" label="Refresh" onClick={files.reload} />
      </div>
      {error && <Message error>{error}</Message>}
      <div className="flex-1 min-h-0 mx-1 flex">
        <ul aria-label="Test cases" style={{ width }} className="sunken max-w-[50%] shrink-0 m-0 p-1 list-none overflow-y-auto">
          {cases.map((c) => (
            <li key={c.row}>
              <button type="button" aria-current={c === test ? 'true' : undefined} onClick={() => setRow(c.row)} className={`w-full px-2 py-1 flex items-start gap-2 text-left cursor-pointer ${c === test ? 'bg-[var(--selected)]' : 'hover:bg-[var(--hover)]'}`}>
                <span title={statusOf(c).label} className="dot mt-1 size-2.5 shrink-0 border border-[var(--text)]" style={{ background: statusOf(c).color }} />
                <span className="min-w-0">
                  <span className="block text-[11px] text-[var(--text-2)]">{c.id}</span>
                  <span className="block text-[13px] break-words">{c.title}</span>
                </span>
              </button>
            </li>
          ))}
        </ul>
        <Splitter label="Resize test case list" onWidth={setWidth} />
        <div className="sunken flex-1 min-w-0 overflow-y-auto">
          {test ? (
            <>
              <Case key={`${key}/${test.row}`} test={test} onSave={save} />
              <div className="px-3 pb-3 flex gap-1">
                <button type="button" disabled={index === 0} onClick={() => setRow(cases[index - 1].row)} className="btn h-7 px-3 text-sm cursor-pointer disabled:opacity-40">Previous</button>
                <button type="button" disabled={index === cases.length - 1} onClick={() => setRow(cases[index + 1].row)} className="btn h-7 px-3 text-sm cursor-pointer disabled:opacity-40">Next</button>
              </div>
            </>
          ) : (
            <Message>
              {without ? 'That file has no saved rows. Upload it again to read them.' : error ? '' : 'Loading…'}
            </Message>
          )}
        </div>
      </div>
      <p aria-live="polite" className="status m-1 px-2 py-0.5 text-[11px] truncate text-[var(--text-2)]">
        {`${cases.length} cases · ${count('PASS')} passed · ${count('FAIL')} failed · ${count('NA')} NA · ${count('Not Executed')} not executed`}
      </p>
    </div>
  );
}
