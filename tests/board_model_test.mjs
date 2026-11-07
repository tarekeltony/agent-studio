import fs from 'fs';
const src = fs.readFileSync(process.argv[2], 'utf8');
const body = src.slice(src.indexOf('function boardModel'), src.indexOf('const STATUS_CLS'));
const boardModel = new Function(body + '; return boardModel;')();
const ev = (seq, a, pr) => ({ type: 'agent.message', seq, ts: seq, sender: a, body: { text: 'x', peer_result: pr } });
const m = boardModel([
  ev(1, 'claude', { status: 'partial', summary: 'a', unresolved: ['merge order', 'old item'], artifacts: ['C:/x/p.patch'], next: 'codex' }),
  { type: 'user.message', seq: 2 },
  ev(3, 'codex', { status: 'done', summary: 'steer', unresolved: ['Merge order'], next: 'agy' }),
  ev(4, 'claude', { status: 'done', summary: 'b', unresolved: ['merge order'], artifacts: ['C:/x/p.patch'], next: 'tarek' }),
]);
const ok = (c, msg) => { if (!c) { console.error('FAIL', msg, JSON.stringify(m)); process.exit(1); } };
ok(m.latest.claude.summary === 'b' && m.latest.claude.status === 'done', 'latest wins');
ok(m.open.length === 1 && m.open[0].text === 'merge order', 'dedupe + replace older list');
ok(m.artifacts.length === 1, 'artifact dedupe');
ok(m.next.who === 'tarek' && m.next.by === 'claude', 'next');
ok(boardModel([]).open.length === 0 && boardModel(undefined).next === null, 'empty');
console.log('BOARD_TESTS_OK');
