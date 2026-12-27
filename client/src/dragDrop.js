// Dragging files and folders: onto a folder to move them, onto the Bin to delete them,
// and from the computer into a folder to upload them. The elements are marked with data
// attributes, styled in index.css, so nothing is drawn again while the pointer moves.

import { inProject } from './api';

const BIN = 'bin';
// a long press on a touch screen opens the menu instead
const canDrag = window.matchMedia('(pointer: fine)').matches;

let dragged = null; // { type, item, path }, or null for files from the computer
let marked = null; // the element that would receive the drop

const idOf = (path) => path.at(-1)?.id ?? null;
const fromComputer = (e) => e.dataTransfer.types.includes('Files');

function mark(element) {
  if (marked === element) return;
  marked?.removeAttribute('data-drop');
  element?.setAttribute('data-drop', '');
  marked = element;
}

function finish() {
  mark(null);
  dragged = null;
  document.body.classList.remove('dragging');
}

// A file dropped beside a folder would replace the whole app, and a preview's frame would
// take it. Both are stopped here, before a folder may accept the file.
const refuse = (e) => {
  if (!fromComputer(e)) return;
  e.preventDefault();
  e.dataTransfer.dropEffect = 'none';
  document.body.classList.add('dragging');
};
window.addEventListener('dragenter', refuse, true);
window.addEventListener('dragover', refuse, true);
window.addEventListener('drop', (e) => fromComputer(e) && e.preventDefault(), true);
window.addEventListener('dragleave', (e) => !e.relatedTarget && !dragged && finish());

// For an element that shows a file or folder
export function dragItem(entry) {
  return {
    draggable: canDrag && !entry.item.project_id, // a project changes in its own folder
    onDragStart: (e) => {
      e.stopPropagation();
      dragged = entry;
      e.dataTransfer.effectAllowed = 'move';
      e.dataTransfer.setData('application/x-foldermind', entry.item.id); // Firefox needs some data
      e.currentTarget.setAttribute('data-dragged', '');
      document.body.classList.add('dragging');
    },
    onDragEnd: (e) => {
      e.currentTarget.removeAttribute('data-dragged');
      finish();
    },
  };
}

function accepts(e, place, files) {
  if (place !== BIN && inProject(place)) return false;
  if (!dragged) return fromComputer(e) && place !== BIN && !files.progress;
  if (place === BIN) return true;
  if (idOf(dragged.path) === idOf(place)) return false; // it is there already
  return !place.some((folder) => folder.id === dragged.item.id); // not into itself
}

// For an element that stands for a folder or the Bin. `place` is a list of folders, from
// the root to the one that receives the drop, or 'bin'. The innermost place decides.
export function dropPlace(place, files) {
  const over = (e) => {
    e.stopPropagation();
    if (!accepts(e, place, files)) {
      mark(null);
      return;
    }
    e.preventDefault();
    e.dataTransfer.dropEffect = dragged ? 'move' : 'copy';
    mark(e.currentTarget);
  };
  return {
    onDragEnter: over,
    onDragOver: over,
    onDragLeave: (e) => {
      if (marked === e.currentTarget && !marked.contains(e.relatedTarget)) mark(null);
    },
    onDrop: (e) => {
      e.preventDefault();
      e.stopPropagation();
      const entry = dragged;
      const accepted = accepts(e, place, files);
      finish();
      if (!accepted) return;
      if (!entry) readDrop(e.dataTransfer).then((picked) => files.upload(picked, place));
      else if (place === BIN) files.remove(entry);
      else files.move(entry, place);
    },
  };
}

// The files in a drop, also those inside folders. `folders` holds the names of the
// folders a file was in, for `upload` to make them again.
async function readDrop(transfer) {
  // the browser empties the drop after this turn, so take everything out first
  const loose = [...transfer.files];
  const entries = [...transfer.items].map((item) => item.webkitGetAsEntry?.()).filter(Boolean);
  if (!entries.length) return loose;

  const found = [];
  const read = async (entry, folders) => {
    if (entry.isFile) {
      const file = await new Promise((resolve, reject) => entry.file(resolve, reject));
      file.folders = folders;
      found.push(file);
      return;
    }
    const reader = entry.createReader();
    for (;;) {
      // comes in parts, until an empty one
      const part = await new Promise((resolve, reject) => reader.readEntries(resolve, reject));
      if (!part.length) return;
      for (const child of part) await read(child, [...folders, entry.name]);
    }
  };
  try {
    for (const entry of entries) await read(entry, []);
  } catch (err) {
    window.alert(`Could not read the dropped files: ${err.message}`);
    return [];
  }
  return found;
}
