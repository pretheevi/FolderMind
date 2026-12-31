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
| `AuthGate.jsx`, `LoginScreen.jsx` | What shows before logging in: the first account, the login and a new password |
| `AccountApp.jsx` | Account: password, API tokens and users |
| `App.jsx` | The desktop: which apps exist and which are open, minimized, maximized or on top |
| `Desktop.jsx`, `AppWindow.jsx` | Desktop icons and taskbar; the frame of an app, which moves and resizes it |
| `dragDrop.js` | Dragging files to folders and the Bin, and from the computer |
| `drag.js` | Follows the pointer while a window or panel is moved or resized |
| `RagApp.jsx` | FolderMind RAG: folder tree, open files and search |
| `FileExplorer.jsx` | File Explorer: one folder at a time, with big icons |
| `BinApp.jsx` | Bin: deleted files in a window of their own |
| `TestRunnerApp.jsx`, `shownSheet.js` | Test Runner, and the sheet last seen in the preview |
| `VideoApp.jsx` | Video Player |
| `FileMapApp.jsx` | File Map: the star map and its search panel |
| `useFiles.js` | Folders, files, projects and the Bin, and every change to them. Both apps share it |
| `useTabs.js` | The open files |
| `Explorer.jsx`, `Bin.jsx` | Folder tree and Bin in FolderMind RAG |
| `Preview.jsx` | Which preview each file type gets |
| `SearchWindow.jsx`, `locate.js` | Search, in FolderMind RAG and File Map, and finding the file of a result |
| `Splitter.jsx` | The bar that resizes two panels |
| `*Preview.jsx` | One preview for each kind of file |
| `LockedFrame.jsx` | The frame for Word and HTML files: no scripts, nothing from other servers |
| `XmlPreview.jsx`, `xmlLinks.js` | XML with links to the web and to other files |
| `passage.js` | Finds a search passage in text, CSV, JSON and XML files |
| `ask.js` | Asks for a name, as the browser's prompt does not exist in the desktop app |
| `api.js` | Calls to the server, and its address |
| `theme.js`, `ThemeMenu.jsx` | The chosen style and colours, and the menu that changes them |
| `saved.js` | Saves the windows, open files and open folders in the browser, for the next refresh |
| `index.css` | The retro style and everything both styles share |
| `modern.css` | What the modern style changes |
| `fileKinds.js` | Which icon each kind of file gets |
| `Icon.jsx` | Which picture each icon name has in each style |
| `icons/`, `PixelIcon.jsx` | Retro pictures, and the small drawn retro icons |
| `icons/modern/` | Large icons of the modern style, made with an AI image tool. The small ones come from Lucide |

To add an app, add it to `APPS` and `content` in `App.jsx`, and its icon to `Icon.jsx`.
