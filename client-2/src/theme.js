import { useEffect, useState } from 'react';

const KEY = 'foldermind-theme';
const system = window.matchMedia('(prefers-color-scheme: dark)');

// storage can be blocked in the browser; the button then works until a reload
function saved() {
  try {
    const theme = localStorage.getItem(KEY);
    return theme === 'light' || theme === 'dark' ? theme : null;
  } catch {
    return null;
  }
}

const current = () => saved() ?? (system.matches ? 'dark' : 'light');
const apply = (theme) => {
  document.documentElement.dataset.theme = theme;
};
apply(current()); // before the first drawing, so the page does not flash

// Follows the computer's setting until the button is used, then remembers the choice
export function useTheme() {
  const [theme, setTheme] = useState(current);

  useEffect(() => apply(theme), [theme]);

  useEffect(() => {
    const follow = () => !saved() && setTheme(system.matches ? 'dark' : 'light');
    system.addEventListener('change', follow);
    return () => system.removeEventListener('change', follow);
  }, []);

  const toggle = () => {
    const next = theme === 'dark' ? 'light' : 'dark';
    try {
      localStorage.setItem(KEY, next);
    } catch {
      // not remembered
    }
    setTheme(next);
  };
  return [theme, toggle];
}
