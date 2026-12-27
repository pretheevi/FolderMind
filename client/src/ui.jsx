import PixelIcon from './PixelIcon';
import book from './icons/book.png';
import image from './icons/image-file.png';
import other from './icons/page.png';
import script from './icons/script-file.png';
import sheet from './icons/spreadsheet-file.png';
import text from './icons/text-file.png';
import markdown from './icons/text-editor.png';
import web from './icons/web-file.png';

const KINDS = [
  { ext: ['pdf'], icon: book },
  { ext: ['xlsx', 'csv'], icon: sheet },
  { ext: ['docx', 'txt'], icon: text },
  { ext: ['md'], icon: markdown },
  { ext: ['html'], icon: web },
  { ext: ['json', 'xml'], icon: script },
  { ext: ['png', 'jpg', 'jpeg', 'gif', 'webp', 'ico', 'svg'], icon: image },
  {
    ext: ['js', 'jsx', 'ts', 'tsx', 'mjs', 'cjs', 'py', 'java', 'kt', 'cs', 'go', 'rs', 'rb', 'php', 'c', 'h', 'cpp', 'hpp',
      'swift', 'sh', 'ps1', 'bat', 'sql', 'css', 'scss', 'less', 'vue', 'svelte', 'yml', 'yaml', 'toml', 'ini'],
    icon: script,
  },
];

export const Message = ({ children, error }) => (
  <p className={`m-0 p-8 text-center text-xs ${error ? 'text-[var(--danger)]' : 'text-[var(--text-3)]'}`}>{children}</p>
);

export function FileIcon({ name, size = 20 }) {
  const ext = name.split('.').pop().toLowerCase();
  return <PixelIcon icon={KINDS.find((k) => k.ext.includes(ext))?.icon ?? other} size={size} />;
}

export function IconButton({ icon, label, ...props }) {
  return (
    <button
      type="button"
      title={label}
      aria-label={label}
      className="btn size-7 shrink-0 grid place-items-center cursor-pointer disabled:opacity-40 disabled:cursor-default"
      {...props}
    >
      <PixelIcon icon={icon} />
    </button>
  );
}

export function MenuButton({ icon, children, danger, onClick }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`w-full px-2 py-1 flex items-center gap-2.5 hover:bg-[var(--titlebar)] hover:text-white cursor-pointer ${danger ? 'text-[var(--danger)]' : ''}`}
    >
      <PixelIcon icon={icon} /> <span className="truncate">{children}</span>
    </button>
  );
}
