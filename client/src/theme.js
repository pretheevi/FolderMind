import { useSyncExternalStore } from 'react';

// How the app looks: a style, and a light or dark mode that can follow the computer
export const STYLES = [{ id: 'modern', label: 'Modern' }, { id: 'retro', label: 'Retro' }];
export const MODES = [
  { id: 'light', label: 'Light' },
  { id: 'dark', label: 'Dark' },
  { id: 'computer', label: 'Same as computer' },
];

const KEYS = { style: 'foldermind-style', mode: 'foldermind-theme' };
const system = window.matchMedia('(prefers-color-scheme: dark)');

// storage can be blocked in the browser; a choice then lasts until a reload
function saved(name, options) {
  try {
    const value = localStorage.getItem(KEYS[name]);
    return options.some((option) => option.id === value) ? value : null;
  } catch {
    return null;
  }
}

let look = { style: saved('style', STYLES) ?? 'modern', mode: saved('mode', MODES) ?? 'computer' };
const listeners = new Set();

function apply() {
  const dark = look.mode === 'dark' || (look.mode === 'computer' && system.matches);
  Object.assign(document.documentElement.dataset, { style: look.style, theme: dark ? 'dark' : 'light' });
}
apply(); // before the first drawing, so the page does not flash
system.addEventListener('change', apply);

// `change` is such as { style: 'retro' } or { mode: 'dark' }
export function setLook(change) {
  look = { ...look, ...change };
  apply();
  try {
    for (const [name, value] of Object.entries(change)) localStorage.setItem(KEYS[name], value);
  } catch {
    // not remembered
  }
  listeners.forEach((listener) => listener());
}

function subscribe(listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export const useLook = () => useSyncExternalStore(subscribe, () => look);
