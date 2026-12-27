# FolderMind app

The browser app of [FolderMind](../README.md), made with React, Vite and Tailwind.
It needs the server running on <http://127.0.0.1:8000>.

```powershell
npm install; npm run dev
```

Then open <http://localhost:5174>. The port is fixed, because the server accepts
requests from this address only.

| Command | What it does |
|---|---|
| `npm run dev` | Starts the app and reloads it when a file changes |
| `npm run lint` | Checks the code |
| `npm run build` | Builds the app into `dist/` |

## Where things are in `src/`

| File | What |
|---|---|
| `App.jsx` | The desktop: which apps exist and which are open, minimized, maximized or on top |
| `Desktop.jsx`, `AppWindow.jsx` | Desktop icons and taskbar; the frame of an app, which moves and resizes it |
| `dragDrop.js` | Dragging files to folders and the Bin, and from the computer |
| `drag.js` | Follows the pointer while a window or panel is moved or resized |
| `RagApp.jsx` | FolderMind RAG: folder tree, open files and search |
| `FileExplorer.jsx` | File Explorer: one folder at a time, with big icons |
| `BinApp.jsx` | Bin: deleted files in a window of their own |
| `useFiles.js` | Folders, files, projects and the Bin, and every change to them. Both apps share it |
| `useTabs.js` | The open files |
| `Explorer.jsx`, `Bin.jsx` | Folder tree and Bin in FolderMind RAG |
| `Preview.jsx` | Which preview each file type gets |
| `SearchWindow.jsx` | Search |
| `*Preview.jsx` | One preview for each kind of file |
| `LockedFrame.jsx` | The frame for Word and HTML files: no scripts, nothing from other servers |
| `passage.js` | Finds a search passage in text, CSV, JSON and XML files |
| `api.js` | Calls to the server, and its address |
| `index.css` | Colours of both themes, at the top |
| `icons/` | Pictures; the small drawn icons are in `PixelIcon.jsx` |

To add an app, add it to `APPS` and `content` in `App.jsx`.
