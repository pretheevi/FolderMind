import { useEffect, useState } from 'react';

// The right-click menu: `menu` is null or { x, y, type, item, path }
export function useMenu() {
  const [menu, setMenu] = useState(null);

  useEffect(() => {
    const close = () => setMenu(null);
    const onKey = (e) => e.key === 'Escape' && close();
    window.addEventListener('click', close);
    window.addEventListener('contextmenu', close, true); // only one menu at a time
    window.addEventListener('blur', close); // a click inside a preview's frame
    window.addEventListener('keydown', onKey);
    return () => {
      window.removeEventListener('click', close);
      window.removeEventListener('contextmenu', close, true);
      window.removeEventListener('blur', close);
      window.removeEventListener('keydown', onKey);
    };
  }, []);

  const openMenu = (e, type = 'empty', item = null, path = []) => {
    e.preventDefault();
    e.stopPropagation();
    // keyboard activation has no pointer position, so open beside the button
    const box = e.currentTarget.getBoundingClientRect();
    const [px, py] = e.clientX || e.clientY ? [e.clientX, e.clientY] : [box.right - 192, box.bottom];
    setMenu({
      type,
      item,
      path,
      x: Math.max(8, Math.min(px, window.innerWidth - 200)),
      y: Math.max(8, Math.min(py, window.innerHeight - 230)),
    });
  };
  return [menu, openMenu];
}
