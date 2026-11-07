// Behavioural test of the theme toggle: clicking changes data-theme, the choice is saved, the next load restores it.
// Runs the real code from web/app.js against a minimal document and localStorage stub. Usage: node tests/theme_toggle_test.mjs web/app.js
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';

const src = readFileSync(process.argv[2] || 'web/app.js', 'utf8');
const pick = (re, what) => { const m = src.match(re); assert.ok(m, `could not find ${what} in app.js`); return m[0]; };
const code = [
  pick(/^const \$ = .*$/m, '$'),
  pick(/^function pref\(k, v\) .*$/m, 'pref'),
  pick(/^function applyTheme\(t\) \{[\s\S]*?^\$\('btnTheme'\)\.onclick = .*$/m, 'theme block'),
].join('\n');

const store = new Map();   // survives between loads, like the browser's localStorage
function load(systemDark) {
  const attrs = {}, btn = { attrs: {}, textContent: '', onclick: null, setAttribute(k, v) { this.attrs[k] = v; } };
  const ctx = {
    document: { documentElement: { setAttribute(k, v) { attrs[k] = v; }, getAttribute: (k) => attrs[k] ?? null },
      getElementById: (id) => (id === 'btnTheme' ? btn : null) },
    localStorage: { getItem: (k) => (store.has(k) ? store.get(k) : null), setItem: (k, v) => store.set(k, String(v)) },
    window: { matchMedia: () => ({ matches: systemDark }) },
  };
  vm.runInNewContext(code, ctx);
  return { theme: () => attrs['data-theme'], btn };
}

// first load, nothing saved: follows the system
let page = load(false);
assert.equal(page.theme(), 'light');
assert.equal(store.size, 0);
// click: theme changes and the choice is saved
page.btn.onclick();
assert.equal(page.theme(), 'dark');
assert.equal(store.get('as.theme'), 'dark');
assert.equal(page.btn.attrs['aria-pressed'], 'true');
// next load restores the saved choice even though the system says light
page = load(false);
assert.equal(page.theme(), 'dark');
// click back: light is saved and restored, even when the system says dark
page.btn.onclick();
assert.equal(page.theme(), 'light');
assert.equal(store.get('as.theme'), 'light');
page = load(true);
assert.equal(page.theme(), 'light');
console.log('THEME_TOGGLE_TESTS_OK');
