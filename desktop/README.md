# FolderMind for Windows

An [Electron](https://www.electronjs.org/) window around the web app. It holds no copy of
the app: it opens your server, so it updates when the server does.

```powershell
cd desktop; npm install; npm start
```

On first start it asks for the server's address: `https://your-domain`, or
`http://localhost:5174` while you run the server and client on this computer. Plain
`http` is accepted only for this computer. **FolderMind > Change server** (press Alt for
the menu) changes it.

```powershell
cd desktop; npm run dist
```

makes the installer in `desktop/dist/`. It is not signed, so Windows warns on install;
a code-signing certificate removes the warning. Update Electron now and then for its
security fixes: `npm install --save-dev electron@latest`.
