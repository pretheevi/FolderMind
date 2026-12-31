// FolderMind in its own window. It shows what the server gives out, so it is the same
// app as in a browser and is updated with the server. Only the address is kept here.
const { app, BrowserWindow, ipcMain, Menu, shell } = require('electron');
const fs = require('fs');
const path = require('path');
const { pathToFileURL } = require('url');

const SETUP = path.join(__dirname, 'setup.html');
const SETUP_URL = pathToFileURL(SETUP).href;
const settings = () => path.join(app.getPath('userData'), 'server.json');

let window = null;
let server = ''; // its origin, such as https://files.example.com

// Plain http would send the password readable, so only this computer may use it
function originOf(address) {
  const url = new URL(/^[a-z]+:\/\//i.test(address) ? address : `https://${address}`);
  const local = ['localhost', '127.0.0.1'].includes(url.hostname);
  if (url.protocol === 'https:' || (url.protocol === 'http:' && local)) return url.origin;
  throw new Error('The address must start with https://');
}

function savedServer() {
  try {
    return originOf(JSON.parse(fs.readFileSync(settings(), 'utf8')).server);
  } catch {
    return '';
  }
}

const within = (url) => !!server && (url.startsWith(`${server}/`) || url.startsWith(`blob:${server}/`));
const openOutside = (url) => /^https?:\/\//i.test(url) && shell.openExternal(url);

function askForServer(problem = '') {
  window.loadFile(SETUP, { query: { server, problem } });
}

function openServer() {
  window.loadURL(`${server}/`).catch(() => {}); // did-fail-load says why
}

function createWindow() {
  window = new BrowserWindow({
    width: 1280,
    height: 820,
    minWidth: 800,
    minHeight: 600,
    icon: path.join(__dirname, 'icon.png'),
    autoHideMenuBar: true,
    webPreferences: { preload: path.join(__dirname, 'preload.js'), plugins: true }, // plugins: the PDF viewer
  });
  const page = window.webContents;

  // downloads go to a Save dialog; other websites open in the browser
  page.setWindowOpenHandler(({ url }) => {
    if (within(url)) page.downloadURL(url);
    else openOutside(url);
    return { action: 'deny' };
  });
  page.on('will-navigate', (event, url) => {
    if (within(url) || url.startsWith(SETUP_URL)) return;
    event.preventDefault();
    openOutside(url);
  });
  page.on('did-fail-load', (_event, code, description, _url, isMainFrame) => {
    if (isMainFrame && code !== -3) askForServer(`Could not reach ${server}: ${description}`); // -3: replaced by another load
  });

  server = savedServer();
  if (server) openServer();
  else askForServer();
}

// only the page that asks for the address may set it
ipcMain.handle('set-server', (event, address) => {
  if (!event.senderFrame.url.startsWith(SETUP_URL)) return 'Not allowed';
  try {
    server = originOf(String(address).trim());
  } catch (error) {
    return error.message;
  }
  fs.writeFileSync(settings(), JSON.stringify({ server }));
  openServer();
  return '';
});

if (!app.requestSingleInstanceLock()) app.quit();
else {
  app.on('second-instance', () => {
    if (window?.isMinimized()) window.restore();
    window?.focus();
  });
  app.on('window-all-closed', () => app.quit());
  app.whenReady().then(() => {
    Menu.setApplicationMenu(Menu.buildFromTemplate([
      { label: 'FolderMind', submenu: [{ label: 'Change server…', click: () => askForServer() }, { role: 'quit' }] },
      { role: 'editMenu' },
      { role: 'viewMenu' },
    ]));
    createWindow();
  });
}
