import { useEffect, useState } from 'react';

// What the desktop looked like, so that it comes back after a refresh: windows, sizes
// and the ids of open files and folders. Names, contents and searches are not saved.
// A key that starts with an app's id, such as "rag.tabs", is forgotten when it closes.
const KEY = 'foldermind-desktop';
const DELAY = 300; // a window being dragged changes many times a second

let state = {};
try {
  const found = JSON.parse(localStorage.getItem(KEY));
  if (found && typeof found === 'object' && !Array.isArray(found)) state = found;
} catch {
  // damaged, or storage is blocked in the browser: start with an empty desktop
}

let waiting = null;
function write() {
  clearTimeout(waiting);
  waiting = null;
  try {
    localStorage.setItem(KEY, JSON.stringify(state));
  } catch {
    // not remembered
  }
}
window.addEventListener('pagehide', () => waiting && write());

function change(next) {
  state = next;
  waiting ??= setTimeout(write, DELAY);
}

export const remember = (key, value) => change({ ...state, [key]: value });
// at once, not after the delay: when a user logs out the page is loaded again
export const clearDesktop = () => {
  state = {};
  write();
};
export const forget = (app) =>
  change(Object.fromEntries(Object.entries(state).filter(([key]) => !key.startsWith(`${app}.`))));

// The saved value, or `first` if there is none or it fails the `check`
export function recall(key, first, check) {
  const value = state[key];
  return value !== undefined && check(value) ? value : first;
}

export const isIds = (value) => Array.isArray(value) && value.every((id) => typeof id === 'string');

// Like useState, but saved
export function useSaved(key, first, check) {
  const [value, setValue] = useState(() => recall(key, first, check));
  useEffect(() => remember(key, value), [key, value]);
  return [value, setValue];
}
