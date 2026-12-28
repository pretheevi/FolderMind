import Icon from './Icon';

const KINDS = [
  { ext: ['pdf'], icon: 'pdf' },
  { ext: ['xlsx', 'csv'], icon: 'sheet' },
  { ext: ['docx', 'txt'], icon: 'text' },
  { ext: ['md'], icon: 'markdown' },
  { ext: ['html'], icon: 'web' },
  { ext: ['json', 'xml'], icon: 'code' },
  { ext: ['mp3', 'm4a', 'wav', 'ogg', 'opus', 'flac', 'aac'], icon: 'audio' },
  { ext: ['mp4', 'm4v', 'mov', 'webm', 'mkv'], icon: 'video' },
  { ext: ['png', 'jpg', 'jpeg', 'gif', 'webp', 'ico', 'svg'], icon: 'image' },
  {
    ext: ['js', 'jsx', 'ts', 'tsx', 'mjs', 'cjs', 'py', 'java', 'kt', 'cs', 'go', 'rs', 'rb', 'php', 'c', 'h', 'cpp', 'hpp',
      'swift', 'sh', 'ps1', 'bat', 'sql', 'css', 'scss', 'less', 'vue', 'svelte', 'yml', 'yaml', 'toml', 'ini'],
    icon: 'code',
  },
];

export const Message = ({ children, error }) => (
  <p className={`m-0 p-8 text-center text-xs ${error ? 'text-[var(--danger)]' : 'text-[var(--text-3)]'}`}>{children}</p>
);

export function FileIcon({ name, size = 20 }) {
  const ext = name.split('.').pop().toLowerCase();
  return <Icon name={KINDS.find((k) => k.ext.includes(ext))?.icon ?? 'other'} size={size} label={ext.length < 5 ? ext.toUpperCase() : ''} />;
}

export function IconButton({ icon, label, ...props }) {
  return (
    <button
      type="button"
      title={label}
      aria-label={label}
      className="btn icon-btn size-7 shrink-0 grid place-items-center cursor-pointer disabled:opacity-40 disabled:cursor-default"
      {...props}
    >
      <Icon name={icon} />
    </button>
  );
}

export function MenuButton({ icon, children, danger, onClick }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`menu-item w-full px-2 py-1 flex items-center gap-2.5 cursor-pointer ${danger ? 'text-[var(--danger)]' : ''}`}
    >
      <Icon name={icon} /> <span className="truncate">{children}</span>
    </button>
  );
}
