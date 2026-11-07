// Agent Studio v2 UI: one conversation, progressive disclosure. Every agent bubble is one real agent call.
import { marked } from '/static/vendor/marked.esm.js';
import DOMPurify from '/static/vendor/purify.es.mjs';

const TOKEN = document.querySelector('meta[name=studio-token]').content;
const FIXTURE = document.querySelector('meta[name=studio-fixture]').content === '1';
const AGENTS = ['claude', 'codex', 'agy'];
const LABEL = { claude: 'Claude', codex: 'Codex', agy: 'agy', you: 'You', all: 'everyone', router: 'Agent Studio' };
const INI = { claude: 'C', codex: 'X', agy: 'A', you: 'Y' };
const ACTIVE = ['created', 'running', 'paused', 'awaiting_confirmation'];
const SESSION_WORD = {
  created: ['Starting', 'run'], running: ['Working', 'run'], paused: ['Paused', 'warn'], awaiting_confirmation: ['Waiting for you', 'warn'],
  verified: ['Done · checked', 'ok'], checked_with_gaps: ['Done · partly checked', 'warn'], completed_unverified: ['Done · not checked by a second agent', 'mute'],
  partial: ['Done with gaps', 'warn'], blocked: ['Blocked', 'bad'], failed: ['Failed', 'bad'], cancelled: ['Stopped', 'mute'], interrupted: ['Interrupted', 'warn'],
};
const TASK_WORD = { queued: 'queued', running: 'working', completed: 'done', partial: 'partly done', blocked: 'blocked', failed: 'failed', timeout: 'timed out', cancelled: 'stopped', interrupted: 'outcome unknown' };
const S = { sessions: [], q: '', sid: null, sess: null, events: [], lastSeq: 0, es: null, drawer: false, tab: 'summary', focusAgent: null,
  expanded: new Set(), liveRendered: new Set(), target: 'all', newAtts: [], msgAtts: [], health: null, opts: false, nearBottom: true, native: null,
  routeText: '', scrolledFinal: new Set(), draft: '', newOpts: null };
const $ = (id) => document.getElementById(id);

// ---------------------------------------------------------------- helpers
function esc(s) { return String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])); }
function clock(ts) { return ts ? new Date(ts * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : ''; }
function when(ts) {
  const d = new Date(ts * 1000), now = new Date();
  return d.toDateString() === now.toDateString() ? clock(ts) : d.toLocaleDateString([], { day: 'numeric', month: 'short' });
}
function dur(s) { if (s == null) return ''; s = Math.max(0, Math.round(s)); return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${s % 60}s`; }
// Live elapsed time on a running call (system status from the stored start time, never agent content).
const SLOW_AFTER = 20;   // seconds: after this a call is marked "still working" so a slow call does not look stuck
// Time estimate from Tarek's own past runs (never a quote): median and the time most runs finished within.
function approx(s) { return s < 90 ? `${Math.round(s)} s` : `${Math.round(s / 60)} min`; }
function estText(e) {
  if (!e) return '';
  if (!e.median_s) return `no time estimate yet (${e.runs || 0} of ${e.min_runs || 5} finished runs of this kind)`;
  return `usually about ${approx(e.median_s)}, most within ${approx(e.p80_s)} (estimate from your ${e.runs} past runs)`;
}
function since(started, cls = '') { return started ? `<span class="elapsed ${cls}" data-since="${started}"></span>` : ''; }
function tickElapsed() {
  const now = Date.now() / 1000;
  document.querySelectorAll('[data-since]').forEach((el) => {
    const s = Math.max(0, now - Number(el.dataset.since)); const slow = s >= SLOW_AFTER;
    el.textContent = el.classList.contains('short') ? dur(s) : (slow ? `still working, ${dur(s)}` : dur(s));
    el.classList.toggle('slow', slow);
  });
}
setInterval(tickElapsed, 1000);
function toast(msg, err) { const t = $('toast'); t.textContent = msg; t.className = 'toast show' + (err ? ' err' : ''); clearTimeout(t._h); t._h = setTimeout(() => (t.className = 'toast'), 4200); }
function withToken(url) { return url + (url.includes('?') ? '&' : '?') + 'token=' + encodeURIComponent(TOKEN); }
async function api(path, opts = {}) {
  const json = opts.body && !(opts.body instanceof FormData);
  const r = await fetch(path, { ...opts, headers: { 'X-Studio-Token': TOKEN, ...(json ? { 'Content-Type': 'application/json' } : {}), ...(opts.headers || {}) } });
  if (!r.ok) { let m = r.statusText; try { const j = await r.json(); m = j.detail || j.error || m; } catch (_) {} throw new Error(m); }
  return (r.headers.get('content-type') || '').includes('json') ? r.json() : r.text();
}
const post = (p, b) => api(p, { method: 'POST', body: JSON.stringify(b || {}) });
function stripContract(t) { return String(t || '').replace(/```peer-result[\s\S]*?```/g, '').trim(); }
function cap(s) { s = String(s || ''); return s.charAt(0).toUpperCase() + s.slice(1); }

// Direction by majority script: dir="auto" alone reads only the first strong character, so "Claude: اقترح ..." went LTR.
const AR = /[؀-ۿݐ-ݿࢠ-ࣿﭐ-﷿ﹰ-﻿]/g;
const LA = /[A-Za-z]/g;
function dirOf(t) { t = String(t || ''); const a = (t.match(AR) || []).length, l = (t.match(LA) || []).length; return a && a / (a + l) >= 0.3 ? 'rtl' : 'ltr'; }
marked.setOptions({ gfm: true, breaks: true });
function rich(src) {
  const div = document.createElement('div');
  div.className = 'rich';
  // Agent text is untrusted: no data-* attributes and no controls, so it can never reach the app's click actions.
  div.innerHTML = DOMPurify.sanitize(marked.parse(String(src || '')), { ADD_ATTR: ['dir', 'start'], ALLOW_DATA_ATTR: false,
    FORBID_TAGS: ['style', 'form', 'input', 'button', 'select', 'textarea'], FORBID_ATTR: ['id', 'name'] });
  div.querySelectorAll('p,li,h1,h2,h3,h4,h5,h6,blockquote,td,th,dt,dd,ol,ul').forEach((el) => el.setAttribute('dir', dirOf(el.textContent)));
  div.querySelectorAll('table').forEach((t) => { t.setAttribute('dir', dirOf(t.textContent)); const w = document.createElement('div'); w.className = 'tbl'; t.replaceWith(w); w.appendChild(t); });
  div.querySelectorAll('pre,code').forEach((c) => c.setAttribute('dir', 'ltr'));
  div.querySelectorAll('a').forEach((a) => {
    const href = a.getAttribute('href') || '';
    if (href && !/^(https?:|mailto:)/i.test(href)) {   // a file the agent names (./x.md, a full path): open it in the app
      let name = href.replace(/\\/g, '/').split('/').pop().split(/[?#]/)[0];
      try { name = decodeURIComponent(name); } catch (_) {}
      a.setAttribute('href', '#'); a.setAttribute('data-agentfile', name); a.title = 'Open ' + name;
      return;
    }
    a.target = '_blank'; a.rel = 'noopener noreferrer';
  });
  div.setAttribute('dir', dirOf(div.textContent));
  return div.outerHTML;
}
// @mentions (same spellings as the server): "@Codex", "@كودكس" ... address a message to that agent only.
const MENTION_RX = /@(claude|codex|agy|antigravity|كلود|كلاود|كودكس|كوديكس)/gi;
const MENTION_AGENT = { claude: 'claude', codex: 'codex', agy: 'agy', antigravity: 'agy', 'كلود': 'claude', 'كلاود': 'claude', 'كودكس': 'codex', 'كوديكس': 'codex' };
const MENTION_PICK = [['claude', 'Claude', 'كلود'], ['codex', 'Codex', 'كودكس'], ['agy', 'agy', 'agy']];
function mentionsIn(t) { const out = []; for (const m of String(t || '').matchAll(MENTION_RX)) { const a = MENTION_AGENT[m[1].toLowerCase()]; if (a && !out.includes(a)) out.push(a); } return out; }
function markMentions(html) { return html.replace(MENTION_RX, (s) => `<span class="mention">${s}</span>`); }   // input is already escaped
function plain(t) { return `<div class="rich" dir="${dirOf(t)}" style="white-space:pre-wrap">${markMentions(esc(t))}</div>`; }
function targetNames(t) { return String(t || '').split(',').map((a) => LABEL[a] || a).join(', '); }
function av(a) { return `<span class="av ${esc(a)}" aria-hidden="true">${INI[a] || '?'}</span>`; }

// ---------------------------------------------------------------- data
async function loadSessions() {
  try { S.sessions = await api('/api/sessions' + (S.q ? `?q=${encodeURIComponent(S.q)}` : '')); } catch (e) { return; }
  renderRail();
}
async function loadHealth() { try { S.health = await api('/api/health'); } catch (_) {} try { S.appSt = await api('/api/settings'); } catch (_) {} try { S.limits = await api('/api/agents/limits'); } catch (_) {} renderConn();
  if (!S.models) loadModels().then(() => { if (S.sess) { scheduleRender(); } }); }
// Tarek 02-Nov: full access + web search by default, no acknowledgement (Settings switch; on unless turned off)
function fullStanding() { return !S.appSt || S.appSt.full_access_standing !== false; }
async function openSession(sid, push = true) {
  if (S.es) { S.es.close(); S.es = null; }
  Object.assign(S, { sid, sess: null, events: [], lastSeq: 0, native: null, target: 'all', msgAtts: [], focusAgent: null, draft: '', hold: false, lastNote: '', soDraft: null });
  if (push) history.replaceState(null, '', '#' + sid);
  closeRail();
  if (VM.on) VM.queue = []; VM.hold.clear();   // replies queued for the previous conversation are never spoken here
  try {
    S.sess = await api(`/api/sessions/${sid}`);
    S.events = await api(`/api/sessions/${sid}/events`);
  } catch (e) { toast('Could not open that conversation: ' + e.message, true); return; }
  S.lastSeq = S.events.length ? S.events[S.events.length - 1].seq : 0;
  if (VM.on) { VM.fromSeq = S.lastSeq; VM.queue = []; VM.hold.clear(); }   // speak only what is said from now on, in this conversation
  S.nearBottom = !S.sess.outcome;
  renderAll();
  if (S.sess.outcome && S.sess.outcome.final_task && !isGroup(S.sess)) { S.scrolledFinal.delete(sid); scrollToFinal(); } else scrollBottom();
  connect();
  if (S.drawer) loadNative();
}
function newConversation() {
  if (S.es) { S.es.close(); S.es = null; }
  Object.assign(S, { sid: null, sess: null, events: [], lastSeq: 0, native: null, newAtts: [], focusAgent: null, draft: '' });
  history.replaceState(null, '', '#');
  closeRail(); setDrawer(false);
  renderAll();
  setTimeout(() => $('box') && $('box').focus(), 30);
}
function connect() {
  if (!S.sid) return;
  const es = new EventSource(withToken(`/api/sessions/${S.sid}/stream?after=${S.lastSeq}`));
  S.es = es;
  es.addEventListener('studio', (m) => {
    const e = JSON.parse(m.data);
    if (e.seq <= S.lastSeq) return;
    S.lastSeq = e.seq; S.events.push(e);
    if (VM.on && e.type === 'agent.message' && e.sender !== 'agy' && ['response', 'decision'].includes(e.msg_type || 'response') && e.seq > VM.fromSeq && e.body && e.body.text) VM.enqueue(e.sender, e.body.text, e.task_id);   // agy writes only; drafts and checks are not read aloud   // agy writes only in voice
    if (e.type !== 'output.chunk') scheduleRefresh();
    scheduleRender();
  });
}
let rT = null, fT = null;
function scheduleRender() { if (rT) return; rT = requestAnimationFrame(() => { rT = null; renderConv(); renderHeader(); if (S.drawer && S.tab === 'board') renderDrawer(); renderPanel(); tickElapsed(); }); }
function scheduleRefresh() {
  clearTimeout(fT);
  fT = setTimeout(async () => {
    if (!S.sid) return;
    const was = S.sess && S.sess.status;
    try { S.sess = await api(`/api/sessions/${S.sid}`); } catch (_) { return; }
    keepDraft();
    renderAll();
    if (S.drawer && S.tab === 'history') loadNative();
    if ((S.drawer && S.tab === 'board') || S.panelShown) loadWorkspaces();
    if (was && ACTIVE.includes(was) && !ACTIVE.includes(S.sess.status)) { loadSessions(); if (S.nearBottom) scrollToFinal(); }
    else if (was !== S.sess.status) loadSessions();
  }, 250);
}

// ---------------------------------------------------------------- conversation model
function phase(step) {
  const s = String(step || '').replace(/-(after-)?consult$/, '');
  let m;
  if (/-talk\d+-/.test(s)) return 'Discussion';
  if (/-wrap-/.test(s)) return 'Wrap-up for you';
  if (s === 'd1-proposal') return 'Round 1 · proposal';                 // sessions recorded before v2 (one proposer)
  if ((m = s.match(/^d(\d+)-/))) return m[1] === '1' ? 'Round 1 · independent contributions' : `Round ${m[1]} · critique and revision`;
  if (s === 'decision') return 'Final answer';                          // pre-v2 name of the synthesis step
  if (s.startsWith('r1-')) return 'Round 1 · independent answers';
  if (s.startsWith('r2-')) return 'Round 2 · comparison';
  if (s.startsWith('synthesis') || s === 'team-integrate') return 'Final answer';
  if (s.startsWith('verify')) return 'Check';
  if (s === 'team-plan') return 'Plan';
  if (s.startsWith('team-w')) return 'Workstreams';
  if (s.startsWith('follow')) return 'Follow-up';
  return '';
}
function noteFor(e) {
  const m = e.meta || {};
  switch (e.type) {
    case 'round.completed': return ['', cap(m.label || 'round complete') + (m.independence === 'at risk' ? ' (independence at risk, see below)' : '')];
    case 'round.skipped': return ['', m.note];
    case 'discussion.converged': return ['', 'Every participant answered and agreed.'];
    case 'control.cancelled': return ['bad', 'Stop requested: nothing new starts. Checking that the running agent processes really ended; finished work is kept.'];
    case 'control.stopped': return ['ok', `Stopped: ${(m.ended || []).length ? `all ${(m.ended || []).length} running agent process${(m.ended || []).length > 1 ? 'es have' : ' has'} ended` : 'no agent process was running'} (checked by the studio).`];
    case 'control.stop_unverified': return ['bad', `Stop not confirmed yet: ${(m.still_running || []).length} agent process(es) have not ended. Nothing new starts until they do; they are being ended again.`];
    case 'dispatch.held': return (m.reason || '').startsWith('stopping') ? ['warn', 'Held: ' + m.reason + '.'] : null;
    case 'mandate.granted': return ['ok', `Standing mandate: the team keeps working until each one is done or blocked (up to ${m.max_rounds} work rounds or ${m.minutes} min).`];
    case 'mandate.round': return ['', `Work round ${m.round} of ${m.of}: ${(m.agents || []).map((a) => LABEL[a] || a).join(', ')}.`];
    case 'mandate.stopping': return ['warn', 'Stopping the mandate: no new work round starts; it ends once the calls already running have really ended.'];
    case 'mandate.steered': return ['', `You steered ${m.target === 'all' ? 'everyone' : LABEL[m.target] || m.target}: the mandate keeps going with your new direction${(m.interrupted || []).length ? `; ${(m.interrupted || []).length} running work turn(s) restart with it` : ''}.`];
    case 'mandate.ended': return [m.processes_ended === false ? 'bad' : '', `Mandate ended: ${m.note}${m.processes_ended === false ? ' (some work calls were still running)' : ''}.`];
    case 'control.synthesis_requested': return ['', 'You asked to finish now: remaining rounds are skipped and the final answer is written next.'];
    case 'control.paused': return ['warn', 'Paused: no new agent calls until you resume.'];
    case 'control.resumed': return ['', 'Resumed.'];
    case 'session.interrupted': return ['warn', 'The app restarted while this was running. Nothing is re-run automatically; finished steps are kept.'];
    case 'session.error': return ['bad', 'Error: ' + (m.error || '')];
    case 'limit.reached': return ['warn', m.note];
    case 'native.user_continued': return ['warn', `${LABEL[m.agent]}'s own conversation was continued outside Agent Studio, so a new linked conversation was started.`];
    case 'native.mismatch': return ['warn', `${LABEL[m.agent]} returned a different session id; it is recorded separately.`];
    case 'native.rollover': return ['', `${LABEL[m.agent]}'s conversation got large; a new linked conversation was started.`];
    case 'independence.at_risk': return ['warn', `${LABEL[m.agent]} touched a place where other agents' work is stored during the independent round, so that round is not guaranteed independent.`];
    case 'consult.routed': return ['', `${LABEL[m.from]} asked ${LABEL[e.recipient]} a question; Agent Studio passed it on.`];
    case 'consult.refused': return ['', 'A request to consult another agent was not passed on: ' + (m.reason || '')];
    case 'plan.unusable': return ['warn', m.note];
    case 'run.halted': return ['bad', m.note];
    case 'agent.unavailable': return ['warn', m.note];
    case 'service.stopping': return ['warn', 'The app was closing, so running agent calls were stopped.'];
    case 'artifact.rejected': return ['warn', "A file outside the agent's own folder was not imported."];
    case 'brief.updated': return ['', 'Criteria updated. Calls already running keep their original instructions.'];
    case 'collab.started': return ['', m.note];
    case 'settings.changed': return ['', `You changed: ${(m.changes || []).join('; ')}. It applies from the next agent call.`];
    default: return null;
  }
}
function model() {
  const items = [], byTask = new Map(), users = new Map();
  let final = null, plan = null, confirm = null;
  for (const e of S.events) {
    const m = e.meta || {};
    switch (e.type) {
      case 'plan.understood': plan = m; break;
      case 'confirmation.required': confirm = m; break;
      case 'confirmation.given': confirm = null; break;
      case 'assignment.dispatched': { const it = { kind: 'task', task: e.task_id, agent: e.recipient, role: m.role, step: m.step, seq: e.seq, ts: e.ts, chunks: '', tool: null, activity: 'thinking', waiting: null, msg: null, model: m.model || '', effort: m.effort || '', retryOf: m.retry_of || null }; byTask.set(e.task_id, it); items.push(it); break; }
      case 'dispatch.waiting': { const it = byTask.get(e.task_id); if (it) it.waiting = m.note; break; }
      case 'agent.started': { const it = byTask.get(e.task_id); if (it) it.activity = 'thinking'; break; }
      case 'output.chunk': { const it = byTask.get(e.task_id); if (it && e.body && e.body.text) { it.chunks += e.body.text; it.activity = 'writing'; } break; }
      case 'tool.started': { const it = byTask.get(e.task_id); if (it) { it.tool = m.tool || 'tool'; it.activity = 'tool'; } break; }
      case 'tool.completed': { const it = byTask.get(e.task_id); if (it) { it.tool = null; it.activity = 'thinking'; } break; }
      case 'agent.message': { const it = byTask.get(e.task_id); if (it) it.msg = e; break; }
      case 'retry.requested': { const it = byTask.get(e.task_id); if (it) it.retried = true; items.push({ kind: 'note', cls: '', text: m.note, seq: e.seq }); break; }
      case 'agent.unavailable': { const it = byTask.get(e.task_id); if (it && m.to) it.handedTo = m.to; items.push({ kind: 'note', cls: 'warn', text: m.note, seq: e.seq }); break; }
      case 'user.message': { const u = { kind: 'user', seq: e.seq, ts: e.ts, text: e.body && e.body.text, target: e.recipient, delivered: [], note: e.msg_type === 'note', carries: (e.meta || {}).carries_notes || 0 }; users.set(e.seq, u); items.push(u); break; }
      case 'user.applied': { const u = users.get(m.message_seq); if (u && !u.delivered.includes(m.agent)) u.delivered.push(m.agent); break; }
      case 'final.result': final = e; break;
      default: { const n = noteFor(e); if (n && n[1]) items.push({ kind: 'note', cls: n[0], text: n[1], seq: e.seq }); }
    }
  }
  return { items, final, plan, confirm };
}
function taskOf(id) { return ((S.sess && S.sess.tasks) || []).find((t) => t.id === id); }

// ---------------------------------------------------------------- render: rail
// Per-viewer preferences (sort, hidden panel) live in localStorage; every access is guarded.
function pref(k, v) { try { if (v === undefined) return localStorage.getItem('as.' + k); localStorage.setItem('as.' + k, v); } catch (_) {} return null; }
S.sort = pref('sort') || 'new'; S.selecting = false; S.selected = new Set(); S.menuFor = null;
function sortedSessions() {
  const list = S.sessions.slice();
  const by = { new: (a, b) => b.created - a.created, old: (a, b) => a.created - b.created,
    active: (a, b) => (b.updated || b.created) - (a.updated || a.created),
    name: (a, b) => (a.title || '').localeCompare(b.title || '', ['ar', 'en'], { sensitivity: 'base' }) }[S.sort] || ((a, b) => b.created - a.created);
  return list.sort(by);
}
function sessItem(s) {
  const [word, cls] = statusWord(s);
  const sel = S.selecting ? `<input type="checkbox" class="sess-check" data-check-sid="${esc(s.id)}"${S.selected.has(s.id) ? ' checked' : ''} aria-label="Select ${esc(s.title || 'conversation')}">` : '';
  const menu = S.menuFor === s.id ? `<div class="sess-menu" role="menu">
      <button type="button" role="menuitem" data-sess-act="pin" data-for="${esc(s.id)}">${s.pinned ? 'Unpin' : 'Pin to top'}</button>
      <button type="button" role="menuitem" data-sess-act="rename" data-for="${esc(s.id)}">Rename</button>
      <button type="button" role="menuitem" class="danger" data-sess-act="delete" data-for="${esc(s.id)}">Delete</button></div>` : '';
  return `<div class="sess-row${s.id === S.sid ? ' on' : ''}${S.selected.has(s.id) ? ' picked' : ''}">${sel}<button class="sess" data-sid="${esc(s.id)}" type="button"><span class="t" dir="auto">${s.pinned ? '<span class="pin" aria-label="pinned">&#9733;</span> ' : ''}${esc(s.title || 'Conversation')}</span><span class="m"><span class="dot ${cls}"></span>${esc(word)} · ${esc(when(s.created))}${s.fixture ? ' · test' : ''}</span></button>
    ${S.selecting ? '' : `<button class="sess-more" type="button" data-sess-menu="${esc(s.id)}" aria-label="More for ${esc(s.title || 'conversation')}" aria-expanded="${S.menuFor === s.id}">&#8943;</button>`}${menu}</div>`;
}
function renderRail() {
  const list = sortedSessions();
  const pinned = list.filter((s) => s.pinned), rest = list.filter((s) => !s.pinned);
  let h = '';
  if (pinned.length) h += `<div class="sess-group">Pinned</div>` + pinned.map(sessItem).join('');
  if (S.sort === 'name') {
    if (rest.length) h += (pinned.length ? `<div class="sess-group">All</div>` : '') + rest.map(sessItem).join('');
  } else {
    const today = new Date().toDateString(), ts = (s) => (S.sort === 'active' ? (s.updated || s.created) : s.created);
    const groups = [['Today', rest.filter((s) => new Date(ts(s) * 1000).toDateString() === today)], ['Earlier', rest.filter((s) => new Date(ts(s) * 1000).toDateString() !== today)]];
    if (S.sort === 'old') groups.reverse();
    for (const [g, l] of groups) if (l.length) h += `<div class="sess-group">${g}</div>` + l.map(sessItem).join('');
  }
  $('sessList').innerHTML = h || `<div class="sess-group">No conversations yet</div>`;
  $('railSort').value = S.sort;
  $('btnSelect').textContent = S.selecting ? 'Cancel' : 'Select';
  $('btnSelect').setAttribute('aria-pressed', String(S.selecting));
  $('selBar').hidden = !S.selecting;
  $('selCount').textContent = `${S.selected.size} selected`;
  $('btnSelDelete').disabled = !S.selected.size;
}
function deleteSessions(ids) {
  const names = ids.map((id) => (S.sessions.find((s) => s.id === id) || {}).title || 'Conversation');
  modal(ids.length > 1 ? `Delete ${ids.length} conversations?` : 'Delete this conversation?',
    `<p>${ids.length > 1 ? 'They are' : 'It is'} removed from Agent Studio. Files already saved stay in the files folder, and each agent's own copy stays in that agent's history.</p>
     <ul class="del-list">${names.slice(0, 8).map((n) => `<li dir="auto">${esc(n)}</li>`).join('')}${names.length > 8 ? `<li>… and ${names.length - 8} more</li>` : ''}</ul>`,
    '<button class="btn" data-act="close-modal" type="button">Keep</button><button class="btn stop" data-act="delete-many-yes" type="button">Delete</button>');
  S.pendingDelete = ids;
}
async function confirmDeleteMany() {
  const ids = S.pendingDelete || []; S.pendingDelete = null;
  try {
    const r = await post('/api/sessions/delete', { ids });
    closeModal();
    if (r.skipped_running.length) toast(`${r.skipped_running.length} running conversation(s) were kept: stop them first.`, true);
    else toast(`${r.deleted.length} conversation(s) deleted`);
    S.selected = new Set(); S.selecting = false; S.menuFor = null;
    if (r.deleted.includes(S.sid)) newConversation();
    loadSessions();
  } catch (e) { toast(e.message, true); }
}
function renameSession(sid) {
  const s = S.sessions.find((x) => x.id === sid) || {};
  modal('Rename conversation', `<label class="sr" for="renameBox">Name</label><input id="renameBox" type="text" dir="auto" maxlength="120" value="${esc(s.title || '')}" style="width:100%;padding:8px;border:1px solid var(--line);border-radius:8px">`,
    `<button class="btn" data-act="close-modal" type="button">Cancel</button><button class="btn primary" data-act="rename-yes" data-for="${esc(sid)}" type="button">Save</button>`);
  setTimeout(() => { const b = $('renameBox'); if (b) { b.focus(); b.select(); } }, 30);
}
// ---------------------------------------------------------------- options panel (right)
// Wide screens: a column that stays open unless Tarek hides it (remembered). Narrower: slides over, opened on demand.
const WIDE = window.matchMedia('(min-width: 1180px)');
function optsVisible() { return !!S.optsShown && !S.drawer; }   // Details takes the right side while it is open
function syncOptsButtons() {
  const l = document.querySelector('[data-act=opts]');
  if (l) { l.textContent = optsVisible() ? 'Hide options' : 'Options'; l.setAttribute('aria-expanded', String(optsVisible())); }
}
// The conversation never gets narrower than CONV_MIN: when it, the board and Options do not fit side by side, Options folds
// away by itself (the board stays) and comes back once there is room; opened by hand without room, it slides over instead.
const CONV_MIN = 560;
function optsRoom() {   // width the conversation would have with Options as a column beside it
  const r = $('optsRail'), col = !r.hidden && getComputedStyle(r).position !== 'fixed';
  const optsW = parseFloat(getComputedStyle($('app')).getPropertyValue('--opts')) || 0;
  return document.querySelector('.main').getBoundingClientRect().width + (col ? r.getBoundingClientRect().width : 0) - optsW;
}
function optsFloating() { return !WIDE.matches || $('app').classList.contains('opts-over'); }
function fitOpts() {
  if (!WIDE.matches || S.drawer) return;
  const fits = optsRoom() >= CONV_MIN, over = $('app').classList.contains('opts-over');
  if (S.optsShown && !over && !fits) { setOptsPanel(false, false); S.optsAuto = true; }
  else if (S.optsShown && over && fits) $('app').classList.remove('opts-over');
  else if (!S.optsShown && S.optsAuto && fits) setOptsPanel(true, false);
}
function setOptsPanel(show, remember = true) {
  if ($('optsPanel')) readOpts();   // keep what was chosen before the form leaves the page
  let over = false;
  if (show && WIDE.matches && !S.drawer && optsRoom() < CONV_MIN) {
    if (remember) over = true; else { S.optsAuto = true; show = false; }   // automatic opening without room waits for room
  }
  if (show || remember) S.optsAuto = false;
  S.optsShown = show;
  $('app').classList.toggle('opts-over', over);
  $('app').classList.toggle('with-opts', show);
  $('optsRail').hidden = !show;
  if (remember && WIDE.matches) pref('optsHidden', show ? '0' : '1');
  if (show && optsFloating()) { closeRail(); if (S.drawer) setDrawer(false); }
  if (show) renderOptsPanel(true);
  syncOptsButtons();
}
function toggleOpts() {
  if (optsVisible()) { setOptsPanel(false); return; }
  if (S.drawer) setDrawer(false);
  setOptsPanel(true);
}
function renderOptsPanel(force) {
  const b = $('optsBody'); if (!b || !S.optsShown) return;
  const key = S.sid || 'new';
  if (key === 'new') {
    if (!force && b.dataset.key === 'new' && $('optsPanel')) return;   // never redraw under Tarek's cursor
    if ($('optsPanel')) readOpts();
    b.innerHTML = `<p class="lead">For the conversation you are about to start.</p>${optionsHtml()}`;
    if (!S.models && !S.modelsAsked) { S.modelsAsked = true; loadModels().then(() => { if (!S.sid && $('optsPanel')) renderOptsPanel(true); }); }
  } else {
    if (!force && b.dataset.key === key && $('sessOptsForm')) return;   // keep what Tarek is changing
    b.innerHTML = sessionSetupHtml(S.sess);
    if (!S.models && !S.modelsAsked) { S.modelsAsked = true; loadModels().then(() => { if (S.sid === key) { readSessDraft(); renderOptsPanel(true); } }); }
  }
  b.dataset.key = key;
}
function sessionSetupHtml(s) {
  if (!s) return '<p class="lead">Loading…</p>';
  const st = s.settings || {}, r = s.routing || {}, am = st.agent_models || {};
  const HOW = { group: 'Group chat: each agent answers', direct: 'One agent answers', handoff: 'One agent does it, another checks', review: 'Independent review', discussion: 'Discussion', team: 'Split into workstreams', auto: 'Auto' };
  const ACCESS = { read: 'read only (enforced)', work: 'own folder only', full: 'full access (not enforced)' };
  const who = participants();
  const rows = [['How they work', HOW[r.pattern] || HOW[s.mode] || s.mode || 'Auto'],
    ['Final answer by', LABEL[s.coordinator] || 'Auto'],
    ['Rounds limit', st.max_rounds ? String(st.max_rounds) : (r.rounds ? String(r.rounds) : 'Auto')],
    ['Agents', who.length ? who.map((a) => LABEL[a]).join(', ') : 'Not decided yet'],
    ...AGENTS.map((a) => { const m = am[a] || {};
      return [LABEL[a], `${ACCESS[(st.modes || {})[a]] || ACCESS.read}; ${m.model || 'model as in Settings'}; ${m.effort ? m.effort + ' effort' : 'effort as in Settings'}`]; }),
    ['Web search', st.web ? 'Allowed' : 'Off'],
    ['Sensitive', s.sensitive ? 'Yes, kept in memory only' : 'No']];
  const fixed = rows.filter(([k]) => ['How they work', 'Final answer by', 'Rounds limit', 'Agents', 'Sensitive'].includes(k));
  const d = sessDraft(s);
  const unenforced = fullStanding() ? [] : Object.entries(d.modes).filter(([a, m]) => m === 'full' || (a === 'codex' && m === 'work'));
  const sel = (id, val, opts) => `<select id="${id}">${opts.map(([v, l]) => `<option value="${v}"${v === val ? ' selected' : ''}>${esc(l)}</option>`).join('')}</select>`;
  return `<dl class="kv">${fixed.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join('')}</dl>
    <h3 class="opts-sub">Change during the conversation</h3>
    <p class="lead">Applies from the next agent call; a reply already being written keeps its settings.</p>
    <div class="options" id="sessOptsForm">
      ${AGENTS.map((a) => `<label>${LABEL[a]} may${sel('soMode_' + a, d.modes[a] || 'read', [['read', 'read only (enforced)'], ['work', 'create files in its own folder'], ['full', 'full access (not enforced)']])}</label>`).join('')}
      ${modelPickers('so', d.models, () => 'As in Settings')}
      <label class="row"><input id="soWeb" type="checkbox"${d.web ? ' checked' : ''}> Allow web search</label>
      ${unenforced.length ? `<label class="row warnline"><input id="soAck" type="checkbox"${d.ack ? ' checked' : ''}> I understand ${esc(unenforced.map(([a, m]) => LABEL[a] + ' ' + m).join(', '))} has no enforced write boundary.</label>` : ''}
      <div class="row"><button class="btn primary" data-act="applySessOpts" type="button">Apply</button><button class="btn" data-act="newconv" type="button">New conversation</button></div>
    </div>`;
}
// What Tarek is changing in an open conversation (kept until applied or another conversation is opened)
function sessDraft(s) {
  if (!S.soDraft || S.soDraft.sid !== s.id) {
    const st = s.settings || {};
    S.soDraft = { sid: s.id, modes: { claude: 'read', codex: 'read', agy: 'read', ...(st.modes || {}) },
      models: JSON.parse(JSON.stringify(st.agent_models || {})), web: !!st.web, ack: false };
  }
  return S.soDraft;
}
function readSessDraft() {
  const d = S.soDraft; if (!d || !$('sessOptsForm')) return;
  AGENTS.forEach((a) => { if ($('soMode_' + a)) d.modes[a] = $('soMode_' + a).value; });
  d.models = readPickers('so'); d.web = $('soWeb').checked; d.ack = $('soAck') ? $('soAck').checked : false;
}
async function applySessOpts() {
  readSessDraft(); const d = S.soDraft; if (!d || d.sid !== S.sid) return;
  try {
    const r = await api(`/api/sessions/${S.sid}/settings`, { method: 'PATCH', body: JSON.stringify({ modes: d.modes, agent_models: d.models, web: d.web, unenforced_ack: d.ack }) });
    toast(r.changed.length ? 'Done: applies from the next agent call.' : 'Nothing changed.');
    S.sess = await api(`/api/sessions/${S.sid}`); S.soDraft = null; renderOptsPanel(true); scheduleRefresh();
  } catch (e) { toast(e.message, true); }
}

function setRailHidden(hidden) {
  $('app').classList.toggle('rail-hidden', hidden);
  pref('railHidden', hidden ? '1' : '0');
  fitOpts();
}
function renderConn() {
  const a = (S.health && S.health.agents) || {};
  $('conn').innerHTML = AGENTS.map((x) => `<span title="${esc((a[x] && a[x].version) || '')}"><span class="dot ${a[x] && a[x].cli_found ? 'ok' : 'bad'}"></span>${LABEL[x]}</span>`).join('');
  renderStatusBar();
}
// Fixed bottom bar: every agent's state (this conversation's, else whether its CLI was found) and the session's state. Display only.
function renderStatusBar() {
  const el = $('statusBar'); if (!el) return;
  const s = S.sess, h = (S.health && S.health.agents) || {}, parts = s ? participants() : [];
  const agents = AGENTS.map((x) => {
    let c = !S.health ? 'mute' : h[x] && h[x].cli_found ? 'ok' : 'bad', w = !S.health ? 'checking' : h[x] && h[x].cli_found ? 'ready' : 'not found';
    if (s && parts.includes(x) && h[x] && h[x].cli_found) { const [k, word] = agentState(x); w = word; if (k === 'working') c = 'run'; }
    return `<span class="sb-item" data-sb-agent="${x}"><span class="dot ${c}"></span><b>${LABEL[x]}</b><span class="sb-w">${esc(w)}</span></span>`;
  }).join('');
  let sess = '<span class="dot mute"></span>No conversation open';
  if (s) { const [w, c] = statusWord(s); const sp = s.live && s.live.stop; sess = `<span class="dot ${c}"></span>${esc(w)}${sp && sp.state !== 'stopped' ? ' · ' + (sp.state === 'stopping' ? 'Stopping' : 'Stop not confirmed yet') : ''}`; }
  el.innerHTML = `<div class="sb-agents">${agents}</div><span class="sb-sess" data-sb-session>Session: ${sess}</span>`;
}
// Light or dark: the viewer's saved choice, else the system's; the toggle saves it.
function applyTheme(t) {
  document.documentElement.setAttribute('data-theme', t);
  const b = $('btnTheme'); if (!b) return;
  b.textContent = t === 'dark' ? 'Light' : 'Dark';
  b.setAttribute('aria-pressed', String(t === 'dark'));
  b.setAttribute('aria-label', t === 'dark' ? 'Switch to light mode' : 'Switch to dark mode');
}
applyTheme(pref('theme') || (window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'));
$('btnTheme').onclick = () => { const t = document.documentElement.getAttribute('data-theme') === 'dark' ? 'light' : 'dark'; pref('theme', t); applyTheme(t); };

// ---------------------------------------------------------------- render: header
// Members: every agent in the conversation (all three by default), not only the ones the first request used.
// Model and effort an agent's next call uses: the conversation's own choice, else Settings, else the agent's own default.
function agentModel(a) {
  const own = (((S.sess && S.sess.settings) || {}).agent_models || {})[a] || {};
  const app = ((S.appSt || {}).agent_models || {})[a] || {};
  const def = (S.models || {})[a] || {};
  return { model: own.model || app.model || def.own_model || '', effort: own.effort || app.effort || def.own_effort || '' };
}
// Header chip line: agy names carry the effort already ("Gemini 4 Argon (High)"), so it is not said twice.
function chipModel(a) {
  const m = agentModel(a), effort = m.effort ? m.effort + ' effort' : '';
  const model = m.model.replace(/\s*\((low|medium|high|xhigh|max)\)\s*$/i, (x, e) => (m.effort && e.toLowerCase() === m.effort ? '' : x));
  const t = [model, effort].filter(Boolean).join(' · ');
  return t ? `<span class="mline" title="${esc(LABEL[a])}'s next call: ${esc(mtagText(m.model, m.effort))}">${esc(t)}</span>` : '';
}
function mtagText(model, effort) { return [model, effort ? effort + ' effort' : ''].filter(Boolean).join(' · '); }
function participants() { const r = (S.sess && S.sess.routing) || {}; return r.members || r.participants || []; }
function isGroup(s) { return ((s && s.routing) || {}).pattern === 'group'; }
function statusWord(s) {
  if (isGroup(s) && s.status === 'completed_unverified') return ['Answered', 'ok'];
  return SESSION_WORD[s.status] || [s.status, 'mute'];
}
function agentState(a) {
  const ts = ((S.sess && S.sess.tasks) || []).filter((t) => t.agent === a);
  const run = ts.filter((t) => t.status === 'running');
  if (run.length) {
    const task = run[run.length - 1], it = model().items.find((item) => item.kind === 'task' && item.task === task.id);
    const word = it && it.activity === 'tool' ? `using a tool (${it.tool})` : it && it.activity === 'writing' ? 'writing' : 'thinking';
    return ['working', word, task.started];
  }
  if (ts.some((t) => t.status === 'queued')) return ['working', 'waiting'];
  const last = ts[ts.length - 1];
  return last ? ['', TASK_WORD[last.status] || last.status] : ['', 'ready'];
}
function renderHeader() {
  const s = S.sess;
  renderStatusBar();
  $('title').textContent = s ? (s.title || 'Conversation') : 'New conversation';
  $('title').setAttribute('dir', dirOf(s ? s.title : ''));
  if (!s) { $('status').innerHTML = '<span class="sub">Claude, Codex and agy in one conversation</span>'; $('chips').innerHTML = ''; $('actions').innerHTML = ''; return; }
  const [word, cls] = statusWord(s);
  let extra = '';
  if (ACTIVE.includes(s.status)) {
    const running = (s.tasks || []).filter((t) => t.status === 'running' || t.status === 'queued');
    const ph = running.length ? phase(running[running.length - 1].step_key) : '';
    if (ph) extra = ' · ' + ph;
  }
  $('status').innerHTML = `<span class="dot ${cls}"></span>${esc(word + extra)}`;
  $('chips').innerHTML = participants().map((a) => { const [c, w, t0] = agentState(a); return `<button class="chip ${c}" data-agent="${a}" type="button" title="${LABEL[a]}: ${esc(w)}. Click to see ${LABEL[a]}'s own history.">${av(a)}<span class="ctext"><span>${LABEL[a]} <span class="st">${esc(w)}${t0 ? ' ' + since(t0, 'short') : ''}</span></span>${chipModel(a)}</span></button>`; }).join('');
  const busy = s.live && s.live.busy;
  const synthStarted = (s.tasks || []).some((t) => (t.step_key || '').startsWith('synthesis') || t.step_key === 'team-integrate');
  let act = '';
  const md = s.live && s.live.mandate;   // Tarek's standing mandate ("كملوا"): server state, not the agents' own claims
  if (md) {
    const left = Math.max(0, Math.round((md.since + md.minutes * 60 - Date.now() / 1000) / 60));
    const per = Object.entries(md.agents || {}).map(([a, v]) => `${LABEL[a] || a}: ${TASK_WORD[v.task_status] || v.task_status} (says ${v.reported})`).join('; ');
    act += `<span class="mandate${md.stopped ? ' stopping' : ''}" title="You told the team to keep working: they take work turns until each one reports done or blocked, you write, you stop it, or a limit is reached.${per ? ' Now: ' + esc(per) + '.' : ''}">${md.stopped ? 'Stopping the mandate' : 'Working on your mandate'} · round ${md.rounds}/${md.max_rounds} · ${left} min left${md.steers ? ` · steered ${md.steers}×` : ''}</span>`;
    if (!md.stopped) act += `<button class="btn" data-act="stopmandate" type="button" title="No new work round starts; the mandate ends once the calls already running have really ended">Stop mandate</button>`;
  }
  const sp = s.live && s.live.stop;   // the studio's own check that stopped processes ended (not assumed)
  if (sp && sp.state !== 'stopped') act += `<span class="mandate stopping" title="Nothing new starts until every stopped agent process has ended">${sp.state === 'stopping' ? 'Stopping' : 'Stop not confirmed yet'} · waiting for ${(sp.waiting || []).length} process${(sp.waiting || []).length === 1 ? '' : 'es'}</span>`;
  if (busy && ['discussion', 'review'].includes(s.mode) && !synthStarted) act += `<button class="btn" data-act="finish" type="button" title="Skip the remaining rounds; the final answer is written after the current replies">Finish now</button>`;
  if (busy || s.status === 'awaiting_confirmation') act += `<button class="btn stop" data-act="stop" type="button" title="End the running agent calls now; finished work is kept">Stop</button>`;
  if (s.status === 'paused') act += `<button class="btn" data-act="resume" type="button">Resume</button>`;
  act += `<button class="btn" data-act="details" type="button" aria-expanded="${S.drawer}">Details</button>`;
  $('actions').innerHTML = act;
}

// ---------------------------------------------------------------- render: conversation
function recipientLabel(r) { return r === 'all' ? 'everyone' : r === 'you' ? 'you' : r === 'coordinator' ? LABEL[S.sess && S.sess.coordinator] : targetNames(r); }
function fileChip(a) {
  return `<span class="file"><span dir="auto">${esc(a.name)}</span><button type="button" data-preview="${esc(a.id)}">Preview</button><a href="${withToken(`/api/artifacts/${a.id}/download`)}" download>Download</a></span>`;
}
function finalCard(fin) {
  const o = (S.sess && S.sess.outcome) || (fin.body && fin.body.outcome) || {};
  const v = o.verification;
  const by = v ? LABEL[v.by] : '';
  let badge;
  switch (o.status) {
    case 'verified': badge = `<span class="badge ok">✓ Checked by ${esc(by)}: passed</span>${v && v.participant ? '<span class="sub">(it also took part)</span>' : ''}`; break;
    case 'checked_with_gaps': badge = `<span class="badge warn">Partly checked by ${esc(by)}</span><span class="sub">${(v.unchecked || []).length} item(s) could not be checked</span>`; break;
    case 'completed_unverified': badge = `<span class="badge mute">Not checked by a second agent</span>`; break;
    case 'cancelled': badge = `<span class="badge mute">Stopped by you</span>`; break;
    case 'partial': badge = v && v.verdict === 'FAIL' ? `<span class="badge bad">Check failed (${esc(by)})</span>` : `<span class="badge warn">Done with gaps</span>`; break;
    default: badge = `<span class="badge bad">${esc((SESSION_WORD[o.status] || [o.status])[0])}</span>`;
  }
  const text = stripContract((fin.body && fin.body.text) || '');
  const arts = (S.sess && S.sess.artifacts) || [];
  const finalArt = arts.find((a) => a.id === o.final_artifact);
  const others = arts.filter((a) => a.id !== o.final_artifact && a.name !== 'final_result.md');
  const changes = Object.entries(o.changes_by_agent || {}).filter(([, x]) => Array.isArray(x) && x.length);
  const open = o.unresolved || [];
  return `<article class="card final" id="finalCard" aria-label="Final answer">
    <div class="final-h"><h2>${/^made together/.test(o.final_label || '') ? `Made together${o.final_agent ? ` <span class="sub">merged by ${esc(LABEL[o.final_agent])} from everyone's drafts</span>` : ''}` : `Final answer${o.final_agent ? ` <span class="sub">by ${esc(LABEL[o.final_agent])}</span>` : ''}`}</h2>${badge}
      ${text ? `<button class="btn small" data-act="copy-final" type="button">Copy</button>` : ''}
      ${finalArt ? `<a class="btn small" href="${withToken(`/api/artifacts/${finalArt.id}/download`)}" download>Download</a>` : ''}</div>
    <div class="final-b">${text ? rich(text) : '<p class="sub">No final answer was produced.</p>'}</div>
    <div class="final-f">
      ${others.length ? `<div class="sub">Files</div><div class="files">${others.map(fileChip).join('')}</div>` : ''}
      ${changes.length ? `<details class="more"><summary>What changed because of each agent</summary><ul>${changes.map(([a, list]) => `<li><b>${esc(LABEL[a] || a)}:</b> ${list.map((x) => `<span dir="auto">${esc(x)}</span>`).join('; ')}</li>`).join('')}</ul><div class="sub">As reported by ${esc(LABEL[o.final_agent] || '')}, who wrote the final answer${v ? `; ${esc(by)} checked it against the discussion record` : ''}.</div></details>` : ''}
      ${open.length ? `<details class="more"><summary>Still open (${open.length})</summary><ul>${open.map((u) => `<li dir="auto">${esc(u)}</li>`).join('')}</ul></details>` : ''}
    </div></article>`;
}
function planCard(p) {
  const asg = Object.entries(p.assignments || {});
  return `<section class="card plan" aria-label="Plan as understood"><h3>Plan as understood from your request</h3>
    <ul>${asg.map(([a, t]) => `<li><b>${esc(LABEL[a])}</b> (round 1, on its own): <span dir="auto">${esc(t)}</span></li>`).join('')}
    ${p.rounds ? `<li>${p.rounds} round${p.rounds > 1 ? 's' : ''} in all, then the final answer and a check by another agent.</li>` : ''}</ul>
    ${(p.notes || []).map((n) => `<div class="sub">Note: ${esc(n)}</div>`).join('')}
    <div class="sub">Not what you meant? Send a correction below; it reaches the agents before their next call.</div></section>`;
}
function confirmCard(c) {
  return `<section class="card confirm"><p><b>Ready to start.</b> This plan uses about ${esc(c.planned_calls)} agent calls (you asked to be asked above ${esc(c.threshold)}).${c.estimate ? `<br><span class="sub">Time: ${esc(estText(c.estimate))}.</span>` : ''}</p>
    <button class="btn primary" data-act="confirm" type="button">Start</button><button class="btn" data-act="stop" type="button">Cancel</button></section>`;
}
function taskBubble(it) {
  const t = taskOf(it.task) || {};
  const status = t.status || 'queued';
  const msg = it.msg;
  const to = msg && msg.recipient && msg.recipient !== it.agent ? recipientLabel(msg.recipient) : '';   // older records addressed some replies to the sender itself
  const roleTxt = String(it.role || '').replace(/^round \d+: /, '');
  const bad = ['failed', 'blocked', 'timeout'].includes(status);
  const def = (S.models || {})[it.agent] || {};   // the runtime's own report of the model wins; "" means the agent's default
  const mtxt = mtagText(t.model || it.model || def.own_model || '', it.effort || def.own_effort || '');
  const mtag = mtxt ? `<span class="mtag" title="Model and reasoning effort for this call${it.effort ? '' : ' (effort: the agent own default)'}">${esc(mtxt)}</span>` : '';
  const head = `<div class="meta"><b>${esc(LABEL[it.agent] || it.agent)}</b>${to ? `<span>→ ${esc(to)}</span>` : ''}<span>${esc(roleTxt)}</span>${mtag}${it.retryOf ? `<span title="${esc(it.retryOf)}">Retry of earlier reply</span>` : ''}
    ${!['completed', 'running', 'queued'].includes(status) ? `<span class="badge ${bad ? 'bad' : 'warn'}">${esc(TASK_WORD[status] || status)}</span>` : ''}
    <span class="when">${esc(clock((msg && msg.ts) || it.ts))}${t.started && t.ended ? ' · ' + dur(t.ended - t.started) : ''}</span></div>`;
  if (msg && VM.on && VM.hold.has(it.task)) {
    return `<div class="msg">${av(it.agent)}<div dir="auto" class="bubble live">${head}<div class="livebar"><span class="spin"></span>${esc(LABEL[it.agent] || it.agent)} is about to speak…</div></div></div>`;
  }
  if (msg) {
    const text = stripContract((msg.body && msg.body.text) || '');
    const long = text.split('\n').length > 14 || text.length > 1400;
    const open = S.expanded.has(it.task) || (S.liveRendered.has(it.task) && !S.expanded.has('closed:' + it.task));
    if (text) REPLY_TEXT.set(it.task, text);
    const tools = (long ? `<button class="showmore" data-expand="${esc(it.task)}" type="button">${open ? 'Show less' : 'Show more'}</button>` : '')
      + (['completed', ...RETRYABLE].includes(status) ? `<button class="retry" data-retry-reply="${esc(it.task)}" type="button">Retry</button>` : '') + (RETRYABLE.includes(status) && status !== 'partial' ? retryTools(it, status) : '')
      + (text ? `<button class="copyreply" data-copyreply="${esc(it.task)}" type="button" title="Copy this reply">Copy</button>` : '');
    return `<div class="msg">${av(it.agent)}<div dir="auto" class="bubble${bad ? ' failed' : ''}">${head}
      <div class="body${long && !open ? ' clamp' : ''}">${text ? rich(text) : '<span class="sub">(no text)</span>'}</div>
      ${tools ? `<div class="replytools">${tools}</div>` : ''}</div></div>`;
  }
  if (status === 'running' || status === 'queued') {
    S.liveRendered.add(it.task);
    const liveText = it.chunks.replace(/```peer-result[\s\S]*$/g, '').trim();
    const live = liveText ? `<div class="body">${rich(liveText)}</div>` : '';
    const what = status === 'queued' ? (it.waiting ? 'Queued: ' + esc(it.waiting) : 'Queued') : it.activity === 'tool' ? `Using a tool (${esc(it.tool)})` : it.activity === 'writing' ? 'Writing' : 'Thinking';
    return `<div class="msg">${av(it.agent)}<div dir="auto" class="bubble live">${head}<div class="livebar"><span class="spin"></span>${what}…${status === 'running' ? ' ' + since(t.started) : ''}</div>${live}${status === 'running' ? `<div class="replytools"><button class="retry" data-stop-reply="${esc(it.task)}" type="button">Stop</button></div>` : ''}</div></div>`;
  }
  const err = (t.outcome && t.outcome.error) || '';
  if (status === 'timeout') {
    const lim = Math.round(((S.sess && S.sess.settings && S.sess.settings.timeout_s) || 600) / 60);
    return `<div class="msg">${av(it.agent)}<div dir="auto" class="bubble failed">${head}<div class="sub">Stopped at the time limit (${lim} min per call) before it finished. Raise "Time limit per call" in Settings for new conversations.</div><div class="replytools"><button class="retry" data-retry-reply="${esc(it.task)}" type="button">Retry</button>${retryTools(it, status)}</div></div></div>`;
  }
  const rt = ['completed', ...RETRYABLE].includes(status) ? `<button class="retry" data-retry-reply="${esc(it.task)}" type="button">Retry</button>` + (RETRYABLE.includes(status) ? retryTools(it, status) : '') : '';
  return `<div class="msg">${av(it.agent)}<div dir="auto" class="bubble failed">${head}<div class="sub">${esc(cap(TASK_WORD[status] || status))}${err ? ': ' + esc(err) : ''}</div>${rt ? `<div class="replytools">${rt}</div>` : ''}</div></div>`;
}
// Tarek 03-Nov: run one stopped or failed call again (same agent or another), instead of the whole conversation.
const RETRYABLE = ['failed', 'blocked', 'timeout', 'partial', 'cancelled', 'interrupted'];
function retryTools(it, status) {
  if (it.retried) return '<span class="sub">Run again below</span>';
  if (it.handedTo) return `<span class="sub">${esc(LABEL[it.handedTo] || it.handedTo)} took this over below</span>`;
  if (!it.task) return '';
  const lim = S.limits || {};
  const others = (S.sess && S.sess.routing && S.sess.routing.participants) || ['claude', 'codex', 'agy'];
  const alt = others.filter((a) => a !== it.agent && !lim[a] && LABEL[a]);
  const same = lim[it.agent] ? `Try ${esc(LABEL[it.agent])} again` : 'Try again';
  return `<button class="retry" data-retry="${esc(it.task)}" type="button" title="Run this call again; the rest of the conversation is kept">${same}</button>`
    + alt.map((a) => `<button class="retry alt" data-retry="${esc(it.task)}" data-retry-agent="${esc(a)}" type="button" title="Give this call to ${esc(LABEL[a])}; the rest of the conversation is kept">Give to ${esc(LABEL[a])}</button>`).join('');
}
function userBubble(u) {
  const busy = S.sess && S.sess.live && S.sess.live.busy;
  const to = u.target === 'all' ? 'everyone' : u.target === 'coordinator' ? LABEL[S.sess.coordinator] : targetNames(u.target);
  const deliv = u.delivered.length
    ? `<div class="deliv done">✓ Delivered to ${u.delivered.map((a) => LABEL[a]).join(', ')}</div>`
    : `<div class="deliv">${busy ? 'Queued: it goes out with the next agent call' : 'Sent'}</div>`;
  if (u.note) return `<div class="msg you">${av('you')}<div dir="auto" class="bubble note"><div class="meta"><b>You</b><span class="ntag">note</span><span class="when">${esc(clock(u.ts))}</span></div>${plain(u.text)}<div class="deliv">Agents not called: it goes out with your next message</div></div></div>`;
  const carried = u.carries ? `<div class="sub">With your ${u.carries} note${u.carries > 1 ? 's' : ''} above</div>` : '';
  return `<div class="msg you">${av('you')}<div dir="auto" class="bubble"><div class="meta"><b>You</b><span>→ ${esc(to)}</span><span class="when">${esc(clock(u.ts))}</span></div>${plain(u.text)}${carried}${deliv}</div></div>`;
}
function renderConv() {
  const inner = $('inner');
  if (!S.sess) { inner.innerHTML = welcome(); $('jump').hidden = true; return; }
  const { items, final, plan, confirm } = model();
  let h = FIXTURE || S.sess.fixture ? `<div class="fixture-banner">Test mode: these replies come from test fixtures, not real agents.</div>` : '';
  // a group chat has replies, not one final answer; except a deliverable the agents made together
  const together = /^made together/.test(((S.sess.outcome || {}).final_label) || ((final && final.body && final.body.outcome) || {}).final_label || '');
  if (final && (!isGroup(S.sess) || together)) h += finalCard(final);
  if (plan) h += planCard(plan);
  if (confirm && S.sess.status === 'awaiting_confirmation') h += confirmCard(confirm);
  const req = S.sess.original_brief && S.sess.original_brief.request;
  if (req) {
    const atts = S.sess.original_brief.attachments || [];
    h += `<div class="msg you">${av('you')}<div dir="auto" class="bubble"><div class="meta"><b>You</b><span>→ ${participants().map((a) => LABEL[a]).join(', ')}</span><span class="when">${esc(clock(S.sess.created))}</span></div>${plain(req)}${atts.length ? `<div class="sub">Attached: ${atts.map((a) => esc(a.name)).join(', ')}</div>` : ''}</div></div>`;
  }
  let cur = null;
  for (const it of items) {
    if (it.kind === 'task') {
      const p = phase(it.step);
      if (p && p !== cur) { h += `<div class="divider">${esc(p)}</div>`; cur = p; }
      h += taskBubble(it);
    } else if (it.kind === 'user') h += userBubble(it);
    else h += `<div class="note ${it.cls}" dir="auto">${esc(it.text)}</div>`;
  }
  const conv = $('conv');
  const wasNear = conv.scrollHeight - conv.scrollTop - conv.clientHeight < 80;
  const previousTop = conv.scrollTop;
  inner.innerHTML = h;
  if (S.nearBottom && wasNear) scrollBottom();
  else conv.scrollTop = previousTop;
}
function welcome() {
  const ex = [
    ['Rewrite this sentence to sound more formal: thanks for sorting the units so fast.', 'One agent answers directly'],
    ['Claude: propose an idea and a short story.\nagy: propose a visual direction.\nCodex: set clarity and feasibility criteria.\nDiscuss in two rounds, then give me one 30-second video script.', 'Each agent works on its own first, then they discuss'],
    ['Check this draft policy for gaps and contradictions. Two agents should review it independently before comparing.', 'Independent review'],
  ];
  return `<div class="welcome"><h2>What should the agents work on?</h2><p>Claude, Codex and agy are all in every conversation. Say hello and each one answers; give a real task and Agent Studio organises the work (you can change that under Options), shows every exchange as it happens, and gives you one final answer.</p>
    <div class="examples">${ex.map(([t, s]) => `<button type="button" data-example="${esc(t)}"><span dir="auto" style="white-space:pre-line">${esc(t)}</span><small>${esc(s)}</small></button>`).join('')}</div></div>`;
}
function scrollBottom() { const c = $('conv'); c.scrollTop = c.scrollHeight; }
function scrollToFinal() {
  if (!S.sid || S.scrolledFinal.has(S.sid)) return;
  requestAnimationFrame(() => { if ($('finalCard')) { $('conv').scrollTop = 0; S.scrolledFinal.add(S.sid); S.nearBottom = false; } });
}

// ---------------------------------------------------------------- render: composer
function renderComposer() {
  const c = $('composer');
  const s = S.sess;
  const atts = S.sid ? S.msgAtts : S.newAtts;
  const attHtml = atts.length ? `<div class="atts">${atts.map((a, i) => `<span class="att">${esc(a.name)}<button type="button" data-unatt="${i}" aria-label="Remove ${esc(a.name)}">×</button></span>`).join('')}</div>` : '';
  if (!s) {
    c.innerHTML = `<div class="box"><div class="mention-pop" id="mentionPop" role="listbox" hidden></div><label class="sr" for="box">Your request</label><textarea id="box" rows="2" dir="${dirOf(S.draft) === 'rtl' ? 'rtl' : 'auto'}" placeholder="Ask Claude, Codex and agy anything. Enter to send, Shift+Enter for a new line.">${esc(S.draft)}</textarea>
      <button class="btn talk${VM.on ? ' on' : ''}" data-act="voice" type="button" title="Talk to the agents by voice">${VM.on ? 'Stop talking' : 'Talk'}</button><button class="btn" data-act="attach" type="button" title="Attach files">Attach</button><button class="btn primary" data-act="start" type="button">Start</button></div>${attHtml}${voiceBar()}
      <div class="hint"><span class="route" id="routeLine">${esc(S.routeText || 'Auto picks the agents and the way they work together.')}</span><button class="linkish" data-act="opts" type="button" aria-expanded="${optsVisible()}">${optsVisible() ? 'Hide options' : 'Options'}</button></div>`;
    return;
  }
  const parts = participants();
  const chips = [['all', 'Everyone'], ...parts.map((a) => [a, LABEL[a]])].map(([k, l]) => `<button class="tchip${S.target === k ? ' on' : ''}" data-target="${k}" type="button" aria-pressed="${S.target === k}">${esc(l)}</button>`).join('');
  const busy = s.live && s.live.busy;
  const hint = composerHint();
  c.innerHTML = `<div class="targets"><span class="lbl">To</span>${chips}</div>
    <div class="box"><div class="mention-pop" id="mentionPop" role="listbox" hidden></div><label class="sr" for="box">Message</label><textarea id="box" rows="1" dir="${dirOf(S.draft) === 'rtl' ? 'rtl' : 'auto'}" placeholder="${busy ? 'Add a correction or an instruction…' : 'Ask a follow-up or correct something…'}">${esc(S.draft)}</textarea>
    <button class="btn talk${VM.on ? ' on' : ''}" data-act="voice" type="button" title="Talk to the agents by voice">${VM.on ? 'Stop talking' : 'Talk'}</button><button class="btn" data-act="attach" type="button">Attach</button><button class="btn hold${S.hold ? ' on' : ''}" data-act="hold" type="button" aria-pressed="${!!S.hold}" title="${S.hold ? 'Send everything you noted to the agents now' : 'Hold the agents: write or talk as much as you like; nobody answers until you press Answer now'}">${S.hold ? 'Answer now' : 'Hold'}</button>${canSteer(s) ? `<button class="btn" data-act="steer" type="button" title="Change the direction of the running mandate without ending it: the agents get this in their next work turn, and the work turns running now restart with it">Steer</button>` : ''}<button class="btn primary" data-act="send" type="button">${S.hold ? 'Add note' : 'Send'}</button></div>${attHtml}${voiceBar()}
    <div class="hint" id="msgHint">${esc(hint)}</div>`;
}
function canSteer(s) { const md = s && s.live && s.live.mandate; const sp = s && s.live && s.live.stop; return !!(md && !md.stopped && !S.hold && !(sp && sp.state !== 'stopped')); }
function composerHint() {
  const s = S.sess; if (!s) return '';
  if (canSteer(s)) return 'Your mandate is running. Steer changes its direction and keeps it going; Send asks the team a question, and they answer once the current work round ends.';
  if (S.hold) return 'Holding: what you write or say is saved as a note and nobody is called. Press Answer now when you are done; your notes go out together.';
  const parts = participants();
  const at = mentionsIn(($('box') && $('box').value) || S.draft);
  if (at.length) return `Goes to ${at.map((a) => '@' + LABEL[a]).join(', ')} only: your @mention decides who answers.`;
  if (s.live && s.live.busy) return 'Reaches the agents before their next call. Replies already being written will not see it. Type @ to address one agent.';
  if (S.target === 'all') return (isGroup(s) ? `${parts.map((a) => LABEL[a]).join(', ')} each answer for themselves.`
    : `${parts.map((a) => LABEL[a]).join(', ')} each answer; ${LABEL[s.coordinator]} also updates the final answer.`) + ' Type @ to address one agent.';
  return `${LABEL[S.target]} answers in its own continuing conversation.`;
}
// @ autocomplete in the message box
const MP = { open: false, items: [], idx: 0, start: -1 };
function mentionToken(el) {
  const upto = el.value.slice(0, el.selectionStart);
  const m = upto.match(/(^|\s)@([A-Za-z\u0600-\u06FF]*)$/);
  return m ? { q: m[2].toLowerCase(), start: upto.length - m[2].length - 1 } : null;
}
function updateMentionPop() {
  const el = $('box'), pop = $('mentionPop');
  if (!el || !pop) return;
  const tok = mentionToken(el);
  const pool = MENTION_PICK.filter(([a]) => !S.sess || participants().includes(a));
  const items = tok ? pool.filter(([a, l, ar]) => !tok.q || a.startsWith(tok.q) || l.toLowerCase().startsWith(tok.q) || ar.startsWith(tok.q)) : [];
  MP.open = !!items.length; MP.items = items; MP.start = tok ? tok.start : -1; if (MP.idx >= items.length) MP.idx = 0;
  pop.hidden = !MP.open;
  pop.innerHTML = items.map(([a, l], i) => `<button type="button" role="option" class="mp-item${i === MP.idx ? ' on' : ''}" data-mention="${a}">${av(a)}<span>@${esc(l)}</span></button>`).join('');
}
function pickMention(a) {
  const el = $('box'); if (!el || MP.start < 0) return;
  const label = LABEL[a];
  el.value = el.value.slice(0, MP.start) + '@' + label + ' ' + el.value.slice(el.selectionStart);
  const pos = MP.start + label.length + 2; el.setSelectionRange(pos, pos); el.focus();
  MP.open = false; $('mentionPop').hidden = true;
  if ($('msgHint')) $('msgHint').textContent = composerHint();
  if (!S.sid) previewRoute();
}
function defaultOpts() { return { mode: 'auto', coordinator: 'auto', rounds: '', modes: Object.assign({ claude: 'full', codex: 'full', agy: 'full' }, (S.appSt && S.appSt.modes) || {}), web: S.appSt ? !!S.appSt.web : true, sensitive: false, sensAuth: '', nativeAuth: '', ack: false, acceptance: '',
  models: { claude: { model: '', effort: '' }, codex: { model: '', effort: '' }, agy: { model: '', effort: '' } } }; }
// Model and effort pickers. defaultLabel: what "" means here (Settings default in Options, the agent's own default in Settings).
function modelPickers(prefix, values, defaultLabel) {
  const cat = S.models || {};
  return AGENTS.map((a) => {
    const c = cat[a] || {}, v = values[a] || {};
    const list = c.models || [];
    const known = !v.model || list.some((m) => m.id === v.model);
    const mo = [['', defaultLabel(a, 'model', c)], ...(known ? [] : [[v.model, v.model]]), ...list.map((m) => [m.id, m.label])];
    const eo = [['', defaultLabel(a, 'effort', c)], ...(c.efforts || ['low', 'medium', 'high', 'xhigh', 'max']).map((e) => [e, e])];
    const sel = (id, val, opts) => `<select id="${id}">${opts.map(([x, l]) => `<option value="${esc(x)}"${x === val ? ' selected' : ''}>${esc(l)}</option>`).join('')}</select>`;
    return `<label class="mp">${LABEL[a]} model${c.loading ? ' <span class="sub">(loading the list…)</span>' : ''}${sel(prefix + 'Model_' + a, v.model || '', mo)}</label>
      <label class="mp">${LABEL[a]} effort${sel(prefix + 'Effort_' + a, v.effort || '', eo)}</label>`;
  }).join('');
}
function readPickers(prefix) {
  const out = {};
  AGENTS.forEach((a) => { out[a] = { model: ($(prefix + 'Model_' + a) || {}).value || '', effort: ($(prefix + 'Effort_' + a) || {}).value || '' }; });
  return out;
}
async function loadModels() { try { S.models = await api('/api/models'); } catch (_) {} return S.models; }
function optionsHtml() {
  const o = S.newOpts || (S.newOpts = defaultOpts());
  const unenforced = fullStanding() ? [] : Object.entries(o.modes).filter(([a, m]) => m === 'full' || (a === 'codex' && m === 'work'));
  const sel = (id, val, opts) => `<select id="${id}">${opts.map(([v, l]) => `<option value="${v}"${v === val ? ' selected' : ''}>${esc(l)}</option>`).join('')}</select>`;
  return `<div class="options" id="optsPanel">
    <label>How they work together${sel('optMode', o.mode, [['auto', 'Auto (recommended)'], ['group', 'Group chat: each agent answers'], ['direct', 'One agent answers'], ['discussion', 'Discussion'], ['review', 'Independent review'], ['team', 'Split into workstreams']])}</label>
    <label>Who writes the final answer${sel('optCoord', o.coordinator, [['auto', 'Auto'], ['claude', 'Claude'], ['codex', 'Codex'], ['agy', 'agy']])}</label>
    <label>Rounds limit<input id="optRounds" type="number" min="1" max="6" placeholder="from your request, else 2" value="${esc(o.rounds)}"></label>
    <label class="full">What a good answer must include (optional)<input id="optAcc" type="text" dir="auto" value="${esc(o.acceptance)}" placeholder="The agent that checks the final answer uses this"></label>
    ${AGENTS.map((a) => `<label>${LABEL[a]} may${sel('optMode_' + a, o.modes[a], [['read', 'read only (enforced)'], ['work', 'create files in its own folder'], ['full', 'full access (not enforced)']])}</label>`).join('')}
    ${unenforced.length ? `<label class="row full warnline ack" id="optAckRow"><input id="optAck" type="checkbox"${o.ack ? ' checked' : ''}> I understand ${esc(unenforced.map(([a, m]) => LABEL[a] + ' ' + m).join(', '))} has no enforced write boundary for this conversation.</label>` : ''}
    <div class="full sub" style="margin-top:4px">Model and reasoning effort for this conversation (leave on "As in Settings" to follow Settings):</div>
    ${modelPickers('opt', o.models, () => 'As in Settings')}
    <label class="row"><input id="optWeb" type="checkbox"${o.web ? ' checked' : ''}> Allow web search</label>
    <label class="row full"><input id="optSens" type="checkbox"${o.sensitive ? ' checked' : ''}> This conversation contains sensitive information</label>
    ${o.sensitive ? `<label class="full">Authorization to send it to the agents (who, what, why)<input id="optSensAuth" type="text" value="${esc(o.sensAuth)}" placeholder="Required if the request contains salaries, rosters, credentials or similar"></label>
      <label class="full">Keep it in each agent's own history? Leave empty for no (${fullStanding() ? 'agy still takes part and keeps its own copy, by your standing choice' : 'agy cannot take part then'}). To allow it, write your authorization:<input id="optNativeAuth" type="text" value="${esc(o.nativeAuth)}" placeholder="e.g. I authorise durable storage in Claude Code and Codex history"></label>
      <div class="full sub">Agent Studio keeps sensitive conversations in memory only; they are gone when the app closes.</div>` : ''}
  </div>`;
}
function readOpts() {
  const o = S.newOpts; if (!o || !$('optsPanel')) return;
  o.mode = $('optMode').value; o.coordinator = $('optCoord').value; o.rounds = $('optRounds').value; o.acceptance = $('optAcc').value;
  AGENTS.forEach((a) => (o.modes[a] = $('optMode_' + a).value));
  o.web = $('optWeb').checked; o.sensitive = $('optSens').checked;
  o.models = readPickers('opt');
  if ($('optAck')) o.ack = $('optAck').checked;
  if ($('optSensAuth')) o.sensAuth = $('optSensAuth').value;
  if ($('optNativeAuth')) o.nativeAuth = $('optNativeAuth').value;
}
let pT = null;
function previewRoute() {
  clearTimeout(pT);
  pT = setTimeout(async () => {
    const text = ($('box') && $('box').value) || '';
    const line = () => $('routeLine');
    if (!text.trim()) { S.routeText = ''; if (line()) line().textContent = 'Auto picks the agents and the way they work together.'; return; }
    const o = S.newOpts || defaultOpts();
    try {
      const r = await post('/api/route-preview', { request: text, mode: o.mode, coordinator: o.coordinator, attachments: S.newAtts });
      const how = r.collab ? 'work together: each drafts alone, one merges the anonymous drafts, the others check' : { group: 'group chat: each agent answers', direct: 'one agent answers', handoff: 'one agent does it, another checks', review: 'independent review', discussion: 'discussion', team: 'split into workstreams' }[r.pattern] || r.pattern;
      S.routeText = `${o.mode === 'auto' ? 'Auto: ' : ''}${how} · ${r.participants.map((a) => LABEL[a]).join(', ')}${r.rounds ? ` · ${r.rounds} rounds` : ''} · about ${r.planned_calls} agent call${r.planned_calls > 1 ? 's' : ''}${r.estimate ? ' · ' + estText(r.estimate) : ''}`;
      if (line()) line().textContent = S.routeText;
    } catch (_) {}
  }, 450);
}

// ---------------------------------------------------------------- render: drawer
const TABS = [['board', 'Session board'], ['summary', 'Summary & files'], ['history', 'Agent history'], ['diag', 'Usage & diagnostics']];
function setDrawer(open, tab) {
  S.drawer = open; if (tab) S.tab = tab;
  $('drawer').hidden = !open;
  $('app').classList.toggle('with-drawer', open);
  if (open) { closeRail(); if (S.optsShown && optsFloating()) setOptsPanel(false, false); renderDrawer(); if (S.tab === 'history') loadNative(); }
  else fitOpts();
  syncOptsButtons();
  renderHeader();
}
async function loadNative() {
  if (!S.sid) return;
  try { S.native = await api(`/api/sessions/${S.sid}/native`); } catch (_) { S.native = null; }
  if (S.drawer && S.tab === 'history') renderDrawer();
}
function renderDrawer() {
  if (!S.drawer) return;
  $('tabs').innerHTML = TABS.map(([k, l]) => `<button class="tab${S.tab === k ? ' on' : ''}" role="tab" aria-selected="${S.tab === k}" data-tab="${k}" type="button">${l}</button>`).join('');
  const s = S.sess, b = $('drawerBody');
  if (!s) { b.innerHTML = '<p class="sub">Start or open a conversation to see its details.</p>'; return; }
  b.innerHTML = S.tab === 'board' ? boardTab() + workspacesSection() : S.tab === 'summary' ? summaryTab(s) : S.tab === 'history' ? historyTab() : diagTab(s);
  if (S.tab === 'history' && S.focusAgent) { const el = $('hist-' + S.focusAgent); if (el) el.scrollIntoView({ block: 'start' }); }
}
// Session board: decisions, open items, owners, who is on what now and the files that changed, read from the events.
const DECIDE_RE = /\b(approve[ds]?|approval|agreed?|go ahead|do not|don't|must|only|never|instead|wrong|correct(ion)?|not allowed|forbidden)\b|موافق|موافقة|اعتمد|ممنوع|فقط|لا ت|بدل|غلط|خطأ|تصحيح|يجب|لازم|إلغاء|تلغي/i;
const PATH_RE = /(?:[A-Za-z]:[\\/])?(?:[\w.-]+[\\/])+[\w-]+\.[A-Za-z][A-Za-z0-9]{0,5}\b/g;
function boardModel(events) {
  const latest = {}, open = new Map(), arts = new Set(), decisions = [], now = {}, files = new Map(), assigned = {}; let next = null;
  const addFile = (f, by) => { f = String(f || '').trim(); if (f && !files.has(f.toLowerCase())) files.set(f.toLowerCase(), { path: f, by }); };
  for (const e of events || []) {
    const a = e.sender, body = e.body || {};
    if (e.type === 'user.message' && body.text && (e.msg_type === 'steer' || DECIDE_RE.test(body.text))) decisions.push({ by: 'you', text: String(body.text), seq: e.seq, ts: e.ts });
    else if (e.type === 'assignment.dispatched' && e.task_id) { const m = e.meta || {}; assigned[e.task_id] = { role: m.role || '', step: m.step || '', text: String(body.text || '').trim().split(/\n/)[0].slice(0, 240) }; }
    else if (e.type === 'agent.started') { const t = assigned[e.task_id] || {}; now[a] = { state: 'thinking', tool: '', task: e.task_id, role: t.role || '', step: t.step || '', what: t.text || '', ts: e.ts }; }
    else if (e.type === 'tool.started' && now[a]) Object.assign(now[a], { state: 'tool', tool: (e.meta || {}).tool || '' });
    else if (e.type === 'tool.completed' && now[a]) Object.assign(now[a], { state: 'thinking', tool: '' });
    else if (e.type === 'output.chunk' && now[a]) Object.assign(now[a], { state: 'writing', tool: '' });
    else if (e.type === 'artifact.created') { const m = e.meta || {}; addFile(m.source_path || m.name, m.owner || a); }
    if (e.type !== 'agent.message' || !e.body) continue;
    if (now[a]) now[a] = { ...now[a], state: 'done', tool: '', ts: e.ts };
    for (const f of String(body.text || '').match(PATH_RE) || []) addFile(f, a);
    if (!e.body.peer_result) continue;
    const pr = e.body.peer_result;
    latest[a] = { status: pr.status || '', summary: pr.summary || '', seq: e.seq, ts: e.ts };
    if (pr.status === 'done' && pr.summary) decisions.push({ by: a, text: String(pr.summary), seq: e.seq, ts: e.ts });
    for (const k of [...open.keys()]) if (open.get(k).agent === a) open.delete(k);   // an agent's newest list replaces its older one
    for (const u of pr.unresolved || []) { const t = String(u).trim(); if (t && !open.has(t.toLowerCase())) open.set(t.toLowerCase(), { text: t, agent: a }); }
    for (const f of pr.artifacts || []) if (f) { arts.add(String(f)); addFile(f, a); }
    if (pr.next) next = { who: String(pr.next).toLowerCase(), by: a };
  }
  return { latest, open: [...open.values()], artifacts: [...arts], next, decisions, now, files: [...files.values()] };
}
const STATUS_CLS = { done: 'ok', partial: 'warn', blocked: 'bad', failed: 'bad' };
const NOW_TXT = { thinking: 'thinking', tool: 'using a tool', writing: 'writing', done: 'finished' };
function boardTab() {
  const m = boardModel(S.events), who = [...new Set([...Object.keys(m.now), ...Object.keys(m.latest)])];
  if (!who.length && !m.decisions.length && !m.files.length) return '<p class="sub">The board fills in as the conversation goes: decisions, what is still open, who is on what, and the files that changed.</p>';
  const nextName = m.next ? (m.next.who === 'tarek' ? 'You' : LABEL[m.next.who] || cap(m.next.who)) : '';
  const dec = m.decisions.slice().reverse();
  return `${m.next ? `<div class="board-next">${m.next.who === 'tarek' ? '' : av(m.next.who)}<div><div class="sub">Next to speak</div><b>${esc(nextName)}</b><span class="sub"> (suggested by ${esc(LABEL[m.next.by] || m.next.by)})</span></div></div>` : ''}
    <h3>Decisions (${m.decisions.length})</h3>${dec.length ? `<ul class="board-dec board-scroll">${dec.map((d) => `<li dir="auto"><span class="board-clip">${esc(d.text)}</span> <span class="sub">· ${esc(LABEL[d.by] || d.by)} ${esc(clock(d.ts))}</span></li>`).join('')}</ul>` : '<p class="sub">None yet.</p>'}
    <h3>Still open (${m.open.length})</h3>${m.open.length ? `<ul class="board-open">${m.open.map((o) => `<li dir="auto">${esc(o.text)} <span class="sub">· ${esc(LABEL[o.agent] || o.agent)}</span></li>`).join('')}</ul>` : '<p class="sub">Nothing open.</p>'}
    <h3>Who is on what</h3>${who.length ? who.map((a) => { const n = m.now[a], l = m.latest[a]; const st = n ? NOW_TXT[n.state] + (n.state === 'tool' && n.tool ? ` (${n.tool})` : '') : ''; return `<div class="board-row">${av(a)}<div class="board-txt"><div><b>${esc(LABEL[a] || a)}</b> ${st ? `<span class="badge${n.state === 'done' ? ' ok' : ''}">${esc(st)}</span>` : ''} ${l ? `<span class="badge ${STATUS_CLS[l.status] || ''}">${esc(l.status || 'no status')}</span> <span class="sub">${esc(clock(l.ts))}</span>` : ''}</div>${n && n.state !== 'done' ? `<div class="board-task" dir="auto"><span class="sub">Working on${n.role ? ` (${esc(n.role)})` : ''}:</span> <span class="board-clip">${esc(n.what || n.step || n.task || 'a task')}</span></div>` : ''}${l ? `<div dir="auto">${esc(l.summary || '(no summary)')}</div>` : ''}</div></div>`; }).join('') : '<p class="sub">Nobody yet.</p>'}
    <h3>Files that changed (${m.files.length})</h3>${m.files.length ? `<ul class="board-files">${m.files.map((f) => `<li class="mono" title="${esc(f.path)}">${esc(f.path.split(/[\\/]/).pop())} <span class="sub">· ${esc(LABEL[f.by] || f.by || '')}</span></li>`).join('')}</ul>` : '<p class="sub">None yet.</p>'}
    <p class="sub">Read from the agents' own reports and messages (self-reported, not verified).</p>`;
}
// Session panel: the board beside the conversation, independent of Options and Details; shown or hidden by choice (saved).
const NARROW = window.matchMedia('(max-width: 1023px)');
function setPanel(show, remember = true) {
  S.panelShown = show;
  $('app').classList.toggle('with-panel', show);
  $('sessPanel').hidden = !show;
  $('btnPanel').setAttribute('aria-pressed', String(show));
  if (remember && !NARROW.matches) pref('panelHidden', show ? '0' : '1');   // the drawer on narrow screens does not overwrite the saved choice
  if (show && NARROW.matches) closeRail();
  renderPanel();
  fitOpts();
}
function renderPanel() {
  const b = $('panelBody'); if (!b || !S.panelShown) return;
  const html = S.sess ? boardTab() + workspacesSection() : '<p class="sub">Open a conversation to see its board.</p>';
  if (b.contains(document.activeElement) && document.activeElement.tagName === 'INPUT') return;   // never redraw under Tarek's cursor
  if (b.dataset.html !== html) { b.dataset.html = html; b.innerHTML = html; }   // only redraw when something changed
}
// 07-Nov: each agent's own git branch (when the conversation targets a repository) and Tarek's explicit merge into main.
let wsAt = 0, wsBusy = false;
async function loadWorkspaces(force) {
  if (!S.sid || wsBusy || (!force && Date.now() - wsAt < 3000)) return;
  wsAt = Date.now(); wsBusy = true;
  const sid = S.sid;
  try { const w = await api(`/api/sessions/${sid}/workspaces`); if (sid === S.sid) { S.ws = { ...w, sid }; if (S.drawer && S.tab === 'board') renderDrawer(); renderPanel(); } } catch (_) { /* keep the last view */ }
  finally { wsBusy = false; }
}
function workspacesSection() {
  const w = S.ws;
  if (!w || w.sid !== S.sid) { loadWorkspaces(true); return '<h3>Agent workspaces</h3><p class="sub">Loading…</p>'; }
  const evs = (S.events || []).filter((e) => /^workspace\.(merged|conflict)$/.test(e.type));
  const lastFor = (a) => evs.filter((e) => (e.meta || {}).agent === a).pop();
  const repoRow = `<div class="row" style="gap:var(--sp-2);margin:var(--sp-2) 0"><input id="wsRepo" class="mono" style="flex:1;min-width:0" placeholder="C:/path/to/a/git/repository" value="${esc((S.sess && S.sess.settings && S.sess.settings.repo) || '')}" aria-label="Repository folder"><button class="btn small" data-wsrepo="1" type="button">Use this repository</button></div>`;
  if (!w.repo) return `<h3>Agent workspaces</h3><p class="sub">No git repository for this conversation: the agents work in their own folders. Give a repository and each agent gets its own branch on its next work task.</p>${repoRow}`;
  const rows = (w.agents || []).map((x) => { const le = lastFor(x.agent), lm = le ? le.meta || {} : null;
    return `<div class="board-row">${av(x.agent)}<div class="board-txt"><div><b>${esc(LABEL[x.agent] || x.agent)}</b> <span class="mono">${esc(x.branch)}</span> <span class="badge">${x.ahead} commit${x.ahead === 1 ? '' : 's'} ahead of ${esc(x.base)}</span>${x.uncommitted ? ` <span class="badge warn">${x.uncommitted} uncommitted</span>` : ''}</div>
      ${x.stat ? `<pre class="mono board-stat">${esc(x.stat)}</pre>` : '<p class="sub">No committed changes yet.</p>'}
      ${lm ? (lm.merged ? `<p class="sub">Merged into ${esc(lm.base)} (${esc(lm.head || '')}); backup branch <span class="mono">${esc(lm.backup)}</span>.</p>` : `<p class="sub" style="color:var(--bad-ink)">Conflict, nothing changed on ${esc(lm.base)} (backup <span class="mono">${esc(lm.backup)}</span>): ${esc((lm.conflicts || []).join(', ') || 'see the message')}. Resolve it yourself, then merge again.</p>`) : ''}
      <button class="btn small" data-wsmerge="${esc(x.agent)}" type="button"${(x.ahead || x.uncommitted) && !w.merge_blocked ? '' : ' disabled'}>Merge into ${esc(x.base)}</button></div></div>`; }).join('');
  const block = w.merge_blocked ? `<p class="sub" role="alert" style="color:var(--bad-ink)"><b>Merging is stopped.</b> ${esc(w.merge_blocked)}. Check the repository yourself, then <button class="btn small" data-wsunblock="1" type="button">Allow merging again</button></p>` : '';
  return `<h3>Agent workspaces</h3><p class="sub mono" title="${esc(w.repo)}">${esc(w.repo)}</p>${block}${rows || '<p class="sub">No agent has had a work task yet: each gets its own branch on its first one.</p>'}
    <p class="sub">Merging makes a backup branch of ${esc((w.agents[0] || {}).base || 'main')} first, never forces, never pushes and never deletes a branch. A conflict is shown, not resolved.</p>`;
}
function summaryTab(s) {
  const r = s.routing || {}, o = s.outcome || {};
  const arts = s.artifacts || [];
  return `<h3>Your request</h3>${plain((s.original_brief && s.original_brief.request) || '(not kept: ephemeral conversation)')}
    ${s.brief && s.brief.acceptance ? `<h3>What a good answer must include</h3>${plain(s.brief.acceptance)}` : ''}
    <h3>How it ran</h3><ul>${(r.reasons || []).map((x) => `<li>${esc(x)}</li>`).join('')}</ul>
    <h3>Files</h3>${arts.length ? `<div class="files">${arts.map(fileChip).join('')}</div><button class="btn small" data-openfolder="${esc(arts[0].id)}" type="button">Open the files folder</button>` : '<p class="sub">No files.</p>'}
    <h3>Transcript</h3><p><a href="${withToken(`/api/sessions/${s.id}/export?format=md`)}" download>Download the transcript (Markdown)</a></p>
    ${(o.objections_raised || []).length ? `<h3>Objections raised during the discussion</h3><ul>${o.objections_raised.map((x) => `<li dir="auto">${esc(x)}</li>`).join('')}</ul><p class="sub">Which were accepted is stated in the final answer.</p>` : ''}
    <h3>Where this conversation is kept</h3><p>${s.retention === 'persist' ? 'Saved in Agent Studio on this computer.' : 'Ephemeral: kept in memory only, gone when the app closes.'} Each agent's own copy: see Agent history.</p>
    <p><button class="btn small stop" data-act="delete" type="button">Delete this conversation from Agent Studio</button></p>`;
}
const CMD_LABEL = { open: 'Continue it in a terminal', copy: 'Open a copy (the original stays unchanged)', desktop: 'Open it in the Claude Desktop app (documented in claude --help; not tested on this computer)',
  list: 'See it in the list of conversations' };
function historyTab() {
  const n = S.native;
  if (!n) return '<p class="sub">Loading…</p>';
  const legend = `<div class="legend"><div><b>Saved in Agent Studio</b>: this conversation as you see it here. ${S.sess.retention === 'persist' ? 'On.' : 'Off (ephemeral).'}</div>
    <div><b>Saved in the agent's own history</b>: each agent's real conversation, in its own app. ${esc(cap(n.native_history))}.</div>
    <div><b>Transcript export</b>: a Markdown copy, in Summary & files.</div><div class="sub" style="margin-top:4px">${esc(n.retention_note)}</div></div>`;
  const order = S.focusAgent ? [S.focusAgent, ...AGENTS.filter((a) => a !== S.focusAgent)] : AGENTS;
  const cards = order.filter((a) => n.agents[a]).map((a) => {
    const th = n.agents[a];
    return `<section class="hist" id="hist-${a}"><div class="hist-h">${av(a)}<b>${LABEL[a]}</b><span class="sub">${th.length} conversation${th.length > 1 ? 's' : ''}</span></div>
      ${th.map((t) => `<div class="thread"><div><span class="badge ${t.saved_natively ? 'ok' : 'warn'}">${t.saved_natively ? 'Saved in ' + LABEL[a] + "'s history" : 'Not found'}</span> <span class="sub">${esc(t.kind)} · ${t.calls} call${t.calls > 1 ? 's' : ''} · last used ${esc(when(t.last_used))}</span></div>
        <div class="sub" style="margin-top:4px">${esc(t.where)}</div>
        <div class="mono" style="margin:4px 0">${esc(t.native_id)}</div>
        ${Object.entries(t.commands).map(([k, c]) => `<div class="sub">${esc(CMD_LABEL[k] || k)}</div><div class="cmd"><code>${esc(c)}</code><button class="btn small" data-copy="${esc(c)}" type="button">Copy</button></div>`).join('')}
        <div style="display:flex;gap:6px;flex-wrap:wrap;margin:6px 0"><button class="btn small primary" data-open-native="${a}|${esc(t.native_id)}|open" type="button"${t.saved_natively ? '' : ' disabled'}>Open in ${LABEL[a]}</button>
        ${a === 'claude' ? `<button class="btn small" data-open-native="${a}|${esc(t.native_id)}|copy" type="button"${t.saved_natively ? '' : ' disabled'} title="Opens a copy, so Agent Studio's conversation stays unchanged">Open a copy</button>` : ''}</div>
        <div class="sub">${esc(t.continuation)}. Opening it gives you ${LABEL[a]}'s normal interactive permissions, not Agent Studio's read-only mode.</div></div>`).join('')}</section>`;
  }).join('');
  return legend + (cards || `<p class="sub">No agent conversations are recorded for this conversation${String(n.native_history).startsWith('off') ? ' (agent history is off for this sensitive conversation)' : ''}.</p>`);
}
function diagTab(s) {
  const tasks = s.tasks || [];
  const usage = (s.outcome || {}).usage || {};
  const rows = AGENTS.filter((a) => tasks.some((t) => t.agent === a)).map((a) => {
    const ts = tasks.filter((t) => t.agent === a);
    const time = ts.reduce((n, t) => n + (t.ended && t.started ? t.ended - t.started : 0), 0);
    const u = usage[a] || {};
    return `<tr><td>${LABEL[a]}</td><td>${ts.length}</td><td>${dur(time)}</td><td>${u.tokens ? u.tokens.toLocaleString() : '–'}</td><td>${u.cost_reported ? '$' + Number(u.cost_usd).toFixed(2) : 'not reported'}</td></tr>`;
  }).join('');
  const reports = S.events.filter((e) => e.type === 'agent.message' && e.body && e.body.peer_result && Object.keys(e.body.peer_result).length);
  return `<h3>Usage and timing</h3><table class="plain"><tr><th>Agent</th><th>Calls</th><th>Time</th><th>Tokens</th><th>Cost</th></tr>${rows}</table>
    <p class="sub">As each agent reported it. Codex and agy report tokens but no cost.</p>
    <h3>Calls</h3><table class="plain"><tr><th>Agent</th><th>Step</th><th>Status</th><th>Time</th></tr>${tasks.map((t) => `<tr><td>${LABEL[t.agent]}</td><td>${esc(t.step_key)}<div class="mono sub">${esc(t.id)}</div></td><td>${esc(TASK_WORD[t.status] || t.status)}<div class="sub">${esc(t.enforcement || '')}</div></td><td>${t.started && t.ended ? dur(t.ended - t.started) : ''}</td></tr>`).join('')}</table>
    <h3>Raw record</h3><p><a href="${withToken(`/api/sessions/${s.id}/export?format=json`)}" download>Download every event (JSON)</a> <span class="sub">${S.events.length} events</span></p>
    <h3>Pause</h3><p><button class="btn small" data-act="${s.status === 'paused' ? 'resume' : 'pause'}" type="button"${(s.live && s.live.busy) || s.status === 'paused' ? '' : ' disabled'}>${s.status === 'paused' ? 'Resume' : 'Pause new calls'}</button> <span class="sub">Holds new agent calls; calls already running finish.</span></p>
    <h3>Agents' own reports</h3>${reports.map((e) => `<details class="more"><summary>${LABEL[e.sender]} · ${esc(phase((taskOf(e.task_id) || {}).step_key) || 'reply')}</summary><pre class="mono" style="white-space:pre-wrap">${esc(JSON.stringify(e.body.peer_result, null, 1))}</pre></details>`).join('') || '<p class="sub">None.</p>'}`;
}

// ---------------------------------------------------------------- actions
async function startSession() {
  const text = $('box').value.trim();
  if (!text) { $('box').focus(); return; }
  readOpts();
  const o = S.newOpts || defaultOpts();
  const settings = { modes: o.modes, web: !!o.web, agent_models: o.models };
  if (o.rounds) settings.max_rounds = Number(o.rounds);
  const body = { request: text, mode: o.mode, coordinator: o.coordinator, attachments: S.newAtts, settings, acceptance: o.acceptance || '',
    sensitive: !!o.sensitive, sensitive_authorization: o.sensitive ? o.sensAuth : '', native_history_authorization: o.sensitive ? o.nativeAuth : '', unenforced_ack: !!o.ack,
    spoken: !!S.spokenNext };
  S.spokenNext = false;
  const btn = document.querySelector('[data-act=start]'); if (btn) btn.disabled = true;
  try {
    const r = await post('/api/sessions', body);
    S.draft = ''; S.newAtts = []; S.routeText = ''; S.opts = false;
    await loadSessions();
    openSession(r.id);
  } catch (e) {
    toast(e.message, true); if (btn) btn.disabled = false;
    const row = $('optAckRow');
    if (row && /acknowledgement/.test(e.message)) {   // show the box the message talks about
      row.scrollIntoView({ block: 'center', behavior: 'smooth' });
      row.classList.remove('flash'); void row.offsetWidth; row.classList.add('flash');
    }
  }
}
async function sendMessage() {
  const text = $('box').value.trim();
  if (!text && !S.msgAtts.length) return;
  if (S.hold) {   // hold mode: saved as a note, no agent is called
    if (!text) { toast('Files go with a real message: press Answer now to send them.', true); return; }
    try {
      await post(`/api/sessions/${S.sid}/messages`, { text, kind: 'note', target: 'all', spoken: !!S.spokenNext });
      S.spokenNext = false; S.lastNote = text; S.draft = ''; S.nearBottom = true;
      renderComposer(); scheduleRefresh(); setTimeout(scrollBottom, 60);
    } catch (e) { toast(e.message, true); }
    return;
  }
  try {
    await post(`/api/sessions/${S.sid}/messages`, { text, target: S.target, kind: /[?؟]\s*$/.test(text) ? 'question' : 'message', attachments: S.msgAtts, spoken: !!S.spokenNext });
    S.spokenNext = false;
    S.draft = ''; S.msgAtts = []; S.nearBottom = true;
    renderComposer(); scheduleRefresh();
    setTimeout(scrollBottom, 60);
  } catch (e) { toast(e.message, true); }
}
// Release the hold: the typed text (or a short go-ahead in Tarek's language) goes out with every note above it.
async function releaseHold() {
  S.hold = false;
  const box = $('box');
  if (box && !box.value.trim() && !S.msgAtts.length) {
    box.value = dirOf(S.lastNote || '') === 'rtl' ? 'تمام كده، ردوا دلوقتي.' : "That's all, go ahead and answer.";
  }
  if (VM.on) S.spokenNext = true;
  await sendMessage();
  renderComposer();
}
function pickFiles() {
  const inp = document.createElement('input'); inp.type = 'file'; inp.multiple = true;
  inp.onchange = async () => {
    for (const f of inp.files) {
      const fd = new FormData(); fd.append('file', f);
      try { const r = await api('/api/uploads', { method: 'POST', body: fd }); (S.sid ? S.msgAtts : S.newAtts).push(r); } catch (e) { toast(e.message, true); }
    }
    renderComposer(); if (!S.sid) previewRoute();
  };
  inp.click();
}
async function sendSteer() {   // Tarek redirects the running mandate; the server checks it is still running
  const text = $('box').value.trim();
  if (!text) { toast('Write the new direction first, then press Steer.', true); return; }
  try {
    await post(`/api/sessions/${S.sid}/steer`, { text, target: S.target === 'coordinator' ? 'all' : S.target });
    S.draft = ''; S.nearBottom = true; renderComposer(); scheduleRefresh(); setTimeout(scrollBottom, 60);
  } catch (e) { toast(e.message, true); }
}
async function control(action) { try { await post(`/api/sessions/${S.sid}/control`, { action }); scheduleRefresh(); } catch (e) { toast(e.message, true); } }
function modal(title, body, foot = '') { $('modalTitle').textContent = title; $('modalBody').innerHTML = body; $('modalFoot').innerHTML = foot; $('modalBg').classList.add('open'); }
function closeModal() { $('modalBg').classList.remove('open'); }
// A file named in an agent's reply: the newest Agent Studio copy with that name (files are imported from the agent's
// own folder when its call ends), shown in the preview.
function openAgentFile(name) {
  const arts = ((S.sess && S.sess.artifacts) || []).filter((a) => a.name.toLowerCase() === String(name || '').toLowerCase());
  if (!arts.length) { toast(`${name} is not among this conversation's files yet (Details lists them).`, true); return; }
  arts.sort((a, b) => (b.version || 0) - (a.version || 0) || (b.created || 0) - (a.created || 0));
  return previewFile(arts[0].id);
}
async function previewFile(id) {
  try {
    const r = await api(`/api/artifacts/${id}/preview`);
    const name = (((S.sess && S.sess.artifacts) || []).find((a) => a.id === id) || {}).name || '';
    modal(name || 'Preview', r.kind === 'text' ? (/\.md$/i.test(name) ? rich(r.text) : plain(r.text)) : `<p class="sub">${esc(r.note)}</p>`,
      `<a class="btn" href="${withToken(`/api/artifacts/${id}/download`)}" download>Download</a>`);
  } catch (e) { toast(e.message, true); }
}
async function openSettings() {
  let st = {};
  try { st = await api('/api/settings'); } catch (_) {}
  await loadModels();
  const a = (S.health && S.health.agents) || {};
  let vs = null; try { vs = await api('/api/voice/status'); } catch (_) {}
  const voicesHtml = vs ? `<h4 style="margin:0 0 6px">Voices</h4>
    <p class="sub">${vs.worker ? 'The local speech worker is running (VoiceStudio voices on this computer).' : 'The speech worker is not running: start lg-tv/ai-gateway/speech/start_worker.cmd.'} Press ▶ to hear a voice; "New take" designs that voice again.</p>
    <label class="row" style="margin:6px 0 4px"><input id="setTashkeel" type="checkbox"${st.voice_egyptian_tashkeel !== false ? ' checked' : ''}> Egyptian pronunciation: Gemini adds Egyptian diacritics to what Claude and Codex say before it is spoken</label>
    <p class="sub" style="margin-top:0">The spoken text goes to Google Gemini (your key from the TV assistant); the words never change, and sensitive conversations are never sent.</p>
    <label style="display:block;margin:10px 0 4px">Who speaks the replies <select id="setEngine"><option value="gemini"${vs.engine !== 'local' ? ' selected' : ''}>Gemini voices (Google, more natural Egyptian)</option><option value="local"${vs.engine === 'local' ? ' selected' : ''}>VoiceStudio voices (on this computer)</option></select></label>
    <div class="voices">${AGENTS.map((a) => `<div class="vrow"><b>${LABEL[a]}</b><label class="vopt">Gemini voice <select id="setGv_${a}">${(vs.gemini_voices || []).map((g) => `<option value="${g.id}"${(vs.gemini_names || {})[a] === g.id ? ' selected' : ''}>${esc(g.id + ': ' + g.label)}</option>`).join('')}</select>
      <button class="btn small" data-gvoice-play="${a}" type="button" aria-label="Play ${LABEL[a]}'s Gemini voice">▶</button></label></div>`).join('')}</div>
    <p class="sub" style="margin-top:4px">Each Gemini line is checked on this computer against what the agent wrote; if the words changed, that line is spoken by the VoiceStudio voice below. Sensitive conversations always use VoiceStudio. agy writes only in voice conversations.</p>
    <label class="row" style="margin:6px 0 4px"><input id="setFastVoice" type="checkbox"${st.voice_fast_replies !== false ? ' checked' : ''}> Faster replies when talking: Claude on Sonnet and Codex on gpt-6-luna, low effort</label>
    <label class="row" style="margin:6px 0 4px"><input id="setFastChat" type="checkbox"${st.chat_fast_replies !== false ? ' checked' : ''}> Faster replies in group chat: agy on low effort (measured 05-Nov: 120-161 s per reply at High); work tasks keep their own effort</label>
    <p class="sub" style="margin-top:0">Only for spoken turns; a conversation's own model choice still wins. Typed messages keep your normal models.</p>
    <div class="voices">${AGENTS.map((a) => `<div class="vrow"><b>${LABEL[a]}</b>${(vs.candidates[a] || []).map((c) => `<label class="vopt"><input type="radio" name="voice_${a}" value="${c.id}"${vs.chosen[a] === c.id ? ' checked' : ''}> ${esc(c.label)}
      <button class="btn small" data-voice-play="${a}|${c.id}" type="button" aria-label="Play ${esc(c.label)}">▶</button><button class="btn small" data-voice-redo="${a}|${c.id}" type="button">New take</button></label>`).join('')}</div>`).join('')}</div>` : '';
  modal('Settings', `${voicesHtml}<h4 style="margin:16px 0 6px">Agents on this computer</h4><table class="plain"><tr><th>Agent</th><th>Version</th><th>Status</th><th></th></tr>
    ${AGENTS.map((x) => `<tr><td>${LABEL[x]}</td><td class="mono">${esc((a[x] && a[x].version) || '')}</td><td>${a[x] && a[x].cli_found ? 'installed' : 'not found'}</td><td><button class="btn small" data-check="${x}" type="button" title="Makes one small real call">Test</button></td></tr>`).join('')}</table>
    <p class="sub">Test makes one small real call to the agent (a few seconds; Claude reports a small cost).</p>
    <h4 style="margin:16px 0 6px">Model and reasoning effort</h4>
    <div class="options" style="background:none;border:0;padding:0">${modelPickers('set', st.agent_models || {}, (a, k, c) => `Default: ${c['default_' + k] || "the agent's own default"}`)}</div>
    <p class="sub">Applies to the next call in every conversation, unless a conversation chose its own under Options. Lower effort answers faster; higher effort thinks longer.</p>
    <h4 style="margin:16px 0 6px">Access</h4>
    <label class="row" style="margin:0 0 4px"><input id="setFullStanding" type="checkbox"${st.full_access_standing !== false ? ' checked' : ''}> Full access and web search for every agent, with Excel, Word, PowerPoint and PDF files, without asking each time</label>
    <p class="sub" style="margin-top:0">Your choice, 02-Nov. Untick to go back to read only by default, a confirmation for full access, and no office files for agents with full access or web search. A conversation can still pick other access under Options.</p>
    <h4 style="margin:16px 0 6px">Sensitive data</h4>
    <label class="row" style="margin:0 0 4px"><input id="setSensCheck" type="checkbox"${st.sensitive_check ? ' checked' : ''}> Check attached files and messages for sensitive data before they go to an agent</label>
    <p class="sub" style="margin-top:0">Off (your choice, 02-Nov): files and data go to the agents without this check, under your standing authorization. On: a conversation needs its own written authorization. Either way, conversations whose input looks sensitive are spoken by VoiceStudio, never Gemini.</p>
    <h4 style="margin:16px 0 6px">Defaults</h4><div class="options" style="background:none;border:0;padding:0">
    <label>Rounds limit<input id="setRounds" type="number" min="1" max="8" value="${esc(st.max_rounds ?? 3)}"></label>
    <label>Time limit per call (seconds)<input id="setTimeout" type="number" min="60" max="3600" value="${esc(st.timeout_s ?? 600)}"></label>
    <label>Ask me before starting more than … calls<input id="setConfirm" type="number" min="1" max="80" value="${esc(st.confirm_calls ?? 8)}"></label>
    <label class="full">Folders whose files may be attached by path (one per line)<textarea id="setRoots" rows="3" style="border:1px solid var(--line);border-radius:6px;padding:6px">${esc((st.approved_roots || []).join('\n'))}</textarea></label></div>
    <p class="sub">Agent Studio listens only on this computer (127.0.0.1). Data folder: <span class="mono">${esc((S.health && S.health.data) || '')}</span></p>`,
    `<button class="btn primary" data-act="save-settings" type="button">Save</button>`);
}
async function saveSettings() {
  try {
    await api('/api/settings', { method: 'PUT', body: JSON.stringify({ ...(($('setFullStanding') && $('setFullStanding').checked !== (S.appSt ? S.appSt.full_access_standing !== false : true))
        ? ($('setFullStanding').checked ? { modes: { claude: 'full', codex: 'full', agy: 'full' }, web: true } : { modes: { claude: 'read', codex: 'read', agy: 'read' }, web: false })
        : {}),
      full_access_standing: $('setFullStanding') ? $('setFullStanding').checked : undefined, sensitive_check: $('setSensCheck') ? $('setSensCheck').checked : undefined, voice_fast_replies: $('setFastVoice') ? $('setFastVoice').checked : undefined, chat_fast_replies: $('setFastChat') ? $('setFastChat').checked : undefined, voice_engine: $('setEngine') ? $('setEngine').value : undefined, voice_gemini_names: $('setGv_claude') ? Object.fromEntries(AGENTS.map((a) => [a, $('setGv_' + a).value])) : undefined, voice_egyptian_tashkeel: $('setTashkeel') ? $('setTashkeel').checked : undefined, agent_models: readPickers('set'), voices: Object.fromEntries(AGENTS.map((a) => [a, (document.querySelector(`input[name=voice_${a}]:checked`) || {}).value]).filter(([, v]) => v)), max_rounds: Number($('setRounds').value), timeout_s: Number($('setTimeout').value), confirm_calls: Number($('setConfirm').value), approved_roots: $('setRoots').value.split('\n').map((x) => x.trim()).filter(Boolean) }) });
    try { S.appSt = await api('/api/settings'); S.newOpts = null; } catch (_) {}
    closeModal(); toast('Settings saved');
  } catch (e) { toast(e.message, true); }
}
async function testAgent(a, btn) {
  btn.disabled = true; btn.textContent = 'Testing…';
  try { const r = await post(`/api/agents/${a}/check`); btn.textContent = r.connected ? 'Connected' : 'Failed'; if (!r.connected) toast(`${LABEL[a]}: ${r.error || r.transport}`, true); }
  catch (e) { btn.textContent = 'Failed'; toast(e.message, true); }
}
function closeRail() { $('app').classList.remove('rail-open'); }
// Copy a reply as its original text (Markdown kept), so it pastes cleanly into Word, email or another agent.
const REPLY_TEXT = new Map();   // task id -> reply text, filled as replies are drawn
function copyText(text, done) {
  if (!text) { toast('Nothing to copy', true); return; }
  const fallback = () => {
    const ta = document.createElement('textarea');
    ta.value = text; ta.setAttribute('readonly', ''); ta.style.cssText = 'position:fixed;top:-1000px;opacity:0';
    document.body.appendChild(ta); ta.select();
    let ok = false; try { ok = document.execCommand('copy'); } catch (_) {}
    ta.remove(); ok ? toast(done) : toast('Could not copy', true);
  };
  if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(text).then(() => toast(done), fallback);
  else fallback();
}
function keepDraft() { if ($('box')) S.draft = $('box').value; }

// ---------------------------------------------------------------- events
document.addEventListener('click', async (ev) => {
  const t = ev.target.closest('button, a');
  if (t && t.matches('a[data-agentfile]')) { ev.preventDefault(); return openAgentFile(t.getAttribute('data-agentfile')); }
  if (!t || t.closest('.rich')) return;     // inside rendered agent text only ordinary link navigation happens
  const d = t.dataset;
  if (d.mention) return pickMention(d.mention);
  if (d.sessMenu) { S.menuFor = S.menuFor === d.sessMenu ? null : d.sessMenu; renderRail(); return; }
  if (d.sessAct) {
    const sid = d.for, s = S.sessions.find((x) => x.id === sid) || {};
    S.menuFor = null;
    if (d.sessAct === 'pin') { try { await api(`/api/sessions/${sid}`, { method: 'PATCH', body: JSON.stringify({ pinned: !s.pinned }) }); loadSessions(); } catch (e) { toast(e.message, true); } return; }
    if (d.sessAct === 'rename') return renameSession(sid);
    if (d.sessAct === 'delete') return deleteSessions([sid]);
  }
  if (S.selecting && d.sid) { S.selected.has(d.sid) ? S.selected.delete(d.sid) : S.selected.add(d.sid); renderRail(); return; }
  if (d.gvoicePlay) {
    const a = d.gvoicePlay; t.disabled = true;
    try {
      const r = await fetch('/api/voice/gemini_sample', { method: 'POST', headers: { 'X-Studio-Token': TOKEN, 'Content-Type': 'application/json' }, body: JSON.stringify({ agent: a, name: $('setGv_' + a).value }) });
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
      VM.stopPlayback(); const au = new Audio(URL.createObjectURL(await r.blob())); VM.preview = au; au.play();
    } catch (e) { toast('Voice: ' + e.message, true); }
    t.disabled = false; return;
  }
  if (d.voicePlay || d.voiceRedo) {
    const [a, cid] = (d.voicePlay || d.voiceRedo).split('|');
    t.disabled = true;
    try {
      if (d.voiceRedo) await post(`/api/voice/redo/${a}/${cid}`);
      const r = await fetch(`/api/voice/preview/${a}/${cid}`, { headers: { 'X-Studio-Token': TOKEN } });
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
      VM.stopPlayback(); const au = new Audio(URL.createObjectURL(await r.blob())); VM.preview = au; au.play();
    } catch (e) { toast('Voice: ' + e.message, true); }
    t.disabled = false; return;
  }
  if (d.sid) return openSession(d.sid);
  if (d.example) { S.draft = d.example; renderComposer(); previewRoute(); $('box').focus(); return; }
  if (d.target) { keepDraft(); S.target = d.target; renderComposer(); $('box').focus(); return; }
  if (d.expand) { const it = model().items.find((item) => item.task === d.expand); const open = S.expanded.has(d.expand) || (it && S.liveRendered.has(it.task) && !S.expanded.has('closed:' + d.expand)); if (open) { S.expanded.delete(d.expand); S.expanded.add('closed:' + d.expand); } else { S.expanded.delete('closed:' + d.expand); S.expanded.add(d.expand); } renderConv(); return; }
  if (d.unatt != null) { keepDraft(); (S.sid ? S.msgAtts : S.newAtts).splice(Number(d.unatt), 1); renderComposer(); return; }
  if (d.tab) { S.tab = d.tab; renderDrawer(); if (d.tab === 'history') loadNative(); return; }
  if (d.agent) { S.focusAgent = d.agent; setDrawer(true, 'history'); return; }
  if (d.preview) return previewFile(d.preview);
  if (d.copy) { copyText(d.copy, 'Copied'); return; }
  if (d.copyreply) { copyText(REPLY_TEXT.get(d.copyreply) || '', 'Reply copied'); return; }
  if (d.stopReply || d.retryReply) {
    t.disabled = true;
    try { await post(`/api/sessions/${S.sid}/tasks/${d.stopReply || d.retryReply}/${d.stopReply ? 'stop' : 'retry-reply'}`, {}); }
    catch (e) { toast(e.message, true); t.disabled = false; }
    return;
  }
  if (d.wsrepo) {
    try { await api(`/api/sessions/${S.sid}/settings`, { method: 'PATCH', body: JSON.stringify({ repo: (t.parentElement.querySelector('input') || {}).value || '' }) }); S.sess = await api(`/api/sessions/${S.sid}`); await loadWorkspaces(true); toast('Repository set: each agent gets its own branch on its next work task'); }
    catch (e) { toast(e.message, true); }
    return;
  }
  if (d.wsunblock) {
    if (!confirm('Have you checked the repository and main is in a clean state? Merging will be allowed again.')) return;
    try { await post(`/api/sessions/${S.sid}/workspaces/unblock`); await loadWorkspaces(true); } catch (e) { toast(e.message, true); }
    return;
  }
  if (d.wsmerge) {
    if (!confirm(`Merge ${LABEL[d.wsmerge] || d.wsmerge}'s branch into main? A backup branch of main is made first; nothing is pushed.`)) return;
    t.disabled = true;
    try { const r = await post(`/api/sessions/${S.sid}/workspaces/${d.wsmerge}/merge`); toast(r.merged ? `Merged (backup ${r.backup})` : r.blocked ? `Merge abort FAILED: ${r.base} may be half merged. Merging is stopped until you check it.` : `Conflict in ${r.conflicts.length} file(s): nothing changed on ${r.base}`, !r.merged); await loadWorkspaces(true); }
    catch (e) { toast(e.message, true); t.disabled = false; }
    return;
  }
  if (d.retry) {
    t.disabled = true;
    try { const r = await post(`/api/sessions/${S.sid}/tasks/${d.retry}/retry`, { agent: d.retryAgent || null }); toast(`${LABEL[r.agent] || r.agent} is running it again`); }
    catch (e) { toast(e.message, true); t.disabled = false; }
    return;
  }
  if (d.check) return testAgent(d.check, t);
  if (d.openfolder) { try { await post(`/api/artifacts/${d.openfolder}/open-folder`); } catch (e) { toast(e.message, true); } return; }
  if (d.openNative) {
    const [a, id, variant] = d.openNative.split('|');
    try { const r = await post(`/api/sessions/${S.sid}/native/open`, { agent: a, native_id: id, variant }); toast(`Opened in a new window: ${r.command}`); }
    catch (e) { toast(e.message, true); }
    return;
  }
  switch (d.act) {
    case 'start': return startSession();
    case 'send': return sendMessage();
    case 'attach': keepDraft(); return pickFiles();
    case 'voice': return VM.on ? VM.stop() : VM.start();
    case 'opts': return toggleOpts();
    case 'hold': return S.hold ? releaseHold() : (keepDraft(), S.hold = true, renderComposer(), $('box') && $('box').focus());
    case 'newconv': return newConversation();
    case 'applySessOpts': return applySessOpts();
    case 'stop': return control('cancel');
    case 'stopmandate': return control('stop_mandate');
    case 'steer': return sendSteer();
    case 'finish': return control('synthesize');
    case 'pause': return control('pause');
    case 'resume': return control('resume');
    case 'confirm': return control('confirm');
    case 'details': return setDrawer(!S.drawer);
    case 'copy-final': { const f = model().final; copyText(stripContract((f && f.body && f.body.text) || ''), 'Final answer copied'); return; }
    case 'save-settings': return saveSettings();
    case 'delete':
      modal('Delete this conversation?', "<p>It is removed from Agent Studio. Files already saved stay in the files folder, and each agent's own copy stays in that agent's history.</p>",
        '<button class="btn" data-act="close-modal" type="button">Keep it</button><button class="btn stop" data-act="delete-yes" type="button">Delete</button>');
      return;
    case 'delete-many-yes': return confirmDeleteMany();
    case 'rename-yes': {
      const title = ($('renameBox') || {}).value || '';
      try { await api(`/api/sessions/${d.for}`, { method: 'PATCH', body: JSON.stringify({ title }) }); closeModal(); await loadSessions(); if (S.sid === d.for && S.sess) { S.sess.title = title; renderHeader(); } }
      catch (e) { toast(e.message, true); }
      return;
    }
    case 'delete-yes':
      try { await api(`/api/sessions/${S.sid}`, { method: 'DELETE' }); closeModal(); newConversation(); loadSessions(); } catch (e) { toast(e.message, true); }
      return;
    case 'close-modal': return closeModal();
    default:
  }
});
document.addEventListener('input', (ev) => {
  const el = ev.target;
  if (el.id === 'box') {
    el.style.height = 'auto'; el.style.height = Math.min(el.scrollHeight, 220) + 'px';
    el.setAttribute('dir', dirOf(el.value) === 'rtl' ? 'rtl' : 'auto');
    updateMentionPop();
    if ($('msgHint')) $('msgHint').textContent = composerHint();
    if (!S.sid) previewRoute();
  }
  if (el.id === 'search') { S.q = el.value; clearTimeout(S._qT); S._qT = setTimeout(loadSessions, 250); }
});
document.addEventListener('change', (ev) => {
  if (ev.target.closest && ev.target.closest('#sessOptsForm')) { readSessDraft(); if (/^soMode_/.test(ev.target.id)) renderOptsPanel(true); return; }
  if (ev.target.closest && ev.target.closest('#optsPanel')) { readOpts(); keepDraft(); if (['optSens', 'optMode_codex', 'optMode_claude', 'optMode_agy'].includes(ev.target.id)) renderOptsPanel(true); previewRoute(); }
});
document.addEventListener('keydown', (ev) => {
  if (ev.target.id === 'box' && MP.open) {
    if (ev.key === 'ArrowDown' || ev.key === 'ArrowUp') { ev.preventDefault(); MP.idx = (MP.idx + (ev.key === 'ArrowDown' ? 1 : MP.items.length - 1)) % MP.items.length; updateMentionPop(); return; }
    if (ev.key === 'Enter' || ev.key === 'Tab') { ev.preventDefault(); pickMention(MP.items[MP.idx][0]); return; }
    if (ev.key === 'Escape') { ev.preventDefault(); MP.open = false; $('mentionPop').hidden = true; return; }
  }
  if (ev.target.id === 'box' && ev.key === 'Enter' && !ev.shiftKey && !ev.isComposing) { ev.preventDefault(); S.sid ? sendMessage() : startSession(); }
  if (ev.key === 'Escape') { if ($('modalBg').classList.contains('open')) closeModal(); else if (S.drawer) setDrawer(false); else if (S.optsShown && optsFloating()) setOptsPanel(false, false); else if (S.panelShown && NARROW.matches) setPanel(false, false); else closeRail(); }
});
$('btnNew').onclick = newConversation;
$('railSort').onchange = (e) => { S.sort = e.target.value; pref('sort', S.sort); renderRail(); };
$('btnSelect').onclick = () => { S.selecting = !S.selecting; S.selected = new Set(); S.menuFor = null; renderRail(); };
$('btnSelAll').onclick = () => { S.selected = S.selected.size === S.sessions.length ? new Set() : new Set(S.sessions.map((s) => s.id)); renderRail(); };
$('btnSelDelete').onclick = () => { if (S.selected.size) deleteSessions([...S.selected]); };
$('btnRailHide').onclick = () => { closeRail(); setRailHidden(true); };
document.addEventListener('change', (ev) => { const id = ev.target.dataset && ev.target.dataset.checkSid; if (id) { ev.target.checked ? S.selected.add(id) : S.selected.delete(id); renderRail(); } });
document.addEventListener('click', (ev) => {   // a click anywhere else closes a conversation's menu
  if (S.menuFor && !ev.target.closest('.sess-menu') && !ev.target.closest('.sess-more')) { S.menuFor = null; renderRail(); }
});
if (pref('railHidden') === '1') setRailHidden(true);
$('btnSettings').onclick = openSettings;
$('btnHam').onclick = () => {
  if ($('app').classList.contains('rail-hidden')) { setRailHidden(false); return; }   // hidden by Tarek: bring it back
  if (S.drawer) setDrawer(false); $('app').classList.toggle('rail-open');
};
$('drawerClose').onclick = () => setDrawer(false);
$('scrim').onclick = () => { closeRail(); if (S.drawer && window.matchMedia('(max-width: 1179px)').matches) setDrawer(false); if (S.optsShown && optsFloating()) setOptsPanel(false, false); if (S.panelShown && NARROW.matches) setPanel(false, false); };
$('btnOpts').onclick = toggleOpts;
$('btnPanel').onclick = () => setPanel(!S.panelShown);
$('btnPanelHide').onclick = () => setPanel(false);
setPanel(!NARROW.matches && pref('panelHidden') !== '1', false);
NARROW.addEventListener('change', () => setPanel(!NARROW.matches && pref('panelHidden') !== '1', false));
$('btnOptsHide').onclick = () => setOptsPanel(false);
WIDE.addEventListener('change', () => setOptsPanel(WIDE.matches && pref('optsHidden') !== '1', false));
setOptsPanel(WIDE.matches && pref('optsHidden') !== '1', false);
let fitQueued = false;
window.addEventListener('resize', () => { if (!fitQueued) { fitQueued = true; requestAnimationFrame(() => { fitQueued = false; fitOpts(); }); } });
$('modalClose').onclick = closeModal;
$('modalBg').onclick = (e) => { if (e.target === $('modalBg')) closeModal(); };
$('jump').onclick = () => { S.nearBottom = true; scrollBottom(); };
$('conv').addEventListener('scroll', () => {
  const c = $('conv'); const near = c.scrollHeight - c.scrollTop - c.clientHeight < 80;
  S.nearBottom = near; $('jump').hidden = near || !S.sid;
});
window.matchMedia('(max-width: 1023px)').addEventListener('change', (m) => { if (m.matches) closeRail(); });

// ---------------------------------------------------------------- voice mode
// Hands-free: listens all the time while on; a phrase ends after ~0.9 s of silence; the recording (16 kHz WAV) goes to
// the LOCAL speech worker; the text is sent as a normal message (mentions work by voice too). Replies are spoken in
// each agent's own voice in arrival order. Speaking while an agent talks stops it (barge-in).
const VM = { hold: new Set(), on: false, state: 'off', fromSeq: 0, queue: [], playing: null, preview: null, level: 0, ctx: null, stream: null, node: null,
  buf: [], pre: [], hearing: false, loud: 0, quiet: 0, floor: 0.01, speaker: '' };
const VOICE_WORDS = () => ({ listening: 'Listening… just talk', hearing: 'Hearing you…', thinking: 'Turning your words into text…',
  speaking: `${LABEL[VM.speaker] || ''} is speaking (talk to interrupt)` });
function voiceBar() {
  if (!VM.on) return '';
  return `<div class="voicebar" id="voiceBar"><span class="vdot ${VM.state}"></span><span id="voiceState">${esc(VOICE_WORDS()[VM.state] || '')}</span><span class="vlevel"><i id="voiceLevel" style="width:${Math.min(100, Math.round(VM.level * 400))}%"></i></span></div>`;
}
function voiceRefresh() {
  if ($('voiceState')) $('voiceState').textContent = VOICE_WORDS()[VM.state] || '';
  const dot = document.querySelector('#voiceBar .vdot'); if (dot) dot.className = 'vdot ' + VM.state;
  if ($('voiceLevel')) $('voiceLevel').style.width = Math.min(100, Math.round(VM.level * 400)) + '%';
}
VM.start = async function () {
  try {
    VM.stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
  } catch (e) { toast('Microphone not available: ' + e.message, true); return; }
  VM.ctx = new AudioContext();
  const src = VM.ctx.createMediaStreamSource(VM.stream);
  VM.node = VM.ctx.createScriptProcessor(2048, 1, 1);
  VM.node.onaudioprocess = (ev) => VM.onAudio(ev.inputBuffer.getChannelData(0));
  src.connect(VM.node); VM.node.connect(VM.ctx.destination);
  VM.on = true; VM.state = 'listening'; VM.fromSeq = S.lastSeq; VM.queue = []; VM.hold.clear();
  renderComposer();
};
VM.stop = function () {
  VM.on = false; VM.state = 'off'; VM.stopPlayback(); VM.queue = []; VM.hold.clear();
  try { VM.node && VM.node.disconnect(); } catch (_) {}
  try { VM.ctx && VM.ctx.close(); } catch (_) {}
  if (VM.stream) VM.stream.getTracks().forEach((t) => t.stop());
  VM.stream = VM.ctx = VM.node = null; VM.hearing = false; VM.buf = []; VM.pre = [];
  renderComposer();
};
VM.onAudio = function (data) {
  let sum = 0; for (let i = 0; i < data.length; i++) sum += data[i] * data[i];
  const rms = Math.sqrt(sum / data.length);
  VM.level = rms; voiceRefresh();
  const chunk = new Float32Array(data);
  if (!VM.hearing) { VM.pre.push(chunk); if (VM.pre.length > 6) VM.pre.shift(); VM.floor = 0.95 * VM.floor + 0.05 * Math.min(rms, 0.05); }
  if (VM.state === 'thinking') return;
  const speaking = !!VM.playing;
  const thr = Math.max(0.018, VM.floor * 3) * (speaking ? 2.5 : 1);      // louder needed to interrupt a speaking agent
  const step = data.length / VM.ctx.sampleRate;
  if (rms > thr) { VM.loud += step; VM.quiet = 0; } else { VM.quiet += step; if (!VM.hearing) VM.loud = 0; }
  if (!VM.hearing && VM.loud > 0.18) {
    VM.hearing = true; VM.buf = VM.pre.slice(); VM.pre = []; VM.state = 'hearing';
    if (speaking) { VM.stopPlayback(); VM.queue = []; VM.hold.clear(); }                      // barge-in: Tarek talks, the agent stops
  }
  if (VM.hearing) {
    VM.buf.push(chunk);
    const dur = VM.buf.length * step;
    if ((VM.quiet > 0.9 && dur > 0.6) || dur > 30) { const b = VM.buf; VM.buf = []; VM.hearing = false; VM.loud = 0; VM.finish(b); }
  }
};
VM.finish = async function (chunks) {
  VM.state = 'thinking'; voiceRefresh();
  try {
    const wav = encodeWav16k(chunks, VM.ctx.sampleRate);
    const fd = new FormData(); fd.append('file', new Blob([wav], { type: 'audio/wav' }), 'speech.wav');
    const r = await api('/api/voice/listen', { method: 'POST', body: fd });
    const text = (r.text || '').trim();
    if (text && r.reason !== 'silence') {
      S.spokenNext = true;
      if ($('box')) $('box').value = text;
      if (S.sid) await sendMessage(); else await startSession();
    }
  } catch (e) { toast('Voice: ' + e.message, true); }
  if (VM.on) { VM.state = VM.playing ? 'speaking' : 'listening'; voiceRefresh(); }
};
// A reply is spoken sentence by sentence: a short first piece is ready fast and the rest are prepared while it plays.
// In voice mode the reply's text appears when its voice starts (VM.hold), so seeing and hearing go together.
function speechChunks(text) {
  const parts = String(text || '').replace(/```[\s\S]*?```/g, ' ').split(/(?<=[.!?؟\n])\s+/).map((s) => s.trim()).filter(Boolean);
  const out = []; let cur = '';
  for (const p of parts) {
    const limit = out.length ? 260 : 120;
    if (cur && (cur + ' ' + p).length > limit) { out.push(cur); cur = p; } else cur = cur ? cur + ' ' + p : p;
  }
  if (cur) out.push(cur);
  return out;
}
VM.enqueue = function (agent, text, taskId) {
  const parts = speechChunks(text);
  if (!parts.length) return;
  parts.forEach((t, i) => VM.queue.push({ agent, text: t, taskId, first: i === 0, wav: null }));
  if (taskId) { VM.hold.add(taskId); scheduleRender(); setTimeout(() => VM.reveal(taskId), 15000); }   // never hidden for long
  VM.prefetch(); VM.next();
};
VM.reveal = function (taskId) { if (VM.hold.delete(taskId)) scheduleRender(); };
VM.prefetch = function () {
  VM.queue.filter((q) => !q.wav).slice(0, 3).forEach((q) => {
    q.wav = fetch('/api/voice/speak', { method: 'POST', headers: { 'X-Studio-Token': TOKEN, 'Content-Type': 'application/json' }, body: JSON.stringify({ agent: q.agent, text: q.text, task_id: q.taskId }) })
      .then((r) => (r.ok ? r.blob() : null)).catch(() => null);
  });
};
VM.next = async function () {
  if (VM.playing || !VM.queue.length || !VM.on) return;
  const q = VM.queue.shift(); VM.prefetch();
  VM.playing = 'loading';
  const blob = await q.wav;
  if (!blob || !VM.on || VM.playing !== 'loading') { if (q.first) VM.reveal(q.taskId); if (VM.playing === 'loading') VM.playing = null; VM.next(); return; }
  const au = new Audio(URL.createObjectURL(blob));
  VM.playing = au; VM.speaker = q.agent; VM.state = 'speaking'; voiceRefresh();
  if (q.first) VM.reveal(q.taskId);      // the text appears as the voice starts
  const done = () => { if (VM.playing === au) { VM.playing = null; VM.speaker = ''; if (VM.on && VM.state === 'speaking') { VM.state = 'listening'; voiceRefresh(); } VM.next(); } };
  au.onended = done; au.onerror = done;
  au.play().catch(done);
};
VM.stopPlayback = function () {
  if (VM.playing && VM.playing !== 'loading') { try { VM.playing.pause(); } catch (_) {} }
  VM.playing = null; VM.speaker = '';
  if (VM.preview) { try { VM.preview.pause(); } catch (_) {} VM.preview = null; }
};
function encodeWav16k(chunks, rate) {
  let n = 0; chunks.forEach((c) => (n += c.length));
  const all = new Float32Array(n); let o = 0; chunks.forEach((c) => { all.set(c, o); o += c.length; });
  const ratio = rate / 16000, len = Math.floor(n / ratio), pcm = new Int16Array(len);
  for (let i = 0; i < len; i++) {
    const a = Math.floor(i * ratio), b = Math.min(n, Math.floor((i + 1) * ratio)); let s = 0;
    for (let j = a; j < b; j++) s += all[j];
    const v = Math.max(-1, Math.min(1, s / Math.max(1, b - a))); pcm[i] = v < 0 ? v * 0x8000 : v * 0x7fff;
  }
  const buf = new ArrayBuffer(44 + pcm.length * 2), dv = new DataView(buf);
  const w = (p, s) => { for (let i = 0; i < s.length; i++) dv.setUint8(p + i, s.charCodeAt(i)); };
  w(0, 'RIFF'); dv.setUint32(4, 36 + pcm.length * 2, true); w(8, 'WAVE'); w(12, 'fmt '); dv.setUint32(16, 16, true);
  dv.setUint16(20, 1, true); dv.setUint16(22, 1, true); dv.setUint32(24, 16000, true); dv.setUint32(28, 32000, true);
  dv.setUint16(32, 2, true); dv.setUint16(34, 16, true); w(36, 'data'); dv.setUint32(40, pcm.length * 2, true);
  new Int16Array(buf, 44).set(pcm);
  return buf;
}

function renderAll() { renderRail(); renderHeader(); renderConv(); renderComposer(); renderDrawer(); renderOptsPanel(); renderPanel(); tickElapsed(); }
(async function init() {
  renderAll();
  await Promise.all([loadSessions(), loadHealth()]);
  const sid = location.hash.slice(1);
  if (sid && S.sessions.some((s) => s.id === sid)) openSession(sid, false);
  setInterval(() => { if (!S.sid || !(S.sess && S.sess.live && S.sess.live.busy)) loadSessions(); }, 15000);
})();
