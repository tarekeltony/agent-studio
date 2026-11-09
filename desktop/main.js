'use strict';
/*
 * Agent Studio desktop shell (Electron main process).
 *
 * The shell never bundles Python: it starts the local service on the REAL system interpreter
 * (`<python> run_studio.py --no-browser --port 0 --ready-file <path>`), waits for /api/health, then shows the UI
 * served by the service. It owns the service lifetime: graceful POST /api/shutdown on quit, taskkill /T /F as the
 * fallback, and the service itself watches this process (STUDIO_PARENT_PID) and sits in a kill-on-close Job Object.
 *
 * Local pages (splash.html, error.html) have no preload and no Node access. Their buttons navigate to
 * `<page>?action=<name>`; the main process intercepts that navigation (will-navigate), cancels it and acts.
 */
const { app, BrowserWindow, Menu, dialog, shell, session } = require('electron');
const { spawn, execFile } = require('child_process');
const crypto = require('crypto');
const fs = require('fs');
const http = require('http');
const os = require('os');
const path = require('path');
const { pathToFileURL } = require('url');

// ------------------------------------------------------------------ single instance (before anything else)
if (!app.requestSingleInstanceLock()) {
  app.quit();
  process.exit(0);
}

// ------------------------------------------------------------------ paths and configuration
const LOCAL = process.env.LOCALAPPDATA || path.join(os.homedir(), 'AppData', 'Local');
const APP_ROOT = path.join(LOCAL, 'AgentStudio');
const DATA_DIR = process.env.STUDIO_DATA || path.join(APP_ROOT, 'data');
const LOG_DIR = process.env.STUDIO_LOG_DIR || path.join(APP_ROOT, 'logs');
const MIGRATE_FROM = process.env.STUDIO_MIGRATE_FROM || path.join(os.homedir(), 'Developer', 'agent-studio', 'data');
const SERVICE_DIR = app.isPackaged ? path.join(process.resourcesPath, 'service') : path.resolve(__dirname, '..');
const RUN_DIR = path.join(os.tmpdir(), 'AgentStudio');
const SPLASH_HTML = path.join(__dirname, 'splash.html');
const ERROR_HTML = path.join(__dirname, 'error.html');
const START_TIMEOUT_MS = 45000;
const SHUTDOWN_WAIT_MS = 20000;
const BRAND_BG = '#00313C';

// ------------------------------------------------------------------ logging (never logs the token)
let secret = '';                      // current token, redacted from anything written to the log
function logFile() {
  const d = new Date();
  const ymd = `${d.getFullYear()}${String(d.getMonth() + 1).padStart(2, '0')}${String(d.getDate()).padStart(2, '0')}`;
  return path.join(LOG_DIR, `desktop-${ymd}.log`);
}
function log(tag, msg) {
  let text = String(msg);
  if (secret) text = text.split(secret).join('[token]');
  const lines = text.split(/\r?\n/).filter((l) => l.length).map((l) => `${new Date().toISOString()} [${tag}] ${l}\n`);
  if (!lines.length) return;
  try {
    fs.mkdirSync(LOG_DIR, { recursive: true });
    fs.appendFileSync(logFile(), lines.join(''), 'utf8');
  } catch (_) { /* logging must never break the app */ }
}

// ------------------------------------------------------------------ state
let splash = null;
let mainWindow = null;
let svc = null;                       // { child, pid, port, token, origin, readyFile, exited, expected, exitInfo, tail }
let quitting = false;                 // true once we are allowed to really quit
let quitFlow = null;                  // promise of the running close/quit flow (prevents double shutdown)
let startupSkipMigration = false;     // user chose "Continue without old sessions" this launch
let restarting = false;

// ------------------------------------------------------------------ helpers
function findPython() {
  if (process.env.STUDIO_PYTHON) return Promise.resolve(process.env.STUDIO_PYTHON);
  const fixed = 'C:\\Python314\\python.exe';
  if (fs.existsSync(fixed)) return Promise.resolve(fixed);
  return new Promise((resolve) => {
    execFile('where', ['python'], { windowsHide: true, timeout: 10000 }, (err, stdout) => {
      const all = String(stdout || '').split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
      const real = all.filter((p) => !/\\WindowsApps\\/i.test(p));
      resolve(real[0] || all[0] || null);
    });
  });
}

function run(file, args, opts) {
  return new Promise((resolve) => {
    execFile(file, args, { windowsHide: true, maxBuffer: 16 * 1024 * 1024, ...opts }, (err, stdout, stderr) => {
      const code = err ? (typeof err.code === 'number' ? err.code : null) : 0;
      resolve({ err, code, stdout: String(stdout || ''), stderr: String(stderr || '') });
    });
  });
}

function serviceEnv(token) {
  const env = { ...process.env };
  delete env.ELECTRON_RUN_AS_NODE;
  delete env.STUDIO_PORT;
  return {
    ...env,
    STUDIO_DATA: DATA_DIR,
    STUDIO_TOKEN_OVERRIDE: token,
    STUDIO_PARENT_PID: String(process.pid),
    PYTHONIOENCODING: 'utf-8',
    PYTHONUNBUFFERED: '1',
  };
}

/** Plain loopback HTTP call (no Origin header). Resolves {status, json} or rejects. */
function api(s, method, p, body, timeoutMs = 3000) {
  return new Promise((resolve, reject) => {
    const data = body === undefined ? null : Buffer.from(JSON.stringify(body));
    const headers = { 'X-Studio-Token': s.token };
    if (data) { headers['Content-Type'] = 'application/json'; headers['Content-Length'] = data.length; }
    const req = http.request({ host: '127.0.0.1', port: s.port, method, path: p, headers, timeout: timeoutMs }, (res) => {
      const chunks = [];
      res.on('data', (c) => chunks.push(c));
      res.on('end', () => {
        let json = null;
        try { json = JSON.parse(Buffer.concat(chunks).toString('utf8')); } catch (_) { /* not JSON */ }
        resolve({ status: res.statusCode, json });
      });
    });
    req.on('timeout', () => req.destroy(new Error('timeout')));
    req.on('error', reject);
    if (data) req.write(data);
    req.end();
  });
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const isAlive = (s) => !!s && !s.exited;

function waitExit(s, ms) {
  if (!isAlive(s)) return Promise.resolve(true);
  return new Promise((resolve) => {
    const t = setTimeout(() => resolve(false), ms);
    s.child.once('exit', () => { clearTimeout(t); resolve(true); });
  });
}

// ------------------------------------------------------------------ splash window
function createSplash() {
  splash = new BrowserWindow({
    width: 460, height: 320, frame: false, resizable: false, show: false, center: true,
    backgroundColor: BRAND_BG, title: 'Agent Studio', icon: path.join(__dirname, 'build', 'icon.ico'),
    webPreferences: { contextIsolation: true, nodeIntegration: false, sandbox: true },
  });
  splash.setMenu(null);
  splash.once('ready-to-show', () => splash && splash.show());
  splash.on('close', () => { if (!quitting && !mainWindow) requestQuit(); });   // Alt+F4 on the splash = quit
  splash.on('closed', () => { splash = null; });
  guardLocalPage(splash, SPLASH_HTML, (action) => {
    if (action === 'retry') startup();
    else if (action === 'continue') { startupSkipMigration = true; startup(); }
    else if (action === 'quit') quitNow();
  });
  return splash.loadFile(SPLASH_HTML);
}

function splashCall(fn, arg) {
  if (!splash || splash.isDestroyed()) return;
  const js = `window.${fn} && window.${fn}(${JSON.stringify(arg === undefined ? null : arg)})`;
  splash.webContents.executeJavaScript(js).catch(() => {});
}
function status(text) { log('shell', `status: ${text}`); splashCall('setStatus', text); }
function splashError(message, opts = {}) {
  if (quitting || quitFlow) return;                 // closing: never resurrect the splash
  log('shell', `error shown: ${message}`);
  if (!splash) {
    createSplash().then(() => splashError(message, opts));
    return;
  }
  splash.setResizable(true);
  splash.setSize(620, 440);
  splash.center();
  splashCall('showError', { message, log: logFile(), canContinue: !!opts.canContinue });
  splash.show(); splash.focus();
}

/** The `action` of a `<local page>?action=x` URL, or null. File URLs are compared case-insensitively. */
function localAction(url, file) {
  try {
    const u = new URL(url);
    const b = pathToFileURL(file);
    if (u.protocol !== 'file:' || decodeURIComponent(u.pathname).toLowerCase() !== decodeURIComponent(b.pathname).toLowerCase()) return null;
    return u.searchParams.get('action');
  } catch (_) { return null; }
}

/** Local pages: no navigation anywhere; `<page>?action=x` becomes a callback. No new windows. */
function guardLocalPage(win, file, onAction) {
  win.webContents.on('will-navigate', (e, url) => {
    e.preventDefault();
    const action = localAction(url, file);
    if (action) onAction(action);
  });
  win.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
}

// ------------------------------------------------------------------ service lifecycle
async function checkPython() {
  const py = await findPython();
  if (!py) {
    return { error: 'Python was not found.\n\nAgent Studio runs on your installed Python 3.14. Install it (or set STUDIO_PYTHON to python.exe) and try again.' };
  }
  const r = await run(py, ['-c', 'import fastapi, uvicorn, multipart'], { cwd: SERVICE_DIR, timeout: 60000 });
  if (r.code === 0) return { py };
  log('shell', `python check failed (${py}): ${r.stderr || (r.err && r.err.message)}`);
  const m = /No module named '([^']+)'/.exec(r.stderr);
  if (m) {
    return { error: `Python is missing a package Agent Studio needs.\n\nPython used: ${py}\nMissing module: ${m[1]}\n\nInstall the packages, then click Try again:\npython -m pip install fastapi uvicorn python-multipart\n(run it with this Python: "${py}" -m pip install fastapi uvicorn python-multipart)` };
  }
  return { error: `Python could not be started.\n\nPython used: ${py}\n${(r.stderr || (r.err && r.err.message) || '').trim().slice(-600)}` };
}

async function migrateIfNeeded(py) {
  if (startupSkipMigration) { log('shell', 'migration skipped by the user (continue without old sessions)'); return { ok: true }; }
  if (fs.existsSync(path.join(DATA_DIR, 'meta.sqlite'))) return { ok: true };
  if (!fs.existsSync(path.join(MIGRATE_FROM, 'meta.sqlite'))) {
    log('shell', `migration: nothing to copy (no meta.sqlite in ${MIGRATE_FROM})`);
    return { ok: true };
  }
  status('Copying your earlier sessions…');
  const r = await run(py, ['-m', 'studio.migrate', '--src', MIGRATE_FROM, '--dst', DATA_DIR],
    { cwd: SERVICE_DIR, timeout: 15 * 60000, env: { ...process.env, PYTHONIOENCODING: 'utf-8' } });
  log('migrate', `exit ${r.code}: ${r.stdout.trim()}`);
  if (r.stderr.trim()) log('migrate', r.stderr.trim());
  if (r.code === 0 || r.code === 2) return { ok: true };
  let reason = '';
  try { reason = JSON.parse(r.stdout.trim().split(/\r?\n/).pop()).error || ''; } catch (_) { reason = (r.stderr || r.stdout).trim().slice(-400); }
  return { ok: false, message: `Your earlier sessions could not be copied.\n\n${reason}\n\nYour original data was not changed. You can try again, or continue with an empty session list.` };
}

/** Spawn the service and wait until /api/health returns 200. Resolves the svc object or throws. */
async function startService(py) {
  fs.mkdirSync(RUN_DIR, { recursive: true });
  for (const f of fs.readdirSync(RUN_DIR)) {        // stale ready files left by a forced kill (older than a day)
    const p = path.join(RUN_DIR, f);
    try { if (/^ready-.*\.json$/.test(f) && Date.now() - fs.statSync(p).mtimeMs > 864e5) fs.unlinkSync(p); } catch (_) { /* ignore */ }
  }
  const token = crypto.randomBytes(32).toString('hex');
  const readyFile = path.join(RUN_DIR, `ready-${process.pid}-${Date.now()}.json`);
  try { fs.unlinkSync(readyFile); } catch (_) { /* none */ }
  secret = token;
  const args = ['run_studio.py', '--no-browser', '--port', '0', '--ready-file', readyFile];
  log('shell', `starting service: "${py}" ${args.join(' ')} (cwd ${SERVICE_DIR}, data ${DATA_DIR})`);
  const child = spawn(py, args, { cwd: SERVICE_DIR, env: serviceEnv(token), windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] });
  const s = { child, pid: child.pid, port: null, token, origin: null, readyFile, exited: false, expected: false, exitInfo: null, tail: [] };
  const keep = (tag) => (buf) => {
    const t = buf.toString('utf8');
    log(tag, t);
    s.tail.push(...t.split(/\r?\n/).filter(Boolean));
    if (s.tail.length > 40) s.tail.splice(0, s.tail.length - 40);
  };
  child.stdout.on('data', keep('svc'));
  child.stderr.on('data', keep('svc!'));
  child.on('error', (err) => {
    log('shell', `service spawn error: ${err.message}`);
    if (!child.pid) { s.exited = true; s.exitInfo = { code: null, signal: null }; s.tail.push(err.message); }
  });
  child.on('exit', (code, signal) => {
    s.exited = true;
    s.exitInfo = { code, signal };
    try { fs.unlinkSync(readyFile); } catch (_) { /* gone */ }
    log('shell', `service pid ${s.pid} exited (code ${code}, signal ${signal}, expected ${s.expected})`);
    onServiceExit(s);
  });
  svc = s;

  const deadline = Date.now() + START_TIMEOUT_MS;
  while (Date.now() < deadline) {
    if (s.exited) throw new Error(`The service stopped while starting (exit code ${s.exitInfo.code}).\n\n${s.tail.slice(-8).join('\n')}`);
    if (!s.port) {
      try {
        const info = JSON.parse(fs.readFileSync(readyFile, 'utf8'));
        if (info && info.port) { s.port = info.port; s.origin = `http://127.0.0.1:${info.port}`; log('shell', `service pid ${info.pid} listening on 127.0.0.1:${info.port}`); }
      } catch (_) { /* not written yet */ }
    } else {
      try {
        const r = await api(s, 'GET', '/api/health', undefined, 5000);
        if (r.status === 200) {
          log('shell', `health 200 (lifecycle: ${JSON.stringify((r.json || {}).lifecycle || {})})`);
          return s;
        }
      } catch (_) { /* not ready */ }
    }
    await sleep(250);
  }
  await stopService(s, 'start timeout');
  throw new Error(`The local service did not become ready within ${START_TIMEOUT_MS / 1000} seconds.`);
}

/** Graceful stop: POST /api/shutdown, wait up to 20 s, then taskkill /T /F on the service pid we started. */
async function stopService(s, why) {
  if (!s) return;
  s.expected = true;
  if (!isAlive(s)) return;
  log('shell', `stopping service pid ${s.pid} (${why})`);
  const t0 = Date.now();
  if (s.port) {
    try {
      const r = await api(s, 'POST', '/api/shutdown', {}, 5000);
      log('shell', `shutdown requested: HTTP ${r.status} ${JSON.stringify(r.json)}`);
    } catch (err) { log('shell', `shutdown request failed: ${err.message}`); }
  }
  if (await waitExit(s, SHUTDOWN_WAIT_MS - (Date.now() - t0))) {
    log('shell', `service exited after ${Date.now() - t0} ms`);
    return;
  }
  log('shell', `service still running after ${Date.now() - t0} ms: taskkill /T /F /PID ${s.pid}`);
  const r = await run('taskkill', ['/T', '/F', '/PID', String(s.pid)], { timeout: 15000 });
  log('shell', `taskkill exit ${r.code}: ${(r.stdout + r.stderr).trim()}`);
  await waitExit(s, 5000);
}

function onServiceExit(s) {
  if (s.expected || quitting || s !== svc) return;
  if (mainWindow && !mainWindow.isDestroyed()) showStoppedPage(`exit code ${s.exitInfo.code}`);
  // during startup the wait loop reports the failure; no automatic restart, ever
}

function showStoppedPage(detail) {
  log('shell', `showing service-stopped page (${detail})`);
  mainWindow.loadFile(ERROR_HTML, { query: { log: logFile(), detail } }).catch(() => {});
}

// ------------------------------------------------------------------ startup sequence
let starting = false;
async function startup() {
  if (starting) return;
  starting = true;
  try {
    if (!splash) await createSplash();
    splashCall('reset');
    if (splash && !splash.isDestroyed()) { splash.setSize(460, 320); splash.center(); }
    status('Checking Python…');
    const chk = await checkPython();
    if (chk.error) return splashError(chk.error);
    const mig = await migrateIfNeeded(chk.py);
    if (!mig.ok) return splashError(mig.message, { canContinue: true });
    status('Starting the local service…');
    let s;
    try { s = await startService(chk.py); } catch (err) { return splashError(err.message); }
    if (quitting || quitFlow) return;
    status('Opening…');
    await openMain(s);
  } catch (err) {
    log('shell', `startup error: ${err.stack || err}`);
    splashError(String(err.message || err));
  } finally {
    starting = false;
  }
}

async function restartService() {
  if (restarting || quitFlow) return;
  restarting = true;
  try {
    if (mainWindow) mainWindow.webContents.executeJavaScript('window.setRestarting && window.setRestarting()').catch(() => {});
    log('shell', 'restart requested by the user');
    if (svc) await stopService(svc, 'restart');
    const chk = await checkPython();
    if (chk.error) throw new Error(chk.error);
    const s = await startService(chk.py);
    await mainWindow.loadURL(s.origin + '/');
  } catch (err) {
    log('shell', `restart failed: ${err.message}`);
    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.loadFile(ERROR_HTML, { query: { log: logFile(), detail: `restart failed: ${String(err.message).slice(0, 300)}` } }).catch(() => {});
    }
  } finally {
    restarting = false;
  }
}

// ------------------------------------------------------------------ main window
async function openMain(s) {
  mainWindow = new BrowserWindow({
    width: 1280, height: 820, minWidth: 900, minHeight: 600, show: false, title: 'Agent Studio',
    backgroundColor: '#F0E9E0', icon: path.join(__dirname, 'build', 'icon.ico'),
    webPreferences: { contextIsolation: true, nodeIntegration: false, sandbox: true, webviewTag: false, spellcheck: true },
  });
  mainWindow.on('page-title-updated', (e) => e.preventDefault());   // keep the window title "Agent Studio"
  const wc = mainWindow.webContents;
  const external = (url) => {
    try {
      const u = new URL(url);
      if ((u.protocol === 'http:' || u.protocol === 'https:') && (!svc || u.origin !== svc.origin)) {
        log('shell', `opening in the default browser: ${u.origin}`);
        shell.openExternal(u.href);
      }
    } catch (_) { /* invalid URL */ }
  };
  const onNav = (e, url) => {
    const action = localAction(url, ERROR_HTML);
    if (action) {
      e.preventDefault();
      if (action === 'restart') restartService();
      else if (action === 'quit') requestQuit();
      return;
    }
    let origin = null;
    try { origin = new URL(url).origin; } catch (_) { /* invalid */ }
    if (svc && origin === svc.origin) return;
    e.preventDefault();
    log('shell', 'blocked navigation away from the service origin');
    external(url);
  };
  wc.on('will-navigate', onNav);
  wc.on('will-redirect', onNav);
  wc.on('will-attach-webview', (e) => e.preventDefault());
  wc.setWindowOpenHandler(({ url }) => {
    let u = null;
    try { u = new URL(url); } catch (_) { /* invalid */ }
    if (u && svc && u.origin === svc.origin && u.pathname.startsWith('/api/')) {
      wc.downloadURL(u.href);              // same-origin exports/downloads: save, never a new window
    } else {
      external(url);
    }
    return { action: 'deny' };
  });
  mainWindow.on('close', (e) => {
    if (quitting) return;
    e.preventDefault();
    requestQuit();
  });
  mainWindow.on('closed', () => { mainWindow = null; });
  mainWindow.once('ready-to-show', () => {
    mainWindow.show();
    if (splash && !splash.isDestroyed()) splash.destroy();
    log('shell', 'main window shown');
  });
  try {
    await mainWindow.loadURL(s.origin + '/');
  } catch (err) {
    log('shell', `main window load failed: ${err.message}`);
    if (!isAlive(s)) showStoppedPage('service exited while loading');
  }
}

// ------------------------------------------------------------------ close / quit flow (single, idempotent)
function requestQuit() {
  if (quitFlow) return quitFlow;
  quitFlow = (async () => {
    let s = svc;
    if (isAlive(s) && s.port && mainWindow && !mainWindow.isDestroyed()) {
      let count = 0;
      try {
        const r = await api(s, 'GET', '/api/live', undefined, 3000);
        if (r.status === 200 && r.json) count = Number(r.json.count) || 0;
      } catch (err) { log('shell', `live check failed: ${err.message}`); }
      log('shell', `close requested; busy sessions: ${count}`);
      if (count > 0) {
        const { response } = await dialog.showMessageBox(mainWindow, {
          type: 'warning', title: 'Agent Studio',
          message: `Agents are still working on ${count} conversation(s). Stop them and quit, or keep working?`,
          buttons: ['Keep working', 'Stop agents and quit'], defaultId: 0, cancelId: 0, noLink: true,
        });
        if (response !== 1) {
          log('shell', 'user chose: keep working');
          quitFlow = null;
          return false;
        }
        log('shell', 'user chose: stop agents and quit');
      }
    }
    quitting = true;
    if (mainWindow && !mainWindow.isDestroyed()) mainWindow.hide();
    if (splash && !splash.isDestroyed()) splash.hide();
    s = svc;
    await stopService(s, 'app quit');
    log('shell', 'quitting');
    app.quit();
    return true;
  })();
  return quitFlow;
}

function quitNow() {      // from the splash (no UI loaded yet): nothing can be busy
  requestQuit();
}

app.on('before-quit', (e) => {
  if (quitting) return;
  e.preventDefault();
  requestQuit();
});

app.on('window-all-closed', () => {
  if (quitting) app.quit();
});

app.on('second-instance', () => {
  log('shell', 'second launch: focusing the existing window');
  const w = (mainWindow && !mainWindow.isDestroyed() && mainWindow) || (splash && !splash.isDestroyed() && splash);
  if (!w) return;
  if (w.isMinimized()) w.restore();
  w.show();
  w.focus();
});

process.on('exit', () => {
  // last-resort: never leave the service behind (the service's own parent watchdog also covers this)
  if (isAlive(svc)) {
    try { require('child_process').execFileSync('taskkill', ['/T', '/F', '/PID', String(svc.pid)], { windowsHide: true, stdio: 'ignore', timeout: 5000 }); } catch (_) { /* ignore */ }
  }
});

// ------------------------------------------------------------------ boot
// Windows shows a renderer Notification as a real toast (Action Center) only for an app with an identity
if (process.platform === 'win32') app.setAppUserModelId('com.tarekeltony.agentstudio')   // = build.appId, so the installed shortcut matches;
app.whenReady().then(() => {
  log('shell', `Agent Studio shell ${app.getVersion()} pid ${process.pid} (packaged ${app.isPackaged}, service dir ${SERVICE_DIR})`);
  // Everything is denied except clipboard writes and the MICROPHONE (audio only, never camera or screen) for the
  // app's own local service page: voice mode records Tarek's speech and sends it to the local speech worker.
  const fromService = (url) => { try { return !!(svc && svc.origin && new URL(url).origin === svc.origin); } catch (_) { return false; } };
  session.defaultSession.setPermissionRequestHandler((wc, permission, cb, details) => {
    if (permission === 'clipboard-sanitized-write') return cb(true);
    // 09-Nov: Windows notifications (work finished, a decision is needed, an agent may be stuck), for the app's own page only
    if (permission === 'notifications') return cb(fromService((details && details.requestingUrl) || wc.getURL()));
    if (permission === 'media') {
      const types = (details && details.mediaTypes) || [];
      return cb(types.length > 0 && types.every((t) => t === 'audio') && fromService((details && details.requestingUrl) || wc.getURL()));
    }
    cb(false);
  });
  session.defaultSession.setPermissionCheckHandler((_wc, permission, origin, details) =>
    permission === 'clipboard-sanitized-write' || (permission === 'notifications' && fromService(origin)) ||
    (permission === 'media' && (!details || !details.mediaType || details.mediaType === 'audio') && fromService(origin)));
  Menu.setApplicationMenu(Menu.buildFromTemplate([
    { role: 'editMenu' },
    { label: 'View', submenu: [{ role: 'reload' }, { role: 'toggleDevTools' }, { type: 'separator' },
      { role: 'resetZoom' }, { role: 'zoomIn' }, { role: 'zoomOut' }] },
  ]));
  startup();
});
