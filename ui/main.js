const { app, BrowserWindow, ipcMain, screen } = require('electron');
const path = require('path');
const fs = require('fs');
const http = require('http');
const os = require('os');
const { spawn } = require('child_process');

// Required for Ubuntu 24.04 unprivileged user namespaces and Wayland coordinate positioning
app.commandLine.appendSwitch('no-sandbox');
app.commandLine.appendSwitch('ozone-platform', 'x11');

const BACKEND_PORT = process.env.MENTOR_PORT || '8765';
const BACKEND_URL = `http://127.0.0.1:${BACKEND_PORT}`;
const STATE_FILE = path.join(os.homedir(), '.config', 'mentor', 'window-state.json');

let mainWindow = null;
let orbWindow = null;
let backendProcess = null;

function loadWindowState() {
  try {
    if (fs.existsSync(STATE_FILE)) {
      return JSON.parse(fs.readFileSync(STATE_FILE, 'utf-8'));
    }
  } catch {
    // Ignore corrupt state file
  }
  const { width: screenW, height: screenH } = screen.getPrimaryDisplay().workAreaSize;
  const width = 460;
  const height = Math.min(760, screenH - 80);
  return {
    x: screenW - width - 24,
    y: 40,
    width,
    height,
  };
}

function saveWindowState() {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  try {
    fs.mkdirSync(path.dirname(STATE_FILE), { recursive: true });
    const bounds = mainWindow.getBounds();
    fs.writeFileSync(STATE_FILE, JSON.stringify(bounds, null, 2), 'utf-8');
  } catch {
    // Ignore write failures
  }
}

function animateWindowOpacity(targetWindow, steps, stepMs, done) {
  let idx = 0;
  const tick = () => {
    if (!targetWindow || targetWindow.isDestroyed()) {
      if (done) done();
      return;
    }
    targetWindow.setOpacity(steps[idx]);
    idx += 1;
    if (idx < steps.length) {
      setTimeout(tick, stepMs);
    } else if (done) {
      done();
    }
  };
  tick();
}

function startBackend() {
  const rootDir = path.resolve(__dirname, '..');
  const venvPython = path.join(rootDir, '.venv', 'bin', 'python');
  const cmd = fs.existsSync(venvPython) ? venvPython : 'uv';
  const args = fs.existsSync(venvPython)
    ? ['-m', 'uvicorn', 'backend.server:app', '--host', '127.0.0.1', '--port', BACKEND_PORT]
    : ['run', 'uvicorn', 'backend.server:app', '--host', '127.0.0.1', '--port', BACKEND_PORT];

  backendProcess = spawn(cmd, args, {
    cwd: rootDir,
    stdio: ['ignore', 'pipe', 'pipe'],
    env: { ...process.env },
  });

  backendProcess.stdout.on('data', (d) => process.stdout.write(`[mentor-api] ${d}`));
  backendProcess.stderr.on('data', (d) => process.stderr.write(`[mentor-api] ${d}`));
}

function waitForBackend(retries = 40) {
  return new Promise((resolve) => {
    const attempt = (left) => {
      const req = http.get(`${BACKEND_URL}/health`, (res) => {
        if (res.statusCode === 200) {
          resolve(true);
        } else if (left > 0) {
          setTimeout(() => attempt(left - 1), 250);
        } else {
          resolve(false);
        }
      });
      req.on('error', () => {
        if (left > 0) {
          setTimeout(() => attempt(left - 1), 250);
        } else {
          resolve(false);
        }
      });
      req.end();
    };
    attempt(retries);
  });
}

function createMainWindow() {
  const bounds = loadWindowState();
  mainWindow = new BrowserWindow({
    x: bounds.x,
    y: bounds.y,
    width: bounds.width,
    height: bounds.height,
    minWidth: 380,
    minHeight: 460,
    frame: false,
    transparent: true,
    alwaysOnTop: true,
    hasShadow: true,
    resizable: true,
    show: false,
    backgroundColor: '#00000000',
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });

  mainWindow.setAlwaysOnTop(true, 'floating');
  mainWindow.loadFile(path.join(__dirname, 'index.html'));

  mainWindow.once('ready-to-show', () => {
    mainWindow.setOpacity(0);
    mainWindow.show();
    animateWindowOpacity(mainWindow, [0.35, 0.7, 1], 25);
  });

  mainWindow.on('moved', saveWindowState);
  mainWindow.on('resized', saveWindowState);
  mainWindow.on('closed', () => {
    mainWindow = null;
  });
}

function ensureOrbWindow() {
  if (orbWindow && !orbWindow.isDestroyed()) {
    orbWindow.show();
    return;
  }
  const { width: screenW } = screen.getPrimaryDisplay().workAreaSize;
  orbWindow = new BrowserWindow({
    x: screenW - 68,
    y: 48,
    width: 48,
    height: 48,
    frame: false,
    transparent: true,
    alwaysOnTop: true,
    skipTaskbar: true,
    resizable: false,
    hasShadow: false,
    show: false,
    backgroundColor: '#00000000',
    webPreferences: {
      nodeIntegration: true,
      contextIsolation: false,
    },
  });
  orbWindow.setAlwaysOnTop(true, 'screen-saver');
  orbWindow.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true });
  orbWindow.loadFile(path.join(__dirname, 'orb.html'));
  orbWindow.once('ready-to-show', () => orbWindow.show());
  orbWindow.on('closed', () => {
    orbWindow = null;
  });
}

function collapseToOrb() {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  animateWindowOpacity(mainWindow, [0.65, 0.3, 0], 25, () => {
    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.hide();
    }
    ensureOrbWindow();
  });
}

function restoreFromOrb() {
  if (orbWindow && !orbWindow.isDestroyed()) {
    orbWindow.hide();
  }
  if (!mainWindow || mainWindow.isDestroyed()) return;
  mainWindow.setOpacity(0);
  mainWindow.show();
  mainWindow.focus();
  animateWindowOpacity(mainWindow, [0.35, 0.7, 1], 25);
}

ipcMain.on('window:minimize-to-orb', collapseToOrb);
ipcMain.on('orb:restore', restoreFromOrb);
ipcMain.on('window:restore-from-eval', restoreFromOrb);
ipcMain.on('window:close', () => app.quit());
ipcMain.on('window:toggle-pin', (_event, pinned) => {
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.setAlwaysOnTop(Boolean(pinned), 'floating');
  }
});

app.whenReady().then(async () => {
  startBackend();
  await waitForBackend();
  createMainWindow();
});

app.on('before-quit', () => {
  if (backendProcess && !backendProcess.killed) {
    backendProcess.kill('SIGTERM');
  }
});

app.on('window-all-closed', () => {
  app.quit();
});
