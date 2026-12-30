import { extOf, kindOf } from './fileKinds';
import Icon from './Icon';

export const Message = ({ children, error }) => (
  <p className={`m-0 p-8 text-center text-xs ${error ? 'text-[var(--danger)]' : 'text-[var(--text-3)]'}`}>{children}</p>
);

export function FileIcon({ name, size = 20 }) {
  const ext = extOf(name);
  return <Icon name={kindOf(name)} size={size} label={ext.length < 5 ? ext.toUpperCase() : ''} />;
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
