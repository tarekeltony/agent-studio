// Agent Studio v2 (Arabic, RTL): the same service and the same features as the classic page (app.js), laid out as
// rail + home + conversation + workspace (files, team proposals, timeline, board, details). Every agent bubble is one
// real agent call; nothing here is sample data.
import { marked } from '/static/vendor/marked.esm.js';
import DOMPurify from '/static/vendor/purify.es.mjs';

const TOKEN = document.querySelector('meta[name=studio-token]').content;
const FIXTURE = document.querySelector('meta[name=studio-fixture]').content === '1';
const AGENTS = ['claude', 'codex', 'agy'];
const LABEL = { claude: 'Claude', codex: 'Codex', agy: 'agy', you: 'إنت', all: 'الكل', router: 'Agent Studio' };
const INI = { claude: 'C', codex: 'X', agy: 'A', you: 'ط' };
const ACTIVE = ['created', 'running', 'paused', 'awaiting_confirmation'];
const SESSION_WORD = {
  created: ['بيبدأ', 'run'], running: ['شغالة', 'run'], paused: ['متوقفة مؤقتًا', 'warn'], awaiting_confirmation: ['مستنياك', 'warn'],
  verified: ['خلصت · اتراجعت', 'ok'], checked_with_gaps: ['خلصت · اتراجع جزء منها', 'warn'], completed_unverified: ['خلصت · من غير مراجعة', 'mute'],
  partial: ['خلصت بنواقص', 'warn'], blocked: ['متوقفة', 'bad'], failed: ['فشلت', 'bad'], cancelled: ['اتوقفت', 'mute'], interrupted: ['اتقطعت', 'warn'],
};
const TASK_WORD = { queued: 'مستني', running: 'شغال', completed: 'خلص', partial: 'خلص جزء', blocked: 'متوقف', failed: 'فشل', timeout: 'خلص وقته', cancelled: 'اتوقف', interrupted: 'النتيجة مش معروفة' };
const S = { sessions: [], q: '', sid: null, sess: null, events: [], lastSeq: 0, es: null, view: 'home', wsTab: 'files', focusAgent: null,
  expanded: new Set(), liveRendered: new Set(), target: 'all', newAtts: [], msgAtts: [], health: null, nearBottom: true, native: null,
  routeText: '', scrolledFinal: new Set(), draft: '', newOpts: null, replyTo: null, pop: false, newPop: false };
const $ = (id) => document.getElementById(id);

// ---------------------------------------------------------------- helpers
function esc(s) { return String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])); }
function clock(ts) { return ts ? new Date(ts * 1000).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' }) : ''; }
function when(ts) {
  const d = new Date(ts * 1000), now = new Date();
  return d.toDateString() === now.toDateString() ? clock(ts) : d.toLocaleDateString('ar-EG', { day: 'numeric', month: 'short' });
}
function dur(s) { if (s == null) return ''; s = Math.max(0, Math.round(s)); return s < 60 ? `${s} ث` : `${Math.floor(s / 60)} د ${s % 60} ث`; }
const SLOW_AFTER = 20;
function approx(s) { return s < 90 ? `${Math.round(s)} ثانية` : `${Math.round(s / 60)} دقيقة`; }
function estText(e) {
  if (!e) return '';
  if (!e.median_s) return `لسه مفيش تقدير للوقت (${e.runs || 0} من ${e.min_runs || 5} مرات خلصت من النوع ده)`;
  return `غالبًا حوالي ${approx(e.median_s)}، وأغلبها في حدود ${approx(e.p80_s)} (من ${e.runs} مرة قبل كده)`;
}
function since(started, cls = '') { return started ? `<span class="elapsed ${cls}" data-since="${started}"></span>` : ''; }
function tickElapsed() {
  const now = Date.now() / 1000;
  document.querySelectorAll('[data-since]').forEach((el) => {
    const s = Math.max(0, now - Number(el.dataset.since)); const slow = s >= SLOW_AFTER;
    el.textContent = el.classList.contains('short') ? dur(s) : (slow ? `لسه شغال، ${dur(s)}` : dur(s));
    el.classList.toggle('slow', slow);
  });
}
setInterval(tickElapsed, 1000);
function toast(msg, err) { const t = $('toast'); t.textContent = msg; t.className = 'toast show' + (err ? ' err' : ''); clearTimeout(t._h); t._h = setTimeout(() => (t.className = 'toast'), 4200); }
function withToken(url) { return url + (url.includes('?') ? '&' : '?') + 'token=' + encodeURIComponent(TOKEN); }
async function api(path, opts = {}) {
  const json = opts.body && !(opts.body instanceof FormData);
  const r = await fetch(path, { ...opts, headers: { 'X-Studio-Token': TOKEN, ...(json ? { 'Content-Type': 'application/json' } : {}), ...(opts.headers || {}) } });
  if (!r.ok) {
    let m = r.statusText, code = '';
    try { const j = await r.json(); code = j.error || ''; m = (typeof j.detail === 'string' ? j.detail : '') || j.error || m; } catch (_) {}
    const e = new Error(m); e.code = code; throw e;
  }
  return (r.headers.get('content-type') || '').includes('json') ? r.json() : r.text();
}
const post = (p, b) => api(p, { method: 'POST', body: JSON.stringify(b || {}) });
function stripContract(t) { return String(t || '').replace(/```peer-result[\s\S]*?```/g, '').trim(); }
function pref(k, v) { try { if (v === undefined) return localStorage.getItem('as2.' + k); if (v === null) localStorage.removeItem('as2.' + k); else localStorage.setItem('as2.' + k, v); } catch (_) {} return null; }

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
      a.setAttribute('href', '#'); a.setAttribute('data-agentfile', name); a.title = 'افتح ' + name;
      return;
    }
    a.target = '_blank'; a.rel = 'noopener noreferrer';
  });
  div.setAttribute('dir', dirOf(div.textContent));
  return div.outerHTML;
}
const MENTION_RX = /@(claude|codex|agy|antigravity|كلود|كلاود|كودكس|كوديكس)/gi;
const MENTION_AGENT = { claude: 'claude', codex: 'codex', agy: 'agy', antigravity: 'agy', 'كلود': 'claude', 'كلاود': 'claude', 'كودكس': 'codex', 'كوديكس': 'codex' };
const MENTION_PICK = [['claude', 'Claude', 'كلود'], ['codex', 'Codex', 'كودكس'], ['agy', 'agy', 'agy']];
function mentionsIn(t) { const out = []; for (const m of String(t || '').matchAll(MENTION_RX)) { const a = MENTION_AGENT[m[1].toLowerCase()]; if (a && !out.includes(a)) out.push(a); } return out; }
function markMentions(html) { return html.replace(MENTION_RX, (s) => `<span class="mention">${s}</span>`); }
function plain(t) { return `<div class="rich" dir="${dirOf(t)}" style="white-space:pre-wrap">${markMentions(esc(t))}</div>`; }
function targetNames(t) { return String(t || '').split(',').map((a) => LABEL[a] || a).join('، '); }
function av(a) { return `<span class="av ${esc(a)}" aria-hidden="true">${INI[a] || '?'}</span>`; }
function ext(n) { const m = /\.([a-z0-9]+)$/i.exec(n || ''); return m ? m[1].toUpperCase() : 'ملف'; }

// ---------------------------------------------------------------- data
async function loadSessions() {
  const before = new Map((S.sessions || []).map((x) => [x.id, x.status]));
  try { S.sessions = await api('/api/sessions' + (S.q ? `?q=${encodeURIComponent(S.q)}` : '')); } catch (e) { return; }
  if (S.seenList) for (const x of S.sessions) { const was = before.get(x.id); if (was && was !== x.status) statusNotice(x, was); }
  S.seenList = true;
  loadInbox();
  renderHomeLists(); renderRailState();
}
async function loadHealth() {
  try { S.health = await api('/api/health'); } catch (_) {}
  try { S.appSt = await api('/api/settings'); } catch (_) {}
  try { S.limits = await api('/api/agents/limits'); } catch (_) {}
  renderHomeLists();
  if (!S.models) loadModels().then(() => { if (S.sess) scheduleRender(); });
}
function fullStanding() { return !S.appSt || S.appSt.full_access_standing !== false; }
function draftKey() { return 'draft.' + (S.view === 'session' && S.sid ? S.sid : 'new'); }
function saveDraft() { const b = $('box'); if (!b) return; S.draft = b.value; pref(draftKey(), S.draft || null); const n = $('draftNote'); if (n) n.textContent = S.draft ? 'المسودة محفوظة' : ''; }
function keepDraft() { if ($('box')) S.draft = $('box').value; }
async function openSession(sid, push = true) {
  if (S.es) { S.es.close(); S.es = null; }
  Object.assign(S, { sid, sess: null, events: [], lastSeq: 0, native: null, target: 'all', msgAtts: [], focusAgent: null, hold: false, lastNote: '', soDraft: null, replyTo: null, pop: false });
  S.draft = pref('draft.' + sid) || '';
  if (push) history.replaceState(null, '', '#' + sid);
  setView('session');
  if (VM.on) VM.queue = []; VM.hold.clear();
  try {
    S.sess = await api(`/api/sessions/${sid}`);
    S.events = await api(`/api/sessions/${sid}/events`);
  } catch (e) { toast('مقدرتش أفتح المحادثة دي: ' + e.message, true); return; }
  S.lastSeq = S.events.length ? S.events[S.events.length - 1].seq : 0;
  if (VM.on) { VM.fromSeq = S.lastSeq; VM.queue = []; VM.hold.clear(); }
  S.nearBottom = !S.sess.outcome;
  renderAll();
  if (S.sess.outcome && S.sess.outcome.final_task && !isGroup(S.sess)) { S.scrolledFinal.delete(sid); scrollToFinal(); } else scrollBottom();
  connect();
  if (S.wsTab === 'details') loadNative();
}
function newConversation() {
  if (S.es) { S.es.close(); S.es = null; }
  if (S.view === 'session') saveDraft();   // keep this conversation's draft under its own key before leaving
  S.view = 'home';
  Object.assign(S, { sid: null, sess: null, events: [], lastSeq: 0, native: null, newAtts: [], focusAgent: null, replyTo: null, pop: false });
  S.draft = pref('draft.new') || '';
  history.replaceState(null, '', '#');
  setView('home');
  renderAll();
  setTimeout(() => { const b = $('box'); if (b) { b.focus(); b.scrollIntoView({ block: 'center' }); } }, 30);
}
function connect() {
  if (!S.sid) return;
  const es = new EventSource(withToken(`/api/sessions/${S.sid}/stream?after=${S.lastSeq}`));
  S.es = es;
  es.addEventListener('studio', (m) => {
    const e = JSON.parse(m.data);
    if (e.seq <= S.lastSeq) return;
    S.lastSeq = e.seq; S.events.push(e);
    if (VM.on && e.type === 'agent.message' && e.sender !== 'agy' && ['response', 'decision'].includes(e.msg_type || 'response') && e.seq > VM.fromSeq && e.body && e.body.text) VM.enqueue(e.sender, e.body.text, e.task_id);
    if (e.type !== 'output.chunk') scheduleRefresh();
    scheduleRender();
  });
}
let rT = null, fT = null;
function scheduleRender() { if (rT) return; rT = requestAnimationFrame(() => { rT = null; renderConv(); renderHeader(); renderWs(); tickElapsed(); }); }
function scheduleRefresh() {
  clearTimeout(fT);
  fT = setTimeout(async () => {
    if (!S.sid) return;
    const was = S.sess && S.sess.status;
    try { S.sess = await api(`/api/sessions/${S.sid}`); } catch (_) { return; }
    keepDraft();
    renderAll();
    if (S.wsTab === 'details') loadNative();
    if (was && ACTIVE.includes(was) && !ACTIVE.includes(S.sess.status)) { loadSessions(); if (S.nearBottom) scrollToFinal(); }
    else if (was !== S.sess.status) loadSessions();
  }, 250);
}
// ---------------------------------------------------------------- conversation model
function phase(step) {
  const s = String(step || '').replace(/-(after-)?consult$/, '');
  let m;
  if (/-talk\d+-/.test(s)) return 'نقاش';
  if (/-wrap-/.test(s)) return 'الخلاصة ليك';
  if (s === 'd1-proposal') return 'الجولة 1 · اقتراح';
  if ((m = s.match(/^d(\d+)-/))) return m[1] === '1' ? 'الجولة 1 · كل واحد لوحده' : `الجولة ${m[1]} · نقد وتعديل`;
  if (s === 'decision') return 'الإجابة النهائية';
  if (s.startsWith('r1-')) return 'الجولة 1 · إجابات مستقلة';
  if (s.startsWith('r2-')) return 'الجولة 2 · مقارنة';
  if (s.startsWith('synthesis') || s === 'team-integrate') return 'الإجابة النهائية';
  if (s.startsWith('verify')) return 'المراجعة';
  if (s === 'team-plan') return 'الخطة';
  if (s.startsWith('team-w')) return 'مسارات الشغل';
  if (s.startsWith('retry-merge')) return 'تحديث بعد إعادة';
  if (s.startsWith('follow')) return 'متابعة';
  return '';
}
// steps whose calls run at the same time: shown side by side
function parallelStep(step) { const s = String(step || ''); return /^d1-/.test(s) || s.startsWith('r1-') || (s.startsWith('team-w') && !/-retry-/.test(s)); }
function noteFor(e) {
  const m = e.meta || {};
  switch (e.type) {
    case 'round.completed': return ['', 'خلصت الجولة' + (m.independence === 'at risk' ? ' (استقلالها مش مضمون، شوف تحت)' : '')];
    case 'round.skipped': return ['', m.note];
    case 'discussion.converged': return ['', 'كل المشاركين ردوا واتفقوا.'];
    case 'control.cancelled': return ['bad', 'طلبت إيقاف: مفيش حاجة جديدة هتبدأ. بنتأكد إن الـ agents اللي شغالين وقفوا فعلًا، والشغل اللي خلص محفوظ.'];
    case 'control.stopped': return ['ok', `وقف: ${(m.ended || []).length ? `كل الـ ${(m.ended || []).length} عمليات اللي كانت شغالة انتهت` : 'مكانش فيه agent شغال'} (اتأكد منها البرنامج).`];
    case 'control.stop_unverified': return ['bad', `الإيقاف لسه ماتأكدش: ${(m.still_running || []).length} عملية لسه ماانتهتش. مفيش حاجة جديدة هتبدأ لحد ما تنتهي.`];
    case 'dispatch.held': return (m.reason || '').startsWith('stopping') ? ['warn', 'متعلّق: ' + m.reason + '.'] : null;
    case 'mandate.granted': return ['ok', `تكليف مستمر: الفريق هيفضل شغال لحد ما كل واحد يخلص أو يقف (لحد ${m.max_rounds} جولات شغل أو ${m.minutes} دقيقة).`];
    case 'mandate.round': return ['', `جولة شغل ${m.round} من ${m.of}: ${(m.agents || []).map((a) => LABEL[a] || a).join('، ')}.`];
    case 'mandate.stopping': return ['warn', 'بنوقف التكليف: مفيش جولة جديدة، وهيخلص أول ما المكالمات الشغالة تنتهي.'];
    case 'mandate.steered': return ['', `وجّهت ${m.target === 'all' ? 'الكل' : LABEL[m.target] || m.target}: التكليف مكمل بالاتجاه الجديد${(m.interrupted || []).length ? `، و${(m.interrupted || []).length} دور شغل هيبدأ من جديد بيه` : ''}.`];
    case 'mandate.ended': return [m.processes_ended === false ? 'bad' : '', `التكليف خلص: ${m.note}${m.processes_ended === false ? ' (كان فيه مكالمات لسه شغالة)' : ''}.`];
    case 'control.synthesis_requested': return ['', 'طلبت تخلّص دلوقتي: الجولات الباقية اتشالت والإجابة النهائية هتتكتب.'];
    case 'control.paused': return ['warn', 'متوقف مؤقتًا: مفيش مكالمات جديدة لحد ما تكمّل.'];
    case 'control.resumed': return ['', 'كمّلنا.'];
    case 'session.interrupted': return ['warn', 'البرنامج اتقفل وهي شغالة. مفيش حاجة هتتعاد لوحدها، والخطوات اللي خلصت محفوظة.'];
    case 'session.error': return ['bad', 'خطأ: ' + (m.error || '')];
    case 'limit.reached': return ['warn', m.note];
    case 'native.user_continued': return ['warn', `محادثة ${LABEL[m.agent]} الأصلية اتكملت برّه Agent Studio، فبدأنا محادثة جديدة مربوطة.`];
    case 'native.mismatch': return ['warn', `${LABEL[m.agent]} رجّع رقم محادثة مختلف، واتسجّل لوحده.`];
    case 'native.rollover': return ['', `محادثة ${LABEL[m.agent]} كبرت، فبدأنا محادثة جديدة مربوطة.`];
    case 'independence.at_risk': return ['warn', `${LABEL[m.agent]} لمس مكان فيه شغل agents تانيين في الجولة المستقلة، فاستقلالها مش مضمون.`];
    case 'consult.routed': return ['', `${LABEL[m.from]} سأل ${LABEL[e.recipient]} سؤال، والبرنامج وصّله.`];
    case 'consult.refused': return ['', 'طلب استشارة agent تاني ماتوصلش: ' + (m.reason || '')];
    case 'plan.unusable': return ['warn', m.note];
    case 'run.halted': return ['bad', m.note];
    case 'service.stopping': return ['warn', 'البرنامج كان بيتقفل، فالمكالمات الشغالة اتوقفت.'];
    case 'artifact.rejected': return ['warn', 'ملف برّه فولدر الـ agent نفسه ماتضافش.'];
    case 'brief.updated': return ['', 'الشروط اتحدثت. المكالمات الشغالة بتكمّل بتعليماتها القديمة.'];
    case 'collab.started': return ['', m.note];
    case 'settings.changed': return ['', `غيّرت: ${(m.changes || []).join('؛ ')}. هيطبّق من المكالمة الجاية.`];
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
      case 'tool.started': { const it = byTask.get(e.task_id); if (it) { it.tool = m.tool || 'أداة'; it.activity = 'tool'; } break; }
      case 'tool.completed': { const it = byTask.get(e.task_id); if (it) { it.tool = null; it.activity = 'thinking'; } break; }
      case 'agent.message': { const it = byTask.get(e.task_id); if (it) it.msg = e; break; }
      case 'retry.requested': { const it = byTask.get(e.task_id); if (it) it.retried = true; items.push({ kind: 'note', cls: '', text: m.note, seq: e.seq }); break; }
      case 'agent.unavailable': { const it = byTask.get(e.task_id); if (it && m.to) it.handedTo = m.to; items.push({ kind: 'note', cls: 'warn', text: m.note, seq: e.seq }); break; }
      case 'user.message': { const u = { kind: 'user', seq: e.seq, ts: e.ts, text: e.body && e.body.text, target: e.recipient, delivered: [], note: e.msg_type === 'note', carries: m.carries_notes || 0, replyTo: m.reply_to || null }; users.set(e.seq, u); items.push(u); break; }
      case 'user.applied': { const u = users.get(m.message_seq); if (u && !u.delivered.includes(m.agent)) u.delivered.push(m.agent); break; }
      case 'final.result': final = e; break;
      default: { const n = noteFor(e); if (n && n[1]) items.push({ kind: 'note', cls: n[0], text: n[1], seq: e.seq }); }
    }
  }
  return { items, final, plan, confirm };
}
function taskOf(id) { return ((S.sess && S.sess.tasks) || []).find((t) => t.id === id); }
function participants() { const r = (S.sess && S.sess.routing) || {}; return r.members || r.participants || []; }
function isGroup(s) { return ((s && s.routing) || {}).pattern === 'group'; }
function statusWord(s) {
  if (isGroup(s) && s.status === 'completed_unverified') return ['ردّوا', 'ok'];
  return SESSION_WORD[s.status] || [s.status, 'mute'];
}
function agentState(a) {
  const ts = ((S.sess && S.sess.tasks) || []).filter((t) => t.agent === a);
  const run = ts.filter((t) => t.status === 'running');
  if (run.length) {
    const task = run[run.length - 1], it = model().items.find((item) => item.kind === 'task' && item.task === task.id);
    const word = it && it.activity === 'tool' ? `بيستخدم أداة (${it.tool})` : it && it.activity === 'writing' ? 'بيكتب' : 'بيفكر';
    return ['working', word, task.started];
  }
  if (ts.some((t) => t.status === 'queued')) return ['working', 'مستني دوره'];
  const last = ts[ts.length - 1];
  return last ? ['', TASK_WORD[last.status] || last.status] : ['', 'جاهز'];
}
// Model and effort an agent's next call uses: the conversation's own choice, else Settings, else the agent's own default.
function agentModel(a) {
  const own = (((S.sess && S.sess.settings) || {}).agent_models || {})[a] || {};
  const app = ((S.appSt || {}).agent_models || {})[a] || {};
  const def = (S.models || {})[a] || {};
  return { model: own.model || app.model || def.own_model || '', effort: own.effort || app.effort || def.own_effort || '' };
}
function mtagText(model, effort) { return [model, effort ? effort + ' effort' : ''].filter(Boolean).join(' · '); }
function chipModel(a) {
  const m = agentModel(a), effort = m.effort ? m.effort + ' effort' : '';
  const mdl = m.model.replace(/\s*\((low|medium|high|xhigh|max)\)\s*$/i, (x, e) => (m.effort && e.toLowerCase() === m.effort ? '' : x));
  const t = [mdl, effort].filter(Boolean).join(' · ');
  return t ? `<span class="mline" dir="ltr" title="المكالمة الجاية لـ ${esc(LABEL[a])}: ${esc(mtagText(m.model, m.effort))}">${esc(t)}</span>` : '';
}
const proposals = () => (S.sess && S.sess.proposals) || [];
const pendingProposals = () => proposals().filter((p) => p.status === 'proposed');
// ---------------------------------------------------------------- views, rail
function setView(v) {
  if (S.view === 'settings' && v !== 'settings' && setDirty()) toast('عندك تغييرات مش محفوظة في الإعدادات؛ ارجع لها واحفظها.', true);
  if (S.view !== v) saveDraft();
  S.view = v;
  S.draft = pref(draftKey()) || '';
  // only one message box on the page at a time: the home one or the conversation one
  if (v === 'home') { $('composer').innerHTML = ''; } else if ($('newBox')) { $('newBox').innerHTML = ''; }
  $('vHome').hidden = v !== 'home'; $('vSession').hidden = v !== 'session'; $('vSettings').hidden = v !== 'settings';
  $('app').classList.toggle('is-home', v === 'home' || v === 'settings');
  renderRailState(); renderHeader();
  if (v === 'home') renderHome(); else if (S.sess) renderComposer();
}
function renderRailState() {
  $('goHome').classList.toggle('on', S.view === 'home');
  $('goSession').classList.toggle('on', S.view === 'session');
  $('goSettings').classList.toggle('on', S.view === 'settings');
  $('goSession').disabled = !S.sid;
  const n = Math.max((S.inbox && S.inbox.count) || 0, pendingProposals().length + (S.sess && S.sess.status === 'awaiting_confirmation' ? 1 : 0));
  $('railBadge').hidden = !n; $('railBadge').textContent = n;
}
function applyTheme(t) { document.documentElement.setAttribute('data-theme', t); }
applyTheme(pref('theme') || (window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'));
function toggleTheme() { const t = document.documentElement.getAttribute('data-theme') === 'dark' ? 'light' : 'dark'; pref('theme', t); applyTheme(t); }
function setWs(open, tab, remember = true) {
  if (tab) S.wsTab = tab;
  S.wsOpen = open;
  $('app').classList.toggle('no-ws', !open);
  $('btnWs').setAttribute('aria-pressed', String(open));
  if (remember && !NARROW.matches) pref('wsHidden', open ? '0' : '1');
  if (open && S.wsTab === 'details') loadNative();
  renderWs(true);
}
function toggleFocus() {
  const on = !document.body.classList.contains('focus');
  document.body.classList.toggle('focus', on);
  $('btnFocus').setAttribute('aria-pressed', String(on));
}
const NARROW = window.matchMedia('(max-width: 1180px)');

// ---------------------------------------------------------------- home
function greet() { const h = new Date().getHours(); return (h < 12 ? 'صباح الخير يا ' : h < 18 ? 'أهلًا يا ' : 'مساء الخير يا ') + '<mark>طارق</mark>'; }
function renderHome() {
  const h = $('vHome');
  if (!h.dataset.built) {
    h.dataset.built = '1';
    h.innerHTML = `<div class="hello" id="homeHello"></div><div class="kpis" id="homeKpis"></div>
      <section id="homeInbox" aria-label="مستنياك"></section>
      <section class="newbox" id="newBox" aria-label="محادثة جديدة"></section>
      <section id="homeSess" aria-label="محادثاتك"></section>
      <section id="homeUsage" aria-label="الاستهلاك"></section>
      <section class="conn-wrap" id="homeConn" aria-label="الـ agents على الجهاز"></section>`;
  }
  renderNewBox(); renderHomeLists();
}
function renderHomeLists() {
  if (S.view !== 'home' || !$('homeKpis')) return;
  const all = S.sessions, today = new Date().toDateString();
  const running = all.filter((s) => ['created', 'running'].includes(s.status));
  const waiting = all.filter((s) => ['awaiting_confirmation', 'paused', 'interrupted'].includes(s.status));
  const inboxN = (S.inbox && S.inbox.count) || waiting.length;
  const doneToday = all.filter((s) => !ACTIVE.includes(s.status) && new Date((s.updated || s.created) * 1000).toDateString() === today);
  $('homeHello').innerHTML = `<h2>${greet()}،<br>الفريق مستني شغلك النهارده</h2><p>Claude وCodex وagy في محادثة واحدة. ${running.length ? `${running.length} محادثة شغالة دلوقتي` : 'مفيش محادثة شغالة دلوقتي'}${waiting.length ? `، و${waiting.length} مستنياك` : ''}.</p>`;
  const IC = { running: '<path d="M5 12h3l2-6 4 12 2-6h3"/>', waiting: '<circle cx="12" cy="12" r="8"/><path d="M12 8v4l3 2"/>', today: '<path d="M5 12l4 4 10-10"/>', all: '<path d="M4 5h16v11H8l-4 4z"/>' };
  const kpi = (l, v, s, act, w) => `<button class="kpi${w ? ' w' : ''}${act === 'today' ? ' g' : ''}" type="button" data-kpi="${act}"><span class="ic" aria-hidden="true"><svg viewBox="0 0 24 24">${IC[act]}</svg></span><span class="l">${l}</span><span class="v">${v}</span><span class="s">${s}</span></button>`;
  $('homeKpis').innerHTML = kpi('شغالة دلوقتي', running.length, running[0] ? esc(running[0].title || '') : 'كله هادي', 'running')
    + kpi('مستنياك', inboxN, inboxN ? 'قرارات وتأكيدات وردود فشلت' : 'مفيش حاجة', 'waiting', inboxN > 0)
    + kpi('خلصت النهارده', doneToday.length, 'محادثات', 'today')
    + kpi('كل المحادثات', all.length, S.q ? 'نتيجة البحث' : 'على الجهاز ده', 'all');
  renderInbox(); renderSessList(); renderConnHome(); renderUsage();
}
function sortedSessions() {
  const list = S.sessions.slice();
  const by = { new: (a, b) => b.created - a.created, old: (a, b) => a.created - b.created,
    active: (a, b) => (b.updated || b.created) - (a.updated || a.created),
    name: (a, b) => (a.title || '').localeCompare(b.title || '', ['ar', 'en'], { sensitivity: 'base' }) }[S.sort] || ((a, b) => b.created - a.created);
  let out = list.sort(by);
  if (S.kpi === 'running') out = out.filter((s) => ['created', 'running'].includes(s.status));
  if (S.kpi === 'waiting') out = out.filter((s) => ['awaiting_confirmation', 'paused', 'interrupted'].includes(s.status));
  if (S.proj === '-') out = out.filter((s) => !s.project);
  else if (S.proj) out = out.filter((s) => (s.project || '') === S.proj);
  if (S.kpi === 'today') out = out.filter((s) => !ACTIVE.includes(s.status) && new Date((s.updated || s.created) * 1000).toDateString() === new Date().toDateString());
  return out;
}
S.sort = pref('sort') || 'new'; S.selecting = false; S.selected = new Set(); S.menuFor = null; S.kpi = ''; S.proj = pref('proj') || '';
function sessCard(s) {
  const [word, cls] = statusWord(s);
  const sel = S.selecting ? `<input type="checkbox" class="sess-check" data-check-sid="${esc(s.id)}"${S.selected.has(s.id) ? ' checked' : ''} aria-label="اختار ${esc(s.title || 'محادثة')}">` : '';
  const menu = S.menuFor === s.id ? `<div class="sess-menu" role="menu">
      <button type="button" role="menuitem" data-sess-act="pin" data-for="${esc(s.id)}">${s.pinned ? 'شيل التثبيت' : 'ثبّت فوق'}</button>
      <button type="button" role="menuitem" data-sess-act="rename" data-for="${esc(s.id)}">غيّر الاسم</button>
      <button type="button" role="menuitem" data-sess-act="project" data-for="${esc(s.id)}">انقل لمشروع</button>
      <button type="button" role="menuitem" data-sess-act="continue" data-for="${esc(s.id)}">كمّل في محادثة جديدة</button>
      <button type="button" role="menuitem" class="danger" data-sess-act="delete" data-for="${esc(s.id)}">امسح</button></div>` : '';
  return `<div class="scard${s.id === S.sid ? ' on' : ''}${S.selected.has(s.id) ? ' picked' : ''}">${sel}<button class="open" data-sid="${esc(s.id)}" type="button">
      <span class="m"><span class="dot ${cls}"></span>${esc(word)}${s.fixture ? ' · تجربة' : ''}${s.sensitive ? ' · حساسة' : ''}${s.project ? ` <span class="projtag" dir="auto">${esc(s.project)}</span>` : ''}</span>
      <span class="t" dir="auto">${s.pinned ? '<span class="pin" aria-label="مثبتة">&#9733;</span> ' : ''}${esc(s.title || 'محادثة')}</span>
      <span class="m">${esc(when(s.created))}${s.updated && s.updated - s.created > 60 ? ` · آخر نشاط ${esc(when(s.updated))}` : ''}</span></button>
    ${S.selecting ? '' : `<button class="more" type="button" data-sess-menu="${esc(s.id)}" aria-label="خيارات ${esc(s.title || 'المحادثة')}" aria-expanded="${S.menuFor === s.id}">&#8943;</button>`}${menu}</div>`;
}
function renderSessList() {
  const box = $('homeSess'); if (!box) return;
  const keepFocus = document.activeElement && document.activeElement.id === 'homeSearch';
  const list = sortedSessions();
  const pinned = list.filter((s) => s.pinned), rest = list.filter((s) => !s.pinned);
  let body = '';
  if (pinned.length) body += `<div class="sgroup">مثبتة</div><div class="cards">${pinned.map(sessCard).join('')}</div>`;
  if (S.sort === 'name') body += rest.length ? `${pinned.length ? '<div class="sgroup">الكل</div>' : ''}<div class="cards">${rest.map(sessCard).join('')}</div>` : '';
  else {
    const today = new Date().toDateString(), ts = (s) => (S.sort === 'active' ? (s.updated || s.created) : s.created);
    const groups = [['النهارده', rest.filter((s) => new Date(ts(s) * 1000).toDateString() === today)], ['قبل كده', rest.filter((s) => new Date(ts(s) * 1000).toDateString() !== today)]];
    if (S.sort === 'old') groups.reverse();
    for (const [g, l] of groups) if (l.length) body += `<div class="sgroup">${g}</div><div class="cards">${l.map(sessCard).join('')}</div>`;
  }
  const kpiNote = S.kpi ? `<button class="tbtn" type="button" data-kpi="">${{ running: 'الشغالة بس', waiting: 'اللي مستنياك بس', today: 'اللي خلصت النهارده بس' }[S.kpi] || ''} ✕</button>` : '';
  const projs = projects();
  const projBar = projs.length || S.proj ? `<div class="projbar" role="group" aria-label="المشاريع">${[['', 'كل المشاريع'], ...projs.map((x) => [x.name, x.name]), ['-', 'من غير مشروع']].map(([v, l]) => `<button type="button" class="tchip${S.proj === v ? ' on' : ''}" data-proj-filter="${esc(v)}" dir="auto">${esc(l)}</button>`).join('')}<button type="button" class="tbtn" data-act="newproj">+ مشروع</button></div>` : `<div class="projbar"><button type="button" class="tbtn" data-act="newproj">+ مشروع جديد</button><span class="sub">جمّع محادثاتك وشروطك الثابتة تحت مشروع</span></div>`;
  box.innerHTML = `<div class="sec-h"><h3>محادثاتك</h3>${kpiNote}
      <label class="sr" for="homeSearch">ابحث في المحادثات</label><input id="homeSearch" type="search" placeholder="ابحث في المحادثات" value="${esc(S.q)}" autocomplete="off">
      <label class="sr" for="homeSort">الترتيب</label><select id="homeSort">${[['new', 'الأحدث الأول'], ['active', 'آخر نشاط'], ['old', 'الأقدم الأول'], ['name', 'بالاسم']].map(([v, l]) => `<option value="${v}"${S.sort === v ? ' selected' : ''}>${l}</option>`).join('')}</select>
      <button class="tbtn" type="button" id="btnSelect" aria-pressed="${S.selecting}">${S.selecting ? 'إلغاء' : 'تحديد'}</button></div>
    ${S.selecting ? `<div class="selbar"><span>${S.selected.size} متحددة</span><button class="tbtn" type="button" id="btnSelAll">الكل</button><button class="tbtn stop" type="button" id="btnSelDelete"${S.selected.size ? '' : ' disabled'}>امسح</button></div>` : ''}
    ${projBar}${body || '<p class="sub">مفيش محادثات هنا.</p>'}`;
  if (keepFocus) { const i = $('homeSearch'); i.focus(); i.setSelectionRange(i.value.length, i.value.length); }
}
function renderConnHome() {
  const box = $('homeConn'); if (!box) return;
  const a = (S.health && S.health.agents) || {}, lim = S.limits || {};
  box.innerHTML = `<div class="sec-h"><h3>الـ agents على الجهاز ده</h3></div><div class="conn">${AGENTS.map((x) => {
    const m = agentModel(x); const l = lim[x];
    return `<span title="${esc((a[x] && a[x].version) || '')}"><span class="dot ${!S.health ? 'mute' : a[x] && a[x].cli_found ? (l ? 'warn' : 'ok') : 'bad'}"></span><b>${LABEL[x]}</b>
      <span class="sub" dir="ltr">${esc(mtagText(m.model, m.effort))}</span>${l ? `<span class="sub">· خلص حده لحد ${esc(new Date(l.until * 1000).toLocaleString('ar-EG', { weekday: 'short', hour: '2-digit', minute: '2-digit' }))}</span>` : ''}</span>`;
  }).join('')}</div>`;
}
function deleteSessions(ids) {
  const names = ids.map((id) => (S.sessions.find((s) => s.id === id) || {}).title || 'محادثة');
  modal(ids.length > 1 ? `تمسح ${ids.length} محادثات؟` : 'تمسح المحادثة دي؟',
    `<p>هتتشال من Agent Studio. الملفات اللي اتحفظت بتفضل في فولدر الملفات، ونسخة كل agent بتفضل في التاريخ بتاعه.</p>
     <ul class="del-list">${names.slice(0, 8).map((n) => `<li dir="auto">${esc(n)}</li>`).join('')}${names.length > 8 ? `<li>… و${names.length - 8} كمان</li>` : ''}</ul>`,
    '<button class="tbtn" data-act="close-modal" type="button">سيبها</button><button class="tbtn stop" data-act="delete-many-yes" type="button">امسح</button>');
  S.pendingDelete = ids;
}
async function confirmDeleteMany() {
  const ids = S.pendingDelete || []; S.pendingDelete = null;
  try {
    const r = await post('/api/sessions/delete', { ids });
    closeModal();
    if (r.skipped_running.length) toast(`${r.skipped_running.length} محادثة شغالة ماتمسحتش: وقّفها الأول.`, true);
    else toast(`اتمسح ${r.deleted.length}`);
    S.selected = new Set(); S.selecting = false; S.menuFor = null;
    if (r.deleted.includes(S.sid)) newConversation();
    loadSessions();
  } catch (e) { toast(e.message, true); }
}
function renameSession(sid) {
  const s = S.sessions.find((x) => x.id === sid) || (S.sess && S.sess.id === sid ? S.sess : {});
  modal('غيّر اسم المحادثة', `<label class="sr" for="renameBox">الاسم</label><input id="renameBox" type="text" dir="auto" maxlength="120" value="${esc(s.title || '')}" style="width:100%;padding:8px;border:1px solid var(--line);border-radius:8px">`,
    `<button class="tbtn" data-act="close-modal" type="button">إلغاء</button><button class="tbtn pri" data-act="rename-yes" data-for="${esc(sid)}" type="button">احفظ</button>`);
  setTimeout(() => { const b = $('renameBox'); if (b) { b.focus(); b.select(); } }, 30);
}
// ---------------------------------------------------------------- new conversation (on the home screen)
const EXAMPLES = [
  ['أعد صياغة الجملة دي بشكل رسمي أكتر: شكرًا إنكم رتبتوا الوحدات بسرعة.', 'agent واحد يرد على طول'],
  ['Claude: اقترح فكرة وقصة قصيرة.\nagy: اقترح اتجاه بصري.\nCodex: حط معايير للوضوح وإمكانية التنفيذ.\nاتناقشوا جولتين، وبعدين اديني سكريبت فيديو 30 ثانية.', 'كل واحد لوحده الأول، وبعدين نقاش'],
  ['راجع مسودة السياسة دي وطلّع الثغرات والتناقضات. اتنين يراجعوها كل واحد لوحده قبل ما يقارنوا.', 'مراجعة مستقلة'],
];
function renderNewBox() {
  const b = $('newBox'); if (!b || S.view !== 'home') return;
  if ($('box') && S.view === 'home' && b.contains($('box'))) keepDraft();
  const atts = S.newAtts;
  b.innerHTML = `<h3>اطلب من الفريق</h3>${templatesRow()}
    <div class="box"><div class="mention-pop" id="mentionPop" role="listbox" hidden></div><label class="sr" for="box">طلبك</label>
      <textarea id="box" rows="3" dir="${dirOf(S.draft) === 'rtl' ? 'rtl' : 'auto'}" placeholder="اطلب أي حاجة من Claude وCodex وagy. Enter للإرسال، وShift+Enter لسطر جديد.">${esc(S.draft)}</textarea>
      <button class="btn primary go" data-act="start" type="button">ابدأ</button></div>
    ${atts.length ? `<div class="atts">${atts.map((a, i) => `<span class="att">${esc(a.name)}<button type="button" data-unatt="${i}" aria-label="شيل ${esc(a.name)}">×</button></span>`).join('')}</div>` : ''}
    <div class="crow"><button class="tbtn talk${VM.on ? ' on' : ''}" data-act="voice" type="button">${VM.on ? 'وقّف الكلام' : 'اتكلم'}</button>
      <button class="tbtn" data-act="attach" type="button">إرفاق</button>
      <button class="tbtn" data-act="newopts" type="button" aria-expanded="${!!S.newPop}">خيارات</button>
      <button class="tbtn" data-act="savetpl" type="button" title="احفظ الطلب ده وخياراته كقالب ترجع له">احفظ كقالب</button>
      <span class="draftnote" id="draftNote">${S.draft ? 'المسودة محفوظة' : ''}</span><span class="sp"></span></div>
    ${voiceBar()}
    <div class="hint"><span class="route" id="routeLine">${esc(S.routeText || 'Auto بيختار الـ agents وطريقة شغلهم مع بعض.')}</span></div>
    <div class="pop" id="newPop"${S.newPop ? '' : ' hidden'}></div>
    <div class="examples">${EXAMPLES.map(([t, s]) => `<button type="button" data-example="${esc(t)}"><span dir="auto" style="white-space:pre-line">${esc(t)}</span><small>${esc(s)}</small></button>`).join('')}</div>`;
  if (S.newPop) renderNewPop(true);
}
function renderNewPop(force) {
  const p = $('newPop'); if (!p || !S.newPop) return;
  if (!force && $('optsPanel')) return;
  if ($('optsPanel')) readOpts();
  p.innerHTML = `<h4>خيارات المحادثة الجديدة</h4>${optionsHtml()}`;
  if (!S.models && !S.modelsAsked) { S.modelsAsked = true; loadModels().then(() => renderNewPop(true)); }
}
function defaultOpts() { return { mode: 'auto', coordinator: 'auto', rounds: '', modes: Object.assign({ claude: 'full', codex: 'full', agy: 'full' }, (S.appSt && S.appSt.modes) || {}), web: S.appSt ? !!S.appSt.web : true, sensitive: false, sensAuth: '', nativeAuth: '', ack: false, acceptance: '',
  models: { claude: { model: '', effort: '' }, codex: { model: '', effort: '' }, agy: { model: '', effort: '' } } }; }
const ACCESS_OPTS = [['read', 'قراءة بس (مضمونة)'], ['work', 'يعمل ملفات في فولدره بس'], ['full', 'صلاحية كاملة (مش مضمونة)']];
const ACCESS_WORD = { read: 'قراءة بس (مضمونة)', work: 'فولدره بس', full: 'صلاحية كاملة (مش مضمونة)' };
const HOW_WORD = { group: 'دردشة جماعية: كل واحد يرد', direct: 'agent واحد يرد', handoff: 'واحد يعمل وواحد يراجع', review: 'مراجعة مستقلة', discussion: 'نقاش', team: 'تقسيم لمسارات شغل', auto: 'Auto' };
function selHtml(id, val, opts) { return `<select id="${id}">${opts.map(([v, l]) => `<option value="${esc(v)}"${v === val ? ' selected' : ''}>${esc(l)}</option>`).join('')}</select>`; }
function modelPickers(prefix, values, defaultLabel) {
  const cat = S.models || {};
  return AGENTS.map((a) => {
    const c = cat[a] || {}, v = values[a] || {};
    const list = c.models || [];
    const known = !v.model || list.some((m) => m.id === v.model);
    const mo = [['', defaultLabel(a, 'model', c)], ...(known ? [] : [[v.model, v.model]]), ...list.map((m) => [m.id, m.label])];
    const eo = [['', defaultLabel(a, 'effort', c)], ...(c.efforts || ['low', 'medium', 'high', 'xhigh', 'max']).map((e) => [e, e])];
    return `<label class="mp">موديل ${LABEL[a]}${c.loading ? ' <span class="sub">(بيحمّل القايمة…)</span>' : ''}${selHtml(prefix + 'Model_' + a, v.model || '', mo)}</label>
      <label class="mp">effort ${LABEL[a]}${selHtml(prefix + 'Effort_' + a, v.effort || '', eo)}</label>`;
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
  return `<div class="options" id="optsPanel">
    <label>طريقة شغلهم مع بعض${selHtml('optMode', o.mode, [['auto', 'Auto (المقترح)'], ['group', 'دردشة جماعية: كل واحد يرد'], ['direct', 'agent واحد يرد'], ['discussion', 'نقاش'], ['review', 'مراجعة مستقلة'], ['team', 'تقسيم لمسارات شغل']])}</label>
    <label>مين يكتب الإجابة النهائية${selHtml('optCoord', o.coordinator, [['auto', 'Auto'], ['claude', 'Claude'], ['codex', 'Codex'], ['agy', 'agy']])}</label>
    <label>أقصى عدد جولات<input id="optRounds" type="number" min="1" max="6" placeholder="من طلبك، وإلا 2" value="${esc(o.rounds)}"></label>
    <label>المشروع${selHtml('optProject', o.project || '', [['', 'من غير مشروع'], ...projects().map((x) => [x.name, x.name])])}</label>
    <label>أقصى عدد مكالمات للمحادثة<input id="optCap" type="number" min="1" max="80" placeholder="${esc((S.appSt && S.appSt.max_calls_hard) || 40)}" value="${esc(o.cap || '')}"></label>
    <label class="full">الإجابة الكويسة لازم يكون فيها (اختياري)<input id="optAcc" type="text" dir="auto" value="${esc(o.acceptance)}" placeholder="الـ agent اللي بيراجع الإجابة النهائية بيستخدم ده"></label>
    ${AGENTS.map((a) => `<label>${LABEL[a]} يقدر${selHtml('optMode_' + a, o.modes[a], ACCESS_OPTS)}</label>`).join('')}
    ${unenforced.length ? `<label class="row full warnline ack" id="optAckRow"><input id="optAck" type="checkbox"${o.ack ? ' checked' : ''}> فاهم إن ${esc(unenforced.map(([a, m]) => LABEL[a] + ' ' + ACCESS_WORD[m]).join('، '))} مالوش حد كتابة مضمون في المحادثة دي.</label>` : ''}
    <div class="full sub">الموديل والـ effort للمحادثة دي (سيبها "زي الإعدادات" عشان تمشي على الإعدادات):</div>
    ${modelPickers('opt', o.models, () => 'زي الإعدادات')}
    <label class="row"><input id="optWeb" type="checkbox"${o.web ? ' checked' : ''}> مسموح بالبحث على النت</label>
    <label class="row full"><input id="optSens" type="checkbox"${o.sensitive ? ' checked' : ''}> المحادثة دي فيها معلومات حساسة</label>
    ${o.sensitive ? `<label class="full">تصريحك بإرسالها للـ agents (مين، إيه، وليه)<input id="optSensAuth" type="text" dir="auto" value="${esc(o.sensAuth)}" placeholder="مطلوب لو الطلب فيه مرتبات أو كشوف موظفين أو بيانات دخول"></label>
      <label class="full">تتحفظ في تاريخ كل agent؟ سيبها فاضية يبقى لأ (${fullStanding() ? 'agy برضه هيشارك ويحتفظ بنسخته، بقرارك الدائم' : 'agy مش هيقدر يشارك ساعتها'}). عشان تسمح، اكتب تصريحك:<input id="optNativeAuth" type="text" dir="auto" value="${esc(o.nativeAuth)}"></label>
      <div class="full sub">Agent Studio بيحتفظ بالمحادثات الحساسة في الذاكرة بس، وبتروح لما البرنامج يتقفل.</div>` : ''}
  </div>`;
}
function readOpts() {
  const o = S.newOpts; if (!o || !$('optsPanel')) return;
  o.mode = $('optMode').value; o.coordinator = $('optCoord').value; o.rounds = $('optRounds').value; o.acceptance = $('optAcc').value;
  const pj = $('optProject') ? $('optProject').value : ''; if (pj !== (o.project || '')) { const c = (projects().find((x) => x.name === pj) || {}).criteria; if (c && !o.acceptance) { o.acceptance = c; $('optAcc').value = c; } }
  o.project = pj; o.cap = $('optCap') ? $('optCap').value : '';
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
    if (!text.trim()) { S.routeText = ''; if (line()) line().textContent = 'Auto بيختار الـ agents وطريقة شغلهم مع بعض.'; return; }
    const o = S.newOpts || defaultOpts();
    try {
      const r = await post('/api/route-preview', { request: text, mode: o.mode, coordinator: o.coordinator, attachments: S.newAtts });
      const how = r.collab ? 'شغل مشترك: كل واحد يكتب مسودة لوحده، وواحد يدمج المسودات، والباقي يراجعوا' : HOW_WORD[r.pattern] || r.pattern;
      S.routeText = `${o.mode === 'auto' ? 'Auto: ' : ''}${how} · ${r.participants.map((a) => LABEL[a]).join('، ')}${r.rounds ? ` · ${r.rounds} جولات` : ''} · حوالي ${r.planned_calls} مكالمة${r.estimate ? ' · ' + estText(r.estimate) : ''}`;
      if (line()) line().textContent = S.routeText;
    } catch (_) {}
  }, 450);
}
// ---------------------------------------------------------------- change an open conversation (options pop-over)
function sessionSetupHtml(s) {
  if (!s) return '<p class="lead">بيحمّل…</p>';
  const st = s.settings || {}, r = s.routing || {};
  const who = participants();
  const fixed = [['طريقة الشغل', HOW_WORD[r.pattern] || HOW_WORD[s.mode] || s.mode || 'Auto'],
    ['الإجابة النهائية', LABEL[s.coordinator] || 'Auto'],
    ['أقصى جولات', st.max_rounds ? String(st.max_rounds) : (r.rounds ? String(r.rounds) : 'Auto')],
    ['الـ agents', who.length ? who.map((a) => LABEL[a]).join('، ') : 'لسه ماتحددش'],
    ['حساسة', s.sensitive ? 'أيوه، في الذاكرة بس' : 'لأ']];
  const d = sessDraft(s);
  const unenforced = fullStanding() ? [] : Object.entries(d.modes).filter(([a, m]) => m === 'full' || (a === 'codex' && m === 'work'));
  return `<h4>خيارات المحادثة دي</h4><dl class="kv">${fixed.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join('')}</dl>
    <h3 class="opts-sub">غيّر وهي شغالة</h3>
    <p class="lead">بيطبّق من المكالمة الجاية؛ الرد اللي بيتكتب دلوقتي بيكمّل بإعداداته.</p>
    <div class="options" id="sessOptsForm">
      ${AGENTS.map((a) => `<label>${LABEL[a]} يقدر${selHtml('soMode_' + a, d.modes[a] || 'read', ACCESS_OPTS)}</label>`).join('')}
      ${modelPickers('so', d.models, () => 'زي الإعدادات')}
      <label class="row"><input id="soWeb" type="checkbox"${d.web ? ' checked' : ''}> مسموح بالبحث على النت</label>
      <label>أقصى عدد مكالمات للمحادثة دي<input id="soCap" type="number" min="1" max="80" value="${esc(d.cap)}"></label>
      ${unenforced.length ? `<label class="row warnline"><input id="soAck" type="checkbox"${d.ack ? ' checked' : ''}> فاهم إن ${esc(unenforced.map(([a, m]) => LABEL[a] + ' ' + ACCESS_WORD[m]).join('، '))} مالوش حد كتابة مضمون.</label>` : ''}
      <div class="row"><button class="btn primary" data-act="applySessOpts" type="button">طبّق</button><button class="btn" data-act="newconv" type="button">محادثة جديدة</button></div>
    </div>`;
}
function sessDraft(s) {
  if (!S.soDraft || S.soDraft.sid !== s.id) {
    const st = s.settings || {};
    S.soDraft = { sid: s.id, modes: { claude: 'read', codex: 'read', agy: 'read', ...(st.modes || {}) },
      models: JSON.parse(JSON.stringify(st.agent_models || {})), web: !!st.web, ack: false, cap: st.max_calls_hard || (S.appSt && S.appSt.max_calls_hard) || 40 };
  }
  return S.soDraft;
}
function readSessDraft() {
  const d = S.soDraft; if (!d || !$('sessOptsForm')) return;
  AGENTS.forEach((a) => { if ($('soMode_' + a)) d.modes[a] = $('soMode_' + a).value; });
  d.models = readPickers('so'); d.web = $('soWeb').checked; d.ack = $('soAck') ? $('soAck').checked : false; d.cap = $('soCap') ? $('soCap').value : d.cap;
}
async function applySessOpts() {
  readSessDraft(); const d = S.soDraft; if (!d || d.sid !== S.sid) return;
  try {
    const r = await api(`/api/sessions/${S.sid}/settings`, { method: 'PATCH', body: JSON.stringify({ modes: d.modes, agent_models: d.models, web: d.web, unenforced_ack: d.ack, max_calls_hard: d.cap ? Number(d.cap) : null }) });
    toast(r.changed.length ? 'تمام: هيطبّق من المكالمة الجاية.' : 'مفيش حاجة اتغيرت.');
    S.sess = await api(`/api/sessions/${S.sid}`); S.soDraft = null; renderSessPop(true); scheduleRefresh();
  } catch (e) { toast(e.message, true); }
}
function renderSessPop(force) {
  const p = $('sessPop'); if (!p) return;
  p.hidden = !S.pop;
  if (!S.pop) return;
  if (!force && p.dataset.key === S.sid && $('sessOptsForm')) return;   // never redraw under Tarek's cursor
  p.innerHTML = sessionSetupHtml(S.sess); p.dataset.key = S.sid || '';
  if (!S.models && !S.modelsAsked) { S.modelsAsked = true; loadModels().then(() => { readSessDraft(); renderSessPop(true); }); }
}
// ---------------------------------------------------------------- header, agents row, status strip
function renderHeader() {
  const s = S.sess;
  renderRailState();
  if (S.view === 'settings') { $('title').textContent = 'الإعدادات'; $('title').setAttribute('dir', 'rtl'); $('status').innerHTML = '<span class="sub">بتتطبّق على كل المحادثات على الجهاز ده</span>'; $('actions').innerHTML = ''; $('chips').innerHTML = ''; $('strip').innerHTML = ''; $('btnWs').hidden = true; $('btnFocus').hidden = true; return; }
  const home = S.view === 'home' || !s;
  $('title').textContent = home ? 'الرئيسية' : (s.title || 'محادثة');
  $('title').setAttribute('dir', home ? 'rtl' : dirOf(s.title));
  $('btnWs').hidden = home; $('btnFocus').hidden = home;
  if (home) { $('status').innerHTML = '<span class="sub">Claude وCodex وagy في محادثة واحدة</span>'; $('actions').innerHTML = ''; $('chips').innerHTML = ''; $('strip').innerHTML = ''; return; }
  const [word, cls] = statusWord(s);
  let extra = '';
  if (ACTIVE.includes(s.status)) {
    const running = (s.tasks || []).filter((t) => t.status === 'running' || t.status === 'queued');
    const ph = running.length ? phase(running[running.length - 1].step_key) : '';
    if (ph) extra = ' · ' + ph;
  }
  $('status').innerHTML = `<span class="dot ${cls}"></span>${esc(word + extra)}`;
  const busy = s.live && s.live.busy;
  const synthStarted = (s.tasks || []).some((t) => (t.step_key || '').startsWith('synthesis') || t.step_key === 'team-integrate');
  let act = '';
  const md = s.live && s.live.mandate;
  if (md) {
    const left = Math.max(0, Math.round((md.since + md.minutes * 60 - Date.now() / 1000) / 60));
    act += `<span class="mandate${md.stopped ? ' stopping' : ''}" title="قلت للفريق يكمّل: بياخدوا أدوار شغل لحد ما كل واحد يقول خلصت أو اتوقفت، أو تكتب إنت، أو توقفه، أو يوصل لحد.">${md.stopped ? 'بنوقف التكليف' : 'شغالين على تكليفك'} · جولة ${md.rounds}/${md.max_rounds} · فاضل ${left} د${md.steers ? ` · اتوجّه ${md.steers} مرة` : ''}</span>`;
    if (!md.stopped) act += `<button class="tbtn" data-act="stopmandate" type="button" title="مفيش جولة شغل جديدة؛ التكليف بيخلص أول ما المكالمات الشغالة تنتهي">وقّف التكليف</button>`;
  }
  const sp = s.live && s.live.stop;
  if (sp && sp.state !== 'stopped') act += `<span class="mandate stopping">${sp.state === 'stopping' ? 'بيوقف' : 'الإيقاف لسه ماتأكدش'} · مستني ${(sp.waiting || []).length} عملية</span>`;
  if (busy && ['discussion', 'review'].includes(s.mode) && !synthStarted) act += `<button class="tbtn" data-act="finish" type="button" title="سيب الجولات الباقية؛ الإجابة النهائية تتكتب بعد الردود الحالية">خلّص دلوقتي</button>`;
  if (busy || s.status === 'awaiting_confirmation') act += `<button class="tbtn stop" data-act="stop" type="button" title="وقّف كل المكالمات الشغالة دلوقتي؛ الشغل اللي خلص محفوظ">إيقاف الكل</button>`;
  if (s.status === 'paused') act += `<button class="tbtn" data-act="resume" type="button">كمّل</button>`;
  $('actions').innerHTML = act;
  $('chips').innerHTML = participants().map((a) => { const [c, w, t0] = agentState(a); return `<button class="chip ${c}" data-agent="${a}" type="button" title="${LABEL[a]}: ${esc(w)}. اضغط تشوف تاريخ ${LABEL[a]}.">${av(a)}<span class="ctext"><span>${LABEL[a]} <span class="st">${esc(w)}${t0 ? ' ' + since(t0, 'short') : ''}</span></span>${chipModel(a)}</span></button>`; }).join('')
    + `<span class="spacer"></span><button class="tbtn" data-act="opts" type="button" aria-expanded="${S.pop}">خيارات المحادثة</button>`;
  renderStrip();
}
function renderStrip() {
  const s = S.sess; if (!s) { $('strip').innerHTML = ''; return; }
  const parts = [];
  const working = participants().filter((a) => agentState(a)[0] === 'working');
  const bm = boardModel(S.events);
  if (working.length) parts.push(`<button class="sbox" type="button" data-ws="board"><span class="dot run"></span>الدور على <b>${esc(working.map((a) => LABEL[a]).join(' و'))}</b></button>`);
  else if (bm.next && !ACTIVE.includes(s.status)) parts.push(`<button class="sbox" type="button" data-ws="board">${bm.next.who === 'tarek' ? 'الدور عليك' : `اللي بعده: <b>${esc(LABEL[bm.next.who] || bm.next.who)}</b>`}</button>`);
  const pend = pendingProposals().length + (s.status === 'awaiting_confirmation' ? 1 : 0);
  if (pend) parts.push(`<button class="sbox w" type="button" data-ws="props">مستني قرارك: <b>${pend === 1 ? 'حاجة واحدة' : pend + ' حاجات'}</b></button>`);
  const arts = (s.artifacts || []).slice().sort((a, b) => (b.created || 0) - (a.created || 0));
  if (arts[0]) parts.push(`<button class="sbox" type="button" data-ws="files">آخر ملف: <b dir="ltr">${esc(arts[0].name)}</b><span class="sub">v${esc(arts[0].version)} · ${esc(clock(arts[0].created))}</span></button>`);
  const lim = Object.keys(S.limits || {}).filter((a) => participants().includes(a));
  if (lim.length) parts.push(`<span class="sbox" title="الأجزاء اللي كانت هتروحله بتروح لحد تاني">${esc(lim.map((a) => LABEL[a]).join('، '))}: <b>خلص حده</b></span>`);
  $('strip').innerHTML = parts.join('');
}
// ---------------------------------------------------------------- conversation
function recipientLabel(r) { return r === 'all' ? 'الكل' : r === 'you' ? 'ليك' : r === 'coordinator' ? LABEL[S.sess && S.sess.coordinator] : targetNames(r); }
function fileChip(a) {
  return `<span class="file"><span dir="auto">${esc(a.name)}</span><button type="button" data-preview="${esc(a.id)}">معاينة</button><a href="${withToken(`/api/artifacts/${a.id}/download`)}" download>تنزيل</a></span>`;
}
function finalCard(fin) {
  const o = (S.sess && S.sess.outcome) || (fin.body && fin.body.outcome) || {};
  const v = o.verification;
  const by = v ? LABEL[v.by] : '';
  let badge;
  switch (o.status) {
    case 'verified': badge = `<span class="badge ok">✓ راجعها ${esc(by)}: عدّت</span>${v && v.participant ? '<span class="sub">(وكان مشارك فيها)</span>' : ''}`; break;
    case 'checked_with_gaps': badge = `<span class="badge warn">راجع ${esc(by)} جزء منها</span><span class="sub">${(v.unchecked || []).length} بند ماتقدرش يتراجع</span>`; break;
    case 'completed_unverified': badge = `<span class="badge mute">ماراجعهاش agent تاني</span>`; break;
    case 'cancelled': badge = `<span class="badge mute">إنت وقفتها</span>`; break;
    case 'partial': badge = v && v.verdict === 'FAIL' ? `<span class="badge bad">المراجعة ماعدّتش (${esc(by)})</span>` : `<span class="badge warn">خلصت بنواقص</span>`; break;
    default: badge = `<span class="badge bad">${esc((SESSION_WORD[o.status] || [o.status])[0])}</span>`;
  }
  const text = stripContract((fin.body && fin.body.text) || '');
  const arts = (S.sess && S.sess.artifacts) || [];
  const finalArt = arts.find((a) => a.id === o.final_artifact);
  const others = arts.filter((a) => a.id !== o.final_artifact && a.name !== 'final_result.md');
  const changes = Object.entries(o.changes_by_agent || {}).filter(([, x]) => Array.isArray(x) && x.length);
  const open = o.unresolved || [];
  return `<article class="card final" id="finalCard" aria-label="الإجابة النهائية">
    <div class="final-h"><h2>${/^made together/.test(o.final_label || '') ? `اتعملت مع بعض${o.final_agent ? ` <span class="sub">دمجها ${esc(LABEL[o.final_agent])} من مسودات الكل</span>` : ''}` : `الإجابة النهائية${o.final_agent ? ` <span class="sub">كتبها ${esc(LABEL[o.final_agent])}</span>` : ''}`}</h2>${badge}
      ${text ? `<button class="btn small" data-act="copy-final" type="button">نسخ</button>` : ''}
      ${finalArt ? `<a class="btn small" href="${withToken(`/api/artifacts/${finalArt.id}/download`)}" download>تنزيل</a>` : ''}</div>
    <div class="final-b">${text ? rich(text) : '<p class="sub">مفيش إجابة نهائية اتكتبت.</p>'}</div>
    <div class="final-f">
      ${others.length ? `<div class="sub">الملفات</div><div class="files">${others.map(fileChip).join('')}</div>` : ''}
      ${changes.length ? `<details class="more"><summary>إيه اللي اتغير بسبب كل agent</summary><ul>${changes.map(([a, list]) => `<li><b>${esc(LABEL[a] || a)}:</b> ${list.map((x) => `<span dir="auto">${esc(x)}</span>`).join('؛ ')}</li>`).join('')}</ul><div class="sub">زي ما قال ${esc(LABEL[o.final_agent] || '')} اللي كتب الإجابة النهائية${v ? `؛ وراجعها ${esc(by)} على سجل النقاش` : ''}.</div></details>` : ''}
      ${open.length ? `<details class="more"><summary>لسه مفتوح (${open.length})</summary><ul>${open.map((u) => `<li dir="auto">${esc(u)}</li>`).join('')}</ul></details>` : ''}
    </div></article>`;
}
function planCard(p) {
  const asg = Object.entries(p.assignments || {});
  return `<section class="card plan" aria-label="الخطة"><h3>الخطة زي ما فهمناها من طلبك</h3>
    <ul>${asg.map(([a, t]) => `<li><b>${esc(LABEL[a])}</b> (الجولة 1، لوحده): <span dir="auto">${esc(t)}</span></li>`).join('')}
    ${p.rounds ? `<li>${p.rounds} جولات في الكل، وبعدين الإجابة النهائية ومراجعة من agent تاني.</li>` : ''}</ul>
    ${(p.notes || []).map((n) => `<div class="sub">ملحوظة: ${esc(n)}</div>`).join('')}
    <div class="sub">مش ده اللي تقصده؟ ابعت تصحيح تحت؛ هيوصلهم قبل مكالمتهم الجاية.</div></section>`;
}
function confirmCard(c) {
  return `<section class="card confirm"><p><b>جاهزين نبدأ.</b> الخطة دي فيها حوالي ${esc(c.planned_calls)} مكالمة (إنت طلبت نسألك لو أكتر من ${esc(c.threshold)}).${c.estimate ? `<br><span class="sub">الوقت: ${esc(estText(c.estimate))}.</span>` : ''}</p>
    <button class="btn primary" data-act="confirm" type="button">ابدأ</button><button class="btn" data-act="stop" type="button">إلغاء</button></section>`;
}
const RETRYABLE = ['failed', 'blocked', 'timeout', 'partial', 'cancelled', 'interrupted'];
function retryTools(it) {
  if (it.retried) return '<span class="sub">اتعاد تحت</span>';
  if (it.handedTo) return `<span class="sub">${esc(LABEL[it.handedTo] || it.handedTo)} خده تحت</span>`;
  if (!it.task) return '';
  const lim = S.limits || {};
  const others = (S.sess && S.sess.routing && S.sess.routing.participants) || AGENTS;
  const alt = others.filter((a) => a !== it.agent && !lim[a] && LABEL[a]);
  const same = lim[it.agent] ? `جرّب ${esc(LABEL[it.agent])} تاني` : 'جرّب تاني';
  return `<button class="retry" data-retry="${esc(it.task)}" type="button" title="شغّل المكالمة دي تاني؛ باقي المحادثة محفوظ">${same}</button>`
    + alt.map((a) => `<button class="retry alt" data-retry="${esc(it.task)}" data-retry-agent="${esc(a)}" type="button" title="اديها لـ ${esc(LABEL[a])}؛ باقي المحادثة محفوظ">اديها لـ ${esc(LABEL[a])}</button>`).join('');
}
function proposalFor(ev) { return ev ? proposals().find((p) => p.source_event_id === ev.id) : null; }
const PSTATUS = { proposed: 'اقتراح · مستني قرارك', approved: '✓ اعتمدته', rejected: '✕ رفضته' };
function taskBubble(it) {
  const t = taskOf(it.task) || {};
  const status = t.status || 'queued';
  const msg = it.msg;
  const to = msg && msg.recipient && msg.recipient !== it.agent ? recipientLabel(msg.recipient) : '';
  const roleTxt = String(it.role || '').replace(/^round \d+: /, '');
  const bad = ['failed', 'blocked', 'timeout'].includes(status);
  const def = (S.models || {})[it.agent] || {};
  const mtxt = mtagText(t.model || it.model || def.own_model || '', it.effort || def.own_effort || '');
  const mtag = mtxt ? `<span class="mtag" dir="ltr" title="الموديل والـ effort للمكالمة دي">${esc(mtxt)}</span>` : '';
  const prop = proposalFor(msg);
  const head = `<div class="meta"><b>${esc(LABEL[it.agent] || it.agent)}</b>${to ? `<span>← ${esc(to)}</span>` : ''}<span dir="auto">${esc(roleTxt)}</span>${mtag}${it.retryOf ? `<span title="${esc(it.retryOf)}">إعادة لرد قبل كده</span>` : ''}
    ${!['completed', 'running', 'queued'].includes(status) ? `<span class="badge ${bad ? 'bad' : 'warn'}">${esc(TASK_WORD[status] || status)}</span>` : ''}
    ${prop ? `<button class="ptag ${prop.status}" type="button" data-ws="props">${esc(PSTATUS[prop.status] || prop.status)}</button>` : ''}
    <span class="when">${esc(clock((msg && msg.ts) || it.ts))}${t.started && t.ended ? ' · ' + dur(t.ended - t.started) : ''}</span></div>`;
  const id = msg ? ` id="e${msg.seq}"` : '';
  if (msg && VM.on && VM.hold.has(it.task)) {
    return `<div class="msg"${id}>${av(it.agent)}<div dir="auto" class="bubble live">${head}<div class="livebar"><span class="spin"></span>${esc(LABEL[it.agent] || it.agent)} على وشك يتكلم…</div></div></div>`;
  }
  if (msg) {
    const text = stripContract((msg.body && msg.body.text) || '');
    const long = text.split('\n').length > 14 || text.length > 1400;
    const open = S.expanded.has(it.task) || (S.liveRendered.has(it.task) && !S.expanded.has('closed:' + it.task));
    if (text) REPLY_TEXT.set(it.task, text);
    const tools = (long ? `<button class="showmore" data-expand="${esc(it.task)}" type="button">${open ? 'اعرض أقل' : 'اعرض أكتر'}</button>` : '')
      + (text ? `<button class="lnk" data-replyto="${msg.seq}" type="button" title="رسالتك الجاية هتبقى تعديل على الرد ده">اطلب تعديل</button>` : '')
      + (text && !prop ? `<button class="lnk" data-pin="${esc(msg.id)}" data-pin-task="${esc(it.task)}" type="button" title="حطه في اقتراحات الفريق عشان تعتمده أو ترفضه">ثبّت كاقتراح</button>` : '')
      + (['completed', ...RETRYABLE].includes(status) ? `<button class="retry" data-retry-reply="${esc(it.task)}" type="button">أعد الرد</button>` : '') + (RETRYABLE.includes(status) && status !== 'partial' ? retryTools(it) : '')
      + (text ? `<button class="copyreply" data-copyreply="${esc(it.task)}" type="button" title="انسخ الرد ده">نسخ</button>` : '');
    return `<div class="msg"${id}>${av(it.agent)}<div dir="auto" class="bubble${bad ? ' failed' : ''}">${head}
      <div class="body${long && !open ? ' clamp' : ''}">${text ? rich(text) : '<span class="sub">(من غير نص)</span>'}</div>
      ${tools ? `<div class="replytools">${tools}</div>` : ''}</div></div>`;
  }
  if (status === 'running' || status === 'queued') {
    S.liveRendered.add(it.task);
    const liveText = it.chunks.replace(/```peer-result[\s\S]*$/g, '').trim();
    const live = liveText ? `<div class="body">${rich(liveText)}</div>` : '';
    const what = status === 'queued' ? (it.waiting ? 'مستني: ' + esc(it.waiting) : 'مستني دوره') : it.activity === 'tool' ? `بيستخدم أداة (${esc(it.tool)})` : it.activity === 'writing' ? 'بيكتب' : 'بيفكر';
    const idle = status === 'running' ? idleFor(it.task, t.started) : 0;
    const stuck = idle >= STUCK_AFTER ? `<div class="stuck">مفيش أي نشاط من ${Math.round(idle / 60)} دقيقة. ممكن يكون علِق: وقّفه، وبعدها «اديها لـ» agent تاني.</div>` : '';
    return `<div class="msg">${av(it.agent)}<div dir="auto" class="bubble live">${head}<div class="livebar"><span class="spin"></span>${what}…${status === 'running' ? ' ' + since(t.started) : ''}</div>${stuck}${live}${status === 'running' ? `<div class="replytools"><button class="retry" data-stop-reply="${esc(it.task)}" type="button">وقّف الرد ده</button></div>` : ''}</div></div>`;
  }
  const err = (t.outcome && t.outcome.error) || '';
  if (status === 'timeout') {
    const lim = Math.round(((S.sess && S.sess.settings && S.sess.settings.timeout_s) || 600) / 60);
    return `<div class="msg">${av(it.agent)}<div dir="auto" class="bubble failed">${head}<div class="sub">وقف عند حد الوقت (${lim} دقيقة للمكالمة) قبل ما يخلص. تقدر تزوّد "حد الوقت للمكالمة" في الإعدادات.</div><div class="replytools"><button class="retry" data-retry-reply="${esc(it.task)}" type="button">أعد الرد</button>${retryTools(it)}</div></div></div>`;
  }
  const rt = ['completed', ...RETRYABLE].includes(status) ? `<button class="retry" data-retry-reply="${esc(it.task)}" type="button">أعد الرد</button>` + (RETRYABLE.includes(status) ? retryTools(it) : '') : '';
  return `<div class="msg">${av(it.agent)}<div dir="auto" class="bubble failed">${head}<div class="sub">${esc(TASK_WORD[status] || status)}${err ? ': ' + esc(err) : ''}</div>${rt ? `<div class="replytools">${rt}</div>` : ''}</div></div>`;
}
function userBubble(u) {
  const busy = S.sess && S.sess.live && S.sess.live.busy;
  const to = u.target === 'all' ? 'الكل' : u.target === 'coordinator' ? LABEL[S.sess.coordinator] : targetNames(u.target);
  const deliv = u.delivered.length ? `<div class="deliv done">✓ وصلت لـ ${u.delivered.map((a) => LABEL[a]).join('، ')}</div>`
    : `<div class="deliv">${busy ? 'في الطابور: هتطلع مع المكالمة الجاية' : 'اتبعتت'}</div>`;
  const ref = u.replyTo ? S.events.find((e) => e.seq === Number(u.replyTo)) : null;
  const refLine = ref ? `<button class="lnk" type="button" data-jump="${ref.seq}">تعديل على رد ${esc(LABEL[ref.sender] || ref.sender)}</button>` : '';
  if (u.note) return `<div class="msg you" id="e${u.seq}">${av('you')}<div dir="auto" class="bubble note"><div class="meta"><b>إنت</b><span class="ntag">ملحوظة</span><span class="when">${esc(clock(u.ts))}</span></div>${plain(u.text)}<div class="deliv">محدش اتنده: هتطلع مع رسالتك الجاية</div></div></div>`;
  const carried = u.carries ? `<div class="sub">ومعاها ${u.carries} ملحوظة من اللي فوق</div>` : '';
  return `<div class="msg you" id="e${u.seq}">${av('you')}<div dir="auto" class="bubble"><div class="meta"><b>إنت</b><span>← ${esc(to)}</span>${refLine}<span class="when">${esc(clock(u.ts))}</span></div>${plain(u.text)}${carried}${deliv}</div></div>`;
}
function renderConv() {
  const inner = $('inner');
  if (!S.sess) { inner.innerHTML = ''; $('jump').hidden = true; return; }
  const { items, final, plan, confirm } = model();
  let h = FIXTURE || S.sess.fixture ? `<div class="fixture-banner">وضع الاختبار: الردود دي من agents تجريبيين، مش agents حقيقيين.</div>` : '';
  const together = /^made together/.test(((S.sess.outcome || {}).final_label) || ((final && final.body && final.body.outcome) || {}).final_label || '');
  if (final && (!isGroup(S.sess) || together)) h += finalCard(final);
  if (plan) h += planCard(plan);
  if (confirm && S.sess.status === 'awaiting_confirmation') h += confirmCard(confirm);
  const req = S.sess.original_brief && S.sess.original_brief.request;
  if (req) {
    const atts = S.sess.original_brief.attachments || [];
    h += `<div class="msg you">${av('you')}<div dir="auto" class="bubble"><div class="meta"><b>إنت</b><span>← ${participants().map((a) => LABEL[a]).join('، ')}</span><span class="when">${esc(clock(S.sess.created))}</span></div>${plain(req)}${atts.length ? `<div class="sub">مرفقات: ${atts.map((a) => esc(a.name)).join('، ')}</div>` : ''}</div></div>`;
  }
  let cur = null, group = [];
  const flush = () => { if (!group.length) return; h += group.length > 1 ? `<div class="round">${group.join('')}</div>` : group[0]; group = []; };
  for (const it of items) {
    if (it.kind === 'task') {
      const p = phase(it.step);
      if (p && p !== cur) { flush(); h += `<div class="divider">${esc(p)}</div>`; cur = p; }
      if (parallelStep(it.step)) group.push(taskBubble(it)); else { flush(); h += taskBubble(it); }
    } else { flush(); h += it.kind === 'user' ? userBubble(it) : `<div class="note ${it.cls}" dir="auto">${esc(it.text)}</div>`; }
  }
  flush();
  h += summaryCard();
  const conv = $('conv');
  const wasNear = conv.scrollHeight - conv.scrollTop - conv.clientHeight < 80;
  const previousTop = conv.scrollTop;
  inner.innerHTML = h;
  if (S.nearBottom && wasNear) scrollBottom();
  else conv.scrollTop = previousTop;
}
function scrollBottom() { const c = $('conv'); c.scrollTop = c.scrollHeight; }
function scrollToFinal() {
  if (!S.sid || S.scrolledFinal.has(S.sid)) return;
  requestAnimationFrame(() => { if ($('finalCard')) { $('conv').scrollTop = 0; S.scrolledFinal.add(S.sid); S.nearBottom = false; } });
}
function jumpTo(seq) {
  if (S.view !== 'session') setView('session');
  const el = $('e' + seq); if (!el) { toast('الرسالة دي مش ظاهرة في الشات', true); return; }
  if (NARROW.matches && S.wsOpen) setWs(false, null, false);
  el.scrollIntoView({ block: 'center', behavior: 'smooth' });
  const b = el.querySelector('.bubble'); if (b) { b.classList.add('hl'); setTimeout(() => b.classList.remove('hl'), 1800); }
}
// ---------------------------------------------------------------- composer (open conversation)
function renderComposer() {
  const c = $('composer'); const s = S.sess;
  if (!s || S.view !== 'session') { c.innerHTML = ''; return; }
  const parts = participants();
  const busy = s.live && s.live.busy;
  const atts = S.msgAtts;
  const pills = [['all', 'الكل'], ...parts.map((a) => [a, '@' + LABEL[a]])].map(([k, l]) => `<button class="tchip${S.target === k ? ' on' : ''}" data-target="${k}" type="button" aria-pressed="${S.target === k}" dir="auto">${esc(l)}</button>`).join('');
  const ref = S.replyTo ? S.events.find((e) => e.seq === S.replyTo) : null;
  const reply = ref ? `<div class="replyto"><span>تعديل على رد <b>${esc(LABEL[ref.sender] || ref.sender)}</b>:</span><q dir="auto">${esc(stripContract((ref.body && ref.body.text) || '').slice(0, 200))}</q><button type="button" data-act="unreply" aria-label="إلغاء التعديل">✕</button></div>` : '';
  c.innerHTML = `${reply}
    <div class="box"><div class="mention-pop" id="mentionPop" role="listbox" hidden></div><label class="sr" for="box">رسالتك</label><textarea id="box" rows="1" dir="${dirOf(S.draft) === 'rtl' ? 'rtl' : 'auto'}" placeholder="${S.hold ? 'اكتب ملحوظة؛ محدش هيرد لحد ما تدوس «ردّوا دلوقتي»…' : busy ? 'ضيف تصحيح أو تعليمات…' : 'اسأل سؤال تاني أو صحّح حاجة… اكتب @ عشان تختار حد'}">${esc(S.draft)}</textarea>
      <button class="btn primary" data-act="send" type="button" id="sendBtn">${S.hold ? 'ضيف ملحوظة' : sendLabel()}</button></div>
    ${atts.length ? `<div class="atts">${atts.map((a, i) => `<span class="att">${esc(a.name)}<button type="button" data-unatt="${i}" aria-label="شيل ${esc(a.name)}">×</button></span>`).join('')}</div>` : ''}
    <div class="crow"><span class="targets" style="margin:0">${pills}</span><span class="sep"></span>
      <button class="tbtn" data-act="attach" type="button">إرفاق</button>
      <button class="tbtn talk${VM.on ? ' on' : ''}" data-act="voice" type="button" title="كلّم الـ agents بصوتك">${VM.on ? 'وقّف الكلام' : 'اتكلم'}</button>
      <button class="tbtn hold${S.hold ? ' on' : ''}" data-act="hold" type="button" aria-pressed="${!!S.hold}" title="${S.hold ? 'ابعت كل ملاحظاتك للـ agents دلوقتي' : 'خلّي الـ agents يستنوا: اكتب أو اتكلم براحتك؛ محدش هيرد لحد ما تدوس ردّوا دلوقتي'}">${S.hold ? 'ردّوا دلوقتي' : 'استنوا'}</button>
      ${canSteer(s) ? `<button class="tbtn" data-act="steer" type="button" title="غيّر اتجاه التكليف الشغال من غير ما توقفه">وجّه</button>` : ''}
      ${isGroup(s) ? `<button class="tbtn" data-act="aswork" type="button" title="ابدأ الطلب ده كشغل متقسم: كل agent في مسار، وواحد بيراجع، في محادثة جديدة فيها السياق">اعمله كشغل متقسم</button>` : ''}
      <span class="speed" role="group" aria-label="السرعة">${[['fast', 'سريع'], ['normal', 'عادي'], ['deep', 'عميق']].map(([k, l]) => `<button type="button" class="tchip${speedOf() === k ? ' on' : ''}" data-speed="${k}" title="${{ fast: 'موديلات أسرع وeffort منخفض', normal: 'زي الإعدادات', deep: 'effort عالي للشغل التقيل' }[k]}">${l}</button>`).join('')}</span>
      <span class="sp"></span><span class="draftnote" id="draftNote">${S.draft ? 'المسودة محفوظة' : ''}</span></div>
    ${voiceBar()}
    <div class="hint" id="msgHint">${esc(composerHint())}</div>`;
  renderSessPop();
}
function canSteer(s) { const md = s && s.live && s.live.mandate; const sp = s && s.live && s.live.stop; return !!(md && !md.stopped && !S.hold && !(sp && sp.state !== 'stopped')); }
function composerHint() {
  const s = S.sess; if (!s) return '';
  if (canSteer(s)) return 'التكليف شغال. «وجّه» بيغيّر اتجاهه ويكمّل؛ «ابعت» بيسأل الفريق، ويردوا لما جولة الشغل الحالية تخلص.';
  if (S.hold) return 'مستنيين: اللي بتكتبه أو بتقوله بيتحفظ كملحوظة ومحدش بيتنده. دوس «ردّوا دلوقتي» لما تخلص؛ ملاحظاتك هتطلع مع بعض.';
  const typed = ($('box') && $('box').value) || S.draft || '';
  if (isGroup(s) && BUILD_RX.test(typed)) return 'ده شكله شغل تنفيذ، مش سؤال: «اعمله كشغل متقسم» بيقسّمه على الـ agents بالتوازي وواحد بيراجع، وده أسرع بكتير من الدردشة.' + estimateText();
  const parts = participants();
  const at = mentionsIn(($('box') && $('box').value) || S.draft);
  if (at.length) return `رايحة لـ ${at.map((a) => '@' + LABEL[a]).join('، ')} بس: الـ @ بتحدد مين يرد.`;
  if (s.live && s.live.busy) return 'هتوصلهم قبل مكالمتهم الجاية. الردود اللي بتتكتب دلوقتي مش هتشوفها. اكتب @ عشان تكلم واحد بس.';
  if (S.target === 'all') return estimateText(true) + (isGroup(s) ? `${parts.map((a) => LABEL[a]).join('، ')} كل واحد يرد لنفسه.` : `${parts.map((a) => LABEL[a]).join('، ')} كل واحد يرد؛ و${LABEL[s.coordinator]} كمان يحدّث الإجابة النهائية.`) + ' اكتب @ عشان تكلم واحد بس.';
  return `${LABEL[S.target]} بس هو اللي هيرد، في محادثته المستمرة.`;
}
const MP = { open: false, items: [], idx: 0, start: -1 };
function mentionToken(el) {
  const upto = el.value.slice(0, el.selectionStart);
  const m = upto.match(/(^|\s)@([A-Za-z؀-ۿ]*)$/);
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
  pop.innerHTML = items.map(([a, l], i) => `<button type="button" role="option" class="mp-item${i === MP.idx ? ' on' : ''}" data-mention="${a}">${av(a)}<span dir="ltr">@${esc(l)}</span></button>`).join('');
}
function pickMention(a) {
  const el = $('box'); if (!el || MP.start < 0) return;
  const label = LABEL[a];
  el.value = el.value.slice(0, MP.start) + '@' + label + ' ' + el.value.slice(el.selectionStart);
  const pos = MP.start + label.length + 2; el.setSelectionRange(pos, pos); el.focus();
  MP.open = false; $('mentionPop').hidden = true;
  if ($('msgHint')) $('msgHint').textContent = composerHint(); if ($('sendBtn') && !S.hold) $('sendBtn').textContent = sendLabel();
  saveDraft();
  if (!S.sid) previewRoute();
}
// ---------------------------------------------------------------- workspace
function wsTabs() {
  const s = S.sess, arts = (s && s.artifacts) || [];
  const names = new Set(arts.map((a) => a.name.toLowerCase()));
  const pend = pendingProposals().length;
  return [['files', 'الملفات', names.size, false], ['props', 'اقتراحات الفريق', pend, pend > 0], ['tl', 'الخط الزمني', 0, false], ['board', 'اللوحة', 0, false], ['details', 'التفاصيل', 0, false]];
}
function renderWs(force) {
  if (!S.wsOpen) return;
  $('wsTabs').innerHTML = wsTabs().map(([k, l, n, w]) => `<button class="tab${S.wsTab === k ? ' on' : ''}" role="tab" aria-selected="${S.wsTab === k}" data-ws="${k}" type="button">${l}${n ? `<span class="n${w ? ' w' : ''}">${n}</span>` : ''}</button>`).join('');
  const b = $('wsBody'), s = S.sess;
  let html;
  if (!s) html = '<p class="sub">افتح محادثة عشان تشوف ملفاتها واقتراحاتها وخطها الزمني.</p>';
  else html = S.wsTab === 'files' ? filesTab(s) : S.wsTab === 'props' ? propsTab() : S.wsTab === 'tl' ? timelineTab() : S.wsTab === 'board' ? boardTab() : detailsTab(s);
  if (force || b.dataset.html !== html) { b.dataset.html = html; b.innerHTML = html; }   // only redraw when something changed
}
function filesTab(s) {
  const arts = (s.artifacts || []).slice().sort((a, b) => (b.created || 0) - (a.created || 0));
  if (!arts.length) return '<p class="sub">لسه مفيش ملفات في المحادثة دي.</p>';
  const byName = new Map();
  for (const a of arts) { const k = a.name.toLowerCase(); if (!byName.has(k)) byName.set(k, []); byName.get(k).push(a); }
  const one = (a, latest) => `<div class="art"><div class="t"><span class="nm" dir="ltr">${esc(a.name)}</span><span class="ty">${esc(ext(a.name))}</span></div>
      <div class="d"><span>${esc(LABEL[a.owner] || a.owner || '')} · v${esc(a.version)} · ${esc(when(a.created))}</span>${a.pii ? '<span class="badge warn">فيه بيانات شخصية</span>' : ''}${latest && proposals().some((p) => p.artifact_id === a.id && p.status === 'approved') ? '<span class="badge ok">✓ اعتمدتها</span>' : ''}</div>
      <div class="a">${VIEWABLE_RX.test(a.name) ? `<button type="button" data-view="${esc(a.id)}">اعرضه هنا</button>` : `<button type="button" data-preview="${esc(a.id)}">معاينة</button>`}<a href="${withToken(`/api/artifacts/${a.id}/download`)}" download>تنزيل</a>${latest && prevOf(a) ? `<button type="button" data-diff="${esc(a.id)}|${esc(prevOf(a).id)}">قارنه بالنسخة اللي قبله</button>` : ''}</div></div>`;
  return `<div class="wsnote">كل ملف بآخر نسخة؛ النسخ الأقدم تحته.</div>${[...byName.values()].map((list) => one(list[0], true)
    + (list.length > 1 ? `<details class="more older"><summary>${list.length - 1} نسخة أقدم</summary>${list.slice(1).map((a) => one(a, false)).join('')}</details>` : '')).join('')}
    <p><button class="tbtn" data-openfolder="${esc(arts[0].id)}" type="button">افتح فولدر الملفات</button></p>`;
}
const PERR = { hash_mismatch: 'الملف اتغيّر بعد ما اتقترح، فمحتاج اقتراح جديد على النسخة الجديدة.', stale_view: 'الشاشة كانت بتعرض نسخة تانية من الملف؛ حدّث الصفحة.',
  already_resolved: 'الاقتراح ده اتحسم قبل كده.', bad_source: 'الرسالة دي مش من المحادثة دي.', bad_artifact: 'الملف ده مش من المحادثة دي.', bad_title: 'الاقتراح محتاج عنوان.',
  not_from_tarek: 'الضغطة دي ماجتش من شاشة إنت فاتحها بنفسك، فاتّرفضت. افتح Agent Studio عادي واضغط من هناك.' };
function propsTab() {
  const ps = proposals().slice().reverse();
  const conf = S.sess.status === 'awaiting_confirmation';
  const note = '<div class="wsnote">الاقتراح بيفضل "مقترح" لحد ما إنت تعتمده. الاعتماد مربوط بالرسالة وبنسخة الملف بالظبط، فلو الملف اتغيّر بعد كده محتاج اقتراح جديد. ثبّت أي رد من زرار «ثبّت كاقتراح» تحته.</div>';
  const confHtml = conf ? `<div class="dec"><div class="st">مستني تأكيدك</div><b>الخطة محتاجة موافقتك قبل ما تبدأ</b><div class="a"><button class="btn small primary" data-act="confirm" type="button">ابدأ</button><button class="btn small" data-act="stop" type="button">إلغاء</button></div></div>` : '';
  if (!ps.length) return note + confHtml + (conf ? '' : '<p class="sub">مفيش اقتراحات لسه.</p>');
  return note + confHtml + ps.map((p) => {
    const src = S.events.find((e) => e.id === p.source_event_id);
    const art = p.artifact_id ? ((S.sess.artifacts || []).find((a) => a.id === p.artifact_id) || {}) : null;
    const st = { proposed: 'مقترح · مستني قرارك', approved: 'اعتمدته', rejected: 'رفضته' }[p.status] || p.status;
    return `<div class="dec ${esc(p.status)}"><div class="st">${st}${p.decided_at ? ` · ${esc(when(p.decided_at))}` : ''}</div>
      <b dir="auto">${esc(p.title || (p.content_retained ? '' : '(العنوان مش محفوظ في المحادثة دي)'))}</b>
      <p>اقترحه ${esc(LABEL[p.author] || p.author || '')}${src ? ` · <button class="lnk" type="button" data-jump="${src.seq}">الرسالة</button>` : ''}${art ? ` · <span dir="ltr">${esc(art.name || '')} v${esc(p.version)}</span>` : ''}</p>
      ${p.status === 'approved' ? (remembered(p.id) ? '<div class="a"><span class="badge ok">✓ اتحفظ في الذاكرة المشتركة</span></div>' : (S.sess.sensitive ? '' : `<div class="a"><button class="btn small" type="button" data-remember="${esc(p.id)}" title="يتكتب في .ai-context عشان كل الـ agents يعرفوه في أي محادثة جاية">احفظه في الذاكرة المشتركة</button></div>`)) : ''}
      ${p.status === 'proposed' ? `<div class="a"><button class="btn small primary" type="button" data-decide="${esc(p.id)}|approved">اعتمد</button><button class="btn small stop" type="button" data-decide="${esc(p.id)}|rejected">ارفض</button>${src ? `<button class="btn small" type="button" data-replyto="${src.seq}">اطلب تعديل</button>` : ''}</div>` : ''}</div>`;
  }).join('');
}
async function pinProposal(eventId, taskId) {
  const text = REPLY_TEXT.get(taskId) || '';
  const first = (text.split('\n').map((l) => l.replace(/^[#>*\-\s]+/, '').trim()).find(Boolean) || '').slice(0, 140);
  const arts = ((S.sess && S.sess.artifacts) || []).filter((a) => a.task_id === taskId).sort((a, b) => (b.version || 0) - (a.version || 0));
  modal('ثبّت كاقتراح', `<label class="sr" for="propTitle">العنوان</label><p class="sub">اكتب الاقتراح في سطر؛ ده اللي هتعتمده أو ترفضه.</p>
    <input id="propTitle" type="text" dir="auto" maxlength="500" value="${esc(first)}" style="width:100%;padding:8px;border:1px solid var(--line);border-radius:8px">
    ${arts.length ? `<label class="row" style="display:flex;gap:8px;margin-top:10px"><input id="propFile" type="checkbox" checked> اربطه بالملف <span dir="ltr">${esc(arts[0].name)} v${esc(arts[0].version)}</span> (لو الملف اتغيّر بعد كده، الاعتماد مش هيتقبل)</label>` : ''}`,
    `<button class="tbtn" data-act="close-modal" type="button">إلغاء</button><button class="tbtn pri" data-act="pin-yes" type="button">ثبّت</button>`);
  S.pinFor = { eventId, artId: arts.length ? arts[0].id : null };
  setTimeout(() => { const b = $('propTitle'); if (b) { b.focus(); b.select(); } }, 30);
}
async function confirmPin() {
  const p = S.pinFor; if (!p) return;
  const title = ($('propTitle') || {}).value || '';
  const withFile = $('propFile') ? $('propFile').checked : false;
  try {
    await post(`/api/sessions/${S.sid}/proposals`, { source_event_id: p.eventId, title, artifact_id: withFile ? p.artId : null });
    closeModal(); S.pinFor = null; toast('اتثبّت كاقتراح'); setWs(true, 'props'); scheduleRefresh();
  } catch (e) { toast(PERR[e.code] || e.message, true); }
}
async function decide(pid, status, btn) {
  const p = proposals().find((x) => x.id === pid); if (!p) return;
  btn.disabled = true;
  try { await post(`/api/sessions/${S.sid}/proposals/${pid}`, { status, expected_sha256: p.sha256 || null }); toast(status === 'approved' ? 'اتسجّل اعتمادك' : 'اتسجّل الرفض'); scheduleRefresh(); }
  catch (e) { toast(PERR[e.code] || e.message, true); btn.disabled = false; }
}
function timelineTab() {
  const out = [];
  const add = (e, cls, title, text) => out.push(`<div class="ev ${cls}"><button type="button"${e.seq ? ` data-jump="${e.seq}"` : ''}><div class="tm">${esc(when(e.ts))}${when(e.ts) !== clock(e.ts) ? ' ' + esc(clock(e.ts)) : ''}</div><b>${title}</b>${text ? `<p dir="auto">${esc(text)}</p>` : ''}</button></div>`);
  for (const e of S.events) {
    const m = e.meta || {};
    if (e.type === 'session.created') add({ ts: e.ts }, 'you', 'بدأت المحادثة', (S.sess.original_brief || {}).request || '');
    else if (e.type === 'user.message') add(e, 'you', e.msg_type === 'note' ? 'كتبت ملحوظة' : e.msg_type === 'steer' ? 'وجّهت التكليف' : 'كتبت', (e.body || {}).text || '');
    else if (e.type === 'final.result') add({ ts: e.ts }, 'ok', 'الإجابة النهائية جاهزة', '');
    else if (e.type === 'artifact.created') add({ ts: e.ts }, '', `${esc(LABEL[m.owner] || m.owner || '')} كتب ملف`, `${m.name || ''} v${m.version || ''}`);
    else if (e.type === 'proposal.created') { const p = proposals().find((x) => x.id === m.proposal_id); add({ ts: e.ts }, 'w', 'اقتراح جديد', (p && p.title) || ''); }
    else if (e.type === 'proposal.resolved') { const p = proposals().find((x) => x.id === m.proposal_id); add({ ts: e.ts }, m.status === 'approved' ? 'ok' : 'bad', m.status === 'approved' ? 'اعتمدت اقتراح' : 'رفضت اقتراح', (p && p.title) || ''); }
    else if (['control.cancelled', 'control.paused', 'control.resumed', 'mandate.granted', 'mandate.ended', 'session.interrupted', 'session.error', 'limit.reached', 'agent.unavailable', 'retry.requested'].includes(e.type)) {
      const n = e.type === 'agent.unavailable' || e.type === 'retry.requested' ? ['warn', m.note] : noteFor(e); if (n && n[1]) add({ ts: e.ts }, n[0] === 'bad' ? 'bad' : n[0] === 'ok' ? 'ok' : 'w', n[1].split(':')[0], n[1].includes(':') ? n[1].slice(n[1].indexOf(':') + 1).trim() : '');
    }
  }
  const s = S.sess;
  if (ACTIVE.includes(s.status)) out.push(`<div class="ev w"><div class="tm">دلوقتي</div><b>${esc(statusWord(s)[0])}</b></div>`);
  return out.length ? `<div class="tl">${out.join('')}</div>` : '<p class="sub">لسه مفيش أحداث.</p>';
}
const DECIDE_RE = /\b(approve[ds]?|approval|agreed?|go ahead|do not|don't|must|only|never|instead|wrong|correct(ion)?|not allowed|forbidden)\b|موافق|موافقة|اعتمد|ممنوع|فقط|لا ت|بدل|غلط|خطأ|تصحيح|يجب|لازم|إلغاء|تلغي/i;
const PATH_RE = /(?:[A-Za-z]:[\\/])?(?:[\w.-]+[\\/])+[\w-]+\.[A-Za-z][A-Za-z0-9]{0,5}\b/g;
function boardModel(events) {
  const latest = {}, open = new Map(), decisions = [], now = {}, files = new Map(), assigned = {}; let next = null;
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
    for (const k of [...open.keys()]) if (open.get(k).agent === a) open.delete(k);
    for (const u of pr.unresolved || []) { const t = String(u).trim(); if (t && !open.has(t.toLowerCase())) open.set(t.toLowerCase(), { text: t, agent: a }); }
    for (const f of pr.artifacts || []) if (f) addFile(f, a);
    if (pr.next) next = { who: String(pr.next).toLowerCase(), by: a };
  }
  return { latest, open: [...open.values()], next, decisions, now, files: [...files.values()] };
}
const STATUS_CLS = { done: 'ok', partial: 'warn', blocked: 'bad', failed: 'bad' };
const STATUS_AR = { done: 'خلص', partial: 'جزء', blocked: 'متوقف', failed: 'فشل' };
const NOW_TXT = { thinking: 'بيفكر', tool: 'بيستخدم أداة', writing: 'بيكتب', done: 'خلص' };
function boardTab() {
  const m = boardModel(S.events), who = [...new Set([...Object.keys(m.now), ...Object.keys(m.latest)])];
  if (!who.length && !m.decisions.length && !m.files.length) return '<p class="sub">اللوحة بتتملي مع المحادثة: القرارات، واللي لسه مفتوح، ومين شغال على إيه، والملفات اللي اتغيرت.</p>';
  const nextName = m.next ? (m.next.who === 'tarek' ? 'إنت' : LABEL[m.next.who] || m.next.who) : '';
  const dec = m.decisions.slice().reverse();
  return `${m.next ? `<div class="board-next">${m.next.who === 'tarek' ? '' : av(m.next.who)}<div><div class="sub">اللي عليه الدور</div><b>${esc(nextName)}</b><span class="sub"> (اقترحه ${esc(LABEL[m.next.by] || m.next.by)})</span></div></div>` : ''}
    <h3>مين شغال على إيه</h3>${who.length ? who.map((a) => { const n = m.now[a], l = m.latest[a]; const st = n ? NOW_TXT[n.state] + (n.state === 'tool' && n.tool ? ` (${n.tool})` : '') : ''; return `<div class="board-row">${av(a)}<div class="board-txt"><div><b>${esc(LABEL[a] || a)}</b> ${st ? `<span class="badge${n.state === 'done' ? ' ok' : ''}">${esc(st)}</span>` : ''} ${l ? `<span class="badge ${STATUS_CLS[l.status] || ''}">${esc(STATUS_AR[l.status] || l.status || 'من غير حالة')}</span> <span class="sub">${esc(clock(l.ts))}</span>` : ''}</div>${n && n.state !== 'done' ? `<div class="board-task" dir="auto"><span class="sub">شغال على${n.role ? ` (${esc(n.role)})` : ''}:</span> <span class="board-clip">${esc(n.what || n.step || n.task || 'مهمة')}</span></div>` : ''}${l ? `<div dir="auto">${esc(l.summary || '(من غير ملخص)')}</div>` : ''}</div></div>`; }).join('') : '<p class="sub">لسه محدش.</p>'}
    <h3>لسه مفتوح (${m.open.length})</h3>${m.open.length ? `<ul class="board-open">${m.open.map((o) => `<li dir="auto">${esc(o.text)} <span class="sub">· ${esc(LABEL[o.agent] || o.agent)}</span></li>`).join('')}</ul>` : '<p class="sub">مفيش حاجة مفتوحة.</p>'}
    <h3>القرارات (${m.decisions.length})</h3>${dec.length ? `<ul class="board-dec board-scroll">${dec.map((d) => `<li dir="auto"><span class="board-clip">${esc(d.text)}</span> <span class="sub">· ${esc(LABEL[d.by] || d.by)} ${esc(clock(d.ts))}</span></li>`).join('')}</ul>` : '<p class="sub">لسه مفيش.</p>'}
    <h3>ملفات اتغيرت (${m.files.length})</h3>${m.files.length ? `<ul class="board-files">${m.files.map((f) => `<li class="mono" title="${esc(f.path)}">${esc(f.path.split(/[\\/]/).pop())} <span class="sub">· ${esc(LABEL[f.by] || f.by || '')}</span></li>`).join('')}</ul>` : '<p class="sub">لسه مفيش.</p>'}
    <p class="sub">من تقارير الـ agents ورسايلهم (هما اللي قالوا كده، مش متراجع).</p>`;
}
async function loadNative() {
  if (!S.sid) return;
  try { S.native = await api(`/api/sessions/${S.sid}/native`); } catch (_) { S.native = null; }
  if (S.wsTab === 'details') renderWs(true);
  if (S.focusAgent) { const el = $('hist-' + S.focusAgent); if (el) el.scrollIntoView({ block: 'start' }); }
}
function detailsTab(s) {
  const r = s.routing || {}, o = s.outcome || {};
  const tasks = s.tasks || [], usage = o.usage || {};
  const rows = AGENTS.filter((a) => tasks.some((t) => t.agent === a)).map((a) => {
    const ts = tasks.filter((t) => t.agent === a);
    const time = ts.reduce((n, t) => n + (t.ended && t.started ? t.ended - t.started : 0), 0);
    const u = usage[a] || {};
    return `<tr><td>${LABEL[a]}</td><td>${ts.length}</td><td>${dur(time)}</td><td>${u.tokens ? u.tokens.toLocaleString('en') : '–'}</td><td>${u.cost_reported ? '$' + Number(u.cost_usd).toFixed(2) : 'مش متقال'}</td></tr>`;
  }).join('');
  const reports = S.events.filter((e) => e.type === 'agent.message' && e.body && e.body.peer_result && Object.keys(e.body.peer_result).length);
  return `<h3>طلبك</h3>${plain((s.original_brief && s.original_brief.request) || '(مش محفوظ: محادثة مؤقتة)')}
    ${s.brief && s.brief.acceptance ? `<h3>الإجابة الكويسة لازم يكون فيها</h3>${plain(s.brief.acceptance)}` : ''}
    <h3>اتشغلت إزاي</h3><ul>${(r.reasons || []).map((x) => `<li dir="auto">${esc(x)}</li>`).join('') || '<li>Auto</li>'}</ul>
    <h3>السجل</h3><p><a href="${withToken(`/api/sessions/${s.id}/export?format=md`)}" download>نزّل المحادثة كلها (Markdown)</a> · <a href="${withToken(`/api/sessions/${s.id}/export?format=json`)}" download>كل الأحداث (JSON)</a> <span class="sub">${S.events.length} حدث</span></p>
    ${(o.objections_raised || []).length ? `<h3>اعتراضات اتقالت في النقاش</h3><ul>${o.objections_raised.map((x) => `<li dir="auto">${esc(x)}</li>`).join('')}</ul>` : ''}
    <h3>المشروع</h3><p>${s.project ? `<span class="projtag" dir="auto">${esc(s.project)}</span> ` : '<span class="sub">من غير مشروع</span> '}<button class="tbtn" data-sess-act="project" data-for="${esc(s.id)}" type="button">${s.project ? 'غيّره' : 'حطها في مشروع'}</button></p>
    <h3>كمّل بعدين</h3><p><button class="tbtn pri" data-sess-act="continue" data-for="${esc(s.id)}" type="button">كمّل في محادثة جديدة بالسياق ده</button></p>
    <h3>بتتحفظ فين</h3><p>${s.retention === 'persist' ? 'متحفوظة في Agent Studio على الجهاز ده.' : 'مؤقتة: في الذاكرة بس، وبتروح لما البرنامج يتقفل.'}</p>
    <h3>تاريخ كل agent</h3>${historyHtml()}
    <h3>الاستخدام والوقت</h3><table class="plain"><tr><th>Agent</th><th>مكالمات</th><th>وقت</th><th>Tokens</th><th>التكلفة</th></tr>${rows}</table>
    <p class="sub">زي ما كل agent قال. Codex وagy بيقولوا الـ tokens من غير تكلفة.</p>
    <details class="more"><summary>كل المكالمات (${tasks.length})</summary><table class="plain"><tr><th>Agent</th><th>الخطوة</th><th>الحالة</th><th>وقت</th></tr>${tasks.map((t) => `<tr><td>${LABEL[t.agent]}</td><td dir="ltr">${esc(t.step_key)}</td><td>${esc(TASK_WORD[t.status] || t.status)}</td><td>${t.started && t.ended ? dur(t.ended - t.started) : ''}</td></tr>`).join('')}</table></details>
    <details class="more"><summary>تقارير الـ agents نفسهم (${reports.length})</summary>${reports.map((e) => `<details class="more"><summary>${LABEL[e.sender]} · ${esc(phase((taskOf(e.task_id) || {}).step_key) || 'رد')}</summary><pre class="mono" dir="ltr" style="white-space:pre-wrap">${esc(JSON.stringify(e.body.peer_result, null, 1))}</pre></details>`).join('') || '<p class="sub">مفيش.</p>'}</details>
    <h3>تحكم</h3><p style="display:flex;gap:8px;flex-wrap:wrap"><button class="tbtn" data-act="${s.status === 'paused' ? 'resume' : 'pause'}" type="button"${(s.live && s.live.busy) || s.status === 'paused' ? '' : ' disabled'}>${s.status === 'paused' ? 'كمّل' : 'وقّف المكالمات الجديدة مؤقتًا'}</button>
      <button class="tbtn" data-sess-act="rename" data-for="${esc(s.id)}" type="button">غيّر الاسم</button>
      <button class="tbtn stop" data-act="delete" type="button">امسح المحادثة</button></p>`;
}
const CMD_LABEL = { open: 'كمّلها في terminal', copy: 'افتح نسخة (الأصل مش هيتغير)', desktop: 'افتحها في Claude Desktop', list: 'شوفها في قايمة المحادثات' };
function historyHtml() {
  const n = S.native;
  if (!n) return '<p class="sub">بيحمّل…</p>';
  const order = S.focusAgent ? [S.focusAgent, ...AGENTS.filter((a) => a !== S.focusAgent)] : AGENTS;
  const cards = order.filter((a) => n.agents[a]).map((a) => {
    const th = n.agents[a];
    return `<section class="hist" id="hist-${a}"><div class="hist-h">${av(a)}<b>${LABEL[a]}</b><span class="sub">${th.length} محادثة</span></div>
      ${th.map((t) => `<div class="thread"><div><span class="badge ${t.saved_natively ? 'ok' : 'warn'}">${t.saved_natively ? 'محفوظة في تاريخ ' + LABEL[a] : 'مش موجودة'}</span> <span class="sub">${esc(t.kind)} · ${t.calls} مكالمة · آخر استخدام ${esc(when(t.last_used))}</span></div>
        <div class="sub" dir="ltr" style="margin-top:4px;text-align:left">${esc(t.where)}</div>
        <div class="mono" style="margin:4px 0">${esc(t.native_id)}</div>
        ${Object.entries(t.commands).map(([k, c]) => `<div class="sub">${esc(CMD_LABEL[k] || k)}</div><div class="cmd"><code>${esc(c)}</code><button class="btn small" data-copy="${esc(c)}" type="button">نسخ</button></div>`).join('')}
        <div style="display:flex;gap:6px;flex-wrap:wrap;margin:6px 0"><button class="btn small primary" data-open-native="${a}|${esc(t.native_id)}|open" type="button"${t.saved_natively ? '' : ' disabled'}>افتح في ${LABEL[a]}</button>
        ${a === 'claude' ? `<button class="btn small" data-open-native="${a}|${esc(t.native_id)}|copy" type="button"${t.saved_natively ? '' : ' disabled'}>افتح نسخة</button>` : ''}</div>
        <div class="sub">لما تفتحها بتاخد صلاحيات ${LABEL[a]} العادية، مش صلاحيات Agent Studio.</div></div>`).join('')}</section>`;
  }).join('');
  return `<p class="sub">${esc(n.retention_note || '')}</p>` + (cards || `<p class="sub">مفيش محادثات agents متسجلة للمحادثة دي${String(n.native_history).startsWith('off') ? ' (تاريخ الـ agents مقفول للمحادثة الحساسة دي)' : ''}.</p>`);
}
// ---------------------------------------------------------------- actions
async function startSession() {
  const text = $('box').value.trim();
  if (!text) { $('box').focus(); return; }
  readOpts();
  const o = S.newOpts || defaultOpts();
  const settings = { modes: o.modes, web: !!o.web, agent_models: o.models };
  if (o.rounds) settings.max_rounds = Number(o.rounds);
  if (o.cap) settings.max_calls_hard = Number(o.cap);
  const body = { request: text, mode: o.mode, coordinator: o.coordinator, attachments: S.newAtts, settings, acceptance: o.acceptance || '',
    sensitive: !!o.sensitive, sensitive_authorization: o.sensitive ? o.sensAuth : '', native_history_authorization: o.sensitive ? o.nativeAuth : '', unenforced_ack: !!o.ack,
    spoken: !!S.spokenNext };
  S.spokenNext = false;
  const btn = document.querySelector('[data-act=start]'); if (btn) btn.disabled = true;
  try {
    const r = await post('/api/sessions', body);
    if (o.project) { try { await api(`/api/sessions/${r.id}`, { method: 'PATCH', body: JSON.stringify({ project: o.project }) }); } catch (_) {} }
    clearTimeout(dT); if ($('box')) $('box').value = ''; S.draft = ''; pref('draft.new', null); S.newAtts = []; S.routeText = ''; S.newPop = false;
    await loadSessions();
    openSession(r.id);
  } catch (e) {
    toast(e.message, true); if (btn) btn.disabled = false;
    if (/acknowledgement/.test(e.message)) { S.newPop = true; renderNewBox(); const row = $('optAckRow'); if (row) { row.scrollIntoView({ block: 'center' }); row.classList.add('flash'); } }
  }
}
async function sendMessage() {
  const text = $('box').value.trim();
  if (!text && !S.msgAtts.length) return;
  if (S.hold) {
    if (!text) { toast('الملفات بتطلع مع رسالة حقيقية: دوس «ردّوا دلوقتي» عشان تبعتها.', true); return; }
    try {
      await post(`/api/sessions/${S.sid}/messages`, { text, kind: 'note', target: 'all', spoken: !!S.spokenNext });
      clearTimeout(dT); S.spokenNext = false; S.lastNote = text; S.draft = ''; pref('draft.' + S.sid, null); S.nearBottom = true;
      renderComposer(); scheduleRefresh(); setTimeout(scrollBottom, 60);
    } catch (e) { toast(e.message, true); }
    return;
  }
  try {
    await post(`/api/sessions/${S.sid}/messages`, { text, target: S.target, kind: /[?؟]\s*$/.test(text) ? 'question' : 'message', attachments: S.msgAtts, spoken: !!S.spokenNext, reply_to: S.replyTo || null });
    S.spokenNext = false; S.replyTo = null;
    if (S.target !== 'all') { toast(`اتبعتت لـ ${LABEL[S.target] || S.target} بس. الرسالة الجاية هتروح للكل.`); S.target = 'all'; }
    clearTimeout(dT); S.draft = ''; pref('draft.' + S.sid, null); S.msgAtts = []; S.nearBottom = true;
    renderComposer(); scheduleRefresh();
    setTimeout(scrollBottom, 60);
  } catch (e) { toast(e.message, true); }
}
async function releaseHold() {
  S.hold = false;
  const box = $('box');
  if (box && !box.value.trim() && !S.msgAtts.length) box.value = dirOf(S.lastNote || '') === 'ltr' ? "That's all, go ahead and answer." : 'تمام كده، ردوا دلوقتي.';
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
    if (S.sid) renderComposer(); else { renderNewBox(); previewRoute(); }
  };
  inp.click();
}
async function sendSteer() {
  const text = $('box').value.trim();
  if (!text) { toast('اكتب الاتجاه الجديد الأول، وبعدين دوس «وجّه».', true); return; }
  try {
    await post(`/api/sessions/${S.sid}/steer`, { text, target: S.target === 'coordinator' ? 'all' : S.target });
    clearTimeout(dT); S.draft = ''; pref('draft.' + S.sid, null); S.nearBottom = true; renderComposer(); scheduleRefresh(); setTimeout(scrollBottom, 60);
  } catch (e) { toast(e.message, true); }
}
async function control(action) { try { await post(`/api/sessions/${S.sid}/control`, { action }); scheduleRefresh(); } catch (e) { toast(e.message, true); } }
function modal(title, body, foot = '') { $('modalTitle').textContent = title; $('modalBody').innerHTML = body; $('modalFoot').innerHTML = foot; $('modalBg').classList.add('open'); }
function closeModal() { $('modalBg').classList.remove('open'); }
function openAgentFile(name) {
  const arts = ((S.sess && S.sess.artifacts) || []).filter((a) => a.name.toLowerCase() === String(name || '').toLowerCase());
  if (!arts.length) { toast(`${name} لسه مش من ملفات المحادثة دي (شوف تبويب الملفات).`, true); return; }
  arts.sort((a, b) => (b.version || 0) - (a.version || 0) || (b.created || 0) - (a.created || 0));
  return previewFile(arts[0].id);
}
async function previewFile(id) {
  try {
    const r = await api(`/api/artifacts/${id}/preview`);
    const name = (((S.sess && S.sess.artifacts) || []).find((a) => a.id === id) || {}).name || '';
    modal(name || 'معاينة', r.kind === 'text' ? (/\.md$/i.test(name) ? rich(r.text) : plain(r.text)) : `<p class="sub">مفيش معاينة للنوع ده؛ نزّله أو افتح الفولدر.</p>`,
      `<a class="tbtn" href="${withToken(`/api/artifacts/${id}/download`)}" download>تنزيل</a>`);
  } catch (e) { toast(e.message, true); }
}
// ---------------------------------------------------------------- settings page (08-Nov redesign: a page, not a modal)
// One draft of every setting; controls write into it; a save bar appears only when something changed.
const SET_SECTIONS = [['agents', 'الـ agents'], ['speed', 'السرعة'], ['access', 'الصلاحيات والأمان'], ['voice', 'الصوت'],
  ['projects', 'المشاريع والقوالب'], ['limits', 'حدود المحادثات'], ['look', 'الشكل والإشعارات'], ['about', 'عن البرنامج']];
const EFFORT_AR = { '': 'الافتراضي', low: 'منخفض', medium: 'متوسط', high: 'عالي', xhigh: 'عالي جدًا', max: 'أقصى' };
async function openSettings(section) {
  if (S.view !== 'settings') S.prevView = S.view;
  setView('settings');
  const v = $('vSettings'); v.innerHTML = '<div class="set-loading sub">بيحمّل الإعدادات…</div>';
  const [st, , vs, u] = await Promise.all([api('/api/settings').catch(() => ({})), loadModels(), api('/api/voice/status').catch(() => null), api('/api/usage').catch(() => null)]);
  try { S.health = await api('/api/health'); } catch (_) {}
  const draft = JSON.parse(JSON.stringify(st));
  draft.agent_models = draft.agent_models || {}; AGENTS.forEach((a) => (draft.agent_models[a] = { model: '', effort: '', ...(draft.agent_models[a] || {}) }));
  draft.timeout_min = Math.round((st.timeout_s ?? 600) / 60);
  draft.voices = draft.voices || (vs && vs.chosen) || {};
  draft.voice_gemini_names = draft.voice_gemini_names || (vs && vs.gemini_names) || {};
  draft.voice_engine = draft.voice_engine || (vs && vs.engine) || 'gemini';
  draft.projects = draft.projects || []; draft.approved_roots = draft.approved_roots || [];
  S.set = { orig: JSON.stringify(draft), draft, vs, usage: u, section: section || (S.set && S.set.section) || 'agents' };
  renderSettings();
  if (section) setTimeout(() => goSection(section), 30);
}
function setDirty() { return S.set && JSON.stringify(S.set.draft) !== S.set.orig; }
function setPath(path, value) {
  const keys = path.split('.'); let o = S.set.draft;
  for (const k of keys.slice(0, -1)) { if (o[k] == null) o[k] = /^\d+$/.test(k) ? [] : {}; o = o[k]; }
  o[keys[keys.length - 1]] = value;
  renderSaveBar();
}
function getPath(path) { return path.split('.').reduce((o, k) => (o == null ? undefined : o[k]), S.set.draft); }
function sw(path, on, label, help) {
  return `<div class="set-row"><div class="set-txt"><b>${label}</b>${help ? `<span>${help}</span>` : ''}</div>
    <button type="button" class="switch" role="switch" aria-checked="${!!on}" data-setsw="${path}" aria-label="${esc(label)}"><i></i></button></div>`;
}
function seg(path, cur, opts, cls = '') { return `<span class="segc ${cls}" role="group">${opts.map(([v, l]) => `<button type="button" class="${String(cur ?? '') === String(v) ? 'on' : ''}" data-setseg="${path}|${esc(v)}">${esc(l)}</button>`).join('')}</span>`; }
function num(path, val, min, max, unit) {
  return `<span class="stepper"><button type="button" data-setstep="${path}|-1|${min}|${max}" aria-label="أقل">−</button><input type="number" min="${min}" max="${max}" value="${esc(val)}" data-set="${path}" data-num="1"><button type="button" data-setstep="${path}|1|${min}|${max}" aria-label="أكتر">+</button>${unit ? `<em>${unit}</em>` : ''}</span>`;
}
function renderSettings() {
  const v = $('vSettings'); if (!v || !S.set) return;
  const d = S.set.draft, vs = S.set.vs, hl = (S.health && S.health.agents) || {}, cat = S.models || {}, lim = S.limits || {}, ut = (S.set.usage && S.set.usage.today) || {};
  const agentCard = (a) => {
    const h = hl[a] || {}, c = cat[a] || {}, m = d.agent_models[a] || {};
    const list = c.models || [], known = !m.model || list.some((x) => x.id === m.model);
    const mo = [['', `الافتراضي (${c.own_model || c.default_model || 'بتاع الـ agent'})`], ...(known ? [] : [[m.model, m.model]]), ...list.map((x) => [x.id, x.label])];
    const efforts = c.efforts || ['low', 'medium', 'high', 'xhigh', 'max'];
    const state = !S.health ? ['mute', 'بيتأكد…'] : !h.cli_found ? ['bad', 'مش متسطّب'] : lim[a] ? ['warn', 'خلص حده لحد ' + new Date(lim[a].until * 1000).toLocaleString('ar-EG', { weekday: 'short', hour: '2-digit', minute: '2-digit' })] : ['ok', 'جاهز'];
    const ver = String(h.version || '').match(/\d+(\.\d+)+/);
    return `<article class="acard"><header>${av(a)}<div><b>${LABEL[a]}</b><span class="mono" dir="ltr" title="${esc(h.version || '')}">${ver ? 'v' + ver[0] : ''}</span></div>
        <span class="pill ${state[0]}">${esc(state[1])}</span></header>
      <label class="fld">الموديل${selHtml('setModel_' + a, m.model || '', mo).replace('<select ', `<select data-set="agent_models.${a}.model" `)}</label>
      <div class="fld">الـ effort ${seg(`agent_models.${a}.effort`, m.effort || '', [['', 'الافتراضي'], ...efforts.map((e) => [e, EFFORT_AR[e] || e])], 'grid3')}</div>
      <footer><p class="hint2">${ut[a] ? `النهارده: ${ut[a].calls} مكالمة · ${dur(ut[a].seconds)}` : 'مفيش مكالمات النهارده'}</p><button type="button" class="tbtn" data-check="${a}" title="بيعمل مكالمة صغيرة حقيقية">جرّب الاتصال</button></footer></article>`;
  };
  const voiceBlock = !vs ? '<p class="sub">مقدرتش أقرا حالة الصوت.</p>' : `
    <div class="set-row"><div class="set-txt"><b>مين يقول الردود</b><span>Gemini أطبع في المصري؛ VoiceStudio على الجهاز ومن غير نت.</span></div>${seg('voice_engine', d.voice_engine, [['gemini', 'Gemini'], ['local', 'VoiceStudio']])}</div>
    ${sw('voice_egyptian_tashkeel', d.voice_egyptian_tashkeel !== false, 'نطق مصري', 'Gemini بيحط تشكيل مصري على الكلام قبل ما يتقال؛ الكلام نفسه مابيتغيرش، والمحادثات الحساسة عمرها ما بتتبعت.')}
    <div class="set-row"><div class="set-txt"><b>عامل الكلام المحلي</b><span>${vs.worker ? 'شغال على الجهاز.' : 'مش شغال: شغّل lg-tv/ai-gateway/speech/start_worker.cmd.'}</span></div><span class="pill ${vs.worker ? 'ok' : 'bad'}">${vs.worker ? 'شغال' : 'واقف'}</span></div>
    <div class="vgrid">${AGENTS.map((a) => `<div class="vcard">${av(a)}<b>${LABEL[a]}</b>
      <label class="fld">صوت Gemini<select id="setGv_${a}" data-set="voice_gemini_names.${a}">${(vs.gemini_voices || []).map((g) => `<option value="${g.id}"${d.voice_gemini_names[a] === g.id ? ' selected' : ''}>${esc(g.id + ': ' + g.label)}</option>`).join('')}</select></label>
      <button class="tbtn" data-gvoice-play="${a}" type="button">▶ اسمعه</button>
      <div class="fld">صوت VoiceStudio${(vs.candidates[a] || []).map((c) => `<label class="radio"><input type="radio" name="voice_${a}" value="${c.id}" data-set="voices.${a}"${d.voices[a] === c.id ? ' checked' : ''}> ${esc(c.label)} <button class="lnk" data-voice-play="${a}|${c.id}" type="button">▶</button> <button class="lnk" data-voice-redo="${a}|${c.id}" type="button">تسجيلة جديدة</button></label>`).join('') || ' <span class="sub">مفيش</span>'}</div></div>`).join('')}</div>`;
  const tpls = userTemplates();
  const sections = {
    agents: `<p class="lead2">الموديل والـ effort هنا بيطبّقوا على كل المحادثات، إلا لو محادثة اختارت لنفسها. effort أقل = أسرع، وأعلى = بيفكر أكتر.</p><div class="agrid">${AGENTS.map(agentCard).join('')}</div>`,
    speed: `${sw('voice_fast_replies', d.voice_fast_replies !== false, 'ردود أسرع وإنت بتتكلم', 'في وضع الكلام: Claude على Sonnet وCodex على gpt-6-luna بـ effort منخفض.')}
      ${sw('chat_fast_replies', d.chat_fast_replies !== false, 'ردود أسرع في الدردشة الجماعية', 'agy بـ effort منخفض في الدردشة (قسنا 05-Nov: 120 لـ 161 ثانية للرد على High). مهام الشغل بتفضل بالـ effort بتاعها.')}
      <div class="tip2">تقدر كمان تختار سريع / عادي / عميق لكل محادثة من تحت خانة الكتابة، أو تبعت أي طلب تنفيذ «كشغل متقسم».</div>`,
    access: `${sw('full_access_standing', d.full_access_standing !== false, 'صلاحية كاملة وبحث على النت لكل الـ agents', 'من غير ما أسألك كل مرة، ومعاها ملفات Excel وWord وPowerPoint وPDF (قرارك 02-Nov). لو قفلته: قراءة بس افتراضيًا، وتأكيد قبل الصلاحية الكاملة.')}
      ${sw('sensitive_check', !!d.sensitive_check, 'افحص البيانات الحساسة قبل ما تروح لأي agent', 'مقفول بقرارك 02-Nov. لو اتفتح: المحادثة اللي فيها مرتبات أو كشوف أو بيانات دخول محتاجة تصريح مكتوب.')}
      <div class="set-row col"><div class="set-txt"><b>فولدرات مسموح نرفق منها بالمسار</b><span>أي ملف جوه الفولدرات دي ينفع يتبعت للـ agents بمساره.</span></div>
        <div class="chips2">${d.approved_roots.map((r, i) => `<span class="chip2" dir="ltr">${esc(r)}<button type="button" data-rootdel="${i}" aria-label="شيل">×</button></span>`).join('') || '<span class="sub">مفيش فولدرات.</span>'}</div>
        <div class="addrow"><input id="rootNew" type="text" dir="ltr" placeholder="C:\\Users\\…\\Folder"><button class="tbtn" type="button" data-act="rootadd">ضيف</button></div></div>`,
    voice: voiceBlock,
    projects: `<div class="set-row col"><div class="set-txt"><b>المشاريع</b><span>كل مشروع ليه شروط ثابتة؛ بتتحط لوحدها كـ«الإجابة الكويسة لازم يكون فيها» في أي محادثة جديدة جواه.</span></div>
        ${d.projects.map((p, i) => `<div class="projrow"><input type="text" dir="auto" value="${esc(p.name)}" data-set="projects.${i}.name" aria-label="اسم المشروع"><textarea rows="2" dir="auto" data-set="projects.${i}.criteria" placeholder="الشروط الثابتة (اختياري)">${esc(p.criteria || '')}</textarea><button class="tbtn stop" type="button" data-projdel="${i}">امسح</button></div>`).join('') || '<p class="sub">لسه مفيش مشاريع.</p>'}
        <button class="tbtn" type="button" data-act="projadd">+ مشروع</button></div>
      <div class="set-row col"><div class="set-txt"><b>قوالبك</b><span>بتتحفظ من «احفظ كقالب» في الرئيسية، وبتفضل على الجهاز ده. فيه كمان ${BUILTIN_TPL.length} قوالب جاهزة.</span></div>
        ${tpls.map((t, i) => `<div class="tplrow"><b dir="auto">${esc(t.name)}</b><span dir="auto">${esc(t.text.slice(0, 90))}</span><button class="tbtn stop" type="button" data-tpldel2="${i}">امسح</button></div>`).join('') || '<p class="sub">لسه محفظتش قوالب.</p>'}</div>`,
    limits: `<div class="set-row"><div class="set-txt"><b>حد الوقت للمكالمة</b><span>بعده المكالمة بتقف، والشغل اللي خلص بيتحفظ.</span></div>${num('timeout_min', d.timeout_min, 1, 60, 'دقيقة')}</div>
      <div class="set-row"><div class="set-txt"><b>أقصى عدد جولات</b><span>في النقاش والمراجعة.</span></div>${num('max_rounds', d.max_rounds ?? 3, 1, 8)}</div>
      <div class="set-row"><div class="set-txt"><b>اسألني قبل ما تبدأ أكتر من</b><span>لو الخطة محتاجة مكالمات أكتر، بتستنى موافقتك.</span></div>${num('confirm_calls', d.confirm_calls ?? 8, 1, 80, 'مكالمة')}</div>
      <div class="set-row"><div class="set-txt"><b>أقصى عدد مكالمات للمحادثة</b><span>سقف ثابت؛ وتقدر تغيّره لمحادثة واحدة من خياراتها.</span></div>${num('max_calls_hard', d.max_calls_hard ?? 40, 1, 80, 'مكالمة')}</div>`,
    look: `<div class="set-row"><div class="set-txt"><b>الشكل</b><span>بيتحفظ على الجهاز ده.</span></div>${seg('_theme', document.documentElement.getAttribute('data-theme'), [['light', 'فاتح'], ['dark', 'داكن']])}</div>
      <div class="set-row"><div class="set-txt"><b>الواجهة اللي البرنامج يفتح عليها</b><span>تقدر تبدّل في أي وقت من زرار «الواجهة القديمة».</span></div>${seg('_ui', (() => { try { return localStorage.getItem('as.ui') === 'classic' ? 'classic' : 'v2'; } catch (_) { return 'v2'; } })(), [['v2', 'الجديدة'], ['classic', 'القديمة']])}</div>
      <div class="set-row"><div class="set-txt"><b>إشعارات على الكمبيوتر</b><span>لما الشغل يخلص، أو يحتاج قرارك، أو agent يعلق.</span></div><button type="button" class="switch" role="switch" aria-checked="${!!S.notify}" data-act="notify" aria-label="الإشعارات"><i></i></button></div>`,
    about: `<dl class="kv2"><dt>بيشتغل على</dt><dd dir="ltr">127.0.0.1 (الجهاز ده بس)</dd><dt>فولدر البيانات</dt><dd class="mono" dir="ltr">${esc((S.health && S.health.data) || '')}</dd>
      <dt>المحادثات</dt><dd>${S.sessions.length}</dd><dt>الإعدادات بتتحفظ في</dt><dd class="mono" dir="ltr">settings.json</dd></dl>`,
  };
  v.innerHTML = `<div class="set-wrap"><nav class="set-nav" aria-label="أقسام الإعدادات"><h2>الإعدادات</h2>${SET_SECTIONS.map(([k, l]) => `<button type="button" data-setnav="${k}" class="${S.set.section === k ? 'on' : ''}">${l}</button>`).join('')}</nav>
    <div class="set-main" id="setMain">${SET_SECTIONS.map(([k, l]) => `<section class="set-sec" id="sec-${k}" data-sec="${k}"><h3>${l}</h3>${sections[k]}</section>`).join('')}<div class="set-end"></div></div></div>
    <div class="savebar" id="saveBar" hidden><span>عندك تغييرات مش محفوظة</span><button class="tbtn" type="button" data-act="set-discard">تجاهلها</button><button class="tbtn pri" type="button" data-act="save-settings">احفظ</button></div>`;
  renderSaveBar();
  const main = $('setMain');
  main.onscroll = () => { const top = main.getBoundingClientRect().top + 80; let cur = SET_SECTIONS[0][0]; main.querySelectorAll('.set-sec').forEach((s) => { if (s.getBoundingClientRect().top <= top) cur = s.dataset.sec; }); if (cur !== S.set.section) { S.set.section = cur; document.querySelectorAll('[data-setnav]').forEach((b) => b.classList.toggle('on', b.dataset.setnav === cur)); } };
}
function goSection(k) { const el = $('sec-' + k); if (el) { el.scrollIntoView({ block: 'start', behavior: 'smooth' }); S.set.section = k; document.querySelectorAll('[data-setnav]').forEach((b) => b.classList.toggle('on', b.dataset.setnav === k)); } }
function renderSaveBar() { const b = $('saveBar'); if (b) b.hidden = !setDirty(); }
async function saveSettings() {
  const d = S.set.draft;
  try {
    const flip = (d.full_access_standing !== false) !== (S.appSt ? S.appSt.full_access_standing !== false : true);
    const body = { ...(flip ? (d.full_access_standing !== false ? { modes: { claude: 'full', codex: 'full', agy: 'full' }, web: true } : { modes: { claude: 'read', codex: 'read', agy: 'read' }, web: false }) : {}),
      full_access_standing: d.full_access_standing !== false, sensitive_check: !!d.sensitive_check, voice_fast_replies: d.voice_fast_replies !== false, chat_fast_replies: d.chat_fast_replies !== false,
      voice_engine: d.voice_engine, voice_gemini_names: d.voice_gemini_names, voice_egyptian_tashkeel: d.voice_egyptian_tashkeel !== false, agent_models: d.agent_models,
      voices: Object.fromEntries(Object.entries(d.voices || {}).filter(([, x]) => x)), max_rounds: Number(d.max_rounds ?? 3), timeout_s: Math.round(Number(d.timeout_min || 10) * 60),
      confirm_calls: Number(d.confirm_calls ?? 8), max_calls_hard: Number(d.max_calls_hard ?? 40), approved_roots: d.approved_roots, projects: d.projects.filter((p) => (p.name || '').trim()) };
    await api('/api/settings', { method: 'PUT', body: JSON.stringify(body) });
    try { S.appSt = await api('/api/settings'); S.newOpts = null; } catch (_) {}
    toast('الإعدادات اتحفظت'); await openSettings(S.set.section);
  } catch (e) { toast(e.message, true); }
}
// settings controls: one delegated handler (clicks are routed here from the main click handler)
function settingsClick(t) {
  const d = t.dataset;
  if (d.setnav) { goSection(d.setnav); return true; }
  if (d.setsw) { const on = t.getAttribute('aria-checked') !== 'true'; t.setAttribute('aria-checked', String(on)); setPath(d.setsw, on); return true; }
  if (d.setseg) {
    const [path, val] = d.setseg.split('|');
    t.parentElement.querySelectorAll('button').forEach((b) => b.classList.toggle('on', b === t));
    if (path === '_theme') { pref('theme', val); applyTheme(val); return true; }
    if (path === '_ui') { try { localStorage.setItem('as.ui', val); } catch (_) {} toast(val === 'classic' ? 'البرنامج هيفتح على الواجهة القديمة من المرة الجاية' : 'البرنامج هيفتح على الواجهة الجديدة'); return true; }
    setPath(path, val); return true;
  }
  if (d.setstep) {
    const [path, step, lo, hi] = d.setstep.split('|'); const cur = Number(getPath(path) || 0);
    const v = Math.max(Number(lo), Math.min(Number(hi), cur + Number(step))); setPath(path, v);
    const inp = t.parentElement.querySelector('input'); if (inp) inp.value = v; return true;
  }
  if (d.rootdel != null) { S.set.draft.approved_roots.splice(Number(d.rootdel), 1); renderSettings(); goSection('access'); return true; }
  if (d.projdel != null) { S.set.draft.projects.splice(Number(d.projdel), 1); renderSettings(); goSection('projects'); return true; }
  if (d.tpldel2 != null) { const l = userTemplates(); l.splice(Number(d.tpldel2), 1); pref('templates', JSON.stringify(l)); renderSettings(); goSection('projects'); toast('القالب اتمسح'); return true; }
  if (d.act === 'rootadd') { const v = ($('rootNew').value || '').trim(); if (v) { S.set.draft.approved_roots.push(v); renderSettings(); goSection('access'); } return true; }
  if (d.act === 'projadd') { S.set.draft.projects.push({ name: '', criteria: '' }); renderSettings(); goSection('projects'); const ins = document.querySelectorAll('.projrow input'); if (ins.length) ins[ins.length - 1].focus(); return true; }
  if (d.act === 'set-discard') { S.set.draft = JSON.parse(S.set.orig); renderSettings(); goSection(S.set.section); return true; }
  return false;
}
document.addEventListener('input', (ev) => {
  const el = ev.target; if (!S.set || !el.dataset || !el.dataset.set || !el.closest('#vSettings')) return;
  setPath(el.dataset.set, el.dataset.num ? Number(el.value) : el.value);
});
document.addEventListener('change', (ev) => {
  const el = ev.target; if (!S.set || !el.dataset || !el.dataset.set || !el.closest('#vSettings')) return;
  setPath(el.dataset.set, el.dataset.num ? Number(el.value) : el.value);
});

async function testAgent(a, btn) {
  btn.disabled = true; btn.textContent = 'بيجرّب…';
  try { const r = await post(`/api/agents/${a}/check`); btn.textContent = r.connected ? 'متوصل' : 'فشل'; if (!r.connected) toast(`${LABEL[a]}: ${r.error || r.transport}`, true); }
  catch (e) { btn.textContent = 'فشل'; toast(e.message, true); }
}
const REPLY_TEXT = new Map();
function copyText(text, done) {
  if (!text) { toast('مفيش حاجة تتنسخ', true); return; }
  const fallback = () => {
    const ta = document.createElement('textarea');
    ta.value = text; ta.setAttribute('readonly', ''); ta.style.cssText = 'position:fixed;top:-1000px;opacity:0';
    document.body.appendChild(ta); ta.select();
    let ok = false; try { ok = document.execCommand('copy'); } catch (_) {}
    ta.remove(); ok ? toast(done) : toast('مقدرتش أنسخ', true);
  };
  if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(text).then(() => toast(done), fallback);
  else fallback();
}
// ---------------------------------------------------------------- search and commands (Ctrl K)
const PAL = { items: [], idx: 0 };
function palItems(q) {
  q = String(q || '').trim();
  const m = q.match(/^@(claude|codex|agy|كلود|كودكس)\s+([\s\S]+)$/i);
  if (m && S.sid) { const a = MENTION_AGENT[m[1].toLowerCase()]; return [{ g: 'ابعت', ic: '➤', t: `ابعت لـ ${LABEL[a]}: «${m[2]}»`, s: 'Enter', run: () => sendFromPal(a, m[2]) }]; }
  const ql = q.toLowerCase(), hit = (t) => !ql || String(t || '').toLowerCase().includes(ql);
  const cmds = [
    ['محادثة جديدة', '+', newConversation], ['الرئيسية', '⌂', () => setView('home')], ['الإعدادات', '⚙', openSettings], ['فاتح أو داكن', '◐', toggleTheme],
    ...(S.sid ? [['المحادثة المفتوحة', '💬', () => setView('session')], ['وضع التركيز', '◎', toggleFocus], ['الملفات', '📄', () => setWs(true, 'files')], ['اقتراحات الفريق', '!', () => setWs(true, 'props')],
      ['الخط الزمني', '⋮', () => setWs(true, 'tl')], ['اللوحة', '▦', () => setWs(true, 'board')], ['التفاصيل وتاريخ الـ agents', 'i', () => setWs(true, 'details')], ['خيارات المحادثة', '⚙', () => { setView('session'); S.pop = true; renderSessPop(true); }]] : []),
    ...(S.sess && S.sess.live && S.sess.live.busy ? [['إيقاف الكل', '■', () => control('cancel')]] : []),
    ['الواجهة القديمة', '↺', () => goClassic()],
  ].filter(([t]) => hit(t)).map(([t, ic, run]) => ({ g: 'أوامر', ic, t, s: '', run }));
  const sess = S.sessions.filter((s) => hit(s.title)).slice(0, ql ? 12 : 6).map((s) => ({ g: 'محادثات', ic: '💬', t: s.title || 'محادثة', s: statusWord(s)[0], run: () => openSession(s.id) }));
  const arts = ((S.sess && S.sess.artifacts) || []).filter((a) => hit(a.name)).slice(0, 8).map((a) => ({ g: 'ملفات المحادثة المفتوحة', ic: '📄', t: a.name, s: `v${a.version}`, run: () => previewFile(a.id) }));
  const props = pendingProposals().filter((p) => hit(p.title)).map((p) => ({ g: 'مستني قرارك', ic: '!', t: p.title || 'اقتراح', s: 'اقتراح', run: () => setWs(true, 'props') }));
  const team = S.sid && !ql ? [{ g: 'كلّم', ic: '@', t: '@claude … / @codex … / @agy …', s: 'اكتب الرسالة بعد الاسم', run: () => { $('palIn').value = '@claude '; renderPal(); } }] : [];
  return [...props, ...cmds, ...sess, ...arts, ...team];
}
async function sendFromPal(agent, text) {
  try { await post(`/api/sessions/${S.sid}/messages`, { text, target: agent, kind: /[?؟]\s*$/.test(text) ? 'question' : 'message' }); toast(`اتبعتت لـ ${LABEL[agent]}`); setView('session'); scheduleRefresh(); }
  catch (e) { toast(e.message, true); }
}
function renderPal() {
  PAL.items = palItems($('palIn').value); if (PAL.idx >= PAL.items.length) PAL.idx = 0;
  let h = '', g = '';
  PAL.items.forEach((it, i) => { if (it.g !== g) { g = it.g; h += `<div class="pgh">${esc(g)}</div>`; } h += `<button class="pit${i === PAL.idx ? ' on' : ''}" type="button" role="option" data-pal="${i}"><span class="ic">${esc(it.ic)}</span><span class="x" dir="auto">${esc(it.t)}</span><small>${esc(it.s)}</small></button>`; });
  $('palRes').innerHTML = h || '<div class="pgh">مفيش نتايج</div>';
}
function openPal(pre = '') { $('pal').hidden = false; $('palIn').value = pre; PAL.idx = 0; renderPal(); setTimeout(() => $('palIn').focus(), 10); }
function closePal() { $('pal').hidden = true; }
function runPal(i) { const it = PAL.items[i]; if (!it) return; closePal(); it.run(); }
// ---------------------------------------------------------------- 08-Nov additions (Tarek: "ركبهم كلهم")
const projects = () => ((S.appSt && S.appSt.projects) || []);
// speed: a request that asks for building or changing something is work, not a chat turn
const BUILD_RX = /(ابني|إبني|ابنى|اعمل|إعمل|نفّذ|نفذ|طبّق|طبق|عدّل|عدل|ضيف|اكتب (ملف|كود|سكريبت)|صمّم|صمم|جهّز|جهز|ركّب|ركب|حدّث|\b(build|implement|create|make|fix|refactor|write (a|the) (file|script|code)|design|install|update)\b)/i;
function estimateText(lead) {
  const s = S.sess; if (!s) return '';
  const done = (s.tasks || []).filter((t) => t.status === 'completed' && t.started && t.ended);
  const med = (a) => { const d = done.filter((t) => t.agent === a).slice(-8).map((t) => t.ended - t.started).sort((x, y) => x - y); return d.length ? d[Math.floor(d.length / 2)] : 0; };
  const who = S.target !== 'all' ? [S.target] : participants();
  const each = who.map(med).filter(Boolean);
  if (!each.length) return '';
  const total = isGroup(s) && S.target === 'all' ? each.reduce((x, y) => x + y, 0) : Math.max(...each);
  const t = `غالبًا هياخد حوالي ${approx(total)} (من ردودهم في المحادثة دي).`;
  return lead ? t + ' ' : ' ' + t;
}
function sendLabel() {
  const at = mentionsIn(($('box') && $('box').value) || S.draft);
  if (at.length) return 'ابعت لـ ' + at.map((a) => LABEL[a]).join(' و');
  return S.target === 'all' ? 'ابعت للكل' : 'ابعت لـ ' + (LABEL[S.target] || S.target);
}
function speedOf() {
  const own = ((S.sess && S.sess.settings) || {}).agent_models || {};
  const eff = participants().map((a) => (own[a] || {}).effort || '');
  if (eff.length && eff.every((e) => e === 'low')) return 'fast';
  if (eff.length && eff.every((e) => ['high', 'xhigh', 'max'].includes(e))) return 'deep';
  return 'normal';
}
async function setSpeed(k) {
  const fast = (S.appSt && S.appSt.voice_fast_models) || {};
  const pick = { fast: (a) => ({ model: (fast[a] || {}).model || '', effort: 'low' }), deep: (a) => ({ model: '', effort: a === 'claude' ? 'xhigh' : 'high' }), normal: () => ({ model: '', effort: '' }) }[k];
  const am = Object.fromEntries(AGENTS.map((a) => [a, pick(a)]));
  try {
    await api(`/api/sessions/${S.sid}/settings`, { method: 'PATCH', body: JSON.stringify({ agent_models: am }) });
    S.sess = await api(`/api/sessions/${S.sid}`); S.soDraft = null; keepDraft(); renderComposer(); renderHeader();
    toast({ fast: 'سريع: موديلات أسرع وeffort منخفض من المكالمة الجاية.', normal: 'عادي: زي الإعدادات من المكالمة الجاية.', deep: 'عميق: effort عالي من المكالمة الجاية.' }[k]);
  } catch (e) { toast(e.message, true); }
}
function contextOf(s, events, limit = 8) {
  const msgs = events.filter((e) => (e.type === 'user.message' || e.type === 'agent.message') && e.body && e.body.text).slice(-limit);
  return msgs.map((e) => `${e.type === 'user.message' ? 'طارق' : LABEL[e.sender] || e.sender}: ${stripContract(e.body.text).replace(/\s+/g, ' ').slice(0, 600)}`).join('\n');
}
async function asWork() {
  const text = (($('box') && $('box').value) || '').trim();
  if (!text) { toast('اكتب المطلوب الأول، وبعدين «اعمله كشغل متقسم».', true); return; }
  const s = S.sess, st = s.settings || {};
  const files = (s.artifacts || []).slice(-12).map((a) => a.name).join('، ');
  const request = `${text}\n\n---\nسياق من محادثة «${s.title || ''}» (Agent Studio):\n${contextOf(s, S.events)}${files ? `\nملفات المحادثة: ${files}` : ''}`;
  const crit = (projects().find((x) => x.name === s.project) || {}).criteria || '';
  try {
    const r = await post('/api/sessions', { request, mode: 'team', coordinator: 'auto', attachments: [], acceptance: (s.brief && s.brief.acceptance) || crit,
      settings: { modes: st.modes, web: !!st.web, agent_models: st.agent_models || {} }, sensitive: !!s.sensitive, unenforced_ack: true });
    if (s.project) { try { await api(`/api/sessions/${r.id}`, { method: 'PATCH', body: JSON.stringify({ project: s.project }) }); } catch (_) {} }
    clearTimeout(dT); if ($('box')) $('box').value = ''; pref('draft.' + S.sid, null); S.draft = '';
    toast('بدأ شغل متقسم في محادثة جديدة فيها السياق');
    await loadSessions(); openSession(r.id);
  } catch (e) { toast(e.message, true); }
}
// a call with no activity for a while
const STUCK_AFTER = 600;
function idleFor(taskId, started) {
  let last = started || 0;
  for (let i = S.events.length - 1; i >= 0; i--) { const e = S.events[i]; if (e.task_id === taskId) { last = Math.max(last, e.ts); break; } }
  return last ? Date.now() / 1000 - last : 0;
}
S.stuckSeen = new Set();
setInterval(() => {
  const s = S.sess; if (!s) return;
  let changed = false;
  for (const t of (s.tasks || []).filter((x) => x.status === 'running')) {
    if (idleFor(t.id, t.started) >= STUCK_AFTER && !S.stuckSeen.has(t.id)) { S.stuckSeen.add(t.id); changed = true; notify(`${LABEL[t.agent]} ممكن يكون علِق`, `مفيش نشاط من 10 دقايق في «${s.title || ''}»`, s.id); }
  }
  if (changed) scheduleRender();
}, 30000);
// summary of where things stand, from the agents' own reports
function summaryCard() {
  const s = S.sess; if (!s || (s.live && s.live.busy)) return '';
  const m = boardModel(S.events), who = Object.keys(m.latest);
  if (!who.length) return '';
  const lines = who.map((a) => `<li dir="auto"><b>${esc(LABEL[a] || a)}:</b> ${esc(String(m.latest[a].summary || '(من غير ملخص)').slice(0, 180))}</li>`).join('');
  const next = m.next ? (m.next.who === 'tarek' ? '<b>الدور عليك.</b>' : `اللي بعده: <b>${esc(LABEL[m.next.who] || m.next.who)}</b>.`) : '';
  return `<section class="card sumcard" aria-label="الخلاصة"><h3>الخلاصة لحد دلوقتي</h3><ul>${lines}</ul>
    <div class="sub">${m.open.length ? `${m.open.length} حاجة لسه مفتوحة (شوف اللوحة). ` : 'مفيش حاجة مفتوحة. '}${next} من تقارير الـ agents نفسهم.</div></section>`;
}
// files: live view (sandboxed) and compare with the previous version
const VIEWABLE_RX = /\.(html?|svg|pdf|png|jpe?g|gif|webp)$/i;
function prevOf(a) {
  return ((S.sess && S.sess.artifacts) || []).filter((x) => x.name.toLowerCase() === a.name.toLowerCase() && (x.version || 0) < (a.version || 0))
    .sort((x, y) => (y.version || 0) - (x.version || 0))[0] || null;
}
async function viewFile(id) {
  const a = ((S.sess && S.sess.artifacts) || []).find((x) => x.id === id) || {};
  try {
    const r = await post(`/api/artifacts/${id}/view-ticket`);
    const pdf = /\.pdf$/i.test(a.name || '');
    modal(a.name || 'عرض', `<iframe class="viewer" src="${esc(r.url)}" title="${esc(a.name || '')}"${pdf ? '' : ' sandbox="allow-scripts"'} referrerpolicy="no-referrer"></iframe>
      <p class="sub">الملف بيشتغل هنا معزول: من غير نت ومن غير وصول للبرنامج.</p>`,
      `<a class="tbtn" href="${withToken(`/api/artifacts/${id}/download`)}" download>تنزيل</a>`);
    document.querySelector('.modal').classList.add('wide');
  } catch (e) { toast(e.message, true); }
}
function lineDiff(a, b) {
  const n = a.length, m = b.length;
  if (n * m > 4e6) return [...a.map((t) => ['-', t]), ...b.map((t) => ['+', t])];
  const L = Array.from({ length: n + 1 }, () => new Uint32Array(m + 1));
  for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--) L[i][j] = a[i] === b[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
  const out = []; let i = 0, j = 0;
  while (i < n && j < m) { if (a[i] === b[j]) { out.push([' ', a[i]]); i++; j++; } else if (L[i + 1][j] >= L[i][j + 1]) out.push(['-', a[i++]]); else out.push(['+', b[j++]]); }
  while (i < n) out.push(['-', a[i++]]); while (j < m) out.push(['+', b[j++]]);
  return out;
}
async function diffFiles(newId, oldId) {
  try {
    const [nw, od] = await Promise.all([api(`/api/artifacts/${newId}/preview`), api(`/api/artifacts/${oldId}/preview`)]);
    if (nw.kind !== 'text' || od.kind !== 'text') { toast('المقارنة للملفات النصية بس (md، txt، csv، json، py…).', true); return; }
    const arts = (S.sess && S.sess.artifacts) || [], A = arts.find((x) => x.id === newId) || {}, B = arts.find((x) => x.id === oldId) || {};
    const d = lineDiff(od.text.split('\n'), nw.text.split('\n'));
    const add = d.filter((x) => x[0] === '+').length, del = d.filter((x) => x[0] === '-').length;
    let h = '', same = [];
    const flushSame = () => { if (same.length > 6) h += same.slice(0, 2).map((t) => `<div class="dl">${esc(t)}</div>`).join('') + `<div class="dl gap">… ${same.length - 4} سطر زي ما هما …</div>` + same.slice(-2).map((t) => `<div class="dl">${esc(t)}</div>`).join(''); else h += same.map((t) => `<div class="dl">${esc(t)}</div>`).join(''); same = []; };
    for (const [k, t] of d) { if (k === ' ') { same.push(t); continue; } flushSame(); h += `<div class="dl ${k === '+' ? 'add' : 'del'}">${k} ${esc(t)}</div>`; }
    flushSame();
    modal(`${A.name || ''}: v${B.version} ← v${A.version}`, `<p class="sub">${add} سطر اتضاف، و${del} سطر اتشال.</p><div class="diff" dir="auto">${h || '<div class="dl">مفيش فرق.</div>'}</div>`);
    document.querySelector('.modal').classList.add('wide');
  } catch (e) { toast(e.message, true); }
}
// proposals: write an approved decision to the shared memory
function remembered(pid) { return S.events.some((e) => e.type === 'proposal.remembered' && (e.meta || {}).proposal_id === pid); }
async function rememberProposal(pid, btn) {
  btn.disabled = true;
  try { const r = await post(`/api/sessions/${S.sid}/proposals/${pid}/remember`); toast(r.duplicate ? 'كان محفوظ قبل كده في الذاكرة المشتركة' : 'اتحفظ في الذاكرة المشتركة (.ai-context)'); scheduleRefresh(); }
  catch (e) { toast(PERR[e.code] || e.message, true); btn.disabled = false; }
}
// templates for recurring work: built in, plus Tarek's own (kept on this computer)
const BUILTIN_TPL = [
  { name: 'هيكل قسم', mode: 'team', text: 'ارسم هيكل قسم ___ من آخر SAP sheet: الأقسام، والمسميات، والدرجات، وخطوط التبعية. طلّع ملف Excel وملخص صفحة واحدة للمدير.', acceptance: 'مطابق لآخر SAP sheet؛ المسميات حسب معايير المسميات المعتمدة؛ الدرجات الجديدة F1..X2؛ أي كود قديم يتعلّم عليه' },
  { name: 'مراجعة سياسة', mode: 'review', text: 'راجع السياسة المرفقة: الثغرات، والتناقضات، والمخاطر، واقترح التعديلات بصيغة سياسة مش إجراءات.', acceptance: 'كل ملحوظة بمرجع البند؛ صياغة سياسة مش إجراءات؛ من غير تصنيفات مخترعة' },
  { name: 'مسودة إيميل', mode: 'direct', text: 'اكتب إيميل قصير لـ ___ عن ___.', acceptance: 'يبدأ بـ Hello؛ قصير جدًا؛ لينك مش مرفق؛ من غير أي التزام بالنيابة عني' },
  { name: 'تحديث OKR', mode: 'team', text: 'جهّز تحديث OKR لـ ___ من الملف المرفق: الإنجاز، والمخاطر، والخطوات الجاية.', acceptance: 'الأرقام من الملف بالظبط؛ أسماء الوظائف مش الأشخاص' },
  { name: 'مراجعة كود', mode: 'review', text: 'راجع التغيير ده في ___: الأخطاء، والأمان، والاختبارات الناقصة. الحكم في سطر، وبعدين الأسباب.', acceptance: 'كل ملحوظة بمكانها في الكود ومثال يفشل' },
];
function userTemplates() { try { return JSON.parse(pref('templates') || '[]'); } catch (_) { return []; } }
function allTemplates() { return [...BUILTIN_TPL.map((t) => ({ ...t, builtin: true })), ...userTemplates()]; }
function templatesRow() {
  const all = allTemplates();
  return `<div class="tpls" role="group" aria-label="قوالب"><span class="sub">قوالب:</span>${all.map((t, i) => `<span class="tpl"><button type="button" data-tpl="${i}" title="${esc(t.text)}">${esc(t.name)}</button>${t.builtin ? '' : `<button type="button" class="x" data-tpl-del="${i - BUILTIN_TPL.length}" aria-label="امسح القالب ${esc(t.name)}">×</button>`}</span>`).join('')}</div>`;
}
function useTemplate(i) {
  const t = allTemplates()[i]; if (!t) return;
  S.draft = t.text; if ($('box')) $('box').value = t.text; saveDraftValue();
  S.newOpts = { ...(S.newOpts || defaultOpts()), mode: t.mode || 'auto', acceptance: t.acceptance || '' };
  renderNewBox(); previewRoute();
  const b = $('box'); if (b) { b.focus(); const k = b.value.indexOf('___'); if (k >= 0) b.setSelectionRange(k, k + 3); }
  toast(`القالب «${t.name}»: طريقة الشغل والشروط اتظبطوا، كمّل الفراغات.`);
}
function saveTemplate() {
  keepDraft(); readOpts();
  if (!S.draft.trim()) { toast('اكتب الطلب الأول، وبعدين احفظه كقالب.', true); return; }
  modal('احفظ كقالب', `<label class="sr" for="tplName">اسم القالب</label><input id="tplName" type="text" dir="auto" maxlength="40" placeholder="اسم قصير" style="width:100%;padding:8px;border:1px solid var(--line);border-radius:8px">
    <p class="sub">هيتحفظ الطلب وطريقة الشغل وشروط الإجابة. حط ___ مكان أي حاجة بتتغير كل مرة.</p>`,
    '<button class="tbtn" data-act="close-modal" type="button">إلغاء</button><button class="tbtn pri" data-act="savetpl-yes" type="button">احفظ</button>');
  setTimeout(() => $('tplName') && $('tplName').focus(), 30);
}
function confirmSaveTemplate() {
  const name = (($('tplName') || {}).value || '').trim(); if (!name) { toast('اكتب اسم للقالب', true); return; }
  const o = S.newOpts || defaultOpts();
  const list = userTemplates(); list.push({ name, text: S.draft, mode: o.mode, acceptance: o.acceptance || '' });
  pref('templates', JSON.stringify(list.slice(-30))); closeModal(); renderNewBox(); toast('القالب اتحفظ');
}
function deleteTemplate(i) { const list = userTemplates(); list.splice(i, 1); pref('templates', JSON.stringify(list)); renderNewBox(); }
// projects: a name and the criteria every answer in it must meet (kept in Settings)
function newProject() {
  modal('مشروع جديد', `<label style="display:block;margin-bottom:8px">اسم المشروع<input id="projName" type="text" dir="auto" maxlength="60" style="width:100%;padding:8px;border:1px solid var(--line);border-radius:8px"></label>
    <label style="display:block">شروط ثابتة لأي إجابة في المشروع ده (اختياري)<textarea id="projCrit" rows="4" dir="auto" style="width:100%;padding:8px;border:1px solid var(--line);border-radius:8px" placeholder="مثلًا: مطابق لآخر SAP sheet؛ المسميات حسب المعايير؛ الدرجات الجديدة"></textarea></label>
    <p class="sub">الـ agent اللي بيراجع الإجابة النهائية بيستخدم الشروط دي في كل محادثة جوه المشروع.</p>`,
    '<button class="tbtn" data-act="close-modal" type="button">إلغاء</button><button class="tbtn pri" data-act="newproj-yes" type="button">احفظ</button>');
  setTimeout(() => $('projName') && $('projName').focus(), 30);
}
async function saveProjects(list) { await api('/api/settings', { method: 'PUT', body: JSON.stringify({ projects: list }) }); S.appSt = await api('/api/settings'); }
async function confirmNewProject() {
  const name = (($('projName') || {}).value || '').trim(); if (!name) { toast('اكتب اسم المشروع', true); return; }
  try { await saveProjects([...projects(), { name, criteria: ($('projCrit') || {}).value || '' }]); closeModal(); S.proj = name; pref('proj', name); renderSessList(); toast('المشروع اتعمل'); }
  catch (e) { toast(e.message, true); }
}
function moveToProject(sid) {
  const s = S.sessions.find((x) => x.id === sid) || (S.sess && S.sess.id === sid ? S.sess : {});
  modal('انقل لمشروع', `<label style="display:block">المشروع${selHtml('moveProj', s.project || '', [['', 'من غير مشروع'], ...projects().map((x) => [x.name, x.name])])}</label>
    <label style="display:block;margin-top:8px">أو مشروع جديد<input id="moveProjNew" type="text" dir="auto" maxlength="60" style="width:100%;padding:8px;border:1px solid var(--line);border-radius:8px"></label>`,
    `<button class="tbtn" data-act="close-modal" type="button">إلغاء</button><button class="tbtn pri" data-act="moveproj-yes" data-for="${esc(sid)}" type="button">انقل</button>`);
}
async function confirmMoveProject(sid) {
  const fresh = (($('moveProjNew') || {}).value || '').trim();
  const name = fresh || ($('moveProj') || {}).value || '';
  try {
    if (fresh && !projects().some((x) => x.name.toLowerCase() === fresh.toLowerCase())) await saveProjects([...projects(), { name: fresh, criteria: '' }]);
    await api(`/api/sessions/${sid}`, { method: 'PATCH', body: JSON.stringify({ project: name }) });
    closeModal(); if (S.sess && S.sess.id === sid) S.sess.project = name; await loadSessions(); renderWs(true); toast(name ? `اتنقلت لـ «${name}»` : 'اتشالت من المشروع');
  } catch (e) { toast(e.message, true); }
}
// continue in a new conversation that starts with this one's context
async function continueInNew(sid) {
  let s = S.sess && S.sess.id === sid ? S.sess : null, evs = s ? S.events : null;
  try { if (!s) { s = await api(`/api/sessions/${sid}`); evs = await api(`/api/sessions/${sid}/events`); } } catch (e) { toast(e.message, true); return; }
  const fin = [...evs].reverse().find((e) => e.type === 'final.result') || [...evs].reverse().find((e) => e.type === 'agent.message' && e.body && e.body.text);
  const req = (s.original_brief && s.original_brief.request) || '';
  const files = (s.artifacts || []).slice(-12).map((a) => a.name).join('، ');
  const draft = `كمّل على محادثة «${s.title || ''}».\n\nالطلب الأصلي:\n${req.slice(0, 800)}\n\nآخر نتيجة:\n${stripContract((fin && fin.body && fin.body.text) || '').slice(0, 1500)}${files ? `\n\nالملفات: ${files}` : ''}\n\nالمطلوب دلوقتي: `;
  pref('draft.new', draft);
  S.newOpts = { ...defaultOpts(), project: s.project || '', acceptance: (projects().find((x) => x.name === s.project) || {}).criteria || '' };
  newConversation();
  setTimeout(() => { const b = $('box'); if (b) { b.focus(); b.setSelectionRange(b.value.length, b.value.length); b.scrollTop = b.scrollHeight; } }, 60);
}
// notifications (this computer; Electron shows them as Windows notifications)
S.notify = pref('notify') === '1';
async function toggleNotify() {
  if (S.notify) { S.notify = false; pref('notify', '0'); toast('الإشعارات اتقفلت'); renderInbox(); if (S.view === 'settings') renderSettings(); return; }
  if (!('Notification' in window)) { toast('الإشعارات مش متاحة هنا', true); return; }
  const p = Notification.permission === 'granted' ? 'granted' : await Notification.requestPermission();
  if (p !== 'granted') { toast('الإشعارات ماتسمحتش', true); return; }
  S.notify = true; pref('notify', '1'); toast('الإشعارات شغالة'); renderInbox(); if (S.view === 'settings') renderSettings();
}
function notify(title, body, sid) {
  if (!S.notify || !('Notification' in window) || Notification.permission !== 'granted') return;
  if (!document.hidden && sid && S.sid === sid && S.view === 'session') return;
  try { const n = new Notification(title, { body, tag: (sid || 'studio') + title }); n.onclick = () => { window.focus(); if (sid) openSession(sid); n.close(); }; } catch (_) {}
}
function statusNotice(x, was) {
  const t = x.title || 'محادثة';
  if (ACTIVE.includes(was) && !ACTIVE.includes(x.status)) notify(`خلصت: ${t}`, statusWord(x)[0], x.id);
  else if (x.status === 'awaiting_confirmation') notify(`مستنية تأكيدك: ${t}`, 'الخطة محتاجة موافقتك قبل ما تبدأ', x.id);
}
// everything waiting on Tarek, across all conversations
async function loadInbox() {
  const prev = S.inbox ? S.inbox.count : null;
  try { S.inbox = await api('/api/inbox'); } catch (_) { return; }
  if (prev != null && S.inbox.count > prev) notify('حاجة جديدة مستنياك', `${S.inbox.count} حاجة مستنية قرارك في Agent Studio`, '');
  renderInbox(); renderRailState();
  if (S.view === 'home' && $('homeKpis')) renderHomeLists();
}
function renderInbox() {
  const box = $('homeInbox'); if (!box || S.view !== 'home') return;
  const ib = S.inbox || { waiting: [], proposals: [], failed: [], count: 0 };
  const nbtn = `<button class="tbtn" data-act="notify" type="button" aria-pressed="${S.notify}">${S.notify ? 'الإشعارات شغالة' : 'شغّل الإشعارات'}</button>`;
  if (!ib.count) { box.innerHTML = `<div class="sec-h"><h3>مستنياك</h3><span class="sub">مفيش حاجة مستنياك دلوقتي.</span>${nbtn}</div>`; return; }
  const WS = { awaiting_confirmation: 'مستنية تأكيدك قبل ما تبدأ', paused: 'متوقفة مؤقتًا', interrupted: 'اتقطعت لما البرنامج اتقفل' };
  const rows = [
    ...ib.waiting.map((w) => `<button class="ibx w" type="button" data-inbox-open="${esc(w.session_id)}|props"><b dir="auto">${esc(w.title || 'محادثة')}</b><span>${esc(WS[w.status] || w.status)}</span></button>`),
    ...ib.proposals.map((p) => `<button class="ibx w" type="button" data-inbox-open="${esc(p.session_id)}|props"><b dir="auto">${esc(p.title || 'اقتراح')}</b><span>اقتراح من ${esc(LABEL[p.author] || p.author || '')} · ${esc(p.session_title || '')}</span></button>`),
    ...ib.failed.map((f) => `<button class="ibx bad" type="button" data-inbox-open="${esc(f.session_id)}|"><b>${esc(LABEL[f.agent] || f.agent)} ${esc(TASK_WORD[f.status] || f.status)}</b><span dir="auto">${esc(f.session_title || '')} · ${esc(when(f.ended || 0))}</span></button>`),
  ];
  box.innerHTML = `<div class="sec-h"><h3>مستنياك (${ib.count})</h3>${nbtn}</div><div class="inbox">${rows.join('')}</div>`;
}
// usage per agent: today and the last 7 days
async function loadUsage() { try { S.usage = await api('/api/usage'); } catch (_) { return; } renderUsage(); }
setInterval(() => { if (S.view === 'home') loadUsage(); }, 60000);
function renderUsage() {
  const box = $('homeUsage'); if (!box || S.view !== 'home') return;
  if (!S.usage) { box.innerHTML = ''; loadUsage(); return; }
  const u = S.usage, lim = S.limits || {};
  const cell = (x) => x ? `${x.calls} مكالمة · ${dur(x.seconds)}${x.tokens ? ` · ${Math.round(x.tokens / 1000).toLocaleString('en')}K tokens` : ''}` : '–';
  box.innerHTML = `<div class="sec-h"><h3>الاستهلاك</h3><span class="sub">من سجل المكالمات على الجهاز ده؛ الـ tokens زي ما كل agent قال.</span></div>
    <div class="usage"><table class="plain"><tr><th>Agent</th><th>النهارده</th><th>آخر 7 أيام</th><th>الحد</th></tr>${AGENTS.map((a) => `<tr><td><b>${LABEL[a]}</b></td><td>${cell(u.today[a])}</td><td>${cell(u.week[a])}</td><td>${lim[a] ? `<span class="badge warn">خلص لحد ${esc(new Date(lim[a].until * 1000).toLocaleString('ar-EG', { weekday: 'short', hour: '2-digit', minute: '2-digit' }))}</span>` : '<span class="badge ok">متاح</span>'}</td></tr>`).join('')}</table></div>`;
}

// ---------------------------------------------------------------- events
document.addEventListener('click', async (ev) => {
  const t = ev.target.closest('button, a');
  if (t && t.matches('a[data-agentfile]')) { ev.preventDefault(); return openAgentFile(t.getAttribute('data-agentfile')); }
  if (S.menuFor && !ev.target.closest('.sess-menu') && !ev.target.closest('.more')) { S.menuFor = null; renderSessList(); }
  if (S.pop && !ev.target.closest('#sessPop') && !(t && t.dataset.act === 'opts')) { S.pop = false; renderSessPop(); }
  if (!t || t.closest('.rich')) return;     // inside rendered agent text only ordinary link navigation happens
  const d = t.dataset;
  if (S.view === 'settings' && t.closest('#vSettings') && settingsClick(t)) return;
  if (d.pal != null) return runPal(Number(d.pal));
  if (d.speed) return setSpeed(d.speed);
  if (d.view) return viewFile(d.view);
  if (d.diff) { const [n, o] = d.diff.split('|'); return diffFiles(n, o); }
  if (d.remember) return rememberProposal(d.remember, t);
  if (d.tpl != null) return useTemplate(Number(d.tpl));
  if (d.tplDel != null) { deleteTemplate(Number(d.tplDel)); return; }
  if (d.projFilter != null) { S.proj = d.projFilter; pref('proj', S.proj || null); renderSessList(); return; }
  if (d.inboxOpen) { const [sid, tab] = d.inboxOpen.split('|'); await openSession(sid); if (tab) setWs(true, tab); return; }
  if (d.mention) return pickMention(d.mention);
  if (d.kpi != null) { S.kpi = S.kpi === d.kpi || d.kpi === 'all' ? '' : d.kpi; renderSessList(); return; }
  if (d.sessMenu) { S.menuFor = S.menuFor === d.sessMenu ? null : d.sessMenu; renderSessList(); return; }
  if (d.sessAct) {
    const sid = d.for, s = S.sessions.find((x) => x.id === sid) || {};
    S.menuFor = null;
    if (d.sessAct === 'pin') { try { await api(`/api/sessions/${sid}`, { method: 'PATCH', body: JSON.stringify({ pinned: !s.pinned }) }); loadSessions(); } catch (e) { toast(e.message, true); } return; }
    if (d.sessAct === 'rename') return renameSession(sid);
    if (d.sessAct === 'delete') return deleteSessions([sid]);
    if (d.sessAct === 'project') return moveToProject(sid);
    if (d.sessAct === 'continue') return continueInNew(sid);
  }
  if (t.id === 'btnSelect') { S.selecting = !S.selecting; S.selected = new Set(); S.menuFor = null; renderSessList(); return; }
  if (t.id === 'btnSelAll') { S.selected = S.selected.size === S.sessions.length ? new Set() : new Set(S.sessions.map((s) => s.id)); renderSessList(); return; }
  if (t.id === 'btnSelDelete') { if (S.selected.size) deleteSessions([...S.selected]); return; }
  if (S.selecting && d.sid) { S.selected.has(d.sid) ? S.selected.delete(d.sid) : S.selected.add(d.sid); renderSessList(); return; }
  if (d.gvoicePlay) {
    const a = d.gvoicePlay; t.disabled = true;
    try {
      const r = await fetch('/api/voice/gemini_sample', { method: 'POST', headers: { 'X-Studio-Token': TOKEN, 'Content-Type': 'application/json' }, body: JSON.stringify({ agent: a, name: $('setGv_' + a).value }) });
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
      VM.stopPlayback(); const au = new Audio(URL.createObjectURL(await r.blob())); VM.preview = au; au.play();
    } catch (e) { toast('الصوت: ' + e.message, true); }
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
    } catch (e) { toast('الصوت: ' + e.message, true); }
    t.disabled = false; return;
  }
  if (d.sid) return openSession(d.sid);
  if (d.example) { S.draft = d.example; saveDraftValue(); renderNewBox(); previewRoute(); $('box').focus(); return; }
  if (d.target) { keepDraft(); S.target = d.target; renderComposer(); $('box').focus(); return; }
  if (d.expand) { const it = model().items.find((item) => item.task === d.expand); const open = S.expanded.has(d.expand) || (it && S.liveRendered.has(it.task) && !S.expanded.has('closed:' + d.expand)); if (open) { S.expanded.delete(d.expand); S.expanded.add('closed:' + d.expand); } else { S.expanded.delete('closed:' + d.expand); S.expanded.add(d.expand); } renderConv(); return; }
  if (d.unatt != null) { keepDraft(); (S.sid ? S.msgAtts : S.newAtts).splice(Number(d.unatt), 1); S.sid ? renderComposer() : renderNewBox(); return; }
  if (d.ws) { setWs(true, d.ws); return; }
  if (d.jump) return jumpTo(Number(d.jump));
  if (d.replyto) { keepDraft(); S.replyTo = Number(d.replyto); if (S.view !== 'session') setView('session'); if (NARROW.matches && S.wsOpen) setWs(false, null, false); renderComposer(); $('box').focus(); return; }
  if (d.pin) return pinProposal(d.pin, d.pinTask);
  if (d.decide) { const [pid, st] = d.decide.split('|'); return decide(pid, st, t); }
  if (d.agent) { S.focusAgent = d.agent; setWs(true, 'details'); return; }
  if (d.preview) return previewFile(d.preview);
  if (d.copy) { copyText(d.copy, 'اتنسخ'); return; }
  if (d.copyreply) { copyText(REPLY_TEXT.get(d.copyreply) || '', 'الرد اتنسخ'); return; }
  if (d.stopReply || d.retryReply) {
    t.disabled = true;
    try { await post(`/api/sessions/${S.sid}/tasks/${d.stopReply || d.retryReply}/${d.stopReply ? 'stop' : 'retry-reply'}`, {}); }
    catch (e) { toast(e.message, true); t.disabled = false; }
    return;
  }
  if (d.retry) {
    t.disabled = true;
    try { const r = await post(`/api/sessions/${S.sid}/tasks/${d.retry}/retry`, { agent: d.retryAgent || null }); toast(`${LABEL[r.agent] || r.agent} بيعيدها`); }
    catch (e) { toast(e.message, true); t.disabled = false; }
    return;
  }
  if (d.check) return testAgent(d.check, t);
  if (d.openfolder) { try { await post(`/api/artifacts/${d.openfolder}/open-folder`); } catch (e) { toast(e.message, true); } return; }
  if (d.openNative) {
    const [a, id, variant] = d.openNative.split('|');
    try { const r = await post(`/api/sessions/${S.sid}/native/open`, { agent: a, native_id: id, variant }); toast(`اتفتحت في شباك جديد: ${r.command}`); }
    catch (e) { toast(e.message, true); }
    return;
  }
  switch (d.act) {
    case 'start': return startSession();
    case 'send': return sendMessage();
    case 'attach': keepDraft(); return pickFiles();
    case 'voice': return VM.on ? VM.stop() : VM.start();
    case 'opts': S.pop = !S.pop; renderSessPop(true); return;
    case 'newopts': if ($('optsPanel')) readOpts(); S.newPop = !S.newPop; t.setAttribute('aria-expanded', String(S.newPop)); $('newPop').hidden = !S.newPop; renderNewPop(true); return;
    case 'hold': return S.hold ? releaseHold() : (keepDraft(), S.hold = true, renderComposer(), $('box') && $('box').focus());
    case 'unreply': S.replyTo = null; keepDraft(); renderComposer(); return;
    case 'newconv': return newConversation();
    case 'applySessOpts': return applySessOpts();
    case 'stop': return control('cancel');
    case 'stopmandate': return control('stop_mandate');
    case 'steer': return sendSteer();
    case 'finish': return control('synthesize');
    case 'pause': return control('pause');
    case 'resume': return control('resume');
    case 'confirm': return control('confirm');
    case 'copy-final': { const f = model().final; copyText(stripContract((f && f.body && f.body.text) || ''), 'الإجابة النهائية اتنسخت'); return; }
    case 'save-settings': return saveSettings();
    case 'pin-yes': return confirmPin();
    case 'aswork': return asWork();
    case 'savetpl': return saveTemplate();
    case 'savetpl-yes': return confirmSaveTemplate();
    case 'newproj': return newProject();
    case 'newproj-yes': return confirmNewProject();
    case 'moveproj-yes': return confirmMoveProject(d.for);
    case 'notify': return toggleNotify();
    case 'delete':
      modal('تمسح المحادثة دي؟', '<p>هتتشال من Agent Studio. الملفات اللي اتحفظت بتفضل في فولدر الملفات، ونسخة كل agent بتفضل في التاريخ بتاعه.</p>',
        '<button class="tbtn" data-act="close-modal" type="button">سيبها</button><button class="tbtn stop" data-act="delete-yes" type="button">امسح</button>');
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
function saveDraftValue() { pref(draftKey(), S.draft || null); }
let dT = null;
document.addEventListener('input', (ev) => {
  const el = ev.target;
  if (el.id === 'box') {
    el.style.height = 'auto'; el.style.height = Math.min(el.scrollHeight, 220) + 'px';
    el.setAttribute('dir', dirOf(el.value) === 'rtl' ? 'rtl' : 'auto');
    updateMentionPop();
    if ($('msgHint')) $('msgHint').textContent = composerHint(); if ($('sendBtn') && !S.hold) $('sendBtn').textContent = sendLabel();
    clearTimeout(dT); dT = setTimeout(saveDraft, 300);
    if (!S.sid) previewRoute();
  }
  if (el.id === 'homeSearch') { S.q = el.value; clearTimeout(S._qT); S._qT = setTimeout(loadSessions, 250); }
  if (el.id === 'palIn') { PAL.idx = 0; renderPal(); }
});
document.addEventListener('change', (ev) => {
  const el = ev.target;
  if (el.id === 'homeSort') { S.sort = el.value; pref('sort', S.sort); renderSessList(); return; }
  if (el.dataset && el.dataset.checkSid) { el.checked ? S.selected.add(el.dataset.checkSid) : S.selected.delete(el.dataset.checkSid); renderSessList(); return; }
  if (el.closest && el.closest('#sessOptsForm')) { readSessDraft(); if (/^soMode_/.test(el.id)) renderSessPop(true); return; }
  if (el.closest && el.closest('#optsPanel')) { readOpts(); keepDraft(); if (['optSens', 'optMode_codex', 'optMode_claude', 'optMode_agy'].includes(el.id)) renderNewPop(true); previewRoute(); }
});
document.addEventListener('keydown', (ev) => {
  if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'k') { ev.preventDefault(); $('pal').hidden ? openPal() : closePal(); return; }
  if (!$('pal').hidden && ev.target.id === 'palIn') {
    if (ev.key === 'ArrowDown' || ev.key === 'ArrowUp') { ev.preventDefault(); const n = PAL.items.length; if (n) { PAL.idx = (PAL.idx + (ev.key === 'ArrowDown' ? 1 : n - 1)) % n; renderPal(); } return; }
    if (ev.key === 'Enter') { ev.preventDefault(); runPal(PAL.idx); return; }
  }
  if (ev.target.id === 'box' && MP.open) {
    if (ev.key === 'ArrowDown' || ev.key === 'ArrowUp') { ev.preventDefault(); MP.idx = (MP.idx + (ev.key === 'ArrowDown' ? 1 : MP.items.length - 1)) % MP.items.length; updateMentionPop(); return; }
    if (ev.key === 'Enter' || ev.key === 'Tab') { ev.preventDefault(); pickMention(MP.items[MP.idx][0]); return; }
    if (ev.key === 'Escape') { ev.preventDefault(); MP.open = false; $('mentionPop').hidden = true; return; }
  }
  if (ev.target.id === 'box' && ev.key === 'Enter' && !ev.shiftKey && !ev.isComposing) { ev.preventDefault(); S.sid && S.view === 'session' ? sendMessage() : startSession(); }
  if (ev.key === 'Escape') {
    if (!$('pal').hidden) closePal(); else if ($('modalBg').classList.contains('open')) closeModal(); else if (S.pop) { S.pop = false; renderSessPop(); }
    else if (S.replyTo) { S.replyTo = null; keepDraft(); renderComposer(); } else if (NARROW.matches && S.wsOpen) setWs(false, null, false);
    else if (document.body.classList.contains('focus')) toggleFocus();
  }
});
$('goHome').onclick = () => setView('home');
$('goSession').onclick = () => { if (S.sid) setView('session'); };
$('goNew').onclick = newConversation;
$('goPal').onclick = () => openPal();
$('topSearch').onclick = () => openPal();
$('goTheme').onclick = toggleTheme;
$('goSettings').onclick = () => openSettings();
$('btnFocus').onclick = toggleFocus;
$('btnWs').onclick = () => setWs(!S.wsOpen);
$('wsClose').onclick = () => setWs(false, null, false);
$('scrim').onclick = () => setWs(false, null, false);
function goClassic() { try { localStorage.setItem('as.ui', 'classic'); } catch (_) {} location.href = '/' + (S.sid ? '#' + S.sid : ''); }
$('btnClassic').onclick = (e) => { e.preventDefault(); goClassic(); };
$('pal').onclick = (e) => { if (e.target === $('pal')) closePal(); };
$('modalClose').onclick = closeModal;
$('modalBg').onclick = (e) => { if (e.target === $('modalBg')) closeModal(); };
$('jump').onclick = () => { S.nearBottom = true; scrollBottom(); };
$('conv').addEventListener('scroll', () => {
  const c = $('conv'); const near = c.scrollHeight - c.scrollTop - c.clientHeight < 80;
  S.nearBottom = near; $('jump').hidden = near || !S.sid;
});
NARROW.addEventListener('change', () => setWs(!NARROW.matches && pref('wsHidden') !== '1', null, false));
// ---------------------------------------------------------------- voice mode
// Hands-free: listens all the time while on; a phrase ends after ~0.9 s of silence; the recording (16 kHz WAV) goes to
// the LOCAL speech worker; the text is sent as a normal message (mentions work by voice too). Replies are spoken in
// each agent's own voice in arrival order. Speaking while an agent talks stops it (barge-in).
const VM = { hold: new Set(), on: false, state: 'off', fromSeq: 0, queue: [], playing: null, preview: null, level: 0, ctx: null, stream: null, node: null,
  buf: [], pre: [], hearing: false, loud: 0, quiet: 0, floor: 0.01, speaker: '' };
const VOICE_WORDS = () => ({ listening: 'بسمعك… اتكلم عادي', hearing: 'سامعك…', thinking: 'بحوّل كلامك لنص…',
  speaking: `${LABEL[VM.speaker] || ''} بيتكلم (اتكلم عشان تقاطعه)` });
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
  } catch (e) { toast('الميكروفون مش متاح: ' + e.message, true); return; }
  VM.ctx = new AudioContext();
  const src = VM.ctx.createMediaStreamSource(VM.stream);
  VM.node = VM.ctx.createScriptProcessor(2048, 1, 1);
  VM.node.onaudioprocess = (ev) => VM.onAudio(ev.inputBuffer.getChannelData(0));
  src.connect(VM.node); VM.node.connect(VM.ctx.destination);
  VM.on = true; VM.state = 'listening'; VM.fromSeq = S.lastSeq; VM.queue = []; VM.hold.clear();
  rerenderInput();
};
VM.stop = function () {
  VM.on = false; VM.state = 'off'; VM.stopPlayback(); VM.queue = []; VM.hold.clear();
  try { VM.node && VM.node.disconnect(); } catch (_) {}
  try { VM.ctx && VM.ctx.close(); } catch (_) {}
  if (VM.stream) VM.stream.getTracks().forEach((t) => t.stop());
  VM.stream = VM.ctx = VM.node = null; VM.hearing = false; VM.buf = []; VM.pre = [];
  rerenderInput();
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
      if (S.sid && S.view === 'session') await sendMessage(); else await startSession();
    }
  } catch (e) { toast('الصوت: ' + e.message, true); }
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


function rerenderInput() { keepDraft(); if (S.sid && S.view === 'session') renderComposer(); else renderNewBox(); }
function renderAll() { renderHeader(); renderConv(); if (S.view === 'session' && S.sid) renderComposer(); if (S.view === 'home') renderHome(); renderWs(); tickElapsed(); }
(async function init() {
  setWs(!NARROW.matches && pref('wsHidden') !== '1', null, false);
  setView('home');
  renderAll();
  await Promise.all([loadSessions(), loadHealth()]);
  const sid = location.hash.slice(1) || new URLSearchParams(location.search).get('sid');
  if (sid && S.sessions.some((s) => s.id === sid)) openSession(sid, false);
  setInterval(() => { if (!S.sid || !(S.sess && S.sess.live && S.sess.live.busy)) loadSessions(); }, 15000);
})();
