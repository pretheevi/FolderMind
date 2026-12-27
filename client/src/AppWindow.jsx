import { useEffect, useRef } from 'react';
import { X } from 'lucide-react';
import PixelIcon from './PixelIcon';

const BUTTON = 'btn size-6 shrink-0 grid place-items-center text-[var(--text)] cursor-pointer';

// An app that fills the desktop. A window that is not `active` stays loaded, so it
// comes back from the taskbar as it was. `tools` are extra buttons in its title bar.
export default function AppWindow({ title, icon, active, tools, onMinimize, onClose, children }) {
  const frame = useRef(null);

  useEffect(() => {
    if (active && !frame.current.contains(document.activeElement)) frame.current.focus();
  }, [active]);

  return (
    <section
      ref={frame}
      tabIndex={-1}
      aria-label={title}
      className={`window absolute inset-0 flex-col outline-none ${active ? 'flex' : 'hidden'}`}
    >
      <div className="titlebar tall">
        <PixelIcon icon={icon} size={20} />
        <h2 className="m-0 mr-auto truncate text-base font-medium">{title}</h2>
        {tools}
        <button type="button" title="Minimize to the taskbar" aria-label={`Minimize ${title}`} onClick={onMinimize} className={BUTTON}>
          <PixelIcon icon="minimize" size={14} />
        </button>
        <button type="button" title="Close" aria-label={`Close ${title}`} onClick={onClose} className={BUTTON}>
          <X size={14} />
        </button>
      </div>
      {children}
    </section>
  );
}
