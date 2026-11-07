import fs from 'fs';
const src = fs.readFileSync(process.argv[2], 'utf8');
const body = src.slice(src.indexOf('const DECIDE_RE'), src.indexOf('const STATUS_CLS'));
const boardModel = new Function(body + '; return boardModel;')();
const ev = (seq, a, pr) => ({ type: 'agent.message', seq, ts: seq, sender: a, body: { text: 'x', peer_result: pr } });
const m = boardModel([
  ev(1, 'claude', { status: 'partial', summary: 'a', unresolved: ['merge order', 'old item'], artifacts: ['C:/x/p.patch'], next: 'codex' }),
  { type: 'user.message', seq: 2 },
  ev(3, 'codex', { status: 'done', summary: 'steer', unresolved: ['Merge order'], next: 'agy' }),
  ev(4, 'claude', { status: 'done', summary: 'b', unresolved: ['merge order'], artifacts: ['C:/x/p.patch'], next: 'tarek' }),
]);
const ok = (c, msg, x = m) => { if (!c) { console.error('FAIL', msg, JSON.stringify(x)); process.exit(1); } };
ok(m.latest.claude.summary === 'b' && m.latest.claude.status === 'done', 'latest wins');
ok(m.open.length === 1 && m.open[0].text === 'merge order', 'dedupe + replace older list');
ok(m.artifacts.length === 1, 'artifact dedupe');
ok(m.next.who === 'tarek' && m.next.by === 'claude', 'next');
ok(boardModel([]).open.length === 0 && boardModel(undefined).next === null, 'empty');

// the four panel sections, filled from a typical stream of events
const um = (seq, text, msg_type = 'request') => ({ type: 'user.message', seq, ts: seq, sender: 'you', msg_type, body: { text } });
const rt = (seq, type, a, meta = {}) => ({ type, seq, ts: seq, sender: a, task_id: 't-' + a, meta, body: null });
const p = boardModel([
  um(1, 'صباح الخير يا شباب'),                                         // greeting: not a decision
  um(2, 'موافق، ابدأ الزيادة الثالثة. ممنوع الدمج.'),                   // approval + constraint
  rt(3, 'agent.started', 'claude'), rt(4, 'agent.started', 'codex'), rt(5, 'agent.started', 'agy'),
  rt(6, 'tool.started', 'claude', { tool: 'Bash' }),
  rt(7, 'tool.started', 'codex', { tool: 'shell' }), rt(8, 'tool.completed', 'codex', { tool: 'shell' }),
  { ...rt(9, 'output.chunk', 'agy'), body: { text: 'partial' } },
  { type: 'artifact.created', seq: 10, ts: 10, sender: null, meta: { name: 'report.docx', owner: 'agy', source_path: 'C:/w/agy/report.docx' } },
  { type: 'agent.message', seq: 11, ts: 11, sender: 'agy', body: { text: 'I changed `web/app.css` and tests/board_model_test.mjs:12.',
    peer_result: { status: 'done', summary: 'panel CSS ready', unresolved: ['dark mode check'], artifacts: ['C:/w/agy/plan.md'] } } },
  um(12, 'Use the old layout instead', 'steer'),
]);
ok(p.decisions.length === 3, 'decisions: approval, done summary, steer correction', p);
ok(p.decisions[0].by === 'you' && p.decisions[0].text.includes('موافق'), 'Tarek approval is a decision', p);
ok(p.decisions[1].by === 'agy' && p.decisions[1].text === 'panel CSS ready', 'done summary is a decision', p);
ok(p.decisions[2].text.startsWith('Use the old'), 'steer is a decision', p);
ok(p.open.length === 1 && p.open[0].text === 'dark mode check' && p.open[0].agent === 'agy', 'open item with its owner', p);
ok(p.now.claude.state === 'tool' && p.now.claude.tool === 'Bash', 'claude using a tool (Bash)', p);
ok(p.now.codex.state === 'thinking', 'codex back to thinking after its tool', p);
ok(p.now.agy.state === 'done', 'agy finished after its reply', p);
const paths = p.files.map((f) => f.path);
ok(paths.length === 4 && paths.includes('C:/w/agy/report.docx') && paths.includes('C:/w/agy/plan.md') && paths.includes('web/app.css') && paths.includes('tests/board_model_test.mjs'), 'files from artifacts and messages, deduped', p);
ok(p.files.find((f) => f.path === 'C:/w/agy/report.docx').by === 'agy', 'file owner', p);
// who is on what: the current task per agent (from its assignment), and every decision kept (no cap)
const as = (seq, a, role, text) => ({ type: 'assignment.dispatched', seq, ts: seq, sender: 'router', recipient: a, task_id: 't-' + a, meta: { role, step: 's-' + a }, body: { text } });
const w = boardModel([
  as(1, 'claude', 'implementer', 'Build the session panel\nmore lines'), rt(2, 'agent.started', 'claude'), rt(3, 'tool.started', 'claude', { tool: 'Edit' }),
  as(4, 'codex', 'reviewer', 'Review 981be22'), rt(5, 'agent.started', 'codex'),
  ...Array.from({ length: 12 }, (_, i) => um(10 + i, 'موافق على البند ' + i)),
]);
ok(w.now.claude.what === 'Build the session panel' && w.now.claude.role === 'implementer' && w.now.claude.state === 'tool', 'claude current task + tool', w);
ok(w.now.codex.what === 'Review 981be22' && w.now.codex.state === 'thinking', 'codex current task', w);
ok(w.decisions.length === 12, 'all decisions kept', w);
const fs2 = src.slice(src.indexOf('function boardTab'), src.indexOf('// Session panel'));
ok(!/decisions\.slice\(-\d+\)/.test(fs2) && fs2.includes('board-scroll') && fs2.includes('Working on'), 'board renders every decision in a scrolling list and the current task', fs2.slice(0, 80));
console.log('BOARD_TESTS_OK');
