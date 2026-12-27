import { File, FileCode, FileSpreadsheet, FileText } from 'lucide-react';

const KINDS = [
  { ext: ['pdf'], icon: FileText, color: 'var(--kind-pdf)' },
  { ext: ['xlsx', 'csv'], icon: FileSpreadsheet, color: 'var(--kind-sheet)' },
  { ext: ['docx', 'txt', 'md'], icon: FileText, color: 'var(--kind-doc)' },
  { ext: ['html', 'json', 'xml'], icon: FileCode, color: 'var(--kind-code)' },
];

export function FileIcon({ name }) {
  const ext = name.split('.').pop().toLowerCase();
  const kind = KINDS.find((k) => k.ext.includes(ext));
  const Icon = kind?.icon ?? File;
  return <Icon size={15} className="shrink-0" style={{ color: kind?.color ?? 'var(--kind-other)' }} />;
}

export function IconButton({ icon: Icon, label, ...props }) {
  return (
    <button
      type="button"
      title={label}
      aria-label={label}
      className="size-7 shrink-0 grid place-items-center rounded-md text-[var(--text-2)] cursor-pointer enabled:hover:bg-[var(--hover)] enabled:hover:text-[var(--text)] disabled:opacity-40 disabled:cursor-default"
      {...props}
    >
      <Icon size={15} />
    </button>
  );
}

export function MenuButton({ icon: Icon, children, danger, onClick }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`w-full px-3 py-1.5 flex items-center gap-2.5 hover:bg-[var(--hover)] cursor-pointer ${danger ? 'text-[var(--danger)]' : ''}`}
    >
      <Icon size={14} /> <span className="truncate">{children}</span>
    </button>
  );
}
