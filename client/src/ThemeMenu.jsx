import Icon from './Icon';
import { MODES, STYLES, setLook, useLook } from './theme';

function Choice({ title, name, options }) {
  const look = useLook();
  return (
    <fieldset className="m-0 p-0 border-0">
      <legend className="mb-1.5 p-0 text-xs text-[var(--text-2)]">{title}</legend>
      <div className="flex gap-1">
        {options.map(({ id, label }) => (
          <button
            key={id}
            type="button"
            aria-pressed={look[name] === id}
            onClick={() => setLook({ [name]: id })}
            className={`btn h-7 px-2.5 text-sm whitespace-nowrap cursor-pointer ${look[name] === id ? 'pressed' : ''}`}
          >
            {label}
          </button>
        ))}
      </div>
    </fieldset>
  );
}

// The button in the taskbar that changes the style and colours of the app. A click
// anywhere else, or Escape, closes its panel.
export default function ThemeMenu({ onRemoveWallpaper }) {
  return (
    <>
      <button type="button" popoverTarget="theme-menu" title="Change the theme" className="btn h-7 shrink-0 px-2 flex items-center gap-2 text-sm cursor-pointer">
        <Icon name="theme" />
        <span className="max-sm:sr-only">Theme</span>
      </button>
      <div id="theme-menu" popover="auto" aria-label="Theme" className="window theme-menu text-[var(--text)]">
        <div className="p-3 grid gap-3">
          <Choice title="Style" name="style" options={STYLES} />
          <Choice title="Colours" name="mode" options={MODES} />
          {onRemoveWallpaper && (
            <button type="button" onClick={onRemoveWallpaper} className="btn h-7 px-2.5 text-sm cursor-pointer">Remove wallpaper</button>
          )}
        </div>
      </div>
    </>
  );
}
