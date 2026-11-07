// Behavioural test of the layout rule: the conversation never gets narrower than 560px beside the board and Options.
// Runs the real fitOpts/setOptsPanel code from web/app.js against a simulated grid. Usage: node tests/layout_fit_test.mjs web/app.js
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';

const src = readFileSync(process.argv[2] || 'web/app.js', 'utf8');
const m = src.match(/^const CONV_MIN = [\s\S]*?^function toggleOpts\(\) \{[\s\S]*?^\}$/m);
assert.ok(m, 'could not find the layout block in app.js');

const RAIL = 264, PANEL = 320, OPTS = 330;
function page(vw) {
  const cls = new Set(['with-panel']);
  const app = { classList: { contains: (c) => cls.has(c), toggle: (c, on) => (on ? cls.add(c) : cls.delete(c)), remove: (c) => cls.delete(c) } };
  const optsRail = { hidden: true };
  const col = () => cls.has('with-opts') && !cls.has('opts-over');   // Options takes a grid column
  const mainW = () => ctx.vw - RAIL - PANEL - (col() ? OPTS : 0);
  const els = { app, optsRail, optsBody: null, optsPanel: null };
  const ctx = {
    vw, S: { drawer: false }, cls,
    $: (id) => els[id] ?? null,
    WIDE: { matches: true },
    document: { querySelector: () => ({ getBoundingClientRect: () => ({ width: mainW() }) }) },
    getComputedStyle: (el) => (el === app ? { getPropertyValue: () => `${OPTS}px` } : { position: cls.has('opts-over') ? 'fixed' : 'static' }),
    readOpts() {}, renderOptsPanel() {}, syncOptsButtons() {}, closeRail() {}, setDrawer() {}, pref() {},
    mainW,
  };
  optsRail.getBoundingClientRect = () => ({ width: OPTS });
  const vis = src.match(/^function optsVisible\(\) .*$/m); assert.ok(vis, 'could not find optsVisible');
  vm.runInNewContext(`${vis[0]}
${m[0]}
this.api = { setOptsPanel, fitOpts, toggleOpts };`, ctx);
  return ctx;
}

// 1600px: room for all three, Options stays a column and the conversation keeps at least 560px
let p = page(1600);
p.api.setOptsPanel(true, false);
assert.ok(p.cls.has('with-opts') && !p.cls.has('opts-over'));
assert.ok(p.mainW() >= 560, `conversation ${p.mainW()}px`);
// window narrows to 1440: Options folds by itself, the board stays, the conversation is back above 560
p.vw = 1440; p.api.fitOpts();
assert.ok(!p.cls.has('with-opts') && p.cls.has('with-panel'));
assert.ok(p.mainW() >= 560);
// window widens again: Options comes back on its own
p.vw = 1600; p.api.fitOpts();
assert.ok(p.cls.has('with-opts'));
// starting narrow: Options does not open as a column at load
p = page(1300); p.api.setOptsPanel(true, false);
assert.ok(!p.cls.has('with-opts') && p.mainW() >= 560);
// opened by hand without room: slides over (not a column), so the conversation still keeps its width
p.api.toggleOpts();
assert.ok(p.cls.has('with-opts') && p.cls.has('opts-over') && p.mainW() >= 560);
// hidden by hand: it does not come back by itself when the window widens
p.api.toggleOpts(); p.vw = 1700; p.api.fitOpts();
assert.ok(!p.cls.has('with-opts'));
console.log('LAYOUT_FIT_TESTS_OK');
