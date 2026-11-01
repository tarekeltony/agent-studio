'use strict';
// Stage the pinned Electron runtime for electron-builder (build.electronDist = ".electron-dist").
// Why: packaging from the installed node_modules/electron (exact pinned version) avoids a second download, and leaving
// out resources/default_app.asar avoids the extract-then-rename step that fails with EBUSY when an endpoint security
// agent holds freshly extracted .asar files open (seen on this machine).
const fs = require('fs');
const path = require('path');
const { spawnSync } = require('child_process');

const root = path.resolve(__dirname, '..');
const pkg = require(path.join(root, 'node_modules', 'electron', 'package.json'));
const src = path.join(root, 'node_modules', 'electron', 'dist');
const dst = path.join(root, '.electron-dist');

if (!fs.existsSync(path.join(src, 'electron.exe'))) {        // npm did not run electron's postinstall download
  console.log('electron binary missing: running electron/install.js');
  const r = spawnSync(process.execPath, [path.join(root, 'node_modules', 'electron', 'install.js')], { stdio: 'inherit' });
  if (r.status !== 0) process.exit(r.status || 1);
}
const have = (() => { try { return fs.readFileSync(path.join(dst, 'version'), 'utf8').trim(); } catch (_) { return ''; } })();
if (have === pkg.version && fs.existsSync(path.join(dst, 'electron.exe'))) {
  console.log(`.electron-dist already holds Electron ${have}`);
  process.exit(0);
}
fs.rmSync(dst, { recursive: true, force: true });
fs.cpSync(src, dst, {
  recursive: true,
  filter: (p) => path.relative(src, p).toLowerCase() !== path.join('resources', 'default_app.asar'),
});
console.log(`staged Electron ${pkg.version} in .electron-dist (without default_app.asar)`);
