const { contextBridge, ipcRenderer } = require('electron');

// for setup.html; main.js refuses it from any other page
contextBridge.exposeInMainWorld('foldermind', {
  setServer: (address) => ipcRenderer.invoke('set-server', address),
});
