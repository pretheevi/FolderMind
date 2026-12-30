import {
  ArrowLeft, ArrowUp, CircleX, Clapperboard, ClipboardPaste, Copy, Download, File, FileCode, FileImage, FileMusic, FilePlay, FileSpreadsheet, FileText, Folder,
  FolderCode, FolderOpen, FolderPlus, FolderSearch, FolderUp, Globe, Link, ListChecks, Minimize2, Minus, Orbit, Monitor, Palette, Pencil,
  RefreshCw, Scissors, Search, Square, Trash2, Undo2, Upload, UserRound, LogOut,
} from 'lucide-react';
import PixelIcon from './PixelIcon';
import { useLook } from './theme';
import book from './icons/book.png';
import checklist from './icons/checklist.png';
import computer from './icons/computer.png';
import copy from './icons/copy.png';
import cut from './icons/cut.png';
import galaxy from './icons/galaxy.png';
import folder from './icons/folder.png';
import folderNew from './icons/folder-new.png';
import folderPink from './icons/folder-pink.png';
import github from './icons/github.png';
import heart from './icons/heart.png';
import imageFile from './icons/image-file.png';
import page from './icons/page.png';
import palette from './icons/palette.png';
import paste from './icons/paste.png';
import recycleBin from './icons/recycle-bin.png';
import script from './icons/script-file.png';
import sheetFile from './icons/spreadsheet-file.png';
import note from './icons/sticky-note.png';
import textEditor from './icons/text-editor.png';
import textFile from './icons/text-file.png';
import webFile from './icons/web-file.png';
import videoScreen from './icons/video-screen.png';
import workspace from './icons/workspace.png';
import glassBin from './icons/modern/bin-empty.png';
import glassBinFull from './icons/modern/bin-full.png';
import glassDocument from './icons/modern/document.png';
import glassFolder from './icons/modern/folder.png';
import glassFolderEmpty from './icons/modern/folder-empty.png';
import glassImage from './icons/modern/image.png';
import glassMap from './icons/modern/map.png';
import glassPlayer from './icons/modern/player.png';
import glassTests from './icons/modern/tests.png';
import glassProject from './icons/modern/project.png';
import glassSearch from './icons/modern/search.png';
import glassSheet from './icons/modern/spreadsheet.png';

// What each name looks like in the retro style. Names that are not here are drawn
// in PixelIcon.jsx.
const RETRO = {
  brand: heart, rag: workspace, files: folderPink, computer, theme: palette,
  bin: recycleBin, binFull: recycleBin, player: videoScreen, tests: checklist, map: galaxy, account: computer, logout: 'back',
  folder, folderOpen: folderPink, folderEmpty: folderPink, folderNew, project: github,
  copy, cut, paste, rename: note,
  pdf: book, sheet: sheetFile, text: textFile, markdown: textEditor, web: webFile, code: script, image: imageFile, audio: page, video: page, other: page,
};

// The modern style has pictures for large icons, and line icons where a picture
// would be too small to see
const LARGE = {
  player: glassPlayer, tests: glassTests, map: glassMap,
  rag: glassSearch, files: glassFolder, bin: glassBin, binFull: glassBinFull,
  folder: glassFolder, folderOpen: glassFolder, folderEmpty: glassFolderEmpty, project: glassProject,
  pdf: glassDocument, sheet: glassSheet, text: glassDocument, markdown: glassDocument, web: glassDocument,
  code: glassDocument, image: glassImage, audio: glassDocument, video: glassDocument, other: glassDocument,
};
const SMALL = {
  brand: FolderSearch, rag: FolderSearch, files: FolderOpen, computer: Monitor, theme: Palette,
  bin: Trash2, binFull: Trash2,
  folder: Folder, folderOpen: FolderOpen, folderEmpty: Folder, folderNew: FolderPlus, project: FolderCode,
  copy: Copy, cut: Scissors, paste: ClipboardPaste, rename: Pencil,
  pdf: FileText, sheet: FileSpreadsheet, text: FileText, markdown: FileText, web: Globe, code: FileCode, image: FileImage, audio: FileMusic, video: FilePlay, other: File,
  search: Search, upload: Upload, download: Download, player: Clapperboard, tests: ListChecks, map: Orbit, account: UserRound, logout: LogOut, folderUp: FolderUp, refresh: RefreshCw, restore: Undo2, empty: CircleX,
  minimize: Minus, maximize: Square, unmaximize: Minimize2, back: ArrowLeft, up: ArrowUp, link: Link,
};
export const LINE_ICONS = SMALL; // for drawings, which the File Map makes
const FILLED = ['folder', 'folderEmpty'];
const PICTURE_SIZE = 32; // from here on

// An icon in the style that is on. `label` is a short text, such as PDF, for the
// large document icon, which is the same for several kinds of file.
export default function Icon({ name, size = 18, label }) {
  const { style } = useLook();
  if (style === 'retro') return <PixelIcon icon={RETRO[name] ?? name} size={size} />;
  if (size >= PICTURE_SIZE && LARGE[name]) {
    return (
      <span className="glass-icon relative shrink-0" style={{ width: size, height: size }}>
        <img src={LARGE[name]} alt="" width={size} height={size} draggable={false} />
        {label && LARGE[name] === glassDocument && <span aria-hidden="true" className="icon-label">{label}</span>}
      </span>
    );
  }
  const Line = SMALL[name];
  return (
    <Line
      aria-hidden="true"
      size={Math.max(12, size - 2)}
      strokeWidth={1.75}
      className="shrink-0"
      fill={FILLED.includes(name) ? 'currentColor' : 'none'}
    />
  );
}
