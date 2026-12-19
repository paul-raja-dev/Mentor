const { contextBridge, ipcRenderer } = require('electron');

const BACKEND_PORT = process.env.MENTOR_PORT || '8765';

contextBridge.exposeInMainWorld('mentorAPI', {
  apiBase: `http://127.0.0.1:${BACKEND_PORT}`,
  wsBase: `ws://127.0.0.1:${BACKEND_PORT}`,
  minimizeToOrb: () => ipcRenderer.send('window:minimize-to-orb'),
  restoreFromEval: () => ipcRenderer.send('window:restore-from-eval'),
  closeApp: () => ipcRenderer.send('window:close'),
  togglePin: (pinned) => ipcRenderer.send('window:toggle-pin', pinned),
});
