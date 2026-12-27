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
| `App.jsx` | The page: tabs, and which preview each file type gets |
| `Explorer.jsx`, `Bin.jsx` | Folder tree and deleted files |
| `SearchWindow.jsx` | Search |
| `*Preview.jsx` | One preview for each kind of file |
| `LockedFrame.jsx` | The frame for Word and HTML files: no scripts, nothing from other servers |
| `passage.js` | Finds a search passage in text, CSV, JSON and XML files |
| `api.js` | Calls to the server, and its address |
| `index.css` | Colours of both themes, at the top |
| `icons/` | Pictures; the small drawn icons are in `PixelIcon.jsx` |
