// Agent Studio v3 "Chapters" (Arabic, RTL; layout mirrors for LTR). Built around the work itself:
// sidebar (navigate) | chapters, one per turn of the conversation (read and act) | inspector on demand (diagnose).
// Every contribution is one real agent call and every badge comes from a recorded event; nothing here is sample data.
import { marked } from '/static/vendor/marked.esm.js';
import DOMPurify from '/static/vendor/purify.es.mjs';
import { openTeams, renderTeamRun } from './teams.js';
import { animateCompanion } from './companion-motion.js';

const TOKEN = document.querySelector('meta[name=studio-token]').content;
const FIXTURE = document.querySelector('meta[name=studio-fixture]').content === '1';
const AGENTS = ['claude', 'codex', 'agy', 'hermes', 'kimi'];   // Hermes and Kimi: full members (10-Nov)
const LABEL = { claude: 'Claude', codex: 'Codex', agy: 'agy', deepseek: 'DeepSeek', hermes: 'Hermes', kimi: 'Kimi', you: 'إنت', all: 'الكل', router: 'Agent Studio' };
const INI = { claude: 'C', codex: 'X', agy: 'A', deepseek: 'D', hermes: 'H', kimi: 'K', you: 'ط' };
// 10-Nov: DeepSeek is optional (turned on with a saved key); while on it has the same permissions as the others
const DSERR = { deepseek_private: 'DeepSeek مبيدخلش المحادثات الحساسة ولا اللي على الذاكرة بس.', deepseek_off: 'DeepSeek مقفول؛ افتحه من الإعدادات > متقدم.',
  deepseek_nokey: 'مفتاح DeepSeek لسه متحفظش على الجهاز.', deepseek_missing: 'DeepSeek مش متسطب على الجهاز ده.' };
function dsOk(s) { return !!(S.ds && S.ds.ready) && !(s && (s.sensitive || s.retention === 'ephemeral')); }
const ACTIVE = ['created', 'running', 'paused', 'awaiting_confirmation'];
const SESSION_WORD = {
  created: ['بيبدأ', 'run'], running: ['شغالة', 'run'], paused: ['متوقفة مؤقتًا', 'warn'], awaiting_confirmation: ['مستنياك', 'warn'],
  verified: ['خلصت · اتراجعت', 'ok'], checked_with_gaps: ['خلصت · اتراجع جزء منها', 'warn'], completed_unverified: ['خلصت · من غير مراجعة', 'mute'],
  partial: ['خلصت بنواقص', 'warn'], blocked: ['متوقفة', 'bad'], failed: ['فشلت', 'bad'], cancelled: ['اتوقفت', 'mute'], interrupted: ['اتقطعت', 'warn'],
};
const TASK_WORD = { queued: 'مستني', running: 'شغال', completed: 'خلص', partial: 'خلص جزء', blocked: 'متوقف', failed: 'فشل', timeout: 'خلص وقته', cancelled: 'اتوقف', interrupted: 'النتيجة مش معروفة' };
const S = { sessions: [], q: '', sid: null, sess: null, events: [], lastSeq: 0, es: null, view: 'home', wsTab: 'agents', focusAgent: null,
  expanded: new Set(), liveRendered: new Set(), target: 'all', newAtts: [], msgAtts: [], health: null, nearBottom: true, native: null,
  routeText: '', scrolledFinal: new Set(), draft: '', newOpts: null, replyTo: null, pop: false, newPop: false,
  wsOpen: false, detOpen: new Set(), chOpen: new Map(), compare: new Set(), filter: 'all', askFull: new Set(), outOpen: false, cmore: false, moreOpen: false, sideAll: false, curChap: '' };
const $ = (id) => document.getElementById(id);

// ---------------------------------------------------------------- helpers
function esc(s) { return String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])); }
// 11-Nov (Tarek: "انا استخدم توقيت القاهرة - صيغة 12 H"): Cairo time, 12-hour, Latin digits like the rest of the app
const TZ = 'Africa/Cairo';
const CLOCK_FMT = new Intl.DateTimeFormat('en-US', { timeZone: TZ, hour: 'numeric', minute: '2-digit', hour12: true });
function hm12(h, m) { return `${h % 12 || 12}:${String(m).padStart(2, '0')} ${h < 12 ? 'ص' : 'م'}`; }
function clockOf(d) {
  const p = Object.fromEntries(CLOCK_FMT.formatToParts(d).map((x) => [x.type, x.value]));
  return `${p.hour}:${p.minute} ${p.dayPeriod === 'PM' ? 'م' : 'ص'}`;
}
function clock(ts) { return ts ? clockOf(new Date(ts * 1000)) : ''; }
function hhmm12(t) { const m = /^(\d{1,2}):(\d{2})/.exec(String(t || '')); return m ? hm12(+m[1], +m[2]) : String(t || ''); }
function dayClock(ts) { const d = new Date(ts * 1000); return `${d.toLocaleDateString(document.documentElement.lang === 'en' ? 'en-GB' : 'ar-EG', { weekday: 'short', timeZone: TZ })} ${clockOf(d)}`; }
function stamp12(ts) { const d = new Date(ts * 1000); return `${d.toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric', timeZone: TZ })} ${clockOf(d)}`; }
function when(ts) {
  const d = new Date(ts * 1000), now = new Date();
  return d.toDateString() === now.toDateString() ? clock(ts) : d.toLocaleDateString('ar-EG', { day: 'numeric', month: 'short', timeZone: TZ });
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
    let det = null;
    try { const j = await r.json(); code = j.error || ''; det = j.detail && typeof j.detail === 'object' ? j.detail : null;
      m = (typeof j.detail === 'string' ? j.detail : '') || (det && det.message) || j.error || m; code = code || (det && det.code) || ''; } catch (_) {}
    if (DSERR[m]) { code = m; m = DSERR[m]; }
    const e = new Error(m); e.code = code; e.status = r.status; e.detail = det; throw e;   // 09-Nov: keep field errors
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
  div.innerHTML = DOMPurify.sanitize(marked.parse(protectPaths(src)), { ADD_ATTR: ['dir', 'start'], ALLOW_DATA_ATTR: false,
    FORBID_TAGS: ['style', 'form', 'input', 'button', 'select', 'textarea'], FORBID_ATTR: ['id', 'name'] });
  div.querySelectorAll('p,li,h1,h2,h3,h4,h5,h6,blockquote,td,th,dt,dd,ol,ul').forEach((el) => el.setAttribute('dir', dirOf(el.textContent)));
  div.querySelectorAll('table').forEach((t) => { t.setAttribute('dir', dirOf(t.textContent)); const w = document.createElement('div'); w.className = 'tbl'; t.replaceWith(w); w.appendChild(t); });
  div.querySelectorAll('pre,code').forEach((c) => c.setAttribute('dir', 'ltr'));
  div.querySelectorAll('a').forEach((a) => {
    let href = a.getAttribute('href') || '';
    if (href.startsWith('#agentpath=')) { try { href = decodeURIComponent(href.slice(11)); } catch (_) { href = ''; } }
    if (href && !/^(https?:|mailto:)/i.test(href)) {   // a file the agent names (./x.md, a full path): open it in the app
      let name = href.replace(/[`<>]/g, '').replace(/\\/g, '/').split('/').pop().split(/[?#]/)[0];
      try { name = decodeURIComponent(name); } catch (_) {}
      a.setAttribute('href', '#'); a.setAttribute('data-agentfile', name); a.title = 'افتح ' + name; a.classList.add('flink');
      const full = toPath(href);   // 12-Nov: file:///C:/... or C:\... in a markdown link opens that exact file
      if (/^[A-Za-z]:\\/.test(full)) a.setAttribute('data-agentpath', full);
      return;
    }
    a.target = '_blank'; a.rel = 'noopener noreferrer';
  });
  linkify(div);
  div.setAttribute('dir', dirOf(div.textContent));
  return div.outerHTML;
}
// 12-Nov (Tarek: "اضف خاصية تحويل الروابط الي روابط قابلة للضغط عليها"): addresses and file paths in a reply open on click
const URL_ONE = /^https?:\/\/[^\s<>"']+$/i;
const PATH_ONE = /^(?:[A-Za-z]:[\\/]|\.{0,2}[\\/]|~[\\/])?(?:[^\\/:*?"<>|\r\n]+[\\/])*[^\\/:*?"<>|\r\n]+\.[A-Za-z0-9]{1,5}$/;
// a full Windows path, with back or forward slashes, optionally as a file:/// address (12-Nov)
const PATH_IN = /(?:file:\/\/\/?)?[A-Za-z]:[\\/](?:[^\\/\r\n<>:"|?*`]+[\\/])*[^\\/\r\n<>:"|?*`]+?\.[A-Za-z0-9]{1,5}(?![A-Za-z0-9])/gi;
const FILE_URL = /^file:\/\/\/?[A-Za-z]:[\\/]/i;
function toPath(t) {
  let p = String(t || '').trim().replace(/^[`<]+|[`>]+$/g, '').replace(/^file:\/\/\/?/i, '');
  try { p = decodeURIComponent(p); } catch (_) {}
  return /^[A-Za-z]:[\\/]/.test(p) ? p.replace(/\//g, '\\') : p;
}
// a Windows path in plain text is marked as code before formatting, so \_ in it is not eaten as an escape.
// 12-Nov (Tarek, screenshot: "حل مشكلة الروابط التي لا تعمل"): never inside a markdown link target such as
// [PowerPoint](<C:/.../Deck.pptx>) or an <C:/...> address; backticks there broke the link ("not one of this
// conversation's files")
// A Windows path as a link target ("C:/..." looks like an unknown "c:" scheme) is dropped by the sanitizer, so it
// travels as "#agentpath=<encoded path>" and the anchor pass below turns it back into a file link.
const LINK_TARGET = /^\]\(<?([^>)\n]*)>?\)$/;
function safeTarget(part) {
  const m = part.match(LINK_TARGET), p = m ? toPath(m[1]) : '';
  return /^[A-Za-z]:\\/.test(p) ? '](#agentpath=' + encodeURIComponent(p) + ')' : part;
}
function protectPaths(src) {
  return String(src || '').split(/(```[\s\S]*?```|`[^`\n]*`|\]\(<[^>\n]*>\)|\]\([^)\n]*\)|<(?:file:\/\/\/?)?[A-Za-z]:[\\/][^>\n]*>)/i).map((part, i) => {
    if (!(i % 2)) return part.replace(PATH_IN, (m) => '`' + m + '`');
    if (part.startsWith('](')) return safeTarget(part);
    if (part.startsWith('<')) { const p = toPath(part); return '[' + p.split('\\').pop() + '](#agentpath=' + encodeURIComponent(p) + ')'; }
    return part;
  }).join('');
}
function fileLink(path) {
  path = toPath(path);
  const a = document.createElement('a');
  const name = path.replace(/\\/g, '/').split('/').pop();
  a.href = '#'; a.className = 'flink'; a.setAttribute('data-agentfile', name); a.title = 'افتح ' + name;
  if (/^[A-Za-z]:[\\/]/.test(path)) a.setAttribute('data-agentpath', path);
  return a;
}
function linkify(div) {
  div.querySelectorAll('code').forEach((c) => {
    if (c.closest('pre, a')) return;
    const t = c.textContent.trim();
    if (URL_ONE.test(t)) {
      const a = document.createElement('a'); a.href = t; a.target = '_blank'; a.rel = 'noopener noreferrer';
      c.replaceWith(a); a.appendChild(c);
    } else if (t.length < 600 && (FILE_URL.test(t) || (PATH_ONE.test(t) && /[\\/]|\.(html?|pdf|docx|xlsx|pptx|csv|md|txt|json|png|jpe?g|svg)$/i.test(t)))) {
      const a = fileLink(t); c.replaceWith(a); a.appendChild(c);
    }
  });
  const walk = document.createTreeWalker(div, NodeFilter.SHOW_TEXT, { acceptNode: (n) => (n.parentElement.closest('a, code, pre') ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT) });
  const hits = [];
  while (walk.nextNode()) { PATH_IN.lastIndex = 0; if (PATH_IN.test(walk.currentNode.nodeValue)) hits.push(walk.currentNode); }
  hits.forEach((n) => {
    const s = n.nodeValue, frag = document.createDocumentFragment(); let at = 0;
    PATH_IN.lastIndex = 0;
    for (const m of s.matchAll(PATH_IN)) {
      frag.append(s.slice(at, m.index));
      const a = fileLink(m[0]); a.textContent = m[0]; a.setAttribute('dir', 'ltr'); frag.append(a);
      at = m.index + m[0].length;
    }
    frag.append(s.slice(at)); n.replaceWith(frag);
  });
}
const MENTION_RX = /@(claude|codex|agy|antigravity|deepseek|hermes|kimi|كلود|كلاود|كودكس|كوديكس|ديب ?سيك|هيرمس|هرمس|كيمي)/gi;
const MENTION_AGENT = { claude: 'claude', codex: 'codex', agy: 'agy', antigravity: 'agy', 'كلود': 'claude', 'كلاود': 'claude', 'كودكس': 'codex', 'كوديكس': 'codex', deepseek: 'deepseek', 'ديب سيك': 'deepseek', 'ديبسيك': 'deepseek', hermes: 'hermes', 'هيرمس': 'hermes', 'هرمس': 'hermes', kimi: 'kimi', 'كيمي': 'kimi' };
const MENTION_PICK = [['claude', 'Claude', 'كلود'], ['codex', 'Codex', 'كودكس'], ['agy', 'agy', 'agy'], ['deepseek', 'DeepSeek', 'ديب سيك'], ['hermes', 'Hermes', 'هيرمس'], ['kimi', 'Kimi', 'كيمي']];
function mentionsIn(t) { const out = []; for (const m of String(t || '').matchAll(MENTION_RX)) { const a = MENTION_AGENT[m[1].toLowerCase()]; if (a && !out.includes(a)) out.push(a); } return out; }
function markMentions(html) { return html.replace(MENTION_RX, (s) => `<span class="mention">${s}</span>`); }
function plain(t) { return `<div class="rich" dir="${dirOf(t)}" style="white-space:pre-wrap">${markMentions(esc(t))}</div>`; }
function targetNames(t) { return String(t || '').split(',').map((a) => LABEL[a] || a).join('، '); }
// 11-Nov (Tarek: "اشكال حقيقية رائعة avatar"): each agent's 3D character picture instead of its letter (web/av-<agent>.png)
const AV_PIC = new Set(['claude', 'codex', 'agy', 'hermes', 'kimi', 'deepseek']);
function av(a) {
  return AV_PIC.has(a) ? `<span class="av img ${esc(a)}" aria-hidden="true"><img src="/static/myth-portrait-${esc(a)}.png" alt="" draggable="false" decoding="async"></span>`
    : `<span class="av ${esc(a)}" aria-hidden="true">${INI[a] || '?'}</span>`;
}
function ext(n) { const m = /\.([a-z0-9]+)$/i.exec(n || ''); return m ? m[1].toUpperCase() : 'ملف'; }

// ---------------------------------------------------------------- data
async function loadSessions() {
  const before = new Map((S.sessions || []).map((x) => [x.id, x.status]));
  try { S.sessions = await api('/api/sessions' + (S.q ? `?q=${encodeURIComponent(S.q)}` : '')); } catch (e) { return; }
  if (S.seenList) for (const x of S.sessions) { const was = before.get(x.id); if (was && was !== x.status) statusNotice(x, was); }
  S.seenList = true;
  loadInbox();
  renderHomeLists(); renderRailState();
  checkOutsideNews();
}
async function loadHealth() {
  try { S.health = await api('/api/health'); } catch (_) {}
  try { S.appSt = await api('/api/settings'); } catch (_) {}
  if (S.appSt && S.appSt.ui_text_size) applyTextSize(S.appSt.ui_text_size);
  if (S.appSt && S.appSt.ui_panels) applyPanels(S.appSt.ui_panels);
  try { S.ds = await api('/api/deepseek'); } catch (_) {}
  try { S.limits = await api('/api/agents/limits'); } catch (_) {}
  renderHomeLists();
  if (!S.models) loadModels().then(() => { if (S.sess) scheduleRender(); });
}
function fullStanding() { return true; }   // Tarek 08-Nov: full access in every conversation, no read-only option
function draftKey() { return 'draft.' + (S.view === 'session' && S.sid ? S.sid : 'new'); }
function saveDraft() { const b = $('box'); if (!b) return; S.draft = b.value; pref(draftKey(), S.draft || null); const n = $('draftNote'); if (n) n.textContent = S.draft ? 'المسودة محفوظة' : ''; }
// After a send: empty the box itself. renderComposer keeps the existing textarea while nothing around it changed
// (so typing survives streaming), which means clearing S.draft alone left the sent text on screen (08-Nov).
function clearBox() { clearTimeout(dT); S.draft = ''; pref(draftKey(), null); const b = $('box'); if (b) { b.value = ''; b.style.height = 'auto'; b.setAttribute('dir', 'auto'); } const n = $('draftNote'); if (n) n.textContent = ''; }
function keepDraft() { if ($('box')) S.draft = $('box').value; }
async function openSession(sid, push = true, newRun = false) {
  if (S.es) { S.es.close(); S.es = null; }
  resetCompanion();
  Object.assign(S, { sid, sess: null, events: [], lastSeq: 0, native: null, target: 'all', msgAtts: [], focusAgent: null, hold: false, lastNote: '', soDraft: null, replyTo: null, pop: false, chOpen: new Map(), compare: new Set(), filter: 'all', askFull: new Set(), outOpen: false, curChap: '', cmore: false });
  S.draft = pref('draft.' + sid) || '';
  if (push) history.replaceState(null, '', '#' + sid);
  setView('session'); renderConv(); renderPulse(); renderComposer();
  if (VM.on) VM.queue = []; VM.hold.clear();
  try {
    const [sess, events] = await Promise.all([api(`/api/sessions/${sid}`), api(`/api/sessions/${sid}/events`)]);
    if (S.sid !== sid) return;
    Object.assign(S, { sess, events });
  } catch (e) { toast('مقدرتش أفتح المحادثة دي: ' + e.message, true); return; }
  S.lastSeq = S.events.length ? S.events[S.events.length - 1].seq : 0;
  if (VM.on) { VM.fromSeq = S.lastSeq; VM.queue = []; VM.hold.clear(); }
  S.nearBottom = !S.sess.outcome;
  S.seenBase = (S.sess.settings || {}).seen || null; S.away = null;
  { const aw = awayCompute(S.seenBase, S.events, S.sess); if (aw) S.away = { sid, data: aw }; }
  renderAll();
  markSeen(true);
  if (newRun) for (const event of S.events) companionEvent(event);
  else restoreCompanion();
  if (S.sess.outcome && S.sess.outcome.final_task && !isGroup(S.sess)) { S.scrolledFinal.delete(sid); scrollToFinal(); } else scrollBottom();
  connect();
  if (S.wsOpen && (S.wsTab === 'details' || S.wsTab === 'agents')) loadNative();
}
function newConversation() {
  if (S.es) { S.es.close(); S.es = null; }
  resetCompanion();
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
    if (S.es !== es) return;
    const e = JSON.parse(m.data);
    if (e.seq <= S.lastSeq) return;
    S.lastSeq = e.seq; S.events.push(e);
    if ((e.type === 'side.message' || e.type === 'side.failed') && e.meta) sideRedraw(e.meta.agent);
    if (e.type !== 'output.chunk') markSeen(false);
    companionEvent(e);
    speakIfDue(e);
    if (e.body == null && e.meta && e.meta.has_body) refetchBody(S.sid, e.seq);
    if (e.type !== 'output.chunk') scheduleRefresh();
    scheduleRender();
  });
}
const VM_STREAM = new Map();
function cleanSpoken(t) {
  return String(t || '').replace(/`[\s\S]*?`/g, ' ').replace(/[^]+/g, ' ').replace(/[#*_~>\[\]()]/g, ' ').trim();
}
function speakIfDue(e) {
  if (!VM.on || e.sender === 'agy') return;
  if (e.type === 'output.chunk' && e.task_id && e.body && e.body.text) {
    if (e.seq <= VM.fromSeq) return;
    let st = VM_STREAM.get(e.task_id);
    if (!st) { st = { buf: '', spokenCount: 0, sender: e.sender }; VM_STREAM.set(e.task_id, st); }
    st.buf += e.body.text;
    const clean = cleanSpoken(st.buf);
    const m = clean.match(/^([\s\S]+?[.!?؟\n])\s+/);
    if (m && st.spokenCount === 0) {
      const firstSentence = m[1].trim();
      if (firstSentence.length >= 8) {
        st.spokenCount++;
        VM.enqueue(e.sender || st.sender, firstSentence, e.task_id);
      }
    }
  } else if (e.type === 'agent.message' && ['response', 'decision'].includes(e.msg_type || 'response') && e.seq > VM.fromSeq && e.body && e.body.text) {
    const st = VM_STREAM.get(e.task_id);
    if (st && st.spokenCount > 0) {
      VM_STREAM.delete(e.task_id);
      const clean = cleanSpoken(e.body.text);
      const m = clean.match(/^[\s\S]+?[.!?؟\n]\s+([\s\S]+)$/);
      const remainder = m ? m[1].trim() : '';
      if (remainder) VM.enqueue(e.sender, remainder, e.task_id);
    } else {
      if (st) VM_STREAM.delete(e.task_id);
      VM.enqueue(e.sender, e.body.text, e.task_id);
    }
  }
}
// Safeguard (08-Nov): an event that should carry text but reached the screen without it is fetched again, so a reply
// never stays on screen as "(من غير نص)" until a reload, and the voice reader does not skip it.
function refetchBody(sid, seq, tries = 0) {
  setTimeout(async () => {
    const e = S.sid === sid && S.events.find((x) => x.seq === seq);
    if (!e || e.body) return;
    try {
      const fresh = (await api(`/api/sessions/${sid}/events?after=${seq - 1}`)).find((x) => x.seq === seq);
      if (fresh && fresh.body) { e.body = fresh.body; e.content_retained = true; MODEL.k = ''; speakIfDue(e); refreshCompanionText(e); scheduleRender(); return; }
    } catch (_) {}
    if (tries < 3) refetchBody(sid, seq, tries + 1);
  }, [600, 1500, 4000, 10000][tries]);
}
let rT = null, fT = null;
function scheduleRender() { if (rT) return; rT = requestAnimationFrame(() => { rT = null; renderConv(); renderHeader(); renderWs(); tickElapsed(); }); }
function scheduleRefresh() {
  clearTimeout(fT);
  fT = setTimeout(async () => {
    if (!S.sid) return;
    const sid = S.sid;
    const was = S.sess && S.sess.status;
    try {
      const sess = await api(`/api/sessions/${sid}`);
      if (S.sid !== sid) return;
      S.sess = sess;
    } catch (_) { return; }
    keepDraft();
    renderAll();
    if (S.wsOpen && (S.wsTab === 'details' || S.wsTab === 'agents')) loadNative();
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
  if (s.startsWith('native-')) return 'أمر بأداة الـ agent';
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
    case 'outside.continued': return ['', `${LABEL[m.agent]}: ده استكمال لمحادثتك معاه برّه البرنامج «${m.title || ''}»${m.how === 'resume' ? '، بنفس المحادثة وتاريخها' : '، ومعاه نص المحادثة اللي فاتت'}.`];
    case 'native.user_continued': return ['warn', `${LABEL[m.agent]}: محادثته الأصلية اتكملت برّه Agent Studio، فبدأنا محادثة جديدة مربوطة.`];
    case 'native.mismatch': return ['warn', `${LABEL[m.agent]} رجّع رقم محادثة مختلف، واتسجّل لوحده.`];
    case 'native.rollover': return ['', `${LABEL[m.agent]}: محادثته كبرت، فبدأنا محادثة جديدة مربوطة بيها.`];
    case 'status.reply': return ['status', statusReplyText(m)];
    case 'mode.changed': return ['', `غيّرت طريقة الشغل لـ «${modeLabelOf(m.pattern, m.coordinator, m.mode_requested)}». رسالتك الجاية هتتعمل بالطريقة دي، واللي اتعمل قبل كده زي ما هو.`];
    case 'mode.applied': return ['', `رسالتك اتعملت بطريقة «${modeLabelOf(m.pattern, m.coordinator)}»${m.pattern === 'group' || m.pattern === 'direct' ? '' : `: ${LABEL[m.coordinator] || m.coordinator} بيقسّم ويجمع، والمشاركين ${(m.participants || []).map((a) => LABEL[a] || a).join('، ')}`}.`];
    case 'followup.side': return ['', `${(m.agents || []).map((a) => LABEL[a] || a).join(', ')} كان فاضي، فرسالتك راحتله على طول وهو بيرد جنب اللي لسه شغال.`];
    case 'checkpoint.continued': return ['warn', `${LABEL[m.agent] || m.agent} وصل للحد الأقصى للوقت وهو لسه شغال، فبيكمّل مرة كمان من مكان ما وقف (بيشوف الأول إيه اللي اتعمل).`];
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
// 10-Nov: Agent Studio's own instant answer when Tarek asks whether a busy agent is still working
// 10-Nov (Tarek: "خلي الخطوات بشكل مشروح بحيث افهم ايه هى الخطوة دي اصلا وهدفها ايه"): every tool call becomes a step
// explained in plain words: what it does and why. The agent's own description wins (the brief asks for a plain one with
// its purpose); otherwise the app explains the kind of step. The technical detail is shown small, underneath.
// Sensitive conversations carry no tool input, so only the kind of step shows there.
function stepField(s, k) {
  const m = new RegExp(`"${k}"\\s*:\\s*"((?:[^"\\\\]|\\\\.)*)`).exec(s || '');
  if (!m) return '';
  try { return JSON.parse(`"${m[1]}"`); } catch (_) { return m[1]; }
}
const SHELL_STEPS = [
  [/\b(pytest|unittest|npm (run )?test|jest|vitest|go test|cargo test)\b/i, 'بيشغّل الاختبارات، عشان يتأكد إن الشغل سليم وإن التعديل ما بوّظش حاجة'],
  [/\bgit (status|diff|log|show)\b/i, 'بيراجع إيه اللي اتغيّر في الملفات، عشان يعرف هو فين في الشغل'],
  [/\bgit commit\b/i, 'بيحفظ التعديلات كنسخة في سجل المشروع، عشان يقدر يرجع لها'],
  [/\bgit push\b/i, 'بيرفع التعديلات على GitHub'],
  [/\bgit\b/i, 'بيتعامل مع سجل نسخ المشروع (git)'],
  [/\b(pip|npm|pnpm|yarn|winget|choco) (install|add|i)\b/i, 'بيسطّب حاجة محتاجها الشغل'],
  [/\b(build|tsc|vite|webpack|electron-builder)\b/i, 'بيبني البرنامج، عشان يتأكد إنه بيتجمّع ويشتغل'],
  [/\b(curl|wget|Invoke-WebRequest|Invoke-RestMethod)\b/i, 'بيكلّم خدمة أو موقع ويشوف بيرد بإيه'],
  [/\b(Start-Sleep|sleep|timeout)\b/i, 'بيستنى شوية لحد ما حاجة تخلص، قبل ما يكمّل'],
  [/\b(rm|del|Remove-Item|rmdir)\b/i, 'بيمسح ملفات أو فولدرات'],
  [/\b(cp|mv|mkdir|Copy-Item|Move-Item|New-Item|robocopy)\b/i, 'بيرتّب ملفات: نسخ أو نقل أو فولدر جديد'],
  [/\b(grep|rg|Select-String|findstr)\b/i, 'بيدوّر على كلمة جوه الملفات، عشان يلاقي المكان اللي هيشتغل فيه'],
  [/\b(cat|type|head|tail|Get-Content|sed -n|less)\b/i, 'بيقرا محتوى ملف، عشان يفهم اللي فيه'],
  [/\b(ls|dir|Get-ChildItem|find|tree)\b/i, 'بيبص على الملفات الموجودة، عشان يعرف إيه فين'],
];
function shellStep(cmd) {
  const hit = SHELL_STEPS.find(([rx]) => rx.test(cmd));
  if (hit) return hit[1];
  const script = /\b(?:python|py|node|pwsh|powershell|bash)\b[^|;&]*?([\w.-]+\.(?:py|js|mjs|ps1|sh))/i.exec(cmd);
  return script ? `بيشغّل سكريبت (${script[1]}) بينفّذ جزء من الشغل` : 'بيشغّل أمر على الجهاز';
}
function explainStep(tool, summary) {
  const t = String(tool || ''), k = t.toLowerCase().replace(/^mcp__.*__/, '');
  const s = typeof summary === 'string' ? summary : '';
  const file = stepField(s, 'file_path') || stepField(s, 'notebook_path') || stepField(s, 'path');
  const name = file ? file.split(/[\\/]/).pop() : '';
  const cmd = stepField(s, 'command') || (s && s[0] !== '{' && s[0] !== '[' ? s : '');
  const q = stepField(s, 'pattern') || stepField(s, 'query');
  const url = stepField(s, 'url');
  let host = ''; try { host = url ? new URL(url).hostname : ''; } catch (_) {}
  const own = stepField(s, 'description');
  let plain, tech = '';
  if (['bash', 'shell', 'powershell', 'exec_command', 'command_execution', 'run_shell_command'].includes(k)) { plain = cmd ? shellStep(cmd) : 'بيشغّل أمر على الجهاز'; tech = cmd; }
  else if (k === 'read' || k === 'read_file' || k === 'readfile') { plain = name ? `بيقرا الملف ${name}، عشان يفهم اللي فيه قبل ما يقرر` : 'بيقرا ملف، عشان يفهم اللي فيه'; tech = file; }
  else if (['edit', 'multiedit', 'notebookedit', 'apply_patch', 'replace', 'edit_file'].includes(k)) { plain = name ? `بيعدّل الملف ${name}: ده تغيير فعلي في الشغل` : 'بيعدّل ملف: ده تغيير فعلي في الشغل'; tech = file; }
  else if (k === 'write' || k === 'write_file') { plain = name ? `بيكتب الملف ${name} (جديد، أو نسخة جديدة منه)` : 'بيكتب ملف'; tech = file; }
  else if (k === 'grep' || k === 'search_file_content') { plain = q ? `بيدوّر جوه الملفات على «${q}»، عشان يلاقي المكان اللي يخصّه` : 'بيدوّر جوه الملفات'; }
  else if (k === 'glob' || k === 'list_directory' || k === 'ls') { plain = 'بيدوّر على ملفات، عشان يعرف هي فين'; tech = q || file; }
  else if (k.includes('search')) { plain = q ? `بيدوّر على النت عن «${q}»، عشان يجيب معلومة حديثة` : 'بيدوّر على النت، عشان يجيب معلومة حديثة'; }
  else if (k.includes('fetch')) { plain = `بيفتح صفحة${host ? ' من ' + host : ''} على النت، عشان يقرا اللي فيها`; tech = url; }
  else if (k === 'task' || k === 'agent') { plain = 'بيدّي جزء من الشغل لـ agent مساعد، عشان يخلص أسرع'; tech = stepField(s, 'description'); }
  else if (k === 'todowrite' || k === 'update_plan') { plain = 'بيكتب لنفسه قايمة الخطوات اللي ناوي يعملها'; }
  else { plain = `بيستخدم أداة (${t || 'أداة'})`; tech = q || name || url || cmd; }
  if (own && k !== 'task' && k !== 'agent') { tech = tech || plain; plain = own; }
  const cut = (x, n) => String(x || '').replace(/\s+/g, ' ').trim().slice(0, n);
  return { plain: cut(plain, 180), tech: cut(tech, 160) };
}
function noteLine(b) { return String(b || '').replace(/```peer-result[\s\S]*$/g, '').replace(/[#*`>_]/g, '').replace(/\s+/g, ' ').trim().slice(0, 220); }
function stepsHtml(it) {
  const all = it.steps || [];
  if (!all.length) return '';
  const shown = all.slice(-6), hidden = all.length - shown.length, now = Date.now() / 1000;
  let lastWhy = hidden ? all[all.length - shown.length - 1].why : '';
  const li = shown.map((x) => {
    const dur = (x.end || now) - x.at, mark = !x.end ? '<span class="spin"></span>' : x.bad ? '✗' : '✓';
    const goal = x.why && x.why !== lastWhy ? `<li class="why"><span class="mk">›</span><span dir="auto"><b>الهدف:</b> ${esc(x.why)}</span></li>` : '';
    lastWhy = x.why;
    const state = !x.end ? '' : x.bad ? ' <span class="sub">· ما نجحش، هيشوف السبب</span>' : '';
    return `${goal}<li class="${!x.end ? 'on' : x.bad ? 'bad' : 'done'}"><span class="mk">${mark}</span><span><span dir="auto">${esc(x.plain)}</span>${dur >= 5 ? ` <span class="sub">· ${esc(approx(dur))}</span>` : ''}${state}${x.tech && x.tech !== x.plain ? `<span class="tech" dir="ltr">${esc(x.tech)}</span>` : ''}</span></li>`;
  }).join('');
  return `<div class="toolsteps"><div class="sub">بيعمل إيه خطوة بخطوة (${all.length})${hidden ? ` · ظاهر آخر ${shown.length}` : ''}</div><ol>${li}</ol></div>`;
}
function statusReplyText(m) {
  // 10-Nov: say what is SEEN. A running tool is work; a long silence without a tool may be a stuck call
  return (m.agents || []).map((r) => {
    const who = LABEL[r.agent] || r.agent, quiet = !r.tool && (r.last_s || 0) >= 300;
    const now = r.tool ? `${who} شغال: بيشغّل أداة (${r.tool}) بقالها ${approx(r.tool_s)}` : quiet ? `${who} مفيش منه أي نشاط من ${approx(r.last_s)} ومفيش أداة شغالة، فممكن يكون علِق. لو عايز، وقّفه وادي الشغل لحد تاني` : `${who} شغال: بيفكر أو بيكتب، وآخر حركة منه من ${approx(r.last_s || 0)}`;
    return `${now}. الرد ده بدأ من ${approx(r.call_s)}، والحد الأقصى الساعة ${clock(r.deadline)}. رسالتك هتوصله أول ما يخلص الرد ده.`;
  }).join(' ');
}
function modelRaw() {
  const items = [], byTask = new Map(), users = new Map();
  let final = null, plan = null, confirm = null;
  for (const e of S.events) {
    const m = e.meta || {};
    switch (e.type) {
      case 'plan.understood': plan = m; break;
      case 'confirmation.required': confirm = m; break;
      case 'confirmation.given': confirm = null; break;
      case 'assignment.dispatched': { const it = { kind: 'task', task: e.task_id, agent: e.recipient, role: m.role, step: m.step, seq: e.seq, ts: e.ts, chunks: '', blocks: [], brk: false, tool: null, activity: 'thinking', waiting: null, msg: null, model: m.model || '', effort: m.effort || '', retryOf: m.retry_of || null }; byTask.set(e.task_id, it); items.push(it); break; }
      case 'dispatch.waiting': { const it = byTask.get(e.task_id); if (it) it.waiting = m.note; break; }
      case 'agent.started': { const it = byTask.get(e.task_id); if (it) it.activity = 'thinking'; break; }
      case 'output.chunk': { const it = byTask.get(e.task_id); if (it && e.body && e.body.text) {   // 09-Nov: a tool call between two texts starts a new block
        if (it.brk || !it.blocks.length) it.blocks.push(e.body.text); else it.blocks[it.blocks.length - 1] += e.body.text;
        it.brk = false; it.chunks = it.blocks.join('\n\n'); it.activity = 'writing'; it.noteFresh = true; } break; }
      case 'tool.started': { const it = byTask.get(e.task_id); if (it) { it.tool = m.tool || 'أداة'; it.activity = 'tool'; it.brk = true; it.toolAt = e.ts;
        const steps = it.steps || (it.steps = []), prev = steps[steps.length - 1];
        // the agent's own words just before this step say what it is going for (the goal of the next steps)
        const why = it.noteFresh ? noteLine(it.blocks[it.blocks.length - 1]) : (prev ? prev.why : '');
        it.noteFresh = false;
        steps.push({ ...explainStep(m.tool, e.body && e.body.summary), why, id: m.tool_id, at: e.ts, end: 0, bad: false }); } break; }
      case 'tool.completed': { const it = byTask.get(e.task_id); if (it) { it.tool = null; it.activity = 'thinking'; it.brk = true; it.toolAt = 0;
        const st = (it.steps || []).filter((x) => !x.end && (!m.tool_id || !x.id || x.id === m.tool_id)).pop();
        if (st) { st.end = e.ts; st.bad = m.status === 'error' || (m.exit_code != null && m.exit_code !== 0); } } break; }
      case 'agent.message': { const it = byTask.get(e.task_id); if (it) it.msg = e; break; }
      case 'retry.requested': { const it = byTask.get(e.task_id); if (it) it.retried = true; items.push({ kind: 'note', cls: '', text: m.note, seq: e.seq }); break; }
      case 'agent.unavailable': { const it = byTask.get(e.task_id); if (it && m.to) it.handedTo = m.to; items.push({ kind: 'note', cls: 'warn', text: m.note, seq: e.seq }); break; }
      case 'user.message': { const u = { kind: 'user', seq: e.seq, ts: e.ts, text: e.body && e.body.text, target: e.recipient, delivered: [], note: e.msg_type === 'note', carries: m.carries_notes || 0, replyTo: m.reply_to || null, native: m.native || null }; users.set(e.seq, u); items.push(u); break; }
      case 'user.applied': { const u = users.get(m.message_seq); if (u && !u.delivered.includes(m.agent)) u.delivered.push(m.agent); break; }
      case 'user.withdrawn': { const u = users.get(m.message_seq); if (u) u.withdrawn = true; break; }
      case 'final.result': final = e; break;
      case 'round.completed': items.push({ kind: 'round', seq: e.seq, ts: e.ts, positions: m.positions || {}, label: m.label || '' }); break;
      case 'handoff.requested': case 'handoff.started': case 'handoff.resolved': case 'handoff.unavailable': items.push({ kind: 'handoff', seq: e.seq, ts: e.ts, from: m.from || e.sender, to: m.to || e.recipient, status: e.type.split('.')[1] }); break;
      case 'artifact.created': items.push({ kind: 'file', seq: e.seq, ts: e.ts, name: m.name || '', owner: m.owner || e.sender, version: m.version || '' }); break;
      default: { const n = noteFor(e); if (n && n[1]) items.push({ kind: 'note', cls: n[0], text: n[1], seq: e.seq }); }
    }
  }
  return { items, final, plan, confirm };
}
const TM = { a: null, m: null };
function taskOf(id) { const a = (S.sess && S.sess.tasks) || []; if (TM.a !== a) { TM.a = a; TM.m = new Map(a.map((t) => [t.id, t])); } return TM.m.get(id); }
function participants() { const r = (S.sess && S.sess.routing) || {}; return r.members || r.participants || []; }
function isGroup(s) { return ((s && s.routing) || {}).pattern === 'group'; }
// 10-Nov (Tarek: "اضافة امكانية التعديل حتي اثناء الجلسات"): the way of working, changeable inside a conversation
const PATTERN_AR = { group: 'دردشة', team: 'شغل متقسم', review: 'مراجعة مستقلة', discussion: 'نقاش', direct: 'agent واحد', handoff: 'مهمة محددة ومراجعة' };
function modeLabelOf(pattern, coordinator, requested) {
  if (pattern === 'team' && coordinator === 'hermes') return 'Hermes يدير';
  return `${requested === 'auto' ? 'Auto: ' : ''}${PATTERN_AR[pattern] || pattern || ''}`;
}
function sessModeKey(s) { const r = (s && s.routing) || {}; return r.pattern === 'team' && r.coordinator === 'hermes' ? 'hermes_lead' : r.pattern; }
function canChangeMode(s) { const p = ((s && s.routing) || {}).pattern; return !!s && ['group', 'direct', 'handoff', 'review', 'discussion', 'team'].includes(p) && !((s.settings || {}).arena); }
function modePickHtml(s) {
  const cur = sessModeKey(s), busy = s.live && s.live.busy, next = (s.settings || {}).mode_next;
  const opts = MODES.filter(([k]) => k !== 'hermes_lead' || hermesUp());
  return `<div class="menu-pop" id="modemenu" role="menu"><div class="lab">طريقة الشغل من رسالتك الجاية</div>
    ${busy ? '<div class="sub" style="padding:4px 10px">فيه رد شغال دلوقتي: غيّر الطريقة لما يخلص، أو وقّفه الأول.</div>' : ''}
    ${opts.map(([k, l, d]) => `<button type="button" role="menuitemradio" aria-checked="${k === cur && !next}" class="${k === cur ? 'on' : ''}" data-switchmode="${k}"${busy ? ' disabled' : ''}><span>${esc(l)}${k === cur ? ' (دلوقتي)' : ''}</span><small>${esc(d)}</small></button>`).join('')}</div>`;
}
async function switchMode(k) {
  const s = S.sess; if (!s) return;
  const body = k === 'hermes_lead' ? { mode: 'team', coordinator: 'hermes' } : k === 'direct' && AGENTS.includes(S.target) ? { mode: 'direct', coordinator: S.target } : { mode: k, coordinator: 'auto' };
  try {
    await post(`/api/sessions/${s.id}/mode`, body);
    S.modePick = false;
    toast(k === 'group' || k === 'direct' ? 'اتغيّرت طريقة الشغل؛ كمّل كلامك عادي' : 'اتغيّرت طريقة الشغل؛ رسالتك الجاية هتتعمل بيها');
    S.sess = await api(`/api/sessions/${S.sid}`); keepDraft(); renderComposer(); renderHeader();
  } catch (e) { toast(e.message, true); }
}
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
// 11-Nov (Tarek: "اسماء موديلات كلود لا تظهر بشكل واضح"): a model's clear name (Opus 5.5, not "opus" or "claude-opus-5-5")
function modelName(id) {
  const s = String(id || ''), lb = S.models && S.models.claude && S.models.claude.labels;
  if (lb && lb[s.replace(/\[1m\]$/i, '')]) return lb[s.replace(/\[1m\]$/i, '')] + (/\[1m\]$/i.test(s) ? ' (1M)' : '');
  const m = /^claude-(opus|fable|sonnet|haiku)-(\d+)-(\d+)(\[1m\])?$/i.exec(s);
  return m ? `${m[1][0].toUpperCase()}${m[1].slice(1).toLowerCase()} ${m[2]}.${m[3]}${m[4] ? ' (1M)' : ''}` : s;
}
function mtagText(model, effort) { return [modelName(model), effort ? effort + ' effort' : ''].filter(Boolean).join(' · '); }
function chipModel(a) {
  const m = agentModel(a), effort = m.effort ? m.effort + ' effort' : '';
  const mdl = modelName(m.model).replace(/\s*\((low|medium|high|xhigh|max)\)\s*$/i, (x, e) => (m.effort && e.toLowerCase() === m.effort ? '' : x));
  const t = [mdl, effort].filter(Boolean).join(' · ');
  return t ? `<span class="mline" dir="ltr" title="المكالمة الجاية لـ ${esc(LABEL[a])}: ${esc(mtagText(m.model, m.effort))}">${esc(t)}</span>` : '';
}
const proposals = () => (S.sess && S.sess.proposals) || [];
const pendingProposals = () => proposals().filter((p) => p.status === 'proposed');
const NARROW = window.matchMedia('(max-width: 1280px)');
const SMALL = window.matchMedia('(max-width: 900px)');
function setView(v) {
  if (S.view === 'settings' && v !== 'settings' && setDirty()) toast('عندك تغييرات مش محفوظة في الإعدادات؛ ارجع لها واحفظها.', true);
  if (S.view !== v) saveDraft();
  S.view = v; S.cmore = false; closeMore();
  S.draft = pref(draftKey()) || '';
  // only one message box on the page at a time: the home one or the conversation one
  if (v === 'home') { $('composer').innerHTML = ''; $('composer').dataset.key = ''; } else if ($('newBox')) { $('newBox').innerHTML = ''; }
  $('vHome').hidden = v !== 'home'; $('vSession').hidden = v !== 'session'; $('vSettings').hidden = v !== 'settings'; $('vOutside').hidden = v !== 'outside';
  if ($('vTeams')) $('vTeams').hidden = v !== 'teams';
  $('btnInsp').hidden = v !== 'session'; $('btnMore').hidden = v !== 'session';
  $('app').classList.toggle('insp-open', !!S.wsOpen && v === 'session');
  if (SMALL.matches) $('app').classList.remove('side-open');
  renderHeader(); renderSessList();
  if (v === 'home') renderHome(); else if (v === 'outside') renderOutside(); else if (S.sess) renderComposer();
}
function renderRailState() {
  const n = Math.max((S.inbox && S.inbox.count) || 0, pendingProposals().length + (S.sess && S.sess.status === 'awaiting_confirmation' ? 1 : 0));
  document.title = (n ? `(${n}) ` : '') + 'Agent Studio';
  if (S._inboxDrawn !== ((S.inbox && S.inbox.count) || 0)) renderSessList();
}
function applyTheme(t) { document.documentElement.setAttribute('data-theme', t); }
applyTheme(pref('theme') || (window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'));
// 11-Nov (Tarek: "اريد اضافة التحكم فى حجم الخط"): the whole screen grows or shrinks together. Saved in Settings,
// because the app opens on a new address each launch and the browser's memory alone would forget it.
const TEXT_STEPS = [0.85, 0.9, 1, 1.1, 1.2, 1.3, 1.45];
function textSize() { return Number(document.documentElement.style.getPropertyValue('--z')) || 1; }
function textPct() { return `${Math.round(textSize() * 100)}%`; }
function applyTextSize(v) {
  v = Math.max(TEXT_STEPS[0], Math.min(TEXT_STEPS[TEXT_STEPS.length - 1], Number(v) || 1));
  document.documentElement.style.setProperty('--z', String(v)); pref('textSize', String(v));
  document.querySelectorAll('.tsz-val').forEach((e) => { e.textContent = textPct(); });
  document.querySelectorAll('[data-tstep]').forEach((b) => {
    const k = b.dataset.tstep; b.disabled = (k === '-1' && v <= TEXT_STEPS[0]) || (k === '1' && v >= TEXT_STEPS[TEXT_STEPS.length - 1]) || (k === '0' && v === 1);
  });
}
applyTextSize(pref('textSize') || 1);
let textSaveT = 0;
function stepText(dir) {
  const cur = textSize();
  let i = TEXT_STEPS.reduce((b, x, j) => (Math.abs(x - cur) < Math.abs(TEXT_STEPS[b] - cur) ? j : b), 0);
  i = dir === 0 ? TEXT_STEPS.indexOf(1) : Math.max(0, Math.min(TEXT_STEPS.length - 1, i + dir));
  const v = TEXT_STEPS[i];
  applyTextSize(v);
  if (S.appSt) S.appSt.ui_text_size = v;
  clearTimeout(textSaveT);
  textSaveT = setTimeout(() => api('/api/settings', { method: 'PUT', body: JSON.stringify({ ui_text_size: v }) }).catch((e) => toast(e.message, true)), 400);
}
function textCtl() {
  const v = textSize(), off = (c) => (c ? ' disabled' : '');
  return `<span class="tsz"><button class="tbtn" type="button" data-tstep="-1" dir="ltr" aria-label="صغّر الخط" title="صغّر الخط"${off(v <= TEXT_STEPS[0])}>A−</button><b class="tsz-val" aria-live="polite">${textPct()}</b><button class="tbtn" type="button" data-tstep="1" dir="ltr" aria-label="كبّر الخط" title="كبّر الخط"${off(v >= TEXT_STEPS[TEXT_STEPS.length - 1])}>A+</button><button class="lnk" type="button" data-tstep="0"${off(v === 1)}>العادي</button></span>`;
}
function toggleTextPop(open) {
  const p = $('textPop'), b = $('goText'); if (!p || !b) return;
  const on = open === undefined ? p.hidden : open;
  if (on) { p.innerHTML = `<div class="lab">حجم الخط</div>${textCtl()}<small>بيكبّر أو يصغّر كل حاجة في الشاشة، وبيفضل كده المرة الجاية.</small>`; applyTextSize(textSize()); }
  p.hidden = !on; b.setAttribute('aria-expanded', String(on));
}
function toggleTheme() { const t = document.documentElement.getAttribute('data-theme') === 'dark' ? 'light' : 'dark'; pref('theme', t); applyTheme(t); }
// the inspector: closed by default; it explains, it is never needed to work
const WS_ALIAS = { board: 'props', tl: 'tl', files: 'files', props: 'props', details: 'details', agents: 'agents' };
function setWs(open, tab, remember = true) {
  if (tab) S.wsTab = WS_ALIAS[tab] || tab;
  if (tab === 'details' && S.focusAgent) S.wsTab = 'agents';
  S.wsOpen = open;
  $('app').classList.toggle('insp-open', open && S.view === 'session');
  $('btnInsp').setAttribute('aria-pressed', String(open));
  if (remember && !NARROW.matches) pref('insp', open ? '1' : '0');
  if (open && (S.wsTab === 'details' || S.wsTab === 'agents')) loadNative();
  renderWs(true);
  renderCompanion();
}
// 11-Nov (Tarek: "اضف ميزة تكبير وتصغير حجم ال panels على الجوانب عن طريق الماوس"): drag the inner edge of the side
// list or the details panel; double-click puts the default back. Saved in Settings (the address changes every launch).
const PANEL = { side: { v: '--side', def: 284, min: 200, max: 480, host: 'side' }, insp: { v: '--insp', def: 400, min: 300, max: 760, host: 'ws' } };
const MAIN_MIN = 520;
function panelW(k) { return parseFloat(document.documentElement.style.getPropertyValue(PANEL[k].v)) || PANEL[k].def; }
function setPanelW(k, w, cap) {
  const p = PANEL[k];
  w = Math.round(Math.max(p.min, Math.min(p.max, cap == null ? p.max : Math.max(p.min, cap), Number(w) || p.def)));
  document.documentElement.style.setProperty(p.v, w + 'px');
  return w;
}
function applyPanels(o) { if (o && typeof o === 'object') for (const k of Object.keys(PANEL)) if (o[k]) setPanelW(k, o[k]); }
try { applyPanels(JSON.parse(pref('panels') || 'null')); } catch (_) {}
let panelSaveT = 0;
function savePanels() {
  const o = { side: panelW('side'), insp: panelW('insp') };
  pref('panels', JSON.stringify(o)); if (S.appSt) S.appSt.ui_panels = o;
  renderCompanion();
  clearTimeout(panelSaveT);
  panelSaveT = setTimeout(() => api('/api/settings', { method: 'PUT', body: JSON.stringify({ ui_panels: o }) }).catch((e) => toast(e.message, true)), 400);
}
window.addEventListener('resize', () => { if (S.view === 'session') renderCompanion(); });
function panelGrip(k) {
  const host = $(PANEL[k].host); if (!host) return;
  const g = document.createElement('div');
  g.className = 'grip ' + k; g.tabIndex = 0;
  g.setAttribute('role', 'separator'); g.setAttribute('aria-orientation', 'vertical');
  g.setAttribute('aria-label', k === 'side' ? 'عرض القايمة' : 'عرض التفاصيل');
  g.title = 'اسحب عشان تكبّر أو تصغّر، ودبل كليك يرجّعه زي ما كان';
  host.appendChild(g);
  const other = k === 'side' ? 'insp' : 'side';
  // room left for this panel so the middle keeps MAIN_MIN, in the same units as the CSS widths
  const capOf = (scale) => { const a = $('app').getBoundingClientRect().width * scale, o = $(PANEL[other].host).getBoundingClientRect().width * scale; return a - o - MAIN_MIN; };
  g.addEventListener('pointerdown', (ev) => {
    if (ev.button !== 0) return;
    const r = host.getBoundingClientRect(); if (!r.width) return;
    ev.preventDefault(); g.setPointerCapture(ev.pointerId);
    const rtl = document.documentElement.dir === 'rtl';
    const outer = (k === 'side') === rtl ? r.right : r.left, scale = panelW(k) / r.width, cap = capOf(scale);
    $('app').classList.add('resizing');
    const move = (e) => setPanelW(k, Math.abs(e.clientX - outer) * scale, cap);
    const up = () => { g.removeEventListener('pointermove', move); g.removeEventListener('pointerup', up); g.removeEventListener('pointercancel', up); $('app').classList.remove('resizing'); savePanels(); };
    g.addEventListener('pointermove', move); g.addEventListener('pointerup', up); g.addEventListener('pointercancel', up);
  });
  g.addEventListener('dblclick', () => { setPanelW(k, PANEL[k].def); savePanels(); });
  g.addEventListener('keydown', (e) => {
    const d = { ArrowLeft: -1, ArrowRight: 1 }[e.key]; if (!d) return;
    e.preventDefault();
    const rtl = document.documentElement.dir === 'rtl', grow = (k === 'side') !== rtl ? d : -d;
    const r = host.getBoundingClientRect(), scale = r.width ? panelW(k) / r.width : 1;
    setPanelW(k, panelW(k) + grow * 20, capOf(scale)); savePanels();
  });
}
panelGrip('side'); panelGrip('insp');
function toggleFocus() { setSide(false); setWs(false, null, false); }
function setSide(show) {
  if (SMALL.matches) { $('app').classList.toggle('side-open', show); return; }
  $('app').classList.toggle('side-hidden', !show); pref('side', show ? '1' : '0');
  $('sideShow').hidden = show;
  if (S.view === 'home') renderHomeBody();
}
function toggleSide() { if (SMALL.matches) setSide(!$('app').classList.contains('side-open')); else setSide($('app').classList.contains('side-hidden')); }
function greet() { const h = new Date().getHours(); return h < 12 ? 'صباح الخير يا طارق' : h < 18 ? 'أهلًا يا طارق' : 'مساء الخير يا طارق'; }
const MODES = [['auto', 'Auto', 'البرنامج يختار'], ['group', 'دردشة', 'كل واحد يرد لنفسه'], ['review', 'مراجعة مستقلة', 'كل واحد لوحده وبعدين مقارنة'],
  ['discussion', 'نقاش', 'يتناقشوا وواحد يلخّص'], ['team', 'شغل متقسم', 'مسارات بالتوازي ومراجع'], ['direct', 'agent واحد', 'أسرع رد'],
  ['hermes_lead', 'Hermes يدير', 'بيستلم منك، يوزّع على الباقيين، ويجمع النتيجة']];
// 10-Nov: "Hermes leads" = the team pattern with Hermes as coordinator (plans the workstreams, integrates the result)
function sendMode(o) { return o.mode === 'hermes_lead' ? { mode: 'team', coordinator: 'hermes' } : { mode: o.mode, coordinator: o.coordinator }; }
function hermesUp() { const h = S.health && S.health.agents && S.health.agents.hermes; return !S.health || !!(h && h.cli_found); }
function renderHome() {
  const h = $('vHome');
  if (!h.dataset.built) {
    h.dataset.built = '1';
    h.innerHTML = `<div class="home-wrap"><div class="hero"><p class="sub" id="homeHello"></p><h2>إيه اللي عايز الفريق يشتغل عليه؟</h2></div>
      <section id="newBox" aria-label="مهمة جديدة"></section>
      <section class="home-sec" id="homeSince" aria-label="اللي حصل من آخر مرة"></section>
      <section class="home-sec" id="homeNeeds" aria-label="مستنياك"></section>
      <div class="home-grid">
        <section class="hcard team-card" aria-label="الفريق"><h3>الفريق</h3><div class="team-list" id="homeAgents"></div></section>
        <div class="hside"><section class="hcard" id="homeWeek" aria-label="الأسبوع ده"></section><section class="hcard" id="homeBase" aria-label="المرجع الحالي"></section></div>
      </div></div>`;
    $('homeBase').addEventListener('click', (e) => { if (e.target.closest('[data-open-lib]')) openLibrary(); });
  }
  $('homeHello').textContent = greet();
  renderNewBox(); renderHomeBody();
}
// 11-Nov home v2: the team, this week and the current reference, from measured records only
function teamHtml(a, lim) {
  const team = [...AGENTS, ...(S.ds && S.ds.ready && !AGENTS.includes('deepseek') ? ['deepseek'] : [])];
  const wk = (S.week && S.week.totals) || {};
  return team.map((x) => {
    const st = !S.health ? ['mute', 'بيتأكد'] : x === 'deepseek' || (a[x] && a[x].cli_found) ? (lim[x] ? ['warn', 'خلص حده'] : ['ok', 'جاهز']) : ['bad', 'مش متسطّب'];
    let m = ''; try { m = mtagText(agentModel(x).model, agentModel(x).effort); } catch (_) {}
    const calls = wk[x] ? wk[x].calls.value : 0;
    return `<div class="tm-a"><span class="tm-pic">${av(x)}</span><div class="tm-t"><b>${esc(LABEL[x] || x)}</b><span class="tm-m" dir="ltr" title="${esc(m)}">${esc(m)}</span></div>`
      + `<div class="tm-s"><span class="chip ${st[0]}"><i class="dot ${st[0]}"></i>${st[1]}</span>${S.week ? `<span class="tm-c">${nAr(calls, 'مكالمة واحدة', 'مكالمتين', 'مكالمات', 'مكالمة')}</span>` : ''}</div></div>`;
  }).join('');
}
function weekHtml() {
  const u = S.week;
  if (!u) return '<h3>الأسبوع ده</h3><p class="sub">بيحسب...</p>';
  const tot = Object.values(u.totals || {});
  const calls = tot.reduce((n, c) => n + (c.calls.value || 0), 0);
  const busy = tot.reduce((n, c) => n + (c.busy_seconds.value || 0), 0);
  const convs = (S.sessions || []).filter((x) => !x.fixture && (x.updated || x.created) >= u.since).length;
  const days = (u.by_day || []).map((d) => ({ d: d.date, n: Object.values(d.agents || {}).reduce((k, c) => k + (c.calls.value || 0), 0) }));
  const max = Math.max(1, ...days.map((x) => x.n));
  const en = document.documentElement.lang === 'en';
  const bars = days.map((x, i) => `<span class="${i === days.length - 1 ? 'today' : ''}" title="${esc(x.d)}: ${x.n}"><i style="height:${3 + Math.round((x.n / max) * 52)}px"></i><em>${esc(new Date(x.d + 'T12:00:00').toLocaleDateString(en ? 'en-GB' : 'ar-EG', { weekday: 'short' }))}</em></span>`).join('');
  return `<h3>الأسبوع ده</h3><div class="wk-stats"><div><b>${convs}</b><span>محادثات</span></div><div><b>${calls}</b><span>مكالمات للـ agents</span></div><div><b>${(Math.round(busy / 360) / 10).toFixed(1)}</b><span>ساعات شغل</span></div></div><div class="wk-bars" aria-label="المكالمات في آخر 7 أيام">${bars}</div>`;
}
function baseHtml() {
  const b = S.libBase;
  if (!b) return '<h3>المرجع الحالي</h3><p class="sub">بيحمّل...</p>';
  const n = (b.references || []).length;
  return '<h3>المرجع الحالي</h3>'
    + (b.sap ? `<div class="base-row"><span class="base-ic">SAP</span><div><b dir="ltr">${esc(b.sap.date)}</b><span class="sub">آخر نسخة SAP بيعتمد عليها الـ agents</span></div></div>` : '<div class="base-row"><span class="base-ic">SAP</span><div><b>مفيش نسخة</b><span class="sub">ملقيتش ملف SAP في الفولدر</span></div></div>')
    + `<div class="base-row"><span class="base-ic">${n}</span><div><b>المراجع المحفوظة</b><span class="sub">في المكتبة، والـ agents بيرجعوا لها</span></div></div>`
    + '<button class="btn small" type="button" data-open-lib>افتح المكتبة</button>';
}
async function loadHomeData() {
  if (S.homeDataAt && Date.now() - S.homeDataAt < 300000) return;
  S.homeDataAt = Date.now();
  const [w, l] = await Promise.all([api('/api/usage/week?days=7').catch(() => null), api('/api/library').catch(() => null)]);
  if (w) S.week = w;
  if (l) S.libBase = l;
  if (S.view === 'home') renderHomeBody();
}
function cleanTitle(t) { return String(t || '').replace(/^\s*#+\s*/, '').replace(/\*+|__|`/g, '').replace(/\s+/g, ' ').trim() || 'محادثة'; }
function sortSessions(list) { return list.slice().sort((a, b) => (b.updated || b.created) - (a.updated || a.created)); }
function statusCls(s) { return ACTIVE.includes(s.status) ? (['awaiting_confirmation', 'paused'].includes(s.status) ? 'warn' : 'run') : statusWord(s)[1] === 'bad' ? 'bad' : statusWord(s)[1] === 'warn' ? 'warn' : 'ok'; }
function needRows(ib) { return needRows0(ib).map((r) => ({ ...r, t: cleanTitle(r.t) })); }   // 10-Nov: no markdown marks
function needRows0(ib) {
  const WS = { awaiting_confirmation: 'مستنية تأكيدك قبل ما تبدأ', paused: 'متوقفة مؤقتًا', interrupted: 'اتقطعت لما البرنامج اتقفل' };
  if (ib.decisions) return [   // 09-Nov: decisions first; a failure the system handles itself is not a decision
    ...ib.decisions.map((d) => ({ cls: 'w', ic: '?', t: d.kind === 'proposal' ? (d.title || 'اقتراح') : (d.title || 'محادثة'), s: DEC_WORD[d.kind] || d.why || '', open: `${d.session_id}|props` })),
    ...ib.operational.filter((o) => o.needs === 'you').map((o) => ({ cls: o.kind === 'failed_call' ? 'bad' : 'w', ic: o.kind === 'failed_call' ? '×' : '!', t: o.title || 'محادثة', s: opText(o), open: `${o.session_id}|`, task: o.kind === 'failed_call' ? o.task_id : '' })),
  ];
  return [
    ...ib.waiting.map((w) => ({ cls: 'w', ic: '!', t: w.title || 'محادثة', s: WS[w.status] || w.status, open: `${w.session_id}|props` })),
    ...ib.proposals.map((p) => ({ cls: 'w', ic: '?', t: p.title || 'اقتراح', s: `اقتراح من ${LABEL[p.author] || p.author || ''} · ${p.session_title || ''}`, open: `${p.session_id}|props` })),
    ...ib.failed.map((f) => ({ cls: 'bad', ic: '×', t: `${LABEL[f.agent] || f.agent} ${TASK_WORD[f.status] || f.status}`, s: `${f.session_title || ''} · ${when(f.ended || 0)}`, open: `${f.session_id}|`, task: f.task_id })),
  ];
}
// 09-Nov: what changed since Tarek last opened the app (this computer only; read from the conversation list)
const LAST_OPEN = Number(pref('lastOpen') || 0);
pref('lastOpen', String(Math.floor(Date.now() / 1000)));
window.addEventListener('pagehide', () => pref('lastOpen', String(Math.floor(Date.now() / 1000))));
function sinceHtml() {
  if (!LAST_OPEN || S.sinceHidden || !S.sessions) return '';
  const ch = sortSessions(S.sessions.filter((x) => (x.updated || x.created) > LAST_OPEN));
  if (!ch.length) return '';
  const n = (k) => ch.filter((x) => statusCls(x) === k).length;
  const parts = [[n('ok'), 'خلصت'], [n('bad'), 'فيها مشكلة'], [n('warn'), 'مستنياك'], [n('run'), 'لسه شغالة']].filter((x) => x[0]).map(([c, w]) => `${c} ${w}`);
  return `<div class="sec-h"><h3>من آخر مرة فتحت (${esc(when(LAST_OPEN))})</h3><span class="sub">${esc(ch.length)} محادثة اتغيّرت: ${esc(parts.join('، '))}</span><button class="tbtn" type="button" data-act="sincehide">تمام</button></div>
    <div class="rows">${ch.slice(0, 5).map((x) => `<button class="row" type="button" data-sid="${esc(x.id)}"><span class="dot ${statusCls(x)}"></span><span class="t" dir="auto">${esc(cleanTitle(x.title))}</span><span class="s hide-sm">${esc(statusWord(x)[0])}</span><span class="s">${esc(when(x.updated || x.created))}</span></button>`).join('')}</div>`;
}
function renderHomeBody() {
  if (S.view !== 'home' || !$('homeNeeds')) return;
  if ($('homeSince')) $('homeSince').innerHTML = sinceHtml();
  const ib = S.inbox || { waiting: [], proposals: [], failed: [], count: 0 };
  // the sidebar already lists what needs Tarek; home repeats it only when the sidebar is not on screen
  const show = SMALL.matches || $('app').classList.contains('side-hidden');
  const rowHtml = (r) => `<button class="row ${r.cls}" type="button" data-inbox-open="${esc(r.open)}"><span class="ic">${r.ic}</span><span class="t" dir="auto">${esc(r.t)}</span><span class="s hide-sm" dir="auto">${esc(r.s)}</span><span class="s">افتح</span></button>`;
  const decs = show && ib.decisions ? ib.decisions.map((d) => ({ cls: 'w', ic: '?', t: d.title || 'محادثة', s: DEC_WORD[d.kind] || d.why || '', open: `${d.session_id}|props` })) : [];
  const ops = ib.operational ? ib.operational.map((o) => ({ cls: o.needs === 'you' ? 'bad' : '', ic: o.needs === 'you' ? '×' : '…', t: o.title || 'محادثة', s: opText(o), open: `${o.session_id}|` })) : [];
  const rows = show && !ib.decisions ? needRows(ib) : [];
  $('homeNeeds').innerHTML = (decs.length ? `<h3>قرارات مستنياك <span class="badge warn">${decs.length}</span></h3><div class="rows">${decs.slice(0, 5).map(rowHtml).join('')}</div>` : '')
    + (rows.length ? `<h3>مستنياك <span class="badge warn">${rows.length}</span></h3><div class="rows">${rows.slice(0, 5).map(rowHtml).join('')}</div>` : '')
    + (ops.length ? `<details class="more"${ops.some((o) => o.cls === 'bad') ? ' open' : ''}><summary>مشاكل في الشغل (${ops.length})</summary><div class="rows">${ops.slice(0, 6).map(rowHtml).join('')}</div></details>` : '');
  const a = (S.health && S.health.agents) || {}, lim = S.limits || {};
  $('homeAgents').innerHTML = teamHtml(a, lim);
  $('homeWeek').innerHTML = weekHtml();
  $('homeBase').innerHTML = baseHtml();
  loadHomeData();
}
// ---------------------------------------------------------------- conversations held outside Agent Studio (08-Nov)
// Read from each agent's own history (read-only). Continuing one starts a conversation here: Claude and agy resume
// the same conversation; Codex starts a new session that is given the earlier conversation's text.
S.out = { agent: '', q: '', auto: false, data: null, loading: false, open: '', detail: {}, draft: '' };
const HOW_OUT = { resume: 'بيكمّل نفس المحادثة', context: 'جلسة جديدة ومعاها نص المحادثة' };
function folderName(f) { const p = String(f || '').replace(/[\\/]+$/, '').split(/[\\/]/); return p[p.length - 1] || ''; }
function openOutside() { setView('outside'); if (SMALL.matches) setSide(false); loadOutside(); }
async function loadOutside() {
  S.out.loading = true; renderOutside();
  try { S.out.data = await api(`/api/outside?agent=${encodeURIComponent(S.out.agent)}&q=${encodeURIComponent(S.out.q)}&automated=${S.out.auto ? 1 : 0}`); }
  catch (e) { S.out.data = { items: [], total: 0, automated_hidden: 0, error: e.message }; }
  S.out.loading = false; renderOutside();
}
function outRow(it) {
  const key = it.agent + '|' + it.id, open = S.out.open === key;
  const sub = [folderName(it.folder), it.updated ? when(it.updated) : '', HOW_OUT[it.how]].filter(Boolean).join(' · ');
  return `<div class="orow${open ? ' open' : ''}"><button class="row" type="button" data-oopen="${esc(key)}" aria-expanded="${open}">${av(it.agent)}<span class="t" dir="auto">${esc(it.title)}</span>${it.active ? '<span class="badge warn">مفتوحة دلوقتي برّه</span>' : '<span></span>'}<span class="s">${esc(sub)}</span></button>${open ? outDetail(it, S.out.detail[key]) : ''}</div>`;
}
function outDetail(it, det) {
  const turns = det && det.turns ? det.turns.slice(-6) : [];
  const body = !det ? '<p class="sub">بيحمّل…</p>' : det.error ? `<p class="sub">${esc(det.error)}</p>`
    : turns.length ? turns.map((t) => `<div class="oturn ${t.role}"><b>${t.role === 'you' ? 'إنت' : esc(LABEL[it.agent])}</b><div dir="auto">${esc(t.text.length > 700 ? t.text.slice(0, 700) + '…' : t.text)}</div></div>`).join('')
    : `<p dir="auto">${esc(it.first || '')}</p><p class="sub">agy بيحتفظ بمحادثاته بصيغته الخاصة، فهنا ملخصه بس؛ لما تكمّلها، agy بيكمّل المحادثة نفسها بتاريخها كله.</p>`;
  const how = it.how === 'resume' ? `${LABEL[it.agent]} هيكمّل نفس المحادثة بتاريخها كله، بصلاحية كاملة.` : 'Codex مايقدرش يكمّل نفس الجلسة هنا، فهيبدأ جلسة جديدة ومعاه نص المحادثة اللي فاتت.';
  return `<div class="odet">${it.folder ? `<div class="sub" dir="ltr">${esc(it.folder)}</div>` : ''}<div class="oturns">${body}</div>
    ${it.active ? '<p class="warnline">المحادثة دي اتغيرت من شوية؛ لو لسه مفتوحة عند الـ agent، اقفلها هناك الأول.</p>' : ''}
    <p class="sub">${esc(how)}</p>
    <label class="sr" for="outText">اللي عايز تكمّل بيه</label><textarea id="outText" rows="3" dir="auto" placeholder="اكتب اللي عايز تكمّل بيه…">${esc(S.out.draft)}</textarea>
    <div class="obar"><button class="btn primary" type="button" data-ocont="${esc(it.agent + '|' + it.id)}">كمّلها هنا</button></div></div>`;
}
function renderOutside() {
  const v = $('vOutside'); if (!v || S.view !== 'outside') return;
  const o = S.out, d = o.data;
  const chips = [['', 'الكل'], ...AGENTS.map((a) => [a, LABEL[a]])].map(([k, l]) => `<button type="button" class="${o.agent === k ? 'on' : ''}" data-oagent="${k}" aria-pressed="${o.agent === k}">${esc(l)}</button>`).join('');
  const hidden = d && d.automated_hidden ? d.automated_hidden : 0;
  const list = !d ? '' : d.error ? `<p class="sub">${esc(d.error)}</p>` : d.items.length ? `<div class="rows">${d.items.map(outRow).join('')}</div>`
    : `<p class="sub">${o.q ? 'مفيش محادثة فيها الكلام ده.' : 'مفيش محادثات من برّه البرنامج.'}</p>`;
  const qFocus = document.activeElement && document.activeElement.id === 'outQ';
  v.innerHTML = `<div class="out-wrap"><p class="lead">محادثاتك مع Claude وCodex وagy اللي اتعملت برّه Agent Studio، من تاريخ كل agent نفسه. البرنامج بيقرا التاريخ ده بس، ومابيغيّرش فيه حاجة. افتح واحدة وكمّلها هنا.</p>
    <div class="out-bar"><span class="filters" role="group" aria-label="الـ agent">${chips}</span><input id="outQ" type="search" dir="auto" placeholder="دوّر في العناوين والفولدرات" value="${esc(o.q)}">
      <label class="out-auto"><input id="outAuto" type="checkbox"${o.auto ? ' checked' : ''}> اعرض الجلسات الآلية كمان${!o.auto && hidden ? ` (${hidden})` : ''}</label></div>
    ${o.loading && !d ? '<p class="sub">بيدوّر في تاريخ الـ agents…</p>' : ''}${list}</div>`;
  if (qFocus) { const q = $('outQ'); q.focus(); q.setSelectionRange(q.value.length, q.value.length); }
}
async function loadOutDetail(k) {
  const [a, id] = k.split('|');
  try { S.out.detail[k] = await api(`/api/outside/${a}/${id}`); } catch (e) { S.out.detail[k] = { error: e.message }; }
  renderOutside();
  const t = $('outText'); if (t) t.focus();
}
async function continueOutside(k, btn) {
  const [a, id] = k.split('|');
  const text = (($('outText') && $('outText').value) || '').trim();
  if (!text) { toast('اكتب الأول اللي عايز تكمّل بيه.', true); if ($('outText')) $('outText').focus(); return; }
  btn.disabled = true;
  try {
    const r = await post('/api/sessions', { request: text, continue_native: { agent: a, native_id: id }, unenforced_ack: true });
    S.out.draft = ''; await loadSessions(); openSession(r.id);
  } catch (e) { toast(e.message, true); btn.disabled = false; }
}
let oT = null;
function outsideEvents() {
  const v = $('vOutside');
  v.addEventListener('click', (e) => {
    const t = e.target.closest('[data-oagent],[data-oopen],[data-ocont]'); if (!t) return;
    if (t.dataset.oagent != null) { S.out.agent = t.dataset.oagent; S.out.open = ''; loadOutside(); return; }
    if (t.dataset.oopen) { const k = t.dataset.oopen; S.out.open = S.out.open === k ? '' : k; renderOutside(); if (S.out.open && !S.out.detail[k]) loadOutDetail(k); return; }
    if (t.dataset.ocont) continueOutside(t.dataset.ocont, t);
  });
  v.addEventListener('input', (e) => {
    if (e.target.id === 'outText') S.out.draft = e.target.value;
    if (e.target.id === 'outQ') { clearTimeout(oT); oT = setTimeout(() => { S.out.q = e.target.value.trim(); S.out.open = ''; loadOutside(); }, 300); }
  });
  v.addEventListener('change', (e) => { if (e.target.id === 'outAuto') { S.out.auto = e.target.checked; loadOutside(); } });
}
function renderHomeLists() { renderSessList(); if (S.view === 'home') renderHomeBody(); }
// ---------------------------------------------------------------- sidebar: needs you, running, pinned, projects, recent
S.selecting = false; S.selected = new Set(); S.menuFor = null; S.projClosed = new Set(JSON.parse(pref('projClosed') || '[]'));
function sessMenu(s) {
  return `<div class="sess-menu" role="menu">
    <button type="button" role="menuitem" data-sess-act="pin" data-for="${esc(s.id)}">${s.pinned ? 'شيل التثبيت' : 'ثبّت فوق'}</button>
    <button type="button" role="menuitem" data-sess-act="rename" data-for="${esc(s.id)}">غيّر الاسم</button>
    <button type="button" role="menuitem" data-sess-act="project" data-for="${esc(s.id)}">انقل لمشروع</button>
    <button type="button" role="menuitem" data-sess-act="continue" data-for="${esc(s.id)}">كمّل في محادثة جديدة</button><hr>
    <button type="button" role="menuitem" class="danger" data-sess-act="delete" data-for="${esc(s.id)}">امسح</button></div>`;
}
function listBy() { return (S.appSt && S.appSt.ui_list_by) || pref('listBy') || 'time'; }
function setListBy(v) {
  pref('listBy', v); if (S.appSt) S.appSt.ui_list_by = v;
  api('/api/settings', { method: 'PUT', body: JSON.stringify({ ui_list_by: v }) }).catch(() => {});
  renderSessList();
}
// 11-Nov: a row's title and the line under it share the title's direction (first Arabic or Latin letter decides)
function titleDir(t) { const m = String(t || '').match(/[A-Za-z؀-ۿ]/); return m && /[؀-ۿ]/.test(m[0]) ? 'rtl' : 'ltr'; }
function siItem(s, inProj, tagProj) {
  const sel = S.selecting ? `<input type="checkbox" class="sess-check" data-check-sid="${esc(s.id)}"${S.selected.has(s.id) ? ' checked' : ''} aria-label="اختار ${esc(cleanTitle(s.title))}">` : '';
  return `<div class="si${s.id === S.sid ? ' on' : ''}${inProj ? ' in-proj' : ''}">${sel}<button class="open" type="button" data-sid="${esc(s.id)}" title="${esc(statusWord(s)[0])}"><span class="dot ${statusCls(s)}"></span><span class="tx" dir="${titleDir(s.title)}"><span class="t">${s.pinned ? '★ ' : ''}${esc(cleanTitle(s.title))}</span><span class="w">${tagProj && s.project ? `<i class="pj" dir="auto" title="${esc(s.project)}">${esc(s.project)}</i>` : ''}<span class="tm">${esc(when(s.updated || s.created))}</span></span></span></button>
    ${S.selecting ? '' : `<button class="more" type="button" data-sess-menu="${esc(s.id)}" aria-label="خيارات ${esc(s.title || 'المحادثة')}" aria-expanded="${S.menuFor === s.id}">&#8943;</button>`}${S.menuFor === s.id ? sessMenu(s) : ''}</div>`;
}
function renderSessList() {
  const box = $('sideList'); if (!box) return;
  const keepFocus = document.activeElement && document.activeElement.id === 'homeSearch';
  const ib = S.inbox || { waiting: [], proposals: [], failed: [], count: 0 };
  S._inboxDrawn = ib.count || 0;
  const all = sortSessions(S.sessions);
  const running = all.filter((s) => ['created', 'running'].includes(s.status));
  const pinned = all.filter((s) => s.pinned && !running.includes(s));
  const names = [...new Set([...projects().map((p) => p.name), ...all.map((s) => s.project).filter(Boolean)])];
  const byTime = listBy() === 'time';
  const rest = all.filter((s) => !s.pinned && !running.includes(s) && (byTime || !s.project));
  let h = `<label class="sr" for="homeSearch">فلتر المحادثات</label><input id="homeSearch" class="side-search side-filter" type="search" placeholder="فلتر بالاسم" value="${esc(S.q)}" autocomplete="off">`;
  if (S.selecting) h += `<div class="selbar"><span>${S.selected.size} متحددة</span><button class="tbtn" type="button" id="btnSelAll">الكل</button><button class="tbtn stop" type="button" id="btnSelDelete"${S.selected.size ? '' : ' disabled'}>امسح</button><button class="tbtn" type="button" id="btnSelect">إلغاء</button></div>`;
  const rows = needRows(ib);
  // 10-Nov (Tarek: "عايزها تتشال"): old failed attempts can be removed from the list (the conversation keeps them)
  if (rows.length) h += `<div class="sgh">مستنياك <span class="n">${rows.length}</span>${rows.some((r) => r.task) ? '<button type="button" data-inbox-dismiss="all" title="شيل كل المحاولات اللي فشلت من القايمة؛ المحادثات نفسها مش هتتغيّر">شيل المحاولات القديمة</button>' : ''}</div>${rows.slice(0, 6).map((r) => `<div class="ibxw"><button class="ibx ${r.cls === 'bad' ? 'bad' : ''}" type="button" data-inbox-open="${esc(r.open)}"><span class="ic">${r.ic}</span><span class="x"><b dir="auto">${esc(r.t)}</b><span dir="auto">${esc(r.s)}</span></span></button>${r.task ? `<button class="ibx-x" type="button" data-inbox-dismiss="${esc(r.task)}" title="شيلها من القايمة؛ المحادثة نفسها مش هتتغيّر" aria-label="شيلها من القايمة">×</button>` : ''}</div>`).join('')}`;
  if (running.length) h += `<div class="sgh">شغالة دلوقتي</div>${running.map((s) => siItem(s)).join('')}`;
  if (pinned.length) h += `<div class="sgh">مثبتة</div>${pinned.map((s) => siItem(s)).join('')}`;
  h += `<div class="listby" role="group" aria-label="طريقة عرض المحادثات"><button type="button" class="${byTime ? 'on' : ''}" data-listby="time" aria-pressed="${byTime}">بالوقت</button><button type="button" class="${byTime ? '' : 'on'}" data-listby="project" aria-pressed="${!byTime}">بالمشروع</button></div>`;
  if (!byTime) h += `<div class="sgh">المشاريع<button type="button" data-act="newproj" title="مشروع جديد">+ مشروع</button></div>`;
  if (!byTime && !names.length) h += '<p class="sub" style="padding:0 8px;margin:2px 0 6px">جمّع المحادثات وشروطها الثابتة تحت مشروع.</p>';
  for (const n of byTime ? [] : names) {
    const list = all.filter((s) => s.project === n && !s.pinned && !running.includes(s));
    const open = !S.projClosed.has(n);
    h += `<button class="proj-h" type="button" data-projtoggle="${esc(n)}" aria-expanded="${open}"><svg class="chev" viewBox="0 0 24 24"><path d="M6 9l6 6 6-6"/></svg><span dir="auto">${esc(n)}</span><span class="c">${list.length}</span></button>`;
    if (open) h += list.slice(0, S.sideAll ? 1e9 : 8).map((s) => siItem(s, true)).join('') + (list.length > 8 && !S.sideAll ? `<button class="side-more" type="button" data-act="sidemore">كل محادثات المشروع (${list.length})</button>` : '');
  }
  // 11-Nov (Tarek: "لغيت ميزة العرض من خلال وقت العمل ... اليوم امس - تاريخ"): by time, every conversation shows
  // under its day, in a project or not; older ones group by month
  const sel = S.selecting ? '' : '<button type="button" id="btnSelect" title="اختار أكتر من محادثة عشان تمسحهم">تحديد</button>';
  const cap = S.sideAll ? 1e9 : 30;
  const day0 = new Date(); day0.setHours(0, 0, 0, 0);
  const groups = [];
  rest.forEach((x) => {
    const d = new Date((x.updated || x.created) * 1000), age = Math.floor((day0 - new Date(d.getFullYear(), d.getMonth(), d.getDate())) / 86400000);
    const label = age <= 0 ? 'النهارده' : age === 1 ? 'امبارح' : age < 7 ? 'آخر 7 أيام'
      : d.toLocaleDateString(document.documentElement.lang === 'en' ? 'en-GB' : 'ar-EG', { month: 'long', year: 'numeric' });
    if (!groups.length || groups[groups.length - 1][0] !== label) groups.push([label, []]);
    groups[groups.length - 1][1].push(x);
  });
  if (!groups.length || groups[0][0] !== 'النهارده') groups.unshift(['النهارده', []]);
  let shown = 0;
  groups.forEach(([label, list], i) => {
    if (shown >= cap) return;
    const part = list.slice(0, cap - shown); shown += part.length;
    h += `<div class="sgh">${esc(label)}${i === 0 ? sel : ''}</div>${part.length ? part.map((x) => siItem(x, false, byTime)).join('') : '<p class="sub" style="padding:0 8px;margin:2px 0 6px">مفيش.</p>'}`;
  });
  if (rest.length > shown) h += `<button class="side-more" type="button" data-act="sidemore">اعرض الكل (${rest.length})</button>`;
  box.innerHTML = h;
  if (keepFocus) { const i = $('homeSearch'); i.focus(); i.setSelectionRange(i.value.length, i.value.length); }
  const a = (S.health && S.health.agents) || {}, lim = S.limits || {};
  const footAgents = [...AGENTS, ...(S.ds && S.ds.ready && !AGENTS.includes('deepseek') ? ['deepseek'] : [])];
  $('sideAgents').innerHTML = footAgents.map((x) => {
    const st = !S.health ? ['mute', 'بيتأكد'] : x === 'deepseek' || (a[x] && a[x].cli_found) ? (lim[x] ? ['warn', 'خلص حده'] : ['ok', 'جاهز']) : ['bad', 'مش متسطّب'];
    return `<span class="sa" title="${esc(LABEL[x])}: ${st[1]}">${av(x)}<i class="dot ${st[0]}"></i></span>`;
  }).join('');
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
    if (r.skipped_running.length) toast(`${nAr(r.skipped_running.length, 'محادثة شغالة ماتمسحتش', 'محادثتين شغالين ماتمسحوش', 'محادثات شغالة ماتمسحتش', 'محادثة شغالة ماتمسحتش')}: وقّفها الأول.`, true);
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
  const atts = S.newAtts, o = S.newOpts || (S.newOpts = defaultOpts());
  b.innerHTML = `<div class="ask"><div class="mention-pop" id="mentionPop" role="listbox" hidden></div><div class="slash-pop" id="slashPop" role="listbox" aria-label="المهارات والأدوات" hidden></div><label class="sr" for="box">طلبك</label>
      <textarea id="box" rows="3" dir="${dirOf(S.draft) === 'rtl' ? 'rtl' : 'auto'}" placeholder="اكتب المهمة زي ما بتكلم زميل… Enter يبعت، Shift+Enter سطر جديد، @ عشان تختار agent، / لمهارات الـ agents وأدواتهم">${esc(S.draft)}</textarea>
      ${atts.length ? `<div class="atts">${atts.map((a, i) => `<span class="att">${esc(a.name)}<button type="button" data-unatt="${i}" aria-label="شيل ${esc(a.name)}">×</button></span>`).join('')}</div>` : ''}
      <div class="bar"><button class="pill" data-act="attach" type="button"><svg viewBox="0 0 24 24"><path d="M21 12.5l-8.6 8.6a5 5 0 0 1-7-7L14 5.5a3.4 3.4 0 0 1 4.8 4.8l-8.5 8.5a1.7 1.7 0 0 1-2.4-2.4l7.8-7.8"/></svg>إرفاق</button>
        <button class="pill talk${VM.on ? ' on' : ''}" data-act="voice" type="button"><svg viewBox="0 0 24 24"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/></svg>${VM.on ? 'وقّف الكلام' : 'اتكلم'}</button>
        <button class="pill" data-act="newopts" type="button" aria-expanded="${!!S.newPop}"><svg viewBox="0 0 24 24"><path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12"/><circle cx="16" cy="6" r="2"/><circle cx="10" cy="12" r="2"/></svg>خيارات متقدمة</button>
        <button class="pill" data-act="savetpl" type="button" title="احفظ الطلب ده وخياراته كقالب ترجع له">احفظ كقالب</button>
        <button class="pill imp" id="btnImprove" data-act="improve" type="button" title="يرتّب طلبك في شكل واضح للـ agents قبل ما تبدأ؛ بتشوفه وتعدّله الأول، وكلامك الأصلي بيتبعت معاه"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3l1.6 4.4L18 9l-4.4 1.6L12 15l-1.6-4.4L6 9l4.4-1.6zM18.5 14l.8 2.2 2.2.8-2.2.8-.8 2.2-.8-2.2-2.2-.8 2.2-.8z"/></svg><span>حسّن الطلب</span></button>
        <span class="sp"></span><span class="sub" id="draftNote">${S.draft ? 'المسودة محفوظة' : ''}</span>
        <button class="btn primary" data-act="start" type="button">ابدأ</button></div>
      <div class="pop" id="newPop"${S.newPop ? '' : ' hidden'}></div></div>
    ${voiceBar()}
    <div class="route" id="routeLine">${esc(S.routeText || 'Auto بيختار الـ agents وطريقة شغلهم من طلبك؛ هتشوف هنا مين وإزاي قبل ما تبدأ.')}</div>
    <div id="modeHint" class="mhint" aria-live="polite">${modeHintHtml()}</div>
    <div class="modes" role="radiogroup" aria-label="طريقة الشغل">${MODES.filter(([k]) => k === 'auto' || (k === 'hermes_lead' && hermesUp()) || k === o.mode || S.modesOpen).map(([k, l, s]) => `<button type="button" class="mode${o.mode === k ? ' on' : ''}" role="radio" aria-checked="${o.mode === k}" data-mode="${k}"><b>${esc(l)}</b><span>${esc(s)}</span></button>`).join('')}<button type="button" class="mode more" data-act="modesmore" aria-expanded="${S.modesOpen}"><b>${S.modesOpen ? 'أقل' : 'طريقة تانية'}</b><span>${S.modesOpen ? 'خبّي باقي الطرق' : 'دردشة، مراجعة، نقاش، شغل متقسم، agent واحد'}</span></button></div>
    ${templatesRow()}`;
  if (S.newPop) renderNewPop(true);
  if (SL.open) renderSlash();
}
function renderNewPop(force) {
  const p = $('newPop'); if (!p || !S.newPop) return;
  if (!force && $('optsPanel')) return;
  if ($('optsPanel')) readOpts();
  p.innerHTML = `<h4>خيارات المحادثة الجديدة</h4>${optionsHtml()}`;
  if (!S.models && !S.modelsAsked) { S.modelsAsked = true; loadModels().then(() => renderNewPop(true)); }
}
function defaultOpts() { return { mode: 'auto', coordinator: 'auto', rounds: '', modes: { claude: 'full', codex: 'full', agy: 'full', hermes: 'full', kimi: 'full' }, web: S.appSt ? !!S.appSt.web : true, sensitive: false, sensAuth: '', nativeAuth: '', ack: false, acceptance: '',
  models: { claude: { model: '', effort: '' }, codex: { model: '', effort: '' }, agy: { model: '', effort: '' }, hermes: { model: '', effort: '' }, kimi: { model: '', effort: '' } } }; }
const HOW_WORD = { group: 'دردشة جماعية: كل واحد يرد', direct: 'agent واحد يرد', handoff: 'واحد يعمل وواحد يراجع', review: 'مراجعة مستقلة', discussion: 'نقاش', team: 'تقسيم لمسارات شغل', teamrun: 'فريق محفوظ بخطوات شغله', auto: 'Auto' };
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
  return `<div class="options" id="optsPanel">
    <label>طريقة شغلهم مع بعض${selHtml('optMode', o.mode, [['auto', 'Auto (المقترح)'], ['group', 'دردشة جماعية: كل واحد يرد'], ['direct', 'agent واحد يرد'], ['discussion', 'نقاش'], ['review', 'مراجعة مستقلة'], ['team', 'تقسيم لمسارات شغل'], ['hermes_lead', 'Hermes يدير الشغل ويوزّعه']])}</label>
    <label>مين يكتب الإجابة النهائية${selHtml('optCoord', o.coordinator, [['auto', 'Auto'], ['claude', 'Claude'], ['codex', 'Codex'], ['agy', 'agy'], ['hermes', 'Hermes'], ['kimi', 'Kimi'], ...(dsOk(null) ? [['deepseek', 'DeepSeek']] : [])])}</label>
    <label>أقصى عدد جولات<input id="optRounds" type="number" min="1" max="99" placeholder="من طلبك، وإلا 2" value="${esc(o.rounds)}"></label>
    <label>المشروع${selHtml('optProject', o.project || '', [['', 'من غير مشروع'], ...projects().map((x) => [x.name, x.name])])}</label>
    <label>أقصى عدد مكالمات لكل رسالة<input id="optCap" type="number" min="1" max="80" placeholder="${esc((S.appSt && S.appSt.max_calls_hard) || 40)}" value="${esc(o.cap || '')}"></label>
    <label class="full">الإجابة الكويسة لازم يكون فيها (اختياري)<input id="optAcc" type="text" dir="auto" value="${esc(o.acceptance)}" placeholder="الـ agent اللي بيراجع الإجابة النهائية بيستخدم ده"></label>
    <div class="full sub">كل الـ agents عندهم صلاحية تنفيذ كاملة في كل محادثة، من أول رسالة.</div>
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
  o.web = $('optWeb').checked; o.sensitive = $('optSens').checked;
  o.models = readPickers('opt');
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
      const r = await post('/api/route-preview', { request: text, ...sendMode(o), attachments: S.newAtts });
      const how = r.collab ? 'شغل مشترك: كل واحد يكتب مسودة لوحده، وواحد يدمج المسودات، والباقي يراجعوا' : HOW_WORD[r.pattern] || r.pattern;
      S.routeText = `${o.mode === 'auto' ? 'Auto: ' : o.mode === 'hermes_lead' ? 'Hermes يدير: ' : ''}${how} · ${r.participants.map((a) => LABEL[a]).join('، ')}${r.rounds ? ` · ${r.rounds} جولات` : ''} · حوالي ${r.planned_calls} مكالمة${r.estimate ? ' · ' + estText(r.estimate) : ''}`;
      if (line()) line().textContent = S.routeText;
      S.modeHint = r.mode_hint || null;
      if ($('modeHint')) $('modeHint').innerHTML = modeHintHtml();
    } catch (_) {}
  }, 450);
}
// 09-Nov: the evaluation results may suggest a mode for this kind of request, with the measured reason. Shown only in
// Auto and only when the trials show a clear difference; Tarek takes it or dismisses it for this kind of request.
const HINT_TYPE = { email_draft: 'إيميل', policy_review: 'مراجعة سياسة', excel_analysis: 'تحليل Excel', okr_development: 'OKRs', code_change: 'تعديل كود' };
function modeHintHtml() {
  const h = S.modeHint, o = S.newOpts || defaultOpts();
  if (!h || !h.mode || o.mode !== 'auto' || (S.hintOff || []).includes(h.task_type)) return '';
  const m = MODES.find((x) => x[0] === h.mode);
  if (!m) return '';
  return `<span class="sub">من نتايج التقييم (${esc(h.n)} تجربة على ${esc(HINT_TYPE[h.task_type] || h.label)}): الأنسب «${esc(m[1])}».</span>
    <span class="sub" dir="ltr">${esc(h.basis)}</span>
    <button class="btn small" type="button" data-hint="yes">استخدمه</button><button class="btn small" type="button" data-hint="no">لأ</button>`;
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
    ['الصلاحيات', 'كاملة لكل الـ agents'],
    ['حساسة', s.sensitive ? 'أيوه، في الذاكرة بس' : 'لأ']];
  const d = sessDraft(s);
  return `<h4>خيارات المحادثة دي</h4><dl class="kv">${fixed.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join('')}</dl>
    <h3 class="opts-sub">غيّر وهي شغالة</h3>
    <p class="lead">بيطبّق من المكالمة الجاية؛ الرد اللي بيتكتب دلوقتي بيكمّل بإعداداته.</p>
    <div class="options" id="sessOptsForm">
      ${modelPickers('so', d.models, () => 'زي الإعدادات')}
      <label class="row"><input id="soWeb" type="checkbox"${d.web ? ' checked' : ''}> مسموح بالبحث على النت</label>
      <label>أقصى عدد مكالمات للمحادثة دي<input id="soCap" type="number" min="1" max="80" value="${esc(d.cap)}"></label>
      <div class="row"><button class="btn primary" data-act="applySessOpts" type="button">طبّق</button><button class="btn" data-act="newconv" type="button">محادثة جديدة</button></div>
    </div>`;
}
function sessDraft(s) {
  if (!S.soDraft || S.soDraft.sid !== s.id) {
    const st = s.settings || {};
    S.soDraft = { sid: s.id, modes: { claude: 'full', codex: 'full', agy: 'full', hermes: 'full', kimi: 'full' },
      models: JSON.parse(JSON.stringify(st.agent_models || {})), web: !!st.web, ack: false, cap: st.max_calls_hard || (S.appSt && S.appSt.max_calls_hard) || 40 };
  }
  return S.soDraft;
}
function readSessDraft() {
  const d = S.soDraft; if (!d || !$('sessOptsForm')) return;
  d.models = readPickers('so'); d.web = $('soWeb').checked; d.cap = $('soCap') ? $('soCap').value : d.cap;
}
async function applySessOpts() {
  readSessDraft(); const d = S.soDraft; if (!d || d.sid !== S.sid) return;
  try {
    const r = await api(`/api/sessions/${S.sid}/settings`, { method: 'PATCH', body: JSON.stringify({ agent_models: d.models, web: d.web, max_calls_hard: d.cap ? Number(d.cap) : null }) });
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
function renderHeader() {
  const s = S.sess;
  renderRailState();
  if (S.view === 'settings') { $('title').textContent = 'الإعدادات'; $('title').setAttribute('dir', document.documentElement.dir); $('status').innerHTML = '<span>بتتطبّق على كل المحادثات على الجهاز ده</span>'; $('actions').innerHTML = ''; $('actions').dataset.html = ''; return; }
  if (S.view === 'teams') { $('title').textContent = 'الفرق'; $('title').setAttribute('dir', document.documentElement.dir); $('status').innerHTML = '<span>فرق من agents حقيقيين: كل خطوة مكالمة فعلية</span>'; $('actions').innerHTML = ''; $('actions').dataset.html = ''; return; }
  if (S.view === 'outside') { $('title').textContent = 'محادثات من برّه البرنامج'; $('title').setAttribute('dir', document.documentElement.dir); $('status').innerHTML = '<span>من تاريخ كل agent نفسه</span>'; $('actions').innerHTML = ''; $('actions').dataset.html = ''; return; }
  const home = S.view === 'home' || !s;
  if (home) { $('title').textContent = 'مهمة جديدة'; $('title').setAttribute('dir', document.documentElement.dir); $('status').innerHTML = ''; $('actions').innerHTML = ''; $('actions').dataset.html = ''; return; }
  $('title').textContent = cleanTitle(s.title); $('title').title = cleanTitle(s.title); $('title').setAttribute('dir', dirOf(cleanTitle(s.title)));
  const [word, cls] = statusWord(s);
  const r = s.routing || {};
  const working = participants().filter((a) => agentState(a)[0] === 'working');
  let now = '';
  if (ACTIVE.includes(s.status)) {
    const running = (s.tasks || []).filter((t) => t.status === 'running' || t.status === 'queued');
    const ph = running.length ? phase(running[running.length - 1].step_key) : '';
    now = working.length ? ` · <b>${esc(working.map((a) => LABEL[a]).join(' و'))}</b> ${working.length > 1 ? 'شغالين' : esc(agentState(working[0])[1])}${ph ? ' · ' + esc(ph) : ''}` : (ph ? ' · ' + esc(ph) : '');
  }
  $('status').innerHTML = `<span class="dot ${cls === 'run' ? 'run' : cls}"></span><span>${esc(word)}</span>${now}<span>· ${esc(HOW_WORD[r.pattern] || HOW_WORD[s.mode] || 'Auto')}</span>${s.project ? `<span class="projtag" dir="auto">${esc(s.project)}</span>` : ''}${s.sensitive ? '<span class="badge warn">حساسة</span>' : ''}`;
  const busy = s.live && s.live.busy;
  const synthStarted = (s.tasks || []).some((t) => (t.step_key || '').startsWith('synthesis') || t.step_key === 'team-integrate');
  let act = '';
  const md = s.live && s.live.mandate;
  if (md) {
    const left = Math.max(0, Math.round((md.since + md.minutes * 60 - Date.now() / 1000) / 60));
    act += `<span class="mandate${md.stopped ? ' stopping' : ''}" title="قلت للفريق يكمّل لحد ما كل واحد يخلص أو يقف، أو تكتب إنت، أو توقفه، أو يوصل لحد.">${md.stopped ? 'بنوقف التكليف' : 'شغالين على تكليفك'} · جولة ${md.rounds}/${md.max_rounds} · فاضل ${left} د</span>`;
    if (!md.stopped) act += `<button class="tbtn" data-act="stopmandate" type="button">وقّف التكليف</button>`;
  }
  const sp = s.live && s.live.stop;
  if (sp && sp.state !== 'stopped') act += `<span class="mandate stopping">${sp.state === 'stopping' ? 'بيوقف' : 'الإيقاف لسه ماتأكدش'} · مستني ${(sp.waiting || []).length}</span>`;
  if (busy && ['discussion', 'review'].includes(s.mode) && !synthStarted) act += `<button class="tbtn" data-act="finish" type="button" title="سيب الجولات الباقية؛ الإجابة النهائية تتكتب بعد الردود الحالية"><span class="lbl">خلّص دلوقتي</span><svg class="only-sm" viewBox="0 0 24 24"><path d="M5 12l4 4 10-10"/></svg></button>`;
  if (busy || s.status === 'awaiting_confirmation') act += `<button class="tbtn stop" data-act="stop" type="button" title="وقّف كل المكالمات الشغالة؛ الشغل اللي خلص محفوظ"><svg viewBox="0 0 24 24"><rect x="6" y="6" width="12" height="12" rx="2"/></svg><span class="lbl">إيقاف</span></button>`;
  if (s.status === 'paused') act += `<button class="tbtn" data-act="resume" type="button">كمّل</button>`;
  if ($('actions').dataset.html !== act) { $('actions').dataset.html = act; $('actions').innerHTML = act; }
  renderPulse();
}
// the pulse: who is in this conversation and what each one is doing right now
function renderPulse() {
  const s = S.sess, p = $('pulse'); if (!p) return;
  if (!s) { p.innerHTML = ''; p.dataset.html = ''; return; }
  const C = chapterModel();
  const counts = { dec: C.chs.filter((c) => c.flags.dec).length, fr: C.chs.filter((c) => c.flags.fr).length, files: C.chs.filter((c) => c.flags.files).length };
  const pills = participants().map((a) => {
    const [c, w, t0] = agentState(a);
    const bad = ['فشل', 'متوقف', 'خلص وقته'].includes(w);
    return `<button class="ap ${c}${bad ? ' bad' : ''}" data-agent="${a}" type="button" title="${LABEL[a]}: ${esc(w)}. اضغط للتفاصيل.">${av(a)}<b>${LABEL[a]}</b><span>${esc(w)}${t0 ? ' ' + since(t0, 'short') : ''}</span></button>`;
  }).join('');
  const f = (k, l, n) => `<button type="button" data-filter="${k}" class="${S.filter === k ? 'on' : ''}" aria-pressed="${S.filter === k}">${l}${n != null ? `<span class="n">${n}</span>` : ''}</button>`;
  const ph = `${pills}<span class="sp"></span>${C.chs.length > 2 ? `<span class="filters" role="group" aria-label="اعرض">${f('all', 'الكل', null)}${f('dec', 'قرارات', counts.dec)}${f('fr', 'خلافات وأعطال', counts.fr)}${f('files', 'ملفات', counts.files)}</span>` : ''}${C.chs.length > 2 ? `<select class="only-sm chapjump" id="chapJump" aria-label="روح لفصل"><option value="">الفصول</option>${C.chs.map((c) => `<option value="${esc(c.key)}">${c.n}. ${esc(excerpt((c.user && c.user.text) || '', 40))}</option>`).join('')}</select>` : ''}`;
  if (p.dataset.html !== ph) { p.dataset.html = ph; p.innerHTML = ph; }
}
// Companions 2.0 - Multi-visitor choreographic system
const POSE_SETS = {   // 12-Nov: every agent has a full set (claude, agy by agy; kimi, deepseek, half of hermes by Codex)
  codex: ['work', 'inspect', 'attention', 'deliver'],
  claude: ['work', 'inspect', 'attention', 'deliver'],
  agy: ['work', 'inspect', 'attention', 'deliver'],
  hermes: ['work', 'inspect', 'attention', 'deliver'],     // work, inspect by agy; attention, deliver by Codex
  kimi: ['work', 'inspect', 'attention', 'deliver'],       // drawn by Codex (12-Nov)
  deepseek: ['work', 'inspect', 'attention', 'deliver'],   // drawn by Codex (12-Nov)
};
const POSE_SEQUENCES = {
  alert: ['attention', 'inspect', 'attention'],
  trick: ['inspect', 'deliver', 'work'],
  task: ['attention', 'work', 'deliver'],
  summary: ['work', 'inspect', 'deliver'],
};
const KIND_LABELS = {
  alert: 'تنبيه',
  trick: 'نصيحة',
  task: 'إضافة مهمة',
  summary: 'ملخص',
};

// Dismissed events survive page reload (localStorage wrapped in try/catch)
const DISMISSED_KEY = 'as2.dismissed_companions';
function getDismissedEvents() {
  try {
    const raw = localStorage.getItem(DISMISSED_KEY);
    return raw ? new Set(JSON.parse(raw)) : new Set();
  } catch (_) {
    return new Set();
  }
}
function saveDismissedEvent(id) {
  if (!id) return;
  try {
    const set = getDismissedEvents();
    set.add(String(id));
    const arr = Array.from(set).slice(-500);
    localStorage.setItem(DISMISSED_KEY, JSON.stringify(arr));
  } catch (_) {}
}
function isDismissedEvent(id) {
  if (!id) return false;
  try {
    return getDismissedEvents().has(String(id));
  } catch (_) {
    return false;
  }
}

// Active visitors and overflow queue
const VISITORS = {
  active: [],
  queue: [],
  live: new Map(),
  openCompact: false,
  tipOpen: new Set(),
};
let visitorSeq = 0;
const VISITOR_H = 280;    // figure plus its card
const MIN_GUTTER = 170;   // a side narrower than this would push the figure over the text: use the compact peek

function resetCompanion() {
  for (const v of VISITORS.active) {
    if (v.timer) { clearInterval(v.timer); v.timer = null; }
    if (v.travelTimer) { clearTimeout(v.travelTimer); v.travelTimer = null; }
  }
  VISITORS.active = [];
  VISITORS.queue = [];
  if (pumpTimer) { clearTimeout(pumpTimer); pumpTimer = null; }
  VISITORS.live.clear();
  VISITORS.openCompact = false;
  VISITORS.tipOpen.clear();
  renderCompanion();
}

function egyptianCompanionLine(value) {
  if (typeof value !== 'string') return '';
  const line = noteLine(value);
  return /[\u0621-\u064a]{2}.*[\u0621-\u064a]{2}/u.test(line) && line.length <= 160 ? line : '';
}

function companionSummary(reply, outcome) {
  const text = egyptianCompanionLine(reply?.body?.peer_result?.studio_takeaway);
  if (text) return text;
  const summary = egyptianCompanionLine(reply?.body?.peer_result?.summary);
  if (/(?:لقيت|طلع|شلت|عدّت|فيه|دلوقتي|اتراجع|اتأكد|بعد ما|لسه|اشتغلت)/u.test(summary)) return summary;
  if (outcome?.unresolved?.length) return `فيه نقاط لسه مفتوحة في التسليم (${outcome.unresolved.length}).`;
  const reviewer = outcome?.verification?.by;
  if (outcome?.status === 'verified' && LABEL[reviewer]) return `النتيجة عدّت المراجعة المستقلة من ${LABEL[reviewer]}.`;
  return '';
}

function replyLine(reply) {
  const pr = reply?.body?.peer_result || {};
  const own = companionSummary(reply, null);
  if (own) return own;
  for (const v of [pr.studio_takeaway, pr.summary]) {
    const line = noteLine(v);
    if (line) return line.length > 150 ? line.slice(0, 149).replace(/\s+\S*$/, '') + '…' : line;
  }
  return '';
}

function companionTestResult(e) {
  const m = e.meta || {};
  const started = S.events.findLast((x) => x.type === 'tool.started' && x.task_id === e.task_id && x.meta?.tool_id === m.tool_id);
  const command = started?.body?.summary || e.body?.summary;
  if (typeof command !== 'string' || !/\b(?:pytest|vitest|jest|npm\s+(?:run\s+)?test|pnpm\s+test|dotnet\s+test|go\s+test|cargo\s+test)\b/i.test(command)) return '';
  const output = typeof e.body?.output === 'string' ? e.body.output : '';
  const passed = output.match(/\b(\d+) passed\b/i)?.[1];
  const failed = output.match(/\b(\d+) failed\b/i)?.[1];
  if (Number(failed) > 0) return `عدد الاختبارات اللي فشلت: ${failed}. افتح المتابعة عشان تشوف السبب.`;
  if (m.status === 'error' || (m.exit_code != null && m.exit_code !== 0)) return 'تشغيل الاختبارات وقف بخطأ. افتح المتابعة عشان تشوف السبب.';
  if (Number(passed) > 0) return `الاختبارات اللي اشتغلت عدّت كلها (${passed}).`;
  return m.exit_code === 0 ? 'تشغيل الاختبارات خلص بنجاح.' : '';
}

function companionLiveLine(e) {
  if (!e.task_id || !e.body?.text) return '';
  const chunks = ((VISITORS.live.get(e.task_id) || '') + e.body.text).split('\n');
  VISITORS.live.set(e.task_id, chunks.pop().slice(-640));
  for (const chunk of chunks.reverse()) {
    const match = chunk.match(/^\s*تحديث مفيد\s*:\s*(.+)$/u);
    const line = egyptianCompanionLine(match?.[1]);
    if (line) return line;
  }
  return '';
}

function refreshCompanionText(e) {
  let changed = false;
  for (const v of VISITORS.active) {
    if (v.jump === e.seq || v.source === e.seq) {
      if (v.final && e.type === 'final.result' && e.body?.outcome?.final_artifact) {
        v.artifact = e.body.outcome.final_artifact;
      }
      const reply = e.type === 'agent.message' ? e : S.events.find((x) => x.seq === v.jump);
      if (v.generic) {
        const line = replyLine(reply);
        if (line) { v.text = line; v.generic = false; }
      }
      v.text = v.text || companionSummary(reply, v.final ? e.body?.outcome : null);
      v.tip = v.tip || egyptianCompanionLine(reply?.body?.peer_result?.studio_tip);
      changed = true;
    }
  }
  if (changed) renderCompanion();
}

function getPoseImageUrl(agent, pose) {
  if (POSE_SETS[agent] && POSE_SETS[agent].includes(pose)) {
    return `/static/myth-${agent}-${pose}.png`;
  }
  return `/static/myth-${agent}.png`;
}

function startPoseTimer(v) {
  if (v.timer) { clearInterval(v.timer); v.timer = null; }
  if (!POSE_SETS[v.agent]) return;
  const seq = POSE_SEQUENCES[v.kind] || ['work', 'inspect', 'deliver'];
  if (!seq || seq.length <= 1) return;

  const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  if (reduced) return;

  v.timer = setInterval(() => {
    if (document.hidden) return;
    v.poseIndex = (v.poseIndex + 1) % seq.length;
    const pose = seq[v.poseIndex];
    const url = getPoseImageUrl(v.agent, pose);
    const el = $('visitor-' + v.id);
    if (!el) return;
    const front = el.querySelector('.pose-front');
    const back = el.querySelector('.pose-back');
    if (front && back) {
      back.src = front.src;
      front.style.opacity = '0';
      front.src = url;
      requestAnimationFrame(() => {
        front.style.opacity = '1';
      });
    }
  }, 2000);
}

function boxesOverlap(x1, y1, w1, h1, x2, y2, w2, h2) {
  return !(x1 + w1 <= x2 || x2 + w2 <= x1 || y1 + h1 <= y2 || y2 + h2 <= y1);
}

// 14-Nov: the text-size setting zooms the whole page (html { zoom }), so a measured screen position is not the CSS
// position a figure needs: at 85 % every figure landed 15 % to the left, over the text. Measure the figure layer's own
// scale with a probe and convert every rectangle into that layer's coordinates.
function paneFrame() {
  // the figure layer is position:fixed at 0,0 under the same zoom as this probe (works while the layer is hidden too)
  const probe = document.createElement('div');
  probe.style.cssText = 'position:fixed;left:100px;top:100px;width:0;height:0;visibility:hidden;pointer-events:none';
  document.body.appendChild(probe);
  const r = probe.getBoundingClientRect();
  probe.remove();
  const s = r.left / 100;
  return { ox: 0, oy: 0, s: s > 0.2 && s < 5 ? s : 1 };
}
function toPane(rect, f) {
  return { left: (rect.left - f.ox) / f.s, right: (rect.right - f.ox) / f.s, top: (rect.top - f.oy) / f.s, bottom: (rect.bottom - f.oy) / f.s };
}

function computeGutters() {
  const f = paneFrame();
  const vw = window.innerWidth / f.s, vh = window.innerHeight / f.s;
  const conv = $('conv') || document.querySelector('.conv');
  const inner = $('inner') || document.querySelector('.conv-inner');
  const convRect = conv ? toPane(conv.getBoundingClientRect(), f) : { left: 0, right: vw, top: 50, bottom: vh - 80 };
  const innerRect = inner ? toPane(inner.getBoundingClientRect(), f) : { left: vw * 0.25, right: vw * 0.75, top: convRect.top, bottom: convRect.bottom };
  const topEl = $('top') || document.querySelector('.top') || document.querySelector('header');
  const topRect = topEl ? toPane(topEl.getBoundingClientRect(), f) : { bottom: 50 };
  const composerEl = $('composerWrap') || $('composer') || document.querySelector('.composer');
  const composerRect = composerEl ? toPane(composerEl.getBoundingClientRect(), f) : { top: vh - 80 };

  const minY = Math.max(convRect.top + 8, topRect.bottom + 8, 64);
  const maxY = Math.min(convRect.bottom - 16, composerRect.top - 16, vh - 80);

  // Free space strictly inside conversation pane, outside reading column (#inner)
  const leftMin = convRect.left + 6;
  const leftMax = innerRect.left - 6;
  const leftWidth = Math.max(0, leftMax - leftMin);

  const rightMin = innerRect.right + 6;
  const rightMax = convRect.right - 6;
  const rightWidth = Math.max(0, rightMax - rightMin);

  return {
    convRect,
    innerRect,
    minY,
    maxY,
    left: { min: leftMin, max: leftMax, width: leftWidth },
    right: { min: rightMin, max: rightMax, width: rightWidth },
  };
}

function getSideCardWidth(side, gutters) {
  const g = side === 'left' ? gutters.left : gutters.right;
  if (g.width < 150) {
    return Math.max(120, g.width);
  }
  return Math.max(160, Math.min(220, g.width));
}

function layoutActiveVisitors() {
  const isNarrow = SMALL.matches || window.innerWidth < 900;
  if (isNarrow) return;
  const gutters = computeGutters();
  const isRtl = document.documentElement.dir === 'rtl';
  const estH = 280;
  const cap = visitorCapacity();
  while (VISITORS.active.length > cap) {      // the space shrank: the newest goes back to wait its turn
    const back = VISITORS.active.pop();
    if (back.timer) { clearInterval(back.timer); back.timer = null; }
    if (back.travelTimer) { clearTimeout(back.travelTimer); back.travelTimer = null; }
    back.x = back.y = null;
    VISITORS.queue.unshift(back);
  }
  const items = VISITORS.active.slice(0, cap);
  if (!items.length) return;
  const fits = (s) => gutters[s].width >= MIN_GUTTER;
  for (const v of items) if (v.side && !fits(v.side)) v.side = null;
  if (!fits('left') || !fits('right')) {
    const only = fits('left') ? 'left' : 'right';
    items.forEach((v) => { v.side = only; });
  }

  // When 2 visitors exist: strictly assign one to each side (no stacking on one side)
  if (items.length === 2) {
    const v0Side = isRtl ? 'right' : 'left';
    const v1Side = isRtl ? 'left' : 'right';
    if (!items[0].side || items[0].side === items[1].side) {
      items[0].side = v0Side;
      items[1].side = v1Side;
    }
  } else if (items.length === 1 && !items[0].side) {
    items[0].side = isRtl ? 'right' : 'left';
  } else if (items.length === 3) {
    const primarySide = isRtl ? 'right' : 'left';
    const secondarySide = isRtl ? 'left' : 'right';
    if (!items[0].side) items[0].side = primarySide;
    if (!items[1].side) items[1].side = secondarySide;
    if (!items[2].side) items[2].side = primarySide;
  }

  const sideSlots = { left: 0, right: 0 };
  for (const v of items) {
    const side = v.side || (isRtl ? 'right' : 'left');
    v.side = side;
    v.w = getSideCardWidth(side, gutters);
    v.h = v.h || estH;

    let targetX = side === 'left' ? Math.round(gutters.left.max - v.w) : Math.round(gutters.right.min);
    if (side === 'left' && targetX < gutters.left.min) targetX = Math.round(gutters.left.min);
    if (side === 'right' && targetX + v.w > gutters.right.max) targetX = Math.round(gutters.right.max - v.w);
    v.x = targetX;

    if (v.y == null) {
      const slot = sideSlots[side]++;
      const variance = ((v.agent.charCodeAt(0) || 0) * 17) % 35;
      let targetY = gutters.minY + 10 + slot * (estH + 24) + variance;
      if (targetY + estH > gutters.maxY) {
        targetY = Math.max(gutters.minY + 8, gutters.maxY - estH);
      }
      v.y = targetY;
    } else {
      sideSlots[side]++;
      v.y = Math.max(gutters.minY + 6, Math.min(gutters.maxY - estH, v.y));
    }
  }

  // Ensure no vertical overlap if two visitors share a side
  for (const side of ['left', 'right']) {
    const onSide = items.filter((v) => v.side === side);
    if (onSide.length === 2) {
      const [first, second] = onSide[0].y <= onSide[1].y ? [onSide[0], onSide[1]] : [onSide[1], onSide[0]];
      if (second.y < first.y + first.h + 16) {
        first.y = gutters.minY + 8;
        second.y = Math.min(gutters.maxY - second.h - 8, first.y + first.h + 20);
      }
    }
  }
}

function scheduleVisitorTravel(v) {
  if (v.travelTimer) {
    clearTimeout(v.travelTimer);
    v.travelTimer = null;
  }
  const isNarrow = SMALL.matches || window.innerWidth < 900;
  if (isNarrow) return;
  const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  if (reduced) return;

  // Travel every 5 to 9 seconds
  const delay = 5000 + Math.floor(Math.random() * 4000);
  v.travelTimer = setTimeout(() => {
    travelVisitor(v);
  }, delay);
}

function travelVisitor(v) {
  if (!VISITORS.active.includes(v)) return;
  if (document.hidden) {
    scheduleVisitorTravel(v);
    return;
  }
  const isNarrow = SMALL.matches || window.innerWidth < 900;
  if (isNarrow) return;

  const gutters = computeGutters();
  const estH = v.h || VISITOR_H;    // real height of this figure and its card (measured after each render)
  const availH = gutters.maxY - gutters.minY;
  if (availH < estH) {
    scheduleVisitorTravel(v);
    return;
  }

  const otherBoxes = VISITORS.active
    .filter((u) => u.id !== v.id && u.x != null && u.y != null)
    .map((u) => ({
      x: u.x,
      y: u.y,
      w: u.w || 164,
      h: u.h || VISITOR_H,
      side: u.side,
    }));

  const candidateSides = ['left', 'right'].filter((s) => gutters[s].width >= MIN_GUTTER);
  if (!candidateSides.length) {
    scheduleVisitorTravel(v);
    return;
  }

  // 14-Nov (Tarek's screenshot): crossing to the other side walked the figure over the answer being read, so it
  // moves only up and down its own side; it changes side only when its side no longer has room
  const sidesToTry = candidateSides.includes(v.side) ? [v.side] : candidateSides.slice(0, 1);
  const spots = [];

  for (const s of sidesToTry) {
    const w = getSideCardWidth(s, gutters);
    let x = s === 'left' ? Math.round(gutters.left.max - w) : Math.round(gutters.right.min);
    if (s === 'left' && x < gutters.left.min) x = Math.round(gutters.left.min);
    if (s === 'right' && x + w > gutters.right.max) x = Math.round(gutters.right.max - w);

    const step = Math.max(35, Math.floor((availH - estH) / 4));
    for (let y = gutters.minY + 8; y <= gutters.maxY - estH; y += step) {
      const collides = otherBoxes.some((b) => boxesOverlap(x, y - 16, w, estH + 32, b.x, b.y, b.w, b.h));
      if (!collides) {
        const dist = Math.hypot(x - (v.x || 0), y - (v.y || 0));
        spots.push({ side: s, x, y, w, h: estH, dist });
      }
    }
  }

  if (!spots.length) {
    scheduleVisitorTravel(v);
    return;
  }

  const moving = spots.filter((sp) => sp.dist > 50);
  const chosen = (moving.length ? moving : spots)[Math.floor(Math.random() * (moving.length ? moving.length : spots.length))];

  v.x = chosen.x;
  v.y = chosen.y;
  v.w = chosen.w;
  v.h = chosen.h;
  v.side = chosen.side;

  const el = $('visitor-' + v.id);
  if (el) {
    el.classList.add('travelling');
    const isFlyer = v.agent === 'agy' || v.agent === 'deepseek';
    el.classList.toggle('flyer', isFlyer);
    el.classList.toggle('walker', !isFlyer);
    el.classList.toggle('side-left', v.side === 'left');
    el.classList.toggle('side-right', v.side === 'right');
    el.style.setProperty('--visitor-x', `${v.x}px`);
    el.style.setProperty('--visitor-y', `${v.y}px`);
    el.style.setProperty('--visitor-width', `${v.w}px`);

    setTimeout(() => {
      if (!VISITORS.active.includes(v)) return;
      const curEl = $('visitor-' + v.id);
      if (curEl) {
        curEl.classList.remove('travelling');
        if (!POSE_SETS[v.agent]) {
          const art = curEl.querySelector('.companion-art');
          if (art && !document.hidden) animateCompanion(art, v.agent);
        }
      }
      scheduleVisitorTravel(v);
    }, 1450);
  } else {
    scheduleVisitorTravel(v);
  }
}

function addVisitor(card) {
  if (!AV_PIC.has(card.agent)) return;
  if (isDismissedEvent(card.eventId)) return;
  if (S.appSt?.ui_companions === false) return;

  // Rule: At most 1 card per agent at any time
  const existingActive = VISITORS.active.find((v) => v.agent === card.agent);
  if (existingActive) {
    existingActive.eventId = card.eventId;
    existingActive.kind = card.kind;
    if (card.text) existingActive.text = card.text;
    if (card.tip) existingActive.tip = card.tip;
    if (card.artifact) existingActive.artifact = card.artifact;
    if (card.jump) existingActive.jump = card.jump;
    if (card.dock != null) existingActive.dock = card.dock;
    if (card.team != null) existingActive.team = card.team;
    if (card.final != null) existingActive.final = card.final;
    if (card.outsideSessionId) existingActive.outsideSessionId = card.outsideSessionId;
    if (card.outsideTitle) existingActive.outsideTitle = card.outsideTitle;
    if (card.origin) existingActive.origin = card.origin;
    existingActive.poseIndex = 0;
    startPoseTimer(existingActive);
    renderCompanion();
    return;
  }

  const existingQueued = VISITORS.queue.find((v) => v.agent === card.agent);
  if (existingQueued) {
    Object.assign(existingQueued, card);
    return;
  }

  const visitor = {
    id: ++visitorSeq,
    poseIndex: 0,
    timer: null,
    travelTimer: null,
    created: Date.now(),
    ...card,
  };

  VISITORS.queue.push(visitor);
  pumpVisitors();
}

// One arrival at a time, highest priority first, with a pause so figures never pile in together
let pumpTimer = null;
// How many figures fit without touching each other: one per free side, two on a side only when it is tall enough
function visitorCapacity() {
  if (SMALL.matches || window.innerWidth < 900) return 1;
  const g = computeGutters();
  const sides = ['left', 'right'].filter((s) => g[s].width >= MIN_GUTTER).length;
  const perSide = Math.max(1, Math.min(2, Math.floor((g.maxY - g.minY + 16) / (VISITOR_H + 16))));
  return Math.max(1, Math.min(3, sides * perSide));
}
function pumpVisitors() {
  if (pumpTimer) return;
  const maxActive = visitorCapacity();
  VISITORS.queue = VISITORS.queue.filter((q) => !isDismissedEvent(q.eventId));
  if (VISITORS.active.length >= maxActive || !VISITORS.queue.length) { renderCompanion(); return; }
  VISITORS.queue.sort((a, b) => (b.priority || 0) - (a.priority || 0) || a.created - b.created);
  const i = VISITORS.queue.findIndex((q) => !VISITORS.active.some((x) => x.agent === q.agent));
  if (i === -1) { renderCompanion(); return; }
  const next = VISITORS.queue.splice(i, 1)[0];
  VISITORS.active.push(next);
  startPoseTimer(next);
  renderCompanion();
  pumpTimer = setTimeout(() => { pumpTimer = null; pumpVisitors(); }, 1600);
}

function dismissVisitor(id, saveDismissal = true) {
  const nId = Number(id);
  const idx = VISITORS.active.findIndex((v) => v.id === nId);
  if (idx === -1) return;
  if ($('visitor-' + nId)?.classList.contains('leaving')) return;   // already on its way out (one click, two handlers)
  const v = VISITORS.active[idx];
  if (saveDismissal && v.eventId) {
    saveDismissedEvent(v.eventId);
  }
  if (v.timer) {
    clearInterval(v.timer);
    v.timer = null;
  }
  if (v.travelTimer) {
    clearTimeout(v.travelTimer);
    v.travelTimer = null;
  }

  const el = $('visitor-' + v.id);
  if (el) {
    el.classList.add('leaving');
    setTimeout(() => {
      el.remove();
      VISITORS.active = VISITORS.active.filter((x) => x.id !== nId);
      promoteFromQueue();
      renderCompanion();
    }, 280);
  } else {
    VISITORS.active = VISITORS.active.filter((x) => x.id !== nId);
    promoteFromQueue();
    renderCompanion();
  }
}

function promoteFromQueue() {
  pumpVisitors();
}

function restoreCompanion() {
  const lastAsk = S.events.findLast((event) => event.type === 'user.message' && event.msg_type !== 'note')?.seq || 0;
  const sources = new Set([
    'artifact.created', 'decision.needed', 'confirmation.required',
    'team.decision.taken', 'confirmation.given', 'final.result', 'control.stopped', 'proposal.created',
  ]);
  for (const event of S.events) {
    if (event.seq > lastAsk && sources.has(event.type)) {
      companionEvent(event, true);
    }
  }
  checkOutsideNews();
  renderCompanion();
}

function companionEvent(e, restoring = false) {
  if (e.type === 'user.message' && e.msg_type !== 'note') {
    resetCompanion();
    return;
  }
  if (S.appSt?.ui_companions === false) return;

  const m = e.meta || {};
  const agent = [e.sender, m.agent, m.owner, S.sess?.coordinator].find((a) => AV_PIC.has(a));
  if (!agent) return;

  const base = { agent, source: e.seq, restoring };

  if (e.type === 'output.chunk' || e.type === 'tool.completed') {
    const text = e.type === 'output.chunk' ? companionLiveLine(e) : companionTestResult(e);
    if (text) {
      const isFail = /فشلت|وقف بخطأ/u.test(text);
      const kind = isFail ? 'alert' : 'summary';
      const eventId = `${S.sid}:${e.task_id || e.seq}:${kind}`;
      addVisitor({ ...base, kind, eventId, text, priority: isFail ? 4 : 1 });
    }
  } else if (e.type === 'agent.message' && !restoring) {
    const st = m.status;
    if (!['completed', 'partial', 'failed', 'blocked', 'timeout'].includes(st)) return;
    const isFail = !['completed', 'partial'].includes(st);
    const kind = isFail ? 'alert' : 'summary';
    const line = isFail ? '' : replyLine(e);
    addVisitor({
      ...base,
      kind,
      eventId: `${S.sid}:${e.seq}:${kind}`,
      priority: isFail ? 4 : 1,
      jump: e.seq,
      generic: !isFail && !line,
      text: isFail ? `${LABEL[agent]} ما قدرش يكمّل رده. افتحه عشان تشوف السبب.` : (line || `${LABEL[agent]} خلّص رده.`),
    });
  } else if (e.type === 'artifact.created' && m.artifact_id && m.name !== 'final_result.md') {
    const kind = 'trick';
    const eventId = `${S.sid}:${m.artifact_id}:${kind}`;
    addVisitor({
      ...base,
      kind,
      eventId,
      priority: 2,
      artifact: m.artifact_id,
      text: `ملف جديد تقدر تراجعه: ${m.name}`,
    });
  } else if (e.type === 'decision.needed' || e.type === 'confirmation.required') {
    const source = [...S.events].reverse().find((x) => x.type === 'agent.message' && x.task_id && x.task_id === e.task_id);
    const kind = 'alert';
    const eventId = `${S.sid}:${e.seq}:${kind}`;
    const text = egyptianCompanionLine(m.text) || (m.planned_calls ? `الخطة فيها ${m.planned_calls} مكالمات. قرّر نبدأ ولا لأ.` : 'محتاج قرارك عشان يكمّل.');
    addVisitor({
      ...base,
      kind,
      eventId,
      priority: 4,
      jump: source?.seq,
      team: !!m.team,
      dock: e.type === 'confirmation.required',
      text,
    });
  } else if (e.type === 'team.decision.taken' || e.type === 'confirmation.given') {
    const alertVisitor = VISITORS.active.find((v) => v.kind === 'alert' && v.agent === agent);
    if (alertVisitor) dismissVisitor(alertVisitor.id, true);
  } else if (e.type === 'proposal.created') {
    const kind = 'task';
    const eventId = `${S.sid}:${e.seq}:${kind}`;
    const text = m.title || m.text || 'اقتراح خطوة جاية مستني قرارك.';
    addVisitor({
      ...base,
      kind,
      eventId,
      priority: 3,
      dock: true,
      text,
    });
  } else if (e.type === 'final.result' || e.type === 'control.stopped') {
    VISITORS.live.clear();
    const o = e.body?.outcome || {};
    const status = m.status || o.status;
    const lastAsk = S.events.findLast((x) => x.type === 'user.message' && x.msg_type !== 'note')?.seq || 0;
    const exact = S.events.findLast((x) => x.type === 'agent.message' && x.seq > lastAsk && m.final_task && x.task_id === m.final_task);
    const reply = exact || S.events.findLast((x) => x.type === 'agent.message' && x.seq > lastAsk && ['completed', 'partial'].includes(x.meta?.status));
    const currentFinal = !!exact || !m.final_task;
    const artifact = currentFinal ? o.final_artifact : reply && S.events.findLast((x) => x.type === 'artifact.created' && x.seq > lastAsk && x.task_id === reply.task_id)?.meta?.artifact_id;
    const isStopped = e.type === 'control.stopped' || status === 'cancelled';
    const isFailed = ['failed', 'blocked', 'timeout'].includes(status);
    const kind = isStopped || isFailed ? 'alert' : 'summary';
    const tip = egyptianCompanionLine(reply?.body?.peer_result?.studio_tip);

    const eventId = `${S.sid}:${e.seq}:${kind}`;
    let text = '';
    if (isStopped) {
      const savedReplies = S.events.filter((x) => x.seq > lastAsk && x.type === 'agent.message' && x.meta?.status === 'completed').length;
      text = savedReplies ? `الردود اللي خلصت قبل الإيقاف محفوظة (${savedReplies}).` : 'الشغل اتوقف.';
    } else if (isFailed) {
      text = 'الشغل ما كملش أو واجه مشكلة. افتح المتابعة عشان تشوف السبب.';
    } else {
      text = companionSummary(reply, currentFinal ? o : null) || 'الإجابة النهائية جاهزة تقدر تراجعها.';
    }

    addVisitor({
      ...base,
      kind,
      eventId,
      priority: isStopped ? 5 : 3,
      agent: o.final_agent || reply?.sender || agent,
      artifact: isStopped || currentFinal ? null : artifact,   // the final answer is already on screen: "View result", not a file
      jump: reply?.seq || null,
      final: e.type === 'final.result',
      currentFinal,
      text,
      tip,
    });

  }
}

// Check other sessions on the page for unread or decision-needed news
function checkOutsideNews() {
  if (S.appSt?.ui_companions === false || !Array.isArray(S.sessions)) return;
  for (const s of S.sessions) {
    if (s.id === S.sid) continue;
    const cleanTtl = cleanTitle(s.title || 'محادثة تانية');
    const agent = s.coordinator && AV_PIC.has(s.coordinator) ? s.coordinator : 'claude';
    if (!s.updated || Date.now() / 1000 - s.updated > 900) continue;   // older news stays in the lists, not as a visitor

    if (s.status === 'awaiting_confirmation') {
      const eventId = `ext:${s.id}:awaiting:${s.updated || s.created}`;
      if (!isDismissedEvent(eventId)) {
        addVisitor({
          agent,
          kind: 'alert',
          eventId,
          outsideSessionId: s.id,
          outsideTitle: cleanTtl,
          origin: cleanTtl,
          text: 'مستنية قرارك أو تأكيدك عشان تبدأ.',
          priority: 4,
        });
      }
    } else if (s.status === 'failed' || s.status === 'blocked') {
      const eventId = `ext:${s.id}:failed:${s.updated || s.created}`;
      if (!isDismissedEvent(eventId)) {
        addVisitor({
          agent,
          kind: 'alert',
          eventId,
          outsideSessionId: s.id,
          outsideTitle: cleanTtl,
          origin: cleanTtl,
          text: 'الشغل في المحادثة دي اتوقف أو واجه مشكلة.',
          priority: 3,
        });
      }
    } else if ((s.proposals || []).some((p) => p.status === 'proposed')) {
      const eventId = `ext:${s.id}:prop:${s.updated || s.created}`;
      if (!isDismissedEvent(eventId)) {
        addVisitor({
          agent,
          kind: 'task',
          eventId,
          outsideSessionId: s.id,
          outsideTitle: cleanTtl,
          origin: cleanTtl,
          text: 'فيه اقتراح خطوة جاية مستني قرارك.',
          priority: 3,
        });
      }
    } else if (['verified', 'completed_unverified'].includes(s.status)) {
      const eventId = `ext:${s.id}:done:${s.updated || s.created}`;
      const isRecent = s.updated && (Date.now() / 1000 - s.updated) < 900;
      if (isRecent && !isDismissedEvent(eventId)) {
        addVisitor({
          agent: s.outcome?.final_agent || agent,
          kind: 'summary',
          eventId,
          outsideSessionId: s.id,
          outsideTitle: cleanTtl,
          origin: cleanTtl,
          text: 'الإجابة النهائية جاهزة تقدر تراجعها.',
          priority: 2,
        });
      }
    }
  }
}

function renderCompanion() {
  const pane = $('companion'), peek = $('companionPeek');
  if (!pane || !peek) return;

  const enabled = S.appSt?.ui_companions !== false && S.view === 'session';
  if (!enabled || (VISITORS.active.length === 0 && VISITORS.queue.length === 0)) {
    pane.hidden = true;
    peek.hidden = true;
    pane.innerHTML = '';
    return;
  }

  const g0 = computeGutters();
  const isNarrow = SMALL.matches || window.innerWidth < 900 || (g0.left.width < MIN_GUTTER && g0.right.width < MIN_GUTTER);
  if (pane.classList.contains('compact') !== isNarrow) pane.innerHTML = '';
  pane.classList.toggle('compact', isNarrow);

  if (isNarrow) {
    peek.hidden = false;
    const topVisitor = VISITORS.active[0] || VISITORS.queue[0];
    if (topVisitor) {
      const peekLabel = KIND_LABELS[topVisitor.kind] || 'تحديث';
      const peekKey = topVisitor.agent + ':' + peekLabel;
      if (peek.dataset.avatar !== peekKey) {
        peek.innerHTML = av(topVisitor.agent) + `<span class="companion-peek-label">${peekLabel}</span>`;
        peek.dataset.avatar = peekKey;
      }
      peek.title = LABEL[topVisitor.agent] + ' · ' + peekLabel;
      peek.setAttribute('aria-label', peek.title);
      peek.setAttribute('aria-expanded', String(VISITORS.openCompact));
    }
    pane.hidden = !VISITORS.openCompact;
  } else {
    peek.hidden = true;
    pane.hidden = false;
    layoutActiveVisitors();
  }

  if (pane.hidden) return;

  const items = isNarrow ? VISITORS.active.slice(0, 1) : VISITORS.active.slice(0, 3);

  const parts = items.map((v) => {
    const isFlyer = v.agent === 'agy' || v.agent === 'deepseek';
    const side = v.side || 'left';
    const cardWidth = v.w || 164;
    const targetX = v.x != null ? v.x : 20;
    const targetY = v.y != null ? v.y : 80;

    const currentPose = (POSE_SETS[v.agent] && POSE_SEQUENCES[v.kind]?.[v.poseIndex]) || 'work';
    const imgUrl = getPoseImageUrl(v.agent, currentPose);

    let actionBtn = '';
    if (v.outsideSessionId) {
      actionBtn = `<button type="button" class="btn small primary" data-companion-open-session="${esc(v.outsideSessionId)}">افتح المحادثة</button>`;
    } else if (v.dock) {
      actionBtn = `<button type="button" class="btn small" data-companion-action="dock">افتح القرار</button>`;
    } else if (v.team) {
      actionBtn = `<button type="button" class="btn small" data-ws="team">افتح القرار</button>`;
    } else if (v.artifact) {
      actionBtn = `<button type="button" class="btn small" data-preview="${esc(v.artifact)}">افتح الملف</button>`;
    } else if (v.jump) {
      actionBtn = `<button type="button" class="btn small" data-jump="${v.jump}">شوف النتيجة</button>`;
    } else if (v.final) {
      actionBtn = `<button type="button" class="btn small" data-companion-action="final">شوف النتيجة</button>`;
    } else {
      actionBtn = `<button type="button" class="btn small" data-agent="${esc(v.agent)}">تابع الشغل</button>`;
    }

    const tipOpen = VISITORS.tipOpen.has(v.id);
    const tipBtn = v.tip ? `<button type="button" class="lnk" data-companion-tip="${v.id}" aria-pressed="${tipOpen}">نصيحة</button>` : '';
    const tipContent = tipOpen && v.tip ? `<p class="companion-tip" dir="auto">${esc(v.tip)}</p>` : '';

    const originTitle = v.outsideTitle || (v.origin ? v.origin.replace(/^من محادثة\s*«?|»?$/gu, '') : '');
    const originHtml = originTitle ? `<span class="companion-origin"><span class="companion-origin-pre">من محادثة</span><span class="companion-origin-title" dir="auto">«${esc(originTitle)}»</span></span>` : '';

    return `<div class="companion-visitor kind-${esc(v.kind)} side-${side} ${isFlyer ? 'flyer' : 'walker'}" id="visitor-${v.id}" data-id="${v.id}" data-agent="${esc(v.agent)}" data-kind="${esc(v.kind)}" style="--visitor-width:${cardWidth}px;--visitor-x:${targetX}px;--visitor-y:${targetY}px;">
      <div class="companion-art" aria-hidden="true">
        <img class="companion-pose pose-back" src="${imgUrl}" alt="" draggable="false">
        <img class="companion-pose pose-front" src="${imgUrl}" alt="" draggable="false">
      </div>
      <div class="companion-bubble" role="dialog" aria-label="${KIND_LABELS[v.kind] || 'تحديث'} من ${LABEL[v.agent]}">
        <div class="companion-bubble-header">
          <span class="companion-kind-badge">${KIND_LABELS[v.kind] || 'تحديث'}</span>
          <button type="button" class="companion-close" data-companion-dismiss="${v.id}" aria-label="اقفل">&#215;</button>
        </div>
        <div class="companion-name">
          ${av(v.agent)}
          <b dir="auto">${esc(LABEL[v.agent])}</b>
          ${originHtml}
        </div>
        <div class="companion-status" role="status">
          ${v.text ? `<p dir="auto">${esc(v.text)}</p>` : ''}
        </div>
        <div class="companion-actions">
          ${actionBtn}
          ${tipBtn}
        </div>
        ${tipContent}
      </div>
    </div>`;
  });

  const keep = new Set(items.map((v) => 'visitor-' + v.id));
  for (const el of [...pane.children]) {
    if (!keep.has(el.id) && !el.classList.contains('leaving')) el.remove();
  }
  items.forEach((v, i) => {
    const tpl = document.createElement('template');
    tpl.innerHTML = parts[i].trim();
    const fresh = tpl.content.firstElementChild;
    const el = $('visitor-' + v.id);
    if (!el) {
      fresh.classList.add('entering');
      fresh.addEventListener('animationend', () => fresh.classList.remove('entering'), { once: true });
      pane.appendChild(fresh);
      return;
    }
    if (el.classList.contains('leaving')) return;
    for (const c of ['side-left', 'side-right', 'flyer', 'walker']) el.classList.toggle(c, fresh.classList.contains(c));
    for (const c of [...el.classList]) if (c.startsWith('kind-')) el.classList.remove(c);
    el.classList.add('kind-' + v.kind);
    el.dataset.kind = v.kind;
    el.setAttribute('style', fresh.getAttribute('style'));
    const nb = fresh.querySelector('.companion-bubble'), ob = el.querySelector('.companion-bubble');
    if (nb && ob && nb.innerHTML !== ob.innerHTML) ob.replaceWith(nb);
  });

  settleVisitors(items);

  for (const v of items) {
    if (!v.travelTimer) {
      scheduleVisitorTravel(v);
    }
    if (!POSE_SETS[v.agent]) {
      const art = pane.querySelector(`#visitor-${v.id} .companion-art`);
      if (art && !art.dataset.animated && !document.hidden) {
        art.dataset.animated = '1';
        animateCompanion(art, v.agent);
      }
    }
  }
}

// 14-Nov (Tarek: two figures on top of each other): cards differ in height, so every render measures each figure
// with its card and stacks the figures on a side with a gap; one that cannot fit waits in the queue instead
function settleVisitors(items) {
  if (SMALL.matches || window.innerWidth < 900) return;
  const g = computeGutters(), f = paneFrame(), GAP = 16;
  for (const v of items) {
    const el = $('visitor-' + v.id);
    if (el && !el.classList.contains('leaving')) v.h = Math.ceil(el.getBoundingClientRect().height / f.s) || v.h || VISITOR_H;
  }
  for (const side of ['left', 'right']) {
    const col = items.filter((v) => v.side === side && v.y != null).sort((a, b) => a.y - b.y);
    if (!col.length) continue;
    const total = col.reduce((n, v) => n + v.h, 0) + GAP * (col.length - 1);
    if (total > g.maxY - g.minY) {                 // too tall together: the newest goes back to wait
      const back = col.reduce((a, b) => (a.created > b.created ? a : b));
      if (back.timer) { clearInterval(back.timer); back.timer = null; }
      if (back.travelTimer) { clearTimeout(back.travelTimer); back.travelTimer = null; }
      VISITORS.active = VISITORS.active.filter((x) => x !== back);
      back.x = back.y = null;
      VISITORS.queue.unshift(back);
      $('visitor-' + back.id)?.remove();
      col.splice(col.indexOf(back), 1);
    }
    let y = g.minY;
    for (const v of col) {
      v.y = Math.max(v.y, y);
      y = v.y + v.h + GAP;
    }
    const over = y - GAP - g.maxY;                // pushed past the bottom: slide the whole stack up
    if (over > 0) for (const v of col) v.y = Math.max(g.minY, v.y - over);
    let y2 = g.minY;
    for (const v of col) {
      v.y = Math.max(v.y, y2);
      y2 = v.y + v.h + GAP;
      $('visitor-' + v.id)?.style.setProperty('--visitor-y', `${v.y}px`);
    }
  }
}

function companionClick(t) {
  if (t.id === 'companionPeek') {
    VISITORS.openCompact = !VISITORS.openCompact;
    renderCompanion();
    return true;
  }
  const dismissId = t.dataset.companionDismiss;
  if (dismissId) {
    dismissVisitor(dismissId, true);
    return true;
  }
  const openSid = t.dataset.companionOpenSession;
  if (openSid) {
    const parent = t.closest('.companion-visitor');
    if (parent?.dataset.id) dismissVisitor(parent.dataset.id, true);
    openSession(openSid);
    return true;
  }
  const tipId = t.dataset.companionTip;
  if (tipId) {
    const n = Number(tipId);
    if (VISITORS.tipOpen.has(n)) VISITORS.tipOpen.delete(n);
    else VISITORS.tipOpen.add(n);
    renderCompanion();
    return true;
  }
  const act = t.dataset.companionAction;
  if (act === 'dock') {
    const parent = t.closest('.companion-visitor');
    if (parent?.dataset.id) dismissVisitor(parent.dataset.id, true);
    $('dock')?.querySelector('button')?.focus();
    return true;
  }
  if (act === 'final') {
    const parent = t.closest('.companion-visitor');
    if (parent?.dataset.id) dismissVisitor(parent.dataset.id, true);
    $('finalCard')?.scrollIntoView({ block: 'start' });
    return true;
  }
  if (t.closest('.companion-actions')) {
    // opening what the figure brought counts as reading it: it leaves, and the page opens the item
    const host = t.closest('.companion-visitor');
    if (host?.dataset.id) dismissVisitor(host.dataset.id, true);
    return false;
  }
  if (t.closest('#companion')) {
    const parent = t.closest('.companion-visitor');
    if (parent?.dataset.id && !t.closest('.companion-actions') && !t.closest('.companion-bubble')) {
      dismissVisitor(parent.dataset.id, true);
      return true;
    }
  }
  return false;
}

function tuckCompanion() {
  if (VISITORS.active.length > 0) {
    for (const v of [...VISITORS.active]) {
      dismissVisitor(v.id, false);
    }
  }
  VISITORS.openCompact = false;
  renderCompanion();
}
document.addEventListener('visibilitychange', () => {
  if (document.hidden) {
    for (const v of VISITORS.active) {
      if (v.travelTimer) {
        clearTimeout(v.travelTimer);
        v.travelTimer = null;
      }
    }
  } else {
    for (const v of VISITORS.active) {
      scheduleVisitorTravel(v);
    }
  }
});
function renderStrip() { renderPulse(); }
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
      ${text ? `<button class="btn small" data-act="copy-final" type="button">نسخ</button><button class="btn small" data-act="ref-final" type="button" title="احفظ الإجابة دي في المكتبة كمرجع معتمد">احفظها كمرجع</button>` : ''}
      ${finalArt ? `<a class="btn small" href="${withToken(`/api/artifacts/${finalArt.id}/download`)}" download>تنزيل</a>` : ''}</div>
    <div class="final-b">${text ? rich(text) : '<p class="sub">مفيش إجابة نهائية اتكتبت.</p>'}</div>
    <div class="final-f">
      ${others.length ? `<div class="sub">الملفات</div><div class="files">${others.map(fileChip).join('')}</div>` : ''}
      ${changes.length ? `<details class="more" data-dk="out:ch"${S.detOpen.has('out:ch') ? ' open' : ''}><summary>إيه اللي اتغير بسبب كل agent</summary><ul>${changes.map(([a, list]) => `<li><b>${esc(LABEL[a] || a)}:</b> ${list.map((x) => `<span dir="auto">${esc(x)}</span>`).join('؛ ')}</li>`).join('')}</ul><div class="sub">زي ما قال ${esc(LABEL[o.final_agent] || '')} اللي كتب الإجابة النهائية${v ? `؛ وراجعها ${esc(by)} على سجل النقاش` : ''}.</div></details>` : ''}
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
  return `<details class="handto"><summary>محاولة تانية ▾</summary><div class="handto-m">`
    + `<button class="retry" data-retry="${esc(it.task)}" type="button" title="شغّل المكالمة دي تاني؛ باقي المحادثة محفوظ">${same}</button>`
    + alt.map((a) => `<button class="retry alt" data-retry="${esc(it.task)}" data-retry-agent="${esc(a)}" type="button" title="اديها لـ ${esc(LABEL[a])}؛ باقي المحادثة محفوظ">اديها لـ ${esc(LABEL[a])}</button>`).join('') + '</div></details>';
}
function proposalFor(ev) { return ev ? proposals().find((p) => p.source_event_id === ev.id) : null; }
const PSTATUS = { proposed: 'اقتراح · مستني قرارك', approved: '✓ اعتمدته', rejected: '✕ رفضته' };
// ---------------------------------------------------------------- chapters: one per turn, built from recorded events only
const MODEL = { k: '', v: null };
function model() {
  const last = S.events.length ? S.events[S.events.length - 1].seq : 0;
  const k = `${S.sid}:${S.events.length}:${last}:${((S.sess && S.sess.tasks) || []).length}`;
  if (MODEL.k !== k) { MODEL.v = modelRaw(); MODEL.k = k; CHAP.k = ''; }
  return MODEL.v;
}
const CHAP = { k: '', v: null };
const POS_WORD = { agree: 'موافق', disagree: 'معترض', object: 'اعترض', partial: 'موافق جزئيًا' };
const POS_CLS = { agree: 'agree', disagree: 'disagree', object: 'disagree', partial: 'partial' };
const ROLE_AR = { 'group conversation': '', 'group conversation (written)': '', 'group conversation (retry)': 'إعادة', 'mandate work': 'شغل التكليف', 'follow-up (to everyone)': '', 'follow-up': '',
  'independent assessor': 'تقييم مستقل', 'comparison reviewer': 'مقارنة', 'independent verifier': 'مراجعة مستقلة', 'coordinator (synthesis)': 'بيكتب الخلاصة', 'executor (direct)': '',
  'round 1: independent contribution': 'لوحده', 'round 2: critique and revision': 'نقد وتعديل', proposer: 'بيقترح', respondent: 'بيرد', 'final synthesis': 'الخلاصة', 'coordinator (planning)': 'بيخطط',
  'coordinator (integration)': 'بيدمج', 'decision owner': 'صاحب القرار', 'native command': 'بأداته الأصلية', 'native command (retry)': 'بأداته الأصلية · إعادة' };
function roleAr(r) { r = String(r || '').replace(/^round \d+: /, '').replace(/ \(for \w+\)$/, ''); if (r in ROLE_AR) return ROLE_AR[r]; const w = r.match(/^workstream owner \((w\d+)\)$/); if (w) return 'مسار ' + w[1].slice(1); const c = r.match(/^consulted by (\w+)$/); if (c) return 'اتسأل من ' + (LABEL[c[1].toLowerCase()] || c[1]); return r; }
const RICH = new Map();
function richCached(key, text) { const c = RICH.get(key); if (c && c.n === text.length) return c.h; const h = rich(text); RICH.set(key, { n: text.length, h }); return h; }
function excerpt(text, n = 170) { return stripContract(text).replace(/```[\s\S]*?```/g, ' ').replace(/[#>*_`|~-]+/g, ' ').replace(/\s+/g, ' ').trim().slice(0, n); }
function chapterModel() {
  const m = model();
  const k = MODEL.k + ':' + (S.sess && S.sess.status) + ':' + proposals().map((p) => p.status).join('') + ':' + ((S.sess && S.sess.tasks) || []).map((x) => x.status).join(',');
  if (CHAP.k === k && CHAP.v) return CHAP.v;
  const chs = [];
  const brief = S.sess && S.sess.original_brief && S.sess.original_brief.request;
  const open = (u, key) => ({ key, user: u, items: [], tasks: [], notes: [], rounds: [], handoffs: [], files: [], usernotes: [] });
  let cur = open(brief ? { kind: 'user', brief: true, text: brief, ts: S.sess.created, target: participants().join(','), delivered: [], atts: S.sess.original_brief.attachments || [], native: (S.sess.settings || {}).native_start || null } : null, 'c0');
  for (const it of m.items) {
    if (it.kind === 'user' && !it.note) { if (cur.user || cur.items.length) chs.push(cur); cur = open(it, 'u' + it.seq); continue; }
    cur.items.push(it);
    if (it.kind === 'task') cur.tasks.push(it); else if (it.kind === 'note') cur.notes.push(it); else if (it.kind === 'round') cur.rounds.push(it);
    else if (it.kind === 'handoff') cur.handoffs.push(it); else if (it.kind === 'file') cur.files.push(it); else if (it.kind === 'user') cur.usernotes.push(it);
  }
  if (cur.user || cur.items.length) chs.push(cur);
  const finalSeq = m.final ? m.final.seq : 0;
  const pend = pendingProposals();
  chs.forEach((c, i) => {
    const st = c.tasks.map((t) => (taskOf(t.task) || {}).status || 'queued');
    const lastRound = c.rounds[c.rounds.length - 1];
    const pos = lastRound ? Object.values(lastRound.positions || {}).map((x) => POS_CLS[x] || 'partial') : [];
    const props = proposals().filter((p) => c.tasks.some((t) => t.msg && t.msg.id === p.source_event_id));
    const next = chs[i + 1];
    const start = c.user && c.user.seq ? c.user.seq : 0, end = next && next.user ? next.user.seq : Infinity;
    c.n = i + 1;
    c.running = st.some((x) => x === 'running' || x === 'queued');
    c.flags = {
      fr: st.some((x) => ['failed', 'blocked', 'timeout'].includes(x)) || pos.some((x) => x === 'disagree' || x === 'partial') || c.notes.some((n) => n.cls === 'bad' || n.cls === 'warn') || c.handoffs.some((h) => h.status === 'unavailable'),
      dec: props.length > 0,
      files: c.files.length > 0,
      need: props.some((p) => pend.includes(p)) || (S.sess.status === 'awaiting_confirmation' && i === chs.length - 1),
      out: !!finalSeq && finalSeq > start && finalSeq < end,
    };
    const started = c.tasks.map((t) => (taskOf(t.task) || {}).started).filter(Boolean), ended = c.tasks.map((t) => (taskOf(t.task) || {}).ended).filter(Boolean);
    c.dur = started.length && ended.length && !c.running ? Math.max(...ended) - Math.min(...started) : 0;
  });
  CHAP.v = { chs, final: m.final, plan: m.plan, confirm: m.confirm }; CHAP.k = k;
  return CHAP.v;
}
function chapOpen(c, n) {
  if (S.chOpen.has(c.key)) return S.chOpen.get(c.key);
  return c.n > n - 3 || c.running || c.flags.need;
}
function chapMatch(c) { return S.filter === 'all' || !!c.flags[S.filter] || c.running || (CHAP.v && c.n === CHAP.v.chs.length); }
// how the agents worked this turn: steps in order, who took part, how each call ended, recorded positions and hand-offs
function ribbon(c, n) {
  const ARW = document.documentElement.dir === 'ltr' ? '→' : '←';
  const steps = []; let last = null;
  for (const t of c.tasks) {
    const ph = phase(t.step), label = ph === 'متابعة' ? '' : (ph || roleAr(t.role));
    if (!last || last.label !== label) { last = { label, step: t.step, tasks: [] }; steps.push(last); }
    last.tasks.push(t);
  }
  const cls = (t) => { const s = (taskOf(t.task) || {}).status || 'queued'; return s === 'completed' ? 'ok' : s === 'running' || s === 'queued' ? 'run' : ['failed', 'blocked', 'timeout'].includes(s) ? 'bad' : 'warn'; };
  const word = (t) => TASK_WORD[(taskOf(t.task) || {}).status || 'queued'] || '';
  let h = steps.map((st, i) => `${i ? `<span class="arrow" aria-hidden="true">${ARW}</span>` : ''}<span class="step">${st.label ? `<span>${esc(st.label)}</span>` : ''}<span class="nodes">${st.tasks.map((t) => `<span class="node ${cls(t)}" title="${esc(LABEL[t.agent])}: ${esc(word(t))}">${av(t.agent)}</span>`).join('')}</span></span>`).join('');
  if (!c.tasks.length) {
    // 10-Nov: the message is queued behind a reply that is still running (an agent cannot read it mid-reply)
    const q = c.user && S.events.find((e) => e.type === 'user.queued' && (e.meta || {}).message_seq === c.user.seq);
    const busy = ((q && q.meta.in_flight) || []).map((id) => (S.sess.tasks || []).find((x) => x.id === id)).filter((x) => x && x.status === 'running');
    const to = String((c.user && c.user.target) || '').split(',').filter((a) => LABEL[a]).map((a) => LABEL[a]);
    const by = [...new Set(busy.map((x) => LABEL[x.agent] || x.agent))].join(', ');
    h = busy.length ? `<span>رسالتك مستنية: هتوصل لـ ${esc(to.length ? to.join(', ') : 'الفريق')} أول ما ${esc(by)} يخلص الرد اللي شغال دلوقتي.</span> <button type="button" class="lnk" data-stop-reply="${esc(busy[0].id)}">وقّف رد ${esc(by)} وابعت دلوقتي</button>`
      : '<span>محدش اتنده في الدور ده</span>';
  }
  const lastRound = c.rounds[c.rounds.length - 1];
  if (lastRound) h += Object.entries(lastRound.positions || {}).map(([a, p]) => `<span class="pos ${POS_CLS[p] || 'partial'}" title="الموقف المسجّل بعد المقارنة">${esc(LABEL[a] || a)} ${esc(POS_WORD[p] || p)}</span>`).join('');
  h += c.handoffs.filter((x) => x.status === 'requested' || x.status === 'unavailable').map((x) => `<span class="${x.status === 'unavailable' ? 'pos partial' : 'ho'}" title="${x.status === 'unavailable' ? 'الطلب ماوصلش' : 'طلب مسجّل من agent لـ agent'}">${esc(LABEL[x.from] || x.from)} سأل ${esc(LABEL[x.to] || x.to)}</span>`).join('');
  const parallel = steps.some((st) => st.tasks.filter((t) => t.msg).length > 1);
  const facts = [c.files.length ? `<span>${esc(nAr(c.files.length, 'ملف واحد', 'ملفين', 'ملفات', 'ملف'))}</span>` : '', c.dur ? `<span>${esc(dur(c.dur))}</span>` : '', parallel && chapOpen(c, n) ? `<button type="button" data-compare="${esc(c.key)}">${S.compare.has(c.key) ? 'تحت بعض' : 'قارن جنب بعض'}</button>` : ''].join('');
  return `<div class="ribbon" aria-label="إزاي اشتغلوا في الدور ده">${h}<span class="rfacts">${facts}</span></div>`;
}
function askHead(c, total) {
  const u = c.user;
  const isOpen = chapOpen(c, total);
  const tog = `<button class="tog" type="button" data-chap="${esc(c.key)}" aria-expanded="${isOpen}">${isOpen ? 'اطوي' : 'افتح'}</button>`;
  if (!u) return `<div class="chap-n">الفصل ${c.n}${tog}</div>`;
  const to = u.native ? LABEL[u.native.agent] || u.native.agent : u.brief ? participants().map((a) => LABEL[a]).join('، ') : (u.target === 'all' ? 'الكل' : u.target === 'coordinator' ? LABEL[S.sess.coordinator] : targetNames(u.target));
  const busy = S.sess.live && S.sess.live.busy;
  // 12-Nov (Tarek: "اضف خيار التراجع عن هذا الامر فى ال Queued"): a queued message can be taken back until an agent receives it
  const nat = u.native;   // 12-Nov: a "/" command: says which agent's own tool ran it
  const nchip = nat ? `<span class="nchip" title="${esc(nat.status === 'unverified' ? 'لسه متجربش: الرد بيبان زي ما هو' : 'من غير قالب Agent Studio')}">${(SL_KIND[nat.kind] || ['•'])[0]} ${esc(SL_KIND[nat.kind] ? SL_KIND[nat.kind][1] : '')} بأداة ${esc(SL_TOOL[nat.agent] || nat.agent)} الأصلية${nat.status === 'unverified' ? ' · لسه متجربش' : ''}</span>` : '';
  const deliv = nat ? nchip : u.brief ? '' : u.withdrawn ? '<span class="deliv gone">اتسحبت: محدش هيستلمها</span>'
    : u.delivered.length ? `<span class="deliv done">✓ وصلت لـ ${u.delivered.map((a) => LABEL[a]).join('، ')}</span>`
      : busy ? `<span class="deliv">في الطابور: هتطلع مع المكالمة الجاية</span><button class="lnk undo" type="button" data-withdraw="${u.seq}" title="اسحب الرسالة دي قبل ما أي agent يستلمها">تراجع عنها</button>`
        : '<span class="deliv">اتبعتت</span>';
  const ref = u.replyTo ? S.events.find((e) => e.seq === Number(u.replyTo)) : null;
  const text = String(u.text || '');
  const long = text.length > 700 && !S.askFull.has(c.key);
  return `<div class="chap-n">الفصل ${c.n}<span class="when">${esc(clock(u.ts))}${u.brief ? ' · الطلب الأصلي' : ''}</span>${tog}</div>
    <div class="ask-card${u.withdrawn ? ' gone' : ''}"><div class="ask-who">إنت ← ${esc(to)}</div>
    <div class="ask-h${long && isOpen ? ' long' : ''}" dir="${dirOf(text)}"${u.seq ? ` id="e${u.seq}"` : ''}>${markMentions(esc(text)).replace(/\*\*([^*\n]+?)\*\*/g, '<b>$1</b>')}</div>
    ${isOpen ? `<div class="ask-m">${deliv}${ref ? `<button class="lnk" type="button" data-jump="${ref.seq}">تعديل على رد ${esc(LABEL[ref.sender] || ref.sender)}</button>` : ''}${u.carries ? `<span>ومعاها ${u.carries} ملحوظة</span>` : ''}${(u.atts || []).length ? `<span>مرفقات: ${u.atts.map((a) => esc(a.name)).join('، ')}</span>` : ''}${long ? `<button class="lnk" type="button" data-askfull="${esc(c.key)}">اعرض الطلب كله</button>` : ''}<button class="lnk" type="button" data-branch="${esc(u.seq || '')}">استكشف بديل من هنا</button></div>` : ''}</div>`;
}
// 11-Nov (Tarek: "تمميز رد كل ايجينت عن الثاني"): another agent named inside a reply is marked in that agent's colour
const AGENT_NAMES = { claude: 'Claude|كلود|كلاود', codex: 'Codex|كودكس|كوديكس', agy: 'agy|Antigravity', hermes: 'Hermes|هيرمس|هرمس',
  kimi: 'Kimi|كيمي', deepseek: 'DeepSeek|ديب ?سيك' };
const AGENT_NAME_RX = new RegExp(`(?<![\\p{L}\\p{N}_@])(${Object.values(AGENT_NAMES).join('|')})(?![\\p{L}\\p{N}_])`, 'giu');
function agentOfName(n) { const s = n.toLowerCase().replace(/\s+/g, ' '); return Object.keys(AGENT_NAMES).find((k) => AGENT_NAMES[k].toLowerCase().split('|').some((x) => new RegExp(`^${x}$`, 'u').test(s))); }
function agentRefs(html, self) {
  let skip = 0;
  return String(html).split(/(<[^>]+>)/).map((part) => {
    if (part.startsWith('<')) {
      const m = /^<(\/?)(code|pre|a|kbd)\b/i.exec(part);
      if (m) skip = Math.max(0, skip + (m[1] ? -1 : 1));
      return part;
    }
    if (skip || !part) return part;
    return part.replace(AGENT_NAME_RX, (s) => { const k = agentOfName(s); return k && k !== self ? `<span class="aref ${k}">${s}</span>` : s; });
  }).join('');
}
function contrib(it) {
  const t = taskOf(it.task) || {};
  const status = t.status || 'queued';
  const msg = it.msg;
  const to = msg && msg.recipient && msg.recipient !== it.agent && msg.recipient !== 'all' ? recipientLabel(msg.recipient) : '';
  const roleTxt = roleAr(it.role);
  const bad = ['failed', 'blocked', 'timeout'].includes(status);
  const def = (S.models || {})[it.agent] || {};
  const mtxt = mtagText(t.model || it.model || def.own_model || '', it.effort || def.own_effort || '');
  const prop = proposalFor(msg);
  const head = `<div class="ch">${av(it.agent)}<span class="who" title="${esc(mtxt)}">${esc(LABEL[it.agent] || it.agent)}</span>${to ? `<span>${document.documentElement.dir === 'ltr' ? '→' : '←'} ${esc(to)}</span>` : ''}${roleTxt ? `<span class="role" dir="auto">${esc(roleTxt)}</span>` : ''}${it.retryOf ? '<span>إعادة</span>' : ''}${(() => { const mb = memberOf(it.task); return mb ? `<span class="role" dir="auto">${esc(mb.member_name)}${mb.temporary ? ' (مؤقت)' : ''}</span>` : ''; })()}${(() => { const cn = continuityOf(it.task); return cn && cn.how === 'resume' ? `<span class="cont ${esc(cn.how)}" title="${esc(cn.note || '')}">${esc(CONT[cn.how] || cn.how)}</span>` : ''; })()}
    ${!['completed', 'running', 'queued'].includes(status) ? `<span class="badge ${bad ? 'bad' : 'warn'}">${esc(TASK_WORD[status] || status)}</span>` : ''}
    ${prop ? `<button class="ptag ${prop.status}" type="button" data-ws="props">${esc(PSTATUS[prop.status] || prop.status)}</button>` : ''}
    <span class="when">${esc(clock((msg && msg.ts) || it.ts))}${t.started && t.ended ? ' · ' + dur(t.ended - t.started) : ''}</span></div>`;
  const id = msg ? ` id="e${msg.seq}"` : '';
  const cls = `contrib ${esc(it.agent)}`;
  if (msg && VM.on && VM.hold.has(it.task)) return `<article class="${cls} live"${id}>${head}<div class="livebar"><span class="spin"></span>${esc(LABEL[it.agent])} على وشك يتكلم…</div></article>`;
  if (msg) {
    const text = stripContract((msg.body && msg.body.text) || '');
    const long = text.split('\n').length > 18 || text.length > 1400;
    const open = S.expanded.has(it.task) || (S.liveRendered.has(it.task) && !S.expanded.has('closed:' + it.task));
    if (text) REPLY_TEXT.set(it.task, text);
    const tools = (long ? `<button class="lnk showmore" data-expand="${esc(it.task)}" type="button">${open ? 'اعرض أقل' : 'اعرض الرد كله'}</button>` : '')
      + (text ? `<button class="lnk" data-copyreply="${esc(it.task)}" type="button">نسخ</button>` : '')
      + (text ? `<button class="lnk" data-side="${esc(it.agent)}" type="button" title="كلام بينك وبينه بس: مش بيظهر لباقي الـ agents ومش بيغيّر المحادثة">رد خاص</button>` : '')
      + (text ? `<button class="lnk" data-replyto="${msg.seq}" type="button" title="رسالتك الجاية هتبقى تعديل على الرد ده">اطلب تعديل</button>` : '')
      + (text && !prop ? `<button class="lnk" data-pin="${esc(msg.id)}" data-pin-task="${esc(it.task)}" type="button" title="حطه كاقتراح تعتمده أو ترفضه">ثبّت كقرار مقترح</button>` : '')
      + (text ? `<button class="lnk" data-ask2="${esc(it.agent)}|${msg.seq}" type="button" title="اطلب من agent تاني يراجع الرد ده لوحده">رأي تاني</button>` : '')
      + (['completed', ...RETRYABLE].includes(status) ? `<button class="lnk retry" data-retry-reply="${esc(it.task)}" type="button">أعد الرد</button>` : '') + (RETRYABLE.includes(status) && status !== 'partial' ? retryTools(it) : '');
    return `<article class="${cls}${bad ? ' failed' : ''}"${id}>${head}<div class="cb${long && !open ? ' clamp' : ''}">${text ? agentRefs(richCached(msg.id || it.task, text), it.agent) : '<span class="sub">(من غير نص)</span>'}</div>${tools ? `<div class="ct">${tools}</div>` : ''}</article>`;
  }
  if (status === 'running' || status === 'queued') {
    S.liveRendered.add(it.task);
    const blocks = it.blocks.map((b) => b.replace(/```peer-result[\s\S]*$/g, '').trim()).filter(Boolean);
    const liveText = blocks.length ? blocks[blocks.length - 1] : '';
    const earlier = blocks.slice(0, -1);
    const steps = earlier.length ? `<details class="livesteps"><summary>${esc(nAr(earlier.length, 'خطوة قبل كده', 'خطوتين قبل كده', 'خطوات قبل كده', 'خطوة قبل كده'))}</summary><ol>${earlier.map((b) => `<li dir="auto">${esc(b.replace(/\s+/g, ' ').slice(0, 260))}${b.length > 260 ? '…' : ''}</li>`).join('')}</ol></details>` : '';
    const toolS = it.activity === 'tool' && it.toolAt ? Date.now() / 1000 - it.toolAt : 0;
    const cur = it.activity === 'tool' ? (it.steps || []).filter((x) => !x.end).pop() : null;
    const what = status === 'queued' ? (it.waiting ? 'مستني: ' + esc(it.waiting) : 'مستني دوره') : it.activity === 'tool' ? `${cur ? esc(cur.plain) : `بيستخدم أداة (${esc(it.tool)})`}${toolS >= 60 ? ` · بقاله ${esc(approx(toolS))}` : ''}` : it.activity === 'writing' ? 'بيكتب' : 'بيفكر';
    // 10-Nov: a long tool run is work, not silence: no "idle" and no "stuck" warning while a tool is running
    const idle = status === 'running' && it.activity !== 'tool' ? idleFor(it.task, t.started) : 0;
    const limS = ((S.sess && S.sess.settings && S.sess.settings.timeout_s) || (S.appSt && S.appSt.timeout_s) || 1800) + 60;
    const limHint = status === 'running' && t.started && Date.now() / 1000 - t.started > 300 ? ` <span class="sub">· الحد الأقصى الساعة ${esc(clock(t.started + limS))}</span>` : '';
    const stuck = idle >= STUCK_AFTER ? `<div class="stuck">مفيش أي نشاط من ${Math.round(idle / 60)} دقيقة. ممكن يكون علِق: وقّفه، وبعدها «اديها لـ» agent تاني.</div>` : '';
    const usual = status === 'running' ? usualFor(it) : 0;
    const hint = status === 'running' ? `${usual ? ` <span class="sub">· عادةً حوالي ${esc(approx(usual))}</span>` : ''}${idle >= 60 && idle < STUCK_AFTER ? ` <span class="sub">· آخر حركة من ${esc(approx(idle))}</span>` : ''}${limHint}` : '';
    return `<article class="${cls} live">${head}<div class="livebar"><span class="spin"></span>${what}…${status === 'running' ? ' ' + since(t.started) : ''}${hint}</div>${stuck}${stepsHtml(it)}${steps}${liveText ? `<div class="cb">${rich(liveText.slice(-6000))}</div>` : ''}${status === 'running' ? `<div class="ct"><button class="lnk retry" data-stop-reply="${esc(it.task)}" type="button">وقّف الرد ده</button></div>` : ''}</article>`;
  }
  const err = (t.outcome && t.outcome.error) || '';
  const lim = Math.round(((S.sess && S.sess.settings && S.sess.settings.timeout_s) || 600) / 60);
  const why = status === 'timeout' ? `وقف عند حد الوقت (${lim} دقيقة للمكالمة) قبل ما يخلص.` : `${esc(TASK_WORD[status] || status)}${err ? ': ' + esc(err) : ''}`;
  const rt = ['completed', ...RETRYABLE].includes(status) ? `<button class="lnk retry" data-retry-reply="${esc(it.task)}" type="button">أعد الرد</button>` + (RETRYABLE.includes(status) ? retryTools(it) : '') : '';
  return `<article class="${cls} ${status === 'cancelled' ? 'stopped' : 'failed'}">${head}<div class="sub">${why}</div>${rt ? `<div class="ct always">${rt}</div>` : ''}</article>`;
}
function chapBody(c) {
  let h = '';
  const flags = c.notes.filter((n) => n.cls === 'bad' || n.cls === 'warn' || n.cls === 'status');
  const quiet = c.notes.filter((n) => !(n.cls === 'bad' || n.cls === 'warn' || n.cls === 'status'));
  let curStep = null, group = [];
  const steps = new Set(c.tasks.map((t) => phase(t.step))).size;
  const flush = () => { if (!group.length) return; h += group.length > 1 && S.compare.has(c.key) ? `<div class="compare">${group.join('')}</div>` : group.join(''); group = []; };
  for (const it of c.items) {
    if (it.kind === 'task') {
      const p = phase(it.step);
      if (p !== curStep) { flush(); if (p && steps > 1) h += `<div class="chap-n" style="margin:4px 0 10px">${esc(p)}</div>`; curStep = p; }
      if (parallelStep(it.step) || S.compare.has(c.key)) group.push(contrib(it)); else { flush(); h += contrib(it); }
    } else if (it.kind === 'user') { flush(); h += `<div class="flag" id="e${it.seq}" style="background:var(--surface-2);color:var(--ink-2)" dir="auto"><b>ملحوظتك:</b> ${markMentions(esc(it.text))}</div>`; }
  }
  flush();
  h += flags.map((n) => `<div class="flag ${n.cls === 'bad' ? 'bad' : n.cls === 'status' ? 'ok' : ''}" dir="auto">${n.cls === 'status' ? '<b>Agent Studio:</b> ' : ''}${esc(n.text)}</div>`).join('');
  if (quiet.length) h += `<details class="more events" data-dk="ev:${esc(c.key)}"${S.detOpen.has('ev:' + c.key) ? ' open' : ''}><summary>${quiet.length} ${quiet.length === 1 ? 'حدث' : 'أحداث'} من البرنامج</summary>${quiet.map((n) => `<div class="note" dir="auto">${esc(n.text)}</div>`).join('')}</details>`;
  return h;
}
function chapClosedBody(c) {
  const ex = c.tasks.filter((t) => t.msg && t.msg.body && t.msg.body.text);
  if (!ex.length) return '';
  return `<div class="excerpts">${ex.slice(0, 4).map((t) => `<button class="ex" type="button" data-openchap="${esc(c.key)}|${t.msg.seq}">${av(t.agent)}<b>${esc(LABEL[t.agent])}</b><span dir="auto">${esc(excerpt(t.msg.body.text))}</span></button>`).join('')}${ex.length > 4 ? `<span class="sub">و${esc(nAr(ex.length - 4, 'رد كمان', 'ردّين كمان', 'ردود كمان', 'رد كمان'))}</span>` : ''}</div>`;
}
function outcomeCard(fin) {
  const o = (S.sess && S.sess.outcome) || (fin.body && fin.body.outcome) || {};
  const v = o.verification, by = v ? LABEL[v.by] : '';
  const badge = {
    verified: `<span class="badge ok">✓ راجعها ${esc(by)}: عدّت</span>`, checked_with_gaps: `<span class="badge warn">راجع ${esc(by)} جزء منها</span>`,
    completed_unverified: '<span class="badge mute">ماراجعهاش agent تاني</span>', cancelled: '<span class="badge mute">إنت وقفتها</span>',
    partial: v && v.verdict === 'FAIL' ? `<span class="badge bad">المراجعة ماعدّتش (${esc(by)})</span>` : '<span class="badge warn">خلصت بنواقص</span>',
  }[o.status] || `<span class="badge bad">${esc((SESSION_WORD[o.status] || [o.status])[0])}</span>`;
  const text = stripContract((fin.body && fin.body.text) || '');
  const arts = (S.sess && S.sess.artifacts) || [];
  const finalArt = arts.find((a) => a.id === o.final_artifact);
  const others = arts.filter((a) => a.id !== o.final_artifact && a.name !== 'final_result.md');
  const latest = new Map(); for (const a of others) { const k = a.name.toLowerCase(); if (!latest.has(k) || (latest.get(k).version || 0) < (a.version || 0)) latest.set(k, a); }
  const changes = Object.entries(o.changes_by_agent || {}).filter(([, x]) => Array.isArray(x) && x.length);
  const open = o.unresolved || [];
  const long = text.length > 1200 && !S.outOpen;
  const together = /^made together/.test(o.final_label || '');
  return `<article class="card outcome" id="finalCard" aria-label="النتيجة"><div class="final-h"><span class="eyebrow">النتيجة</span>
      <h2>${together ? 'اتعملت مع بعض' : 'الإجابة النهائية'}${o.final_agent ? ` <span class="sub">${together ? 'دمجها' : 'كتبها'} ${esc(LABEL[o.final_agent])}</span>` : ''}</h2>${badge}
      ${text ? '<button class="btn small" data-act="copy-final" type="button">نسخ</button><button class="btn small" data-act="ref-final" type="button" title="احفظ الإجابة دي في المكتبة كمرجع معتمد">احفظها كمرجع</button>' : ''}${finalArt ? `<a class="btn small" href="${withToken(`/api/artifacts/${finalArt.id}/download`)}" download>تنزيل</a>` : ''}</div>
    <div class="final-b${long ? ' clamp' : ''}">${text ? richCached('final:' + S.sid + ':' + fin.seq, text) : '<p class="sub">مفيش إجابة نهائية اتكتبت.</p>'}</div>
    ${text.length > 1200 ? `<button class="grow" type="button" data-act="outtoggle">${S.outOpen ? 'اعرض أقل' : 'اقرا النتيجة كلها'}</button>` : ''}
    <div class="final-f">${latest.size ? `<div class="files">${[...latest.values()].map(fileChip).join('')}</div>` : ''}
      ${changes.length ? `<details class="more" data-dk="out:ch"${S.detOpen.has('out:ch') ? ' open' : ''}><summary>إيه اللي اتغير بسبب كل agent</summary><ul>${changes.map(([a, list]) => `<li><b>${esc(LABEL[a] || a)}:</b> ${list.map((x) => `<span dir="auto">${esc(x)}</span>`).join('؛ ')}</li>`).join('')}</ul></details>` : ''}
      ${open.length ? `<details class="more" data-dk="out:open"${S.detOpen.has('out:open') ? ' open' : ''}><summary>لسه مفتوح (${open.length})</summary><ul>${open.map((u) => `<li dir="auto">${esc(u)}</li>`).join('')}</ul></details>` : ''}</div></article>`;
}
// group conversations have no single final answer: show where things stand, from the agents' own latest reports
function standingCard() {
  const s = S.sess; if (!s) return '';
  const m = boardModel(S.events), who = Object.keys(m.latest);
  if (!who.length) return '';
  const lines = who.map((a) => `<li dir="auto"><b>${esc(LABEL[a] || a)}:</b> ${esc(String(m.latest[a].summary || '(من غير ملخص)').slice(0, 220))}<button type="button" data-jump="${m.latest[a].seq}">الرد</button></li>`).join('');
  const next = m.next ? (m.next.who === 'tarek' ? ' <b>الدور عليك.</b>' : ` اللي بعده: <b>${esc(LABEL[m.next.who] || m.next.who)}</b>.`) : '';
  return `<section class="card outcome standing" aria-label="فين وصلنا"><div class="final-h"><span class="eyebrow">فين وصلنا</span><h2 style="font-size:var(--fs-base)">آخر تقرير من كل agent <span class="sub">(هما اللي قالوا كده، مش متراجع)</span></h2></div>
    <div class="final-b"><ul>${lines}</ul><div class="sub">${m.open.length ? `${esc(nAr(m.open.length, 'حاجة واحدة', 'حاجتين', 'حاجات', 'حاجة'))} لسه مفتوحة. ` : ''}${next}</div></div></section>`;
}
function renderConv() {
  const inner = $('inner');
  if (!S.sess) { inner.innerHTML = ''; inner.dataset.keys = ''; PARTS.clear(); $('jump').hidden = true; $('scrub').innerHTML = ''; $('scrub').dataset.k = ''; $('dock').innerHTML = ''; $('dock').dataset.html = ''; return; }
  const C = chapterModel(), n = C.chs.length;
  const together = /^made together/.test(((S.sess.outcome || {}).final_label) || ((C.final && C.final.body && C.final.body.outcome) || {}).final_label || '');
  let head = FIXTURE || S.sess.fixture ? '<div class="fixture-banner">وضع الاختبار: الردود دي من agents تجريبيين، مش agents حقيقيين.</div>' : '';
  head += awayHtml();
  if (C.final && (!isGroup(S.sess) || together)) head += outcomeCard(C.final); else if (!(S.sess.live && S.sess.live.busy)) head += standingCard();
  if (C.plan) head += planCard(C.plan);
  // each chapter is its own part: while an agent streams, only its chapter is rebuilt (open details, selections and
  // clicks elsewhere survive, and the reader's scroll position is left alone unless they follow the bottom)
  const parts = [['_head', `<div data-part="_head">${head}</div>`]];
  let hidden = 0;
  for (const c of C.chs) {
    if (!chapMatch(c)) { hidden++; continue; }
    const isOpen = chapOpen(c, n);
    parts.push([c.key, `<section class="chap${isOpen ? '' : ' closed'}" id="ch-${esc(c.key)}" data-key="${esc(c.key)}" data-part="${esc(c.key)}">${askHead(c, n)}${ribbon(c, n)}${isOpen ? chapBody(c) : chapClosedBody(c)}</section>`]);
  }
  parts.push(['_tail', `<div data-part="_tail">${hidden ? `<p class="sub" style="text-align:center">${esc(nAr(hidden, 'فصل واحد مش ظاهر', 'فصلين مش ظاهرين', 'فصول مش ظاهرة', 'فصل مش ظاهر'))} بسبب الفلتر. <button class="lnk" type="button" data-filter="all">اعرض الكل</button></p>` : ''}</div>`]);
  const conv = $('conv');
  const wasNear = conv.scrollHeight - conv.scrollTop - conv.clientHeight < 80;
  const keys = parts.map((x) => x[0]).join('|');
  let changed = false;
  if (inner.dataset.keys !== keys) {
    const previousTop = conv.scrollTop;
    inner.innerHTML = parts.map((x) => x[1]).join(''); inner.dataset.keys = keys;
    PARTS.clear(); parts.forEach(([k, h]) => PARTS.set(k, h)); changed = true;
    if (!(S.nearBottom && wasNear)) conv.scrollTop = previousTop;
  } else {
    for (const [k, h] of parts) {
      if (PARTS.get(k) === h) continue;
      const el = inner.querySelector(`[data-part="${CSS.escape(k)}"]`);
      if (el) { el.outerHTML = h; PARTS.set(k, h); changed = true; }
    }
  }
  if (changed && S.nearBottom && wasNear) scrollBottom();
  renderScrub(C); renderDock(C);
  if (changed) requestAnimationFrame(trackChapter);
}
const PARTS = new Map();
// Arabic counts: 1, 2, 3-10, 11+
// Arabic: 1 and 2 have their own words, 3-10 take the plural, 11+ the singular. English (the /en build): 1, 2, then the
// plural for every other count, lower-cased because the same word may also be a capitalised label elsewhere.
function nAr(n, one, two, few, many) {
  if (document.documentElement.lang === 'en') return n === 1 ? one : n === 2 ? two : `${n} ${few.charAt(0).toLowerCase()}${few.slice(1)}`;
  return n === 1 ? one : n === 2 ? two : n <= 10 ? `${n} ${few}` : `${n} ${many}`;
}
function scrollBottom() { const c = $('conv'); c.scrollTop = c.scrollHeight; }
function scrollToFinal() {
  if (!S.sid || S.scrolledFinal.has(S.sid)) return;
  requestAnimationFrame(() => { if ($('finalCard')) { $('conv').scrollTop = 0; S.scrolledFinal.add(S.sid); S.nearBottom = false; } });
}
function chapOf(seq) { const C = chapterModel(); return C.chs.find((c) => (c.user && c.user.seq === seq) || c.items.some((it) => (it.msg && it.msg.seq === seq) || it.seq === seq)); }
function jumpTo(seq) {
  if (S.view !== 'session') setView('session');
  let el = $('e' + seq);
  if (!el) { const c = chapOf(seq); if (c) { S.chOpen.set(c.key, true); if (!chapMatch(c)) S.filter = 'all'; S.nearBottom = false; renderConv(); renderPulse(); el = $('e' + seq); } }
  if (!el) { toast('الرسالة دي مش ظاهرة في المحادثة', true); return; }
  if (NARROW.matches && S.wsOpen) setWs(false, null, false);
  S.nearBottom = false;
  el.scrollIntoView({ block: 'center', behavior: 'smooth' });
  el.classList.add('hl'); setTimeout(() => el.classList.remove('hl'), 1800);
}
function goChap(key) {
  const el = $('ch-' + key); if (!el) return;
  S.nearBottom = false; el.scrollIntoView({ block: 'start', behavior: 'smooth' });
}
// the scrubber: one tick per chapter, coloured by what happened in it
function renderScrub(C) {
  const sc = $('scrub'); if (!sc) return;
  const sk = CHAP.k + ':' + S.filter + ':' + S.curChap; if (sc.dataset.k === sk) return; sc.dataset.k = sk;
  if (C.chs.length < 2) { sc.innerHTML = ''; return; }
  sc.innerHTML = C.chs.map((c) => {
    const k = c.flags.need ? 't-need' : c.flags.fr ? 't-fr' : c.flags.out ? 't-out' : c.flags.dec ? 't-dec' : '';
    const tip = `الفصل ${c.n}: ${excerpt((c.user && c.user.text) || '', 90)}${c.flags.need ? ' · مستنياك' : c.flags.fr ? ' · خلاف أو عطل' : c.flags.dec ? ' · قرار' : ''}`;
    return `<button class="tick ${k}${chapMatch(c) ? '' : ' dim'}${S.curChap === c.key ? ' cur' : ''}" type="button" data-goto="${esc(c.key)}" data-tip="${esc(tip)}" aria-label="${esc(tip)}"><i></i></button>`;
  }).join('');
}
function trackChapter() {
  const conv = $('conv'); if (!conv || S.view !== 'session') return;
  const top = conv.getBoundingClientRect().top + 40;
  let cur = '';
  for (const el of conv.querySelectorAll('.chap')) { if (el.getBoundingClientRect().top <= top) cur = el.dataset.key; else break; }
  if (!cur) { const f = conv.querySelector('.chap'); cur = f ? f.dataset.key : ''; }
  if (cur !== S.curChap) { S.curChap = cur; document.querySelectorAll('.tick').forEach((t) => t.classList.toggle('cur', t.dataset.goto === cur)); }
}
// the dock: only what is waiting on Tarek in this conversation, with the real actions
function renderDock(C) {
  const d = $('dock'); if (!d) return;
  const s = S.sess, rows = [];
  if (C.confirm && s.status === 'awaiting_confirmation') rows.push(`<div class="need"><span class="ic">!</span><span class="x"><b>الخطة محتاجة موافقتك قبل ما تبدأ</b><span>حوالي ${esc(C.confirm.planned_calls)} مكالمة${C.confirm.estimate ? ' · ' + esc(estText(C.confirm.estimate)) : ''}</span></span><span class="a"><button class="btn small primary" data-act="confirm" type="button">ابدأ</button><button class="btn small" data-act="stop" type="button">إلغاء</button></span></div>`);
  for (const p of pendingProposals().slice(0, 3)) {
    const src = S.events.find((e) => e.id === p.source_event_id);
    rows.push(`<div class="need"><span class="ic">?</span><span class="x"><b dir="auto">${esc(p.title || 'اقتراح')}</b><span>اقتراح من ${esc(LABEL[p.author] || p.author || '')} مستني قرارك</span></span><span class="a"><button class="btn small primary" type="button" data-decide="${esc(p.id)}|approved">اعتمد</button><button class="btn small stop" type="button" data-decide="${esc(p.id)}|rejected">ارفض</button>${src ? `<button class="btn small" type="button" data-jump="${src.seq}">شوفه</button>` : ''}</span></div>`);
  }
  const lastChap = C.chs[C.chs.length - 1];
  const failed = lastChap ? lastChap.tasks.filter((it) => { const st = (taskOf(it.task) || {}).status; return ['failed', 'blocked', 'timeout'].includes(st) && !it.retried && !it.handedTo; }).slice(-2) : [];
  for (const it of failed) rows.push(`<div class="need bad"><span class="ic">×</span><span class="x"><b>${esc(LABEL[it.agent])} ${esc(TASK_WORD[(taskOf(it.task) || {}).status] || '')}</b><span>الباقي محفوظ؛ تقدر تعيده أو تديه لحد تاني</span></span><span class="a">${retryTools(it).replace(/class="retry( alt)?"/g, 'class="btn small"')}</span></div>`);
  for (const t of (s.tasks || []).filter((x) => x.status === 'running' && idleFor(x.id, x.started) >= STUCK_AFTER)) rows.push(`<div class="need"><span class="ic">…</span><span class="x"><b>${esc(LABEL[t.agent])} ممكن يكون علِق</b><span>مفيش نشاط من ${Math.round(idleFor(t.id, t.started) / 60)} دقيقة</span></span><span class="a"><button class="btn small" type="button" data-stop-reply="${esc(t.id)}">وقّفه</button></span></div>`);
  if (s.status === 'interrupted') rows.push('<div class="need"><span class="ic">!</span><span class="x"><b>البرنامج اتقفل وهي شغالة</b><span>اللي خلص محفوظ ومش هيتعاد؛ اللي فشل هيتعاد، واللي ماتعرفش نتيجته الـ agent هيتأكد منه الأول</span></span><span class="a"><button class="btn small primary" type="button" data-act="resumeall">كمّل الشغل الباقي</button></span></div>');
  const html = rows.length ? `<div class="dock-in" role="region" aria-label="مستنياك">${rows.join('')}${pendingProposals().length > 3 ? `<button class="lnk" type="button" data-ws="props">و${pendingProposals().length - 3} كمان</button>` : ''}</div>` : '';
  if (d.dataset.html !== html) { d.dataset.html = html; d.innerHTML = html; }
}
// ---------------------------------------------------------------- composer (open conversation)
function renderComposer() {
  const c = $('composer'); const s = S.sess;
  if (!s || S.view !== 'session') { c.innerHTML = ''; c.dataset.key = ''; return; }
  const parts = participants();
  const atts = S.msgAtts;
  const to = [['all', 'الكل'], ...parts.map((a) => [a, LABEL[a]])].map(([k, l]) => `<button class="${S.target === k ? 'on' : ''}" data-target="${k}" type="button" aria-pressed="${S.target === k}" title="${k === 'all' ? 'ابعت للكل' : 'ابعت لـ ' + l + ' بس'}">${k === 'all' ? '' : av(k)}${esc(l)}</button>`).join('');
  const ref = S.replyTo ? S.events.find((e) => e.seq === S.replyTo) : null;
  const reply = ref ? `<div class="replyto"><span>تعديل على رد <b>${esc(LABEL[ref.sender] || ref.sender)}</b>:</span><q dir="auto">${esc(stripContract((ref.body && ref.body.text) || '').slice(0, 200))}</q><button type="button" data-act="unreply" aria-label="إلغاء التعديل">✕</button></div>` : '';
  const busy = s.live && s.live.busy;
  const html = `${reply}<div class="cbox"><div class="mention-pop" id="mentionPop" role="listbox" hidden></div><div class="slash-pop" id="slashPop" role="listbox" aria-label="المهارات والأدوات" hidden></div><label class="sr" for="box">رسالتك</label>
      <textarea id="box" rows="1" dir="${dirOf(S.draft) === 'rtl' ? 'rtl' : 'auto'}" placeholder="${S.hold ? 'اكتب ملحوظة؛ محدش هيرد لحد ما تدوس «ردّوا دلوقتي»…' : busy ? 'ضيف تصحيح أو معلومة وهما شغالين… توصلهم مع المكالمة الجاية' : 'اسأل، صحّح، أو اطلب خطوة جاية… @ عشان تكلم واحد بس، / لمهارة أو أداة'}">${esc(S.draft)}</textarea>
      ${atts.length ? `<div class="atts">${atts.map((a, i) => `<span class="att">${esc(a.name)}<button type="button" data-unatt="${i}" aria-label="شيل ${esc(a.name)}">×</button></span>`).join('')}</div>` : ''}
      <div class="cbar"><span class="to" role="group" aria-label="لمين">${to}</span>
        <button class="ibtn" data-act="attach" type="button" aria-label="إرفاق" title="إرفاق"><svg viewBox="0 0 24 24"><path d="M21 12.5l-8.6 8.6a5 5 0 0 1-7-7L14 5.5a3.4 3.4 0 0 1 4.8 4.8l-8.5 8.5a1.7 1.7 0 0 1-2.4-2.4l7.8-7.8"/></svg></button>
        <button class="ibtn talk${VM.on ? ' on' : ''}" data-act="voice" type="button" aria-pressed="${VM.on}" aria-label="${VM.on ? 'وقّف الكلام' : 'اتكلم'}" title="${VM.on ? 'وقّف الكلام' : 'كلّم الـ agents بصوتك'}"><svg viewBox="0 0 24 24"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/></svg></button>
        <button class="ibtn imp" id="btnImprove" data-act="improve" type="button" title="يرتّب رسالتك في شكل واضح للـ agents قبل ما تبعتها؛ بتشوفها وتعدّلها الأول، وكلامك الأصلي بيتبعت معاها"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3l1.6 4.4L18 9l-4.4 1.6L12 15l-1.6-4.4L6 9l4.4-1.6zM18.5 14l.8 2.2 2.2.8-2.2.8-.8 2.2-.8-2.2-2.2-.8 2.2-.8z"/></svg><span>حسّن</span></button>
        <button class="ibtn" data-act="cmore" type="button" aria-expanded="${S.cmore}" aria-label="تحكم أكتر" title="استنوا، وجّه، السرعة، شغل متقسم، خيارات"><svg viewBox="0 0 24 24"><circle cx="5" cy="12" r="1.3"/><circle cx="12" cy="12" r="1.3"/><circle cx="19" cy="12" r="1.3"/></svg></button>
        ${S.hold ? '<button class="tbtn" data-act="hold" type="button" style="color:var(--warn)">ردّوا دلوقتي</button>' : ''}
        ${canChangeMode(s) ? (() => { const pend = !!(s.settings || {}).mode_next, lab = modeLabelOf(s.routing.pattern, s.routing.coordinator, pend ? (s.settings.mode_next || {}).mode : ''); return `<button class="tbtn modechip${pend ? ' pending' : ''}" data-act="modepick" type="button" aria-expanded="${!!S.modePick}" title="${esc(pend ? `طريقة الشغل «${lab}» هتتطبّق من رسالتك الجاية. اضغط عشان تغيّرها` : 'غيّر طريقة شغلهم من رسالتك الجاية')}">${pend ? '<span class="pdot"></span>' : ''}${esc(lab)}</button>`; })() : ''}
        <span class="sp"></span><span class="sub" id="draftNote">${S.draft ? 'المسودة محفوظة' : ''}</span>
        <button class="btn primary" data-act="send" type="button" id="sendBtn">${S.hold ? 'ضيف ملحوظة' : sendLabel()}</button></div>
      ${S.cmore ? cmoreHtml(s) : ''}${S.modePick && canChangeMode(s) ? modePickHtml(s) : ''}</div>
    ${voiceBar()}<div class="chint" id="msgHint">${esc(composerHint())}</div>`;
  const key = S.sid + html.replace(/<textarea[\s\S]*?<\/textarea>/, '').replace(/<span class="sub" id="draftNote">[^<]*<\/span>/, '').replace(/<div class="chint" id="msgHint">[^<]*<\/div>/, '').replace(/id="sendBtn">[^<]*</, 'id="sendBtn"><');
  if (c.dataset.key === key && $('box')) {
    // 14-Nov: the kept box must still follow the state (it said "while they work" after everyone had replied)
    const ph = /<textarea id="box"[^>]*placeholder="([^"]*)"/.exec(html);
    if (ph) { const d = document.createElement('textarea'); d.innerHTML = ph[1]; if ($('box').placeholder !== d.value) $('box').placeholder = d.value; }
    const h = $('msgHint'); if (h) h.textContent = composerHint(); const sb = $('sendBtn'); if (sb && !S.hold) sb.textContent = sendLabel(); renderSessPop(); return; }
  const box = $('box'), focused = !!box && document.activeElement === box, sel = focused ? [box.selectionStart, box.selectionEnd] : null;
  c.innerHTML = html; c.dataset.key = key;
  const nb = $('box');
  if (nb) { nb.style.height = 'auto'; nb.style.height = Math.min(nb.scrollHeight, 240) + 'px'; if (focused) { nb.focus(); nb.setSelectionRange(sel[0], sel[1]); } }
  if (SL.open) renderSlash();
  renderSessPop();
}
function cmoreHtml(s) {
  return `<div class="menu-pop" id="cmenu" role="menu">
    <button type="button" class="${S.hold ? 'on' : ''}" data-act="hold"><span>${S.hold ? 'ردّوا دلوقتي' : 'استنوا لما أخلص'}</span><small>${S.hold ? 'ابعت كل ملاحظاتك مرة واحدة' : 'اكتب أو اتكلم براحتك؛ محدش يرد لحد ما تقول'}</small></button>
    ${canSteer(s) ? '<button type="button" data-act="steer"><span>وجّه التكليف</span><small>غيّر الاتجاه من غير ما توقف الشغل</small></button>' : ''}
    ${isGroup(s) ? '<button type="button" data-act="aswork"><span>اعمله كشغل متقسم</span><small>مسارات بالتوازي ومراجع، في محادثة جديدة فيها السياق</small></button>' : ''}
    <div class="lab">السرعة من المكالمة الجاية</div><div class="seg">${[['fast', 'سريع'], ['normal', 'عادي'], ['deep', 'عميق']].map(([k, l]) => `<button type="button" class="${speedOf() === k ? 'on' : ''}" data-speed="${k}">${l}</button>`).join('')}</div><hr>
    <button type="button" data-act="opts"><span>خيارات المحادثة دي</span><small>الصلاحيات، الموديل، الحد الأقصى للمكالمات</small></button></div>`;
}
function canSteer(s) { const md = s && s.live && s.live.mandate; const sp = s && s.live && s.live.stop; return !!(md && !md.stopped && !S.hold && !(sp && sp.state !== 'stopped')); }
function composerHint() {
  const s = S.sess; if (!s) return '';
  const nh = slashHint(); if (nh) return nh;
  if (canSteer(s)) return 'التكليف شغال. «وجّه» بيغيّر اتجاهه ويكمّل؛ «ابعت» بيسأل الفريق، ويردوا لما جولة الشغل الحالية تخلص.';
  const nx = (s.settings || {}).mode_next, r0 = s.routing || {};
  if (nx && S.target === 'all' && !mentionsIn(($('box') && $('box').value) || S.draft).length && !['group', 'direct'].includes(r0.pattern)) {
    const lead = LABEL[r0.coordinator] || r0.coordinator, others = participants().filter((a) => a !== r0.coordinator).map((a) => LABEL[a] || a).join('، ');
    return r0.pattern === 'team' ? `من رسالتك الجاية: ${lead} هيستلمها، يقسّمها مسارات على ${others}، ويجمع النتيجة، وبعدين حد تاني يراجعها.`
      : `رسالتك الجاية هتتعمل بطريقة «${modeLabelOf(r0.pattern, r0.coordinator)}» من أولها، ومعاها اللي اتعمل في المحادثة دي.`;
  }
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
  const pool = MENTION_PICK.filter(([a]) => (a === 'deepseek' ? dsOk(S.sess) : (!S.sess || participants().includes(a))));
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
// ---------------------------------------------------------------- "/" menu (12-Nov): each agent's own skills, commands, plugins, MCP
// Tarek: typing "/" lists the REAL skills of every agent and runs the chosen one natively in that agent's own tool.
// The list comes from /api/capabilities (discovered on this PC, kept in sync); sending passes native {id, args}.
const SL = { open: false, start: -1, q: '', idx: 0, rows: [], data: null, agent: '', kind: '', ready: false, cat: '', chosen: null, chosenFor: '', req: 0, loading: false };
const SL_TOOL = { claude: 'Claude Code', codex: 'Codex CLI', agy: 'agy', hermes: 'Hermes', kimi: 'Kimi Code', deepseek: 'DeepSeek Harness' };
const SL_KIND = { skill: ['✦', 'مهارة'], command: ['›', 'أمر'], plugin: ['▣', 'بلجن'], mcp: ['⇄', 'MCP'] };
const SL_STATUS = { ready: ['جاهز', 'ok'], unverified: ['لسه متجربش', 'warn'], needs_setup: ['محتاج إعداد', 'bad'], not_supported: ['مش مدعوم', 'mute'] };
const SL_CAT = { documents: 'مستندات ومكتب', design: 'تصميم وواجهات', code: 'برمجة وهندسة', data: 'بيانات وتحليل', research: 'بحث وويب',
  media: 'صور وفيديو وصوت', browser: 'متصفح وأتمتة', business: 'شغل وموارد بشرية وعمليات', agents: 'agents وذكاء اصطناعي',
  productivity: 'إنتاجية وتنظيم', mcp: 'أدوات متوصلة (MCP)', commands: 'أوامرك', other: 'تانية' };
function slReason(it) {
  const t = SL_TOOL[it.agent] || it.agent;
  const R = { agent_missing: `${t} مش متسطب على الجهاز ده`, agent_off: `${t} مش جاهز دلوقتي (افتحه أو احفظ مفتاحه من الإعدادات)`,
    plugin_off: `البلجن ده مقفول في ${t}`, codex_plugins_locked: 'Agent Studio بيقفل بلجنات Codex وتطبيقاته في كل مكالمة',
    mcp_off: `السيرفر ده مقفول في إعدادات ${t}`, claude_mcp: 'Claude شغال بصلاحية كاملة، فكل سيرفرات MCP بتاعته شغالة، والسيرفر ده بيتسمّى للمكالمة كمان',
    codex_mcp: 'السيرفر ده بس اللي بيتفتح للمكالمة دي', agy_mcp_all: 'agy مبيقدرش يختار سيرفر MCP واحد: كل سيرفراته شغالة في كل مكالمة',
    config_mcp: `${t} بياخد سيرفرات MCP من إعداداته؛ مفيش اختيار لكل مكالمة`, kimi_no_mcp: 'Agent Studio بيشغّل Kimi من غير سيرفرات MCP',
    kimi_outside_home: 'المهارة دي برّه فولدر Kimi بتاع Agent Studio؛ لسه متأكدناش إن Kimi بيشوفها', agy_plugin_unverified: 'تشغيل مهارات بلجنات agy بالاسم لسه متجربش',
    plugin_list_failed: 'قايمة بلجنات agy مقريتش، فحالتها مش معروفة', plugin_container: 'ده بلجن: اختار واحدة من مهاراته' };
  return R[it.reason_code] || it.reason || '';
}
function slKey() { return S.sid && S.view === 'session' ? S.sid : 'new'; }
function slAgents() {
  if (S.sid && S.view === 'session') return participants().filter((a) => a !== 'deepseek' || dsOk(S.sess));
  return [...AGENTS, ...(dsOk(null) ? ['deepseek'] : [])];
}
function slDefaultAgent() {
  if (S.sid && S.view === 'session') return LABEL[S.target] && S.target !== 'all' ? S.target : '';
  const co = (S.newOpts || {}).coordinator; return co && co !== 'auto' ? co : '';
}
function slashToken(el) {
  const upto = el.value.slice(0, el.selectionStart);
  const m = upto.match(/(^|\s)\/([^\s/]*)$/);
  return m ? { q: m[2], start: upto.length - m[2].length - 1 } : null;
}
// the chosen item still in the box -> {id, args}; deleting its token forgets the choice
function nativeFor(text) {
  const c = SL.chosen; if (!c || SL.chosenFor !== slKey()) return null;
  const tok = '/' + c.title, t = String(text || ''), i = t.indexOf(tok), after = t.charAt(i + tok.length);
  if (i < 0 || (i > 0 && !/\s/.test(t.charAt(i - 1))) || (after && !/\s/.test(after))) { SL.chosen = null; return null; }
  return { id: c.id, args: (t.slice(0, i) + t.slice(i + tok.length)).trim() };
}
function slashHint() {
  const c = SL.chosen; if (!c || !nativeFor(($('box') && $('box').value) || '')) return '';
  return `${SL_KIND[c.kind][1]} «${c.title}» هتشتغل بأداة ${SL_TOOL[c.agent]} الأصلية، زي ما هي من غير قالب Agent Studio${c.status === 'unverified' ? ' (لسه متجربش)' : ''}.`;
}
let slT = 0;
function updateSlashPop() {
  const el = $('box'); if (!el) return;
  const tok = slashToken(el);
  if (!tok) { if (SL.open) closeSlash(); return; }
  if (!SL.open) { SL.open = true; SL.agent = slDefaultAgent(); SL.kind = ''; SL.cat = ''; SL.idx = 0; }
  SL.start = tok.start; SL.q = tok.q;
  renderSlash();
  clearTimeout(slT); slT = setTimeout(loadSlash, SL.data ? 120 : 0);
}
function closeSlash() { SL.open = false; SL.start = -1; const p = $('slashPop'); if (p) { p.hidden = true; p.innerHTML = ''; } }
async function loadSlash() {
  if (!SL.open) return;
  const n = ++SL.req;
  const box = ($('box') && $('box').value) || '';
  const ctx = `${(S.sid && S.view === 'session' && S.sess && S.sess.title) || ''} ${box.replace(/(^|\s)\/\S*/g, ' ')}`.trim().slice(0, 1500);
  const p = new URLSearchParams({ agent: SL.agent || slAgents().join(','), kind: SL.kind, q: SL.q, category: SL.cat, ready: SL.ready ? '1' : '0', limit: '80', context: ctx });
  SL.loading = true; if (!SL.data) renderSlash();
  try { const d = await api('/api/capabilities?' + p.toString()); if (n !== SL.req) return; SL.data = d; SL.err = ''; }
  catch (e) { if (n !== SL.req) return; SL.err = e.message; }
  SL.loading = false; if (SL.open) renderSlash();
}
function slRow(it, i) {
  const st = SL_STATUS[it.status] || [it.status, 'mute'], k = SL_KIND[it.kind] || ['•', it.kind], why = slReason(it);
  const fav = ((SL.data && SL.data.favorites) || []).some((f) => f.id === it.id);
  return `<div class="sl-item${i === SL.idx ? ' on' : ''}${['ready', 'unverified'].includes(it.status) && it.invocable ? '' : ' off'}" role="option" aria-selected="${i === SL.idx}" data-slash-pick="${i}">
    <span class="sl-k" title="${esc(k[1])}">${k[0]}</span>${av(it.agent)}<span class="sl-x"><b dir="ltr">/${esc(it.title)}</b><small dir="auto">${esc(it.description || '')}</small></span>
    <span class="badge ${st[1]}" title="${esc(why || st[0])}">${esc(st[0])}</span>
    <button type="button" class="sl-star${fav ? ' on' : ''}" data-slash-fav="${esc(it.id)}" aria-pressed="${fav}" aria-label="${fav ? 'شيله من المفضلة' : 'ضيفه للمفضلة'}" title="${fav ? 'شيله من المفضلة' : 'ضيفه للمفضلة'}">${fav ? '★' : '☆'}</button></div>`;
}
function renderSlash() {
  const pop = $('slashPop'); if (!pop || !SL.open) return;
  const d = SL.data, rows = [], parts = [];
  const sec = (title, list) => { if (!list || !list.length) return; parts.push(`<div class="sl-h">${esc(title)}</div>`); list.forEach((it) => { parts.push(slRow(it, rows.length)); rows.push(it); }); };
  if (d) {
    if (!SL.q && !SL.cat) { sec('المفضلة', d.favorites); sec('الأكتر استخدامًا', d.most_used); sec('مقترح لطلبك', d.suggested); }
    if (SL.q || SL.cat) sec(SL.cat ? SL_CAT[SL.cat] || SL.cat : `النتايج (${d.matched})`, d.items);
    else { const by = {}; d.items.forEach((it) => (by[it.category] = by[it.category] || []).push(it)); Object.keys(SL_CAT).forEach((c) => sec(SL_CAT[c], by[c])); }
  }
  SL.rows = rows; if (SL.idx >= rows.length) SL.idx = 0;
  const ag = slAgents(), chip = (attr, v, cur, label) => `<button type="button" class="sl-chip${cur === v ? ' on' : ''}" data-slash-${attr}="${esc(v)}" aria-pressed="${cur === v}">${label}</button>`;
  const cats = d ? Object.entries(d.facets.categories || {}).sort((a, b) => Object.keys(SL_CAT).indexOf(a[0]) - Object.keys(SL_CAT).indexOf(b[0])) : [];
  const cur = rows[SL.idx];
  const det = cur ? `<div class="sl-det"><b>${esc(SL_KIND[cur.kind][1])} · يشتغل بأداة ${esc(SL_TOOL[cur.agent])} الأصلية</b>${cur.token ? `<span>بيتبعت كده: <code dir="ltr">${esc(cur.token)}</code> وبعدها كلامك</span>` : `<span>بيتبعت كلامك زي ما هو</span>`}${slReason(cur) ? `<span class="${cur.status === 'ready' ? '' : 'warn'}">${esc(slReason(cur))}</span>` : ''}<small dir="ltr">${esc(cur.source || '')}</small></div>` : '';
  pop.hidden = false;
  pop.innerHTML = `<div class="sl-top"><span class="sl-q" dir="ltr">/${esc(SL.q)}</span><span class="sp"></span>
      <button type="button" class="sl-chip${SL.ready ? ' on' : ''}" data-slash-ready="1" aria-pressed="${SL.ready}">الجاهز بس</button>
      <button type="button" class="sl-chip" data-slash-refresh="1" title="دوّر تاني على المهارات والأدوات على الجهاز">حدّث</button></div>
    <div class="sl-chips" role="group" aria-label="الـ agent">${chip('agent', '', SL.agent, 'الكل')}${ag.map((a) => chip('agent', a, SL.agent, av(a) + esc(LABEL[a]))).join('')}</div>
    <div class="sl-chips" role="group" aria-label="النوع">${chip('kind', '', SL.kind, 'كل الأنواع')}${['skill', 'command', 'mcp', 'plugin'].map((k) => chip('kind', k, SL.kind, esc(SL_KIND[k][1]))).join('')}</div>
    ${cats.length > 1 || SL.cat ? `<div class="sl-chips cats" role="group" aria-label="التصنيف">${chip('cat', '', SL.cat, 'كل التصنيفات')}${cats.map(([c, n]) => chip('cat', c, SL.cat, `${esc(SL_CAT[c] || c)} <small>${n}</small>`)).join('')}</div>` : ''}
    <div class="sl-list" id="slashList">${parts.join('') || `<div class="sl-empty">${SL.err ? esc(SL.err) : SL.loading || !d ? 'بيدوّر على المهارات والأدوات على الجهاز…' : 'مفيش حاجة بالاسم ده. جرّب كلمة تانية أو شيل الفلتر.'}</div>`}</div>
    ${det}<div class="sl-foot">↑↓ تتحرك · Enter أو Tab تختار · Esc تقفل${d ? ` · ${d.total} في المجموع، آخر تحديث ${esc(clock(d.generated))}` : ''}</div>`;
  const on = pop.querySelector('.sl-item.on'); if (on) on.scrollIntoView({ block: 'nearest' });
}
function pickSlash(it) {
  const el = $('box'); if (!el || !it || SL.start < 0) return;
  if (it.kind === 'plugin') {   // a plugin: narrow the menu to its own skills and commands
    const t = '/' + it.name + ':'; el.value = el.value.slice(0, SL.start) + t + el.value.slice(el.selectionStart);
    const pos = SL.start + t.length; el.setSelectionRange(pos, pos); el.focus(); SL.kind = ''; SL.idx = 0; updateSlashPop(); return;
  }
  if (!['ready', 'unverified'].includes(it.status)) { toast(`«${it.title}» مش هتشتغل دلوقتي: ${slReason(it) || SL_STATUS[it.status][0]}`, true); return; }
  const t = '/' + it.title + ' ';
  el.value = el.value.slice(0, SL.start) + t + el.value.slice(el.selectionStart).replace(/^\S*\s?/, '');
  const pos = SL.start + t.length; el.setSelectionRange(pos, pos); el.focus();
  SL.chosen = it; SL.chosenFor = slKey(); closeSlash();
  if (it.status === 'unverified') toast(`«${it.title}»: ${slReason(it) || 'لسه متجربش'}. هتشتغل، والرد هيبان زي ما هو.`);
  if ($('msgHint')) $('msgHint').textContent = composerHint();
  saveDraft();
}
async function slashFav(id) {
  const on = !((SL.data && SL.data.favorites) || []).some((f) => f.id === id);
  try { await post('/api/capabilities/favorite', { id, on }); toast(on ? 'اتضافت للمفضلة' : 'اتشالت من المفضلة'); loadSlash(); } catch (e) { toast(e.message, true); }
}
document.addEventListener('mousedown', (ev) => {
  const pop = ev.target.closest && ev.target.closest('#slashPop'); if (!pop) { if (SL.open && ev.target.id !== 'box') closeSlash(); return; }
  ev.preventDefault();          // keep the typing focus in the box
  const b = ev.target.closest('[data-slash-fav],[data-slash-agent],[data-slash-kind],[data-slash-cat],[data-slash-ready],[data-slash-refresh],[data-slash-pick]'); if (!b) return;
  const d = b.dataset;
  if (d.slashFav) return slashFav(d.slashFav);
  if (d.slashAgent != null) { SL.agent = d.slashAgent; SL.idx = 0; return loadSlash(); }
  if (d.slashKind != null) { SL.kind = d.slashKind; SL.idx = 0; return loadSlash(); }
  if (d.slashCat != null) { SL.cat = SL.cat === d.slashCat ? '' : d.slashCat; SL.idx = 0; return loadSlash(); }
  if (d.slashReady) { SL.ready = !SL.ready; SL.idx = 0; return loadSlash(); }
  if (d.slashRefresh) { SL.data = null; renderSlash(); return post('/api/capabilities/refresh', {}).then(loadSlash).catch((e) => toast(e.message, true)); }
  if (d.slashPick != null) return pickSlash(SL.rows[Number(d.slashPick)]);
});
// ---------------------------------------------------------------- workspace
function wsTabs() {
  const s = S.sess, arts = (s && s.artifacts) || [];
  const names = new Set(arts.map((a) => a.name.toLowerCase()));
  const pend = pendingProposals().length;
  const tr = s && (s.routing || {}).pattern === 'teamrun';
  return [...(tr ? [['team', 'الفريق شغال إزاي', 0, false]] : []), ['know', 'الفريق عارف إيه', 0, false], ['agents', 'الـ agents', 0, false], ['props', 'القرارات', pend, pend > 0], ['files', 'الملفات', names.size, false], ['tl', 'السجل', 0, false], ['details', 'التفاصيل', 0, false]];
}
function renderWs(force) {
  if (!S.wsOpen) return;
  const wk = [MODEL.k, S.wsTab, S.sess && S.sess.status, S.know && S.know.seq, S.reviews && S.reviews.seq, S.branches && S.branches.sid, proposals().map((p) => p.status).join(''), ((S.sess && S.sess.tasks) || []).map((x) => x.status).join(','), !!S.native, S.focusAgent, (S.sess && (S.sess.artifacts || []).length)].join('|');
  if (!force && S._wsKey === wk) return; S._wsKey = wk;
  $('wsTabs').innerHTML = wsTabs().map(([k, l, n, w]) => `<button class="tab${S.wsTab === k ? ' on' : ''}" role="tab" aria-selected="${S.wsTab === k}" data-wstab="${k}" type="button">${l}${n ? `<span class="n${w ? ' w' : ''}">${n}</span>` : ''}</button>`).join('');
  const b = $('wsBody'), s = S.sess;
  let html;
  if (!s) html = '<p class="sub">افتح محادثة عشان تشوف تفاصيلها.</p>';
  else if (S.wsTab === 'team' && (s.routing || {}).pattern !== 'teamrun') S.wsTab = 'know';
  if (s && S.wsTab === 'team') html = '<div id="teamRunBox" class="teamrun-box"><p class="sub">بيحمّل حالة الفريق…</p></div>';
  else if (s) html = S.wsTab === 'know' ? knowTab(s) : S.wsTab === 'files' ? filesTab(s) : S.wsTab === 'props' ? propsTab() + `<h3>من تقارير الـ agents</h3>${boardTab()}` : S.wsTab === 'tl' ? timelineTab() : S.wsTab === 'agents' ? agentsTab(s) : detailsTab(s);
  if (force || b.dataset.html !== html) { b.dataset.html = html; b.innerHTML = html; }
  if (s && S.wsTab === 'team') loadTeamRun();
}
// what each agent is doing, on what, with which model, how much it has done, and where its own history is
function agentsTab(s) {
  const m = boardModel(S.events), tasks = s.tasks || [], usage = (s.outcome || {}).usage || {};
  const who = [...new Set([...participants(), ...tasks.map((t) => t.agent)])].filter((a) => LABEL[a]);
  if (!who.length) return '<p class="sub">لسه محدش اتنده.</p>';
  const nat = (S.native && S.native.agents) || {};
  return who.map((a) => {
    const [, word, t0] = agentState(a);
    const ts = tasks.filter((t) => t.agent === a);
    const time = ts.reduce((n, t) => n + (t.ended && t.started ? t.ended - t.started : 0), 0);
    const last = ts[ts.length - 1] || {};
    const failed = [...ts].reverse().find((t) => ['failed', 'blocked', 'timeout'].includes(t.status));
    const am = agentModel(a), n = m.now[a], l = m.latest[a], u = usage[a] || {};
    const lim = (S.limits || {})[a];
    const th = nat[a] || [];
    return `<section class="acard2${S.focusAgent === a ? ' on' : ''}" id="ag-${a}"><header>${av(a)}<b>${LABEL[a]}</b><span class="badge${t0 ? ' run' : ''}">${esc(word)}${t0 ? ' ' + since(t0, 'short') : ''}</span></header>
      ${n && n.state !== 'done' ? `<div class="now" dir="auto"><b>شغال على${n.role ? ` (${esc(n.role)})` : ''}:</b> ${esc(n.what || n.step || 'مهمة')}${n.state === 'tool' && n.tool ? ` · بيستخدم <span dir="ltr">${esc(n.tool)}</span>` : ''}</div>` : ''}
      <dl><dt>الموديل الجاي</dt><dd dir="ltr">${esc(mtagText(am.model, am.effort) || 'الافتراضي')}</dd>
        ${last.model ? `<dt>آخر مكالمة اشتغلت على</dt><dd><span dir="ltr">${esc(last.model)}</span>${(() => { const asked = askedModel(last.id); return asked && !sameModel(asked, last.model) ? ` <span class="badge warn">${esc(`إنت اخترت ${asked}`)}</span>` : ''; })()}</dd>` : ''}
        ${a === 'codex' && ts.some((t) => t.status === 'queued') ? '<dt>الطابور</dt><dd>مستني دوره: Codex بيشتغل مكالمة واحدة في المرة على البرنامج كله، والمكالمة دي بتبدأ أول ما اللي قبلها تخلص.</dd>' : ''}
        <dt>المكالمات</dt><dd><bdi>${esc(nAr(ts.length, 'مكالمة واحدة', 'مكالمتين', 'مكالمات', 'مكالمة'))}</bdi> · <bdi>${esc(dur(time) || '0 ث')}</bdi>${u.tokens ? ` · <bdi dir="ltr">${u.tokens.toLocaleString('en')} tokens</bdi>` : ''}</dd>
        ${l ? `<dt>آخر تقرير</dt><dd dir="auto">${esc(STATUS_AR[l.status] || l.status || '')}${l.summary ? ': ' + esc(String(l.summary).slice(0, 160)) : ''}</dd>` : ''}
        ${failed ? `<dt>آخر عطل</dt><dd dir="auto">${esc(TASK_WORD[failed.status] || failed.status)}${failed.outcome && failed.outcome.error ? ': ' + esc(String(failed.outcome.error).slice(0, 160)) : ''}</dd>` : ''}
        ${lim ? `<dt>الحد</dt><dd>خلص لحد ${esc(dayClock(lim.until))}</dd>` : ''}
        <dt>تاريخه</dt><dd>${S.native ? (th.length ? `${esc(nAr(th.length, 'محادثة واحدة', 'محادثتين', 'محادثات', 'محادثة'))} في تاريخ ${LABEL[a]} نفسه` : 'مفيش محادثة مسجّلة') : 'بيحمّل…'}</dd></dl>
      <div class="a"><button class="btn small" type="button" data-target="${a}">ابعت لـ ${LABEL[a]} بس</button><button class="btn small" type="button" data-side="${a}" title="كلام بينك وبينه بس: مش بيظهر لباقي الـ agents ومش بيغيّر المحادثة">دردشة جانبية</button>
        ${th.length && th[0].saved_natively ? `<button class="btn small" type="button" data-open-native="${a}|${esc(th[0].native_id)}|open">افتحها في ${LABEL[a]}</button>` : ''}
        <button class="btn small" type="button" data-wstab="details">كل التفاصيل</button></div></section>`;
  }).join('') + '<p class="sub">الحالة من سجل المكالمات؛ "آخر تقرير" هو كلام الـ agent نفسه، مش متراجع. الأرقام زي ما كل agent قال.</p>';
}
function filesTab(s) {
  if (!S.reviews || S.reviews.sid !== s.id || S.reviews.seq !== S.lastSeq) loadReviews();
  const arts = (s.artifacts || []).slice().sort((a, b) => (b.created || 0) - (a.created || 0));
  if (!arts.length) return '<p class="sub">لسه مفيش ملفات في المحادثة دي.</p>';
  const byName = new Map();
  for (const a of arts) { const k = a.name.toLowerCase(); if (!byName.has(k)) byName.set(k, []); byName.get(k).push(a); }
  const one = (a, latest) => `<div class="art"><div class="t"><span class="nm" dir="ltr">${esc(a.name)}</span><span class="ty">${esc(ext(a.name))}</span></div>
      ${latest ? reviewBlock(a.name) + editCheckHtml(a) : ''}<div class="d"><span>${esc(LABEL[a.owner] || a.owner || '')} · v${esc(a.version)} · ${esc(when(a.created))}</span>${a.pii ? '<span class="badge warn">فيه بيانات شخصية</span>' : ''}${latest && proposals().some((p) => p.artifact_id === a.id && p.status === 'approved') ? '<span class="badge ok">✓ اعتمدتها</span>' : ''}</div>
      <div class="a">${VIEWABLE_RX.test(a.name) ? `<button type="button" data-view="${esc(a.id)}">اعرضه هنا</button>` : `<button type="button" data-preview="${esc(a.id)}">معاينة</button>`}<a href="${withToken(`/api/artifacts/${a.id}/download`)}" download>تنزيل</a>${latest && prevOf(a) ? `<button type="button" data-diff="${esc(a.id)}|${esc(prevOf(a).id)}">قارنه بالنسخة اللي قبله</button>` : ''}${latest && TEDIT_RX.test(a.name) ? `<button type="button" data-tedit="${esc(a.id)}">غيّر جزء بس</button>` : ''}</div></div>`;
  return `<div class="wsnote">كل ملف بآخر نسخة؛ النسخ الأقدم تحته.</div>${[...byName.values()].map((list) => one(list[0], true)
    + (list.length > 1 ? `<details class="more older"><summary>${esc(nAr(list.length - 1, 'نسخة أقدم', 'نسختين أقدم', 'نسخ أقدم', 'نسخة أقدم'))}</summary>${list.slice(1).map((a) => one(a, false)).join('')}</details>` : '')).join('')}
    <p><button class="tbtn" data-openfolder="${esc(arts[0].id)}" type="button">افتح فولدر الملفات</button></p>`;
}
const PERR = { hash_mismatch: 'الملف اتغيّر بعد ما اتقترح، فمحتاج اقتراح جديد على النسخة الجديدة.', stale_view: 'الشاشة كانت بتعرض نسخة تانية من الملف؛ حدّث الصفحة.',
  already_resolved: 'الاقتراح ده اتحسم قبل كده.', bad_source: 'الرسالة دي مش من المحادثة دي.', bad_artifact: 'الملف ده مش من المحادثة دي.', bad_title: 'الاقتراح محتاج عنوان.',
  not_from_tarek: 'الضغطة دي ماجتش من شاشة إنت فاتحها بنفسك، فاتّرفضت. افتح Agent Studio عادي واضغط من هناك.',
  no_project: 'حط المحادثة دي تحت مشروع الأول.', sensitive: 'المحادثة الحساسة مبتتحفظش كمرجع ولا في الذاكرة.', arena_run: 'مقارنة الساحة متغيّرش قرارات معتمدة.' };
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
      ${p.status === 'approved' && !S.sess.sensitive && !(S.sess.settings || {}).arena ? `<div class="a">${remembered(p.id) ? '<span class="badge ok">✓ اتحفظ في الذاكرة المشتركة</span>' : `<button class="btn small" type="button" data-remember="${esc(p.id)}" title="يتكتب في .ai-context عشان كل الـ agents يعرفوه في أي محادثة جاية">احفظه في الذاكرة المشتركة</button>`}${referenced(p.id) ? `<span class="badge ok">✓ بقى مرجع لمشروع «${esc(referenced(p.id))}»</span>` : `<button class="btn small" type="button" data-proref="${esc(p.id)}" title="يتضاف لمراجع المشروع، فكل محادثة جاية في نفس المشروع تبدأ منه">خليه مرجع للمشروع</button>`}</div>` : ''}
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
  const add = (e, cls, title, text) => out.push(`<div class="ev ${cls}"><button type="button"${e.seq ? ` data-jump="${e.seq}"` : ''}><div class="tm">${esc(when(e.ts))}${when(e.ts) !== clock(e.ts) ? ' ' + esc(clock(e.ts)) : ''}</div><b>${esc(title)}</b>${text ? `<p dir="auto">${esc(text)}</p>` : ''}</button></div>`);
  for (const e of S.events) {
    const m = e.meta || {};
    if (e.type === 'session.created') add({ ts: e.ts }, 'you', 'بدأت المحادثة', (S.sess.original_brief || {}).request || '');
    else if (e.type === 'user.message') add(e, 'you', e.msg_type === 'note' ? 'كتبت ملحوظة' : e.msg_type === 'steer' ? 'وجّهت التكليف' : 'كتبت', (e.body || {}).text || '');
    else if (e.type === 'final.result') add({ ts: e.ts }, 'ok', 'الإجابة النهائية جاهزة', '');
    else if (e.type === 'artifact.created') add({ ts: e.ts }, '', `${LABEL[m.owner] || m.owner || ''} كتب ملف`, `${m.name || ''} v${m.version || ''}`);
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
  if (S.wsTab === 'details' || S.wsTab === 'agents') renderWs(true);
  if (S.focusAgent && S.wsTab === 'details') { const el = $('hist-' + S.focusAgent); if (el) el.scrollIntoView({ block: 'start' }); }
}

// ---------------------------------------------------------------- 09-Nov: what the team knows, reviews, recovery, branches
// Tarek: "Provide a simple view answering: What does the team currently know about this task?" The state comes from the
// service (studio/taskstate.py); only Tarek's own marks change an item.
S.know = null; S.reviews = null; S.branches = null; S.modesOpen = false;
const ISTAT = { active: 'سارية', superseded: 'اتلغت بتعليمات أحدث', withdrawn: 'اتسحبت' };
const RSTAT = { passed: ['عدّى', 'ok'], partial: ['جزئي', 'warn'], failed: ['ماعدّاش', 'bad'], not_checked: ['ماتراجعش', 'mute'] };
async function loadKnow(force) {
  if (!S.sid) return;
  const sid = S.sid, seq = S.lastSeq;
  if (!force && S.know && S.know.sid === sid && S.know.seq === seq) return;
  try { const d = await api(`/api/sessions/${sid}/state`); if (S.sid === sid) { S.know = { sid, seq, d }; renderWs(true); } } catch (_) {}
}
async function loadReviews(force) {
  if (!S.sid) return;
  const sid = S.sid, seq = S.lastSeq;
  if (!force && S.reviews && S.reviews.sid === sid && S.reviews.seq === seq) return;
  try { const d = await api(`/api/sessions/${sid}/reviews`); if (S.sid === sid) { S.reviews = { sid, seq, d }; renderWs(true); } } catch (_) {}
}
async function loadBranches() {
  if (!S.sid) return;
  const sid = S.sid;
  try { const d = await api(`/api/sessions/${sid}/branches`); if (S.sid === sid) { S.branches = { sid, d }; renderWs(true); } } catch (_) {}
}
const KNOW_BASE = {};
function knowBase(sid, rev) {
  if (!(sid in KNOW_BASE)) KNOW_BASE[sid] = Number(pref('knowSeen.' + sid) || 0);
  pref('knowSeen.' + sid, String(rev || 0));
  return KNOW_BASE[sid];
}
function knowTab(s) {
  if (!S.know || S.know.sid !== s.id) { loadKnow(); return '<p class="sub">بجيب اللي الفريق عارفه…</p>'; }
  if (S.know.seq !== S.lastSeq) loadKnow();
  const d = S.know.d, sm = d.summary || {};
  if (!d.content_available) return '<p class="sub">المحادثة دي حساسة ومحتواها راح لما البرنامج اتقفل، فمفيش حاجة تتعرض هنا.</p>';
  const o = d.objective || {};
  const ins = d.instructions || [];
  const live = ins.filter((i) => i.status === 'active'), gone = ins.filter((i) => i.status !== 'active');
  const base = knowBase(s.id, d.revision), isNew = (seq) => !!base && Number(seq) > base;
  const item = (i) => {
    const tag = i.inherited ? 'من المسار الأساسي' : i.correction ? 'تصحيح' : i.standing ? 'ثابتة' : i.kind === 'note' ? 'ملحوظة' : 'تعليمات';
    const acts = i.inherited ? '' : i.status === 'active'
      ? `<button class="lnk" type="button" data-know="${i.seq}|withdraw">اسحبها</button><button class="lnk" type="button" data-know="${i.seq}|standing">${i.standing ? 'شيلها من الثابتة' : 'خليها ثابتة'}</button><button class="lnk" type="button" data-know="${i.seq}|edit">عدّل صياغتها</button>`
      : `<button class="lnk" type="button" data-know="${i.seq}|restore">رجّعها</button>`;
    return `<li class="kn ${esc(i.status)}${isNew(i.seq) ? ' new' : ''}">${isNew(i.seq) ? '<span class="badge ok">جديد</span>' : ''}<span class="badge ${i.correction ? 'warn' : 'mute'}">${esc(tag)}</span>${i.hint ? '<span class="badge mute" title="الصياغة شكلها تصحيح؛ البرنامج ما بيلغيش حاجة لوحده">ممكن تكون تصحيح</span>' : ''}
      <span class="x" dir="auto">${esc(i.text)}</span><span class="sub">#${esc(i.seq)}${i.status !== 'active' ? ' · ' + esc(ISTAT[i.status] || i.status) : ''}${(i.history || []).length ? ` · اتعدلت ${i.history.length} مرة` : ''}</span><span class="a">${acts}</span></li>`;
  };
  const dec = d.decisions || {}, p = d.progress || {};
  // 10-Nov: last update, and what is new since Tarek last opened this panel (this computer only)
  const upd = (S.events.find((e) => e.seq === d.revision) || S.events[S.events.length - 1] || {}).ts;
  const req = String(o.request || '').split('\n\n### Earlier in this conversation')[0];
  const longReq = req.split('\n').length > 5 || req.length > 420;
  const nNew = live.filter((i) => isNew(i.seq)).length;
  return `<div class="wsnote">ده اللي كل agent بيستلمه عن المهمة دي${upd ? ` · آخر تحديث ${esc(clock(upd))}` : ''}${nNew ? ` · <b>${esc(nAr(nNew, 'حاجة جديدة', 'حاجتين جداد', 'حاجات جديدة', 'حاجة جديدة'))} من آخر مرة فتحتها</b>` : ''}. الأحدث من كلامك بيغلب لو فيه تعارض، ومفيش حاجة بتتلغي غير بإيدك.</div>
    <h3>المطلوب</h3><div class="kreq${longReq && !S.knowFull ? ' clamp' : ''}" dir="auto">${richCached('know:' + s.id, req)}</div>${longReq ? `<button class="lnk" type="button" data-act="knowfull">${S.knowFull ? 'اعرض أقل' : 'اعرض الطلب كله'}</button>` : ''}${o.acceptance ? `<p class="sub" dir="auto">معايير القبول: ${esc(o.acceptance)}</p>` : ''}
    ${o.branch_of ? `<p class="sub">ده بديل متفرّع من محادثة تانية عند الرسالة #${esc(o.branch_of.at_seq)}؛ المسار الأساسي مابيتغيرش.</p>` : ''}
    <h3>فين وصلنا</h3><p>${esc(nAr(p.calls_done || 0, 'مكالمة خلصت', 'مكالمتين خلصوا', 'مكالمات خلصت', 'مكالمة خلصت'))} من ${esc(p.calls_total || 0)}${(p.open_failures || []).length ? ` · ${esc(nAr(p.open_failures.length, 'خطوة لسه ماخلصتش', 'خطوتين لسه ماخلصوش', 'خطوات لسه ماخلصتش', 'خطوة لسه ماخلصتش'))}` : ''}</p>
    ${(p.remaining || []).length ? `<ul class="klist">${p.remaining.map((r) => `<li><span class="x" dir="auto">${esc(r.text)}</span><span class="sub">باقي</span></li>`).join('')}</ul>` : ''}
    ${p.next_step ? `<p dir="auto"><b>الخطوة الجاية:</b> ${esc(p.next_step.text)}</p>` : ''}
    <h3>تعليماتك وتصحيحاتك <span class="sub">${esc(nAr(sm.instructions || 0, 'سارية', 'ساريتين', 'سارية', 'سارية'))}</span></h3>
    ${live.length ? `<ul class="klist">${live.map(item).join('')}</ul>` : '<p class="sub">مفيش تعليمات بعد الطلب الأصلي.</p>'}
    ${gone.length ? `<details class="more"><summary>مابقتش سارية (${gone.length})</summary><ul class="klist">${gone.map(item).join('')}</ul></details>` : ''}
    <h3>قرارات اعتمدتها</h3>${(dec.approved || []).length ? `<ul class="klist">${dec.approved.map((x) => `<li><span class="x" dir="auto">${esc(x.title)}</span>${x.version ? `<span class="sub">نسخة ${esc(x.version)}</span>` : ''}</li>`).join('')}</ul>` : '<p class="sub">لسه مفيش.</p>'}
    ${(dec.rejected || []).length ? `<h3>بدائل رفضتها</h3><ul class="klist">${dec.rejected.map((x) => `<li><span class="x" dir="auto">${esc(x.title)}</span>${x.reason ? `<span class="sub" dir="auto">السبب: ${esc(x.reason)}</span>` : ''}</li>`).join('')}</ul>` : ''}
    ${(d.disagreements || []).length ? `<h3>خلافات لسه مفتوحة</h3><ul class="klist">${d.disagreements.map((x) => `<li><span class="x" dir="auto">${esc(x.text)}</span><span class="sub">${esc(LABEL[x.agent] || x.agent)}</span></li>`).join('')}</ul>` : ''}
    ${(d.questions || []).length || (d.assumptions || []).length ? `<h3>افتراضات وأسئلة من الـ agents <span class="sub">(مش مؤكدة منك)</span></h3><ul class="klist">${(d.assumptions || []).map((a) => `<li><span class="x" dir="auto">${esc(a.text)}</span><span class="sub">افتراض · ${esc(LABEL[a.agent] || a.agent)}</span></li>`).join('')}${(d.questions || []).map((q) => `<li><span class="x" dir="auto">${esc(q.text)}</span><span class="sub">سؤال · ${esc(LABEL[q.agent] || q.agent)}</span></li>`).join('')}</ul>` : ''}
    ${(d.references || []).length ? `<h3>المراجع</h3><ul class="klist">${d.references.map((r) => `<li><span class="x" dir="auto">${esc(r.name || r.title)}</span><span class="sub">${esc(r.kind || '')}${r.version ? ' · ' + esc(r.version) : ''}</span></li>`).join('')}</ul>` : ''}
    ${(d.deliverables || []).length ? `<h3>الملفات الحالية</h3><ul class="klist">${d.deliverables.map((f) => `<li><span class="x" dir="ltr">${esc(f.name)} v${esc(f.version)}</span><span class="sub">${esc(LABEL[f.owner] || f.owner)} · ${esc(f.verification || '')}</span></li>`).join('')}</ul>` : ''}`;
}
async function editKnow(spec) {
  const [seq, action] = spec.split('|');
  const body = { seq: Number(seq), action };
  if (action === 'edit') {
    const cur = ((S.know && S.know.d.instructions) || []).find((i) => String(i.seq) === seq);
    modal('عدّل صياغة التعليمات', `<label class="sr" for="knowText">الصياغة الجديدة</label><textarea id="knowText" rows="4" dir="auto">${esc((cur || {}).text || '')}</textarea><p class="sub">الصياغة القديمة بتفضل في تاريخ التعليمات.</p>`,
      `<button class="btn primary" type="button" data-knowsave="${esc(seq)}">احفظ</button><button class="btn" type="button" data-act="closemodal">إلغاء</button>`);
    return;
  }
  if (action === 'standing') { const cur = ((S.know && S.know.d.instructions) || []).find((i) => String(i.seq) === seq); body.value = !(cur && cur.standing); }
  try { await post(`/api/sessions/${S.sid}/state/items`, body); await loadKnow(true); toast('اتسجّل، وهيوصل للـ agents من المكالمة الجاية'); } catch (e) { toast(e.message, true); }
}
function reviewBlock(name) {
  const f = S.reviews && S.reviews.sid === S.sid ? (S.reviews.d.files || []).find((x) => x.name === name) : null;
  if (!f) return '';
  const st = RSTAT[f.status] || RSTAT.not_checked;
  const rows = (f.reviews || []).map((r) => `<li><span class="badge ${RSTAT[r.status][1]}">${esc(RSTAT[r.status][0])}</span><span class="x" dir="auto">${esc(r.criterion)}</span><span class="sub" dir="auto">${esc(r.reviewer.startsWith('check:') ? 'فحص تلقائي' : (LABEL[r.reviewer] || r.reviewer))}${r.evidence ? ' · ' + esc(r.evidence) : ''}</span></li>`).join('');
  const stale = (f.stale || []).filter((r) => !r.reviewer.startsWith('check:'));
  return `<div class="rv"><span class="badge ${st[1]}">المراجعة: ${esc(st[0])}</span><span class="sub">على النسخة v${esc(f.version)} بالظبط${f.agent_reviewed ? '' : ' · ماراجعهاش agent'}</span>
    ${rows ? `<details class="more"><summary>اتراجع إيه ومين راجعه</summary><ul class="klist">${rows}</ul></details>` : ''}
    ${stale.length ? `<p class="sub">فيه ${esc(stale.length)} مراجعة على نسخة أقدم: الملف اتغيّر بعدها.</p>` : ''}
    ${name === 'final_result.md' && !f.agent_reviewed ? '<button class="tbtn" type="button" data-act="recheck">خلّي agent يراجع النسخة دي</button>' : ''}
    ${f.house_fix ? `<button class="tbtn" type="button" data-housefix="${esc(name)}" title="بيبعت للـ agent اللي عمل الملف قائمة المخالفات بالظبط عشان يصلّحها في نسخة جديدة">اطلب التصحيح من ${esc(LABEL[f.owner] || 'الفريق')}</button>` : ''}</div>`;
}
function branchesHtml(s) {
  if (!S.branches || S.branches.sid !== s.id) { loadBranches(); return ''; }
  const bs = S.branches.d.branches || [];
  const list = bs.length > 1 ? `<ul class="klist">${bs.map((b) => `<li><span class="x" dir="auto">${b.main ? '<b>المسار الأساسي</b> · ' : ''}${esc(b.label || '')} ${esc(cleanTitle(b.title))}</span><span class="sub">${esc(statusWord(b)[0])}</span><span class="a">${b.id !== s.id ? `<button class="lnk" type="button" data-sid="${esc(b.id)}">افتح</button>` : '<span class="sub">إنت هنا</span>'}${!b.main && s.id === S.branches.d.main ? `<button class="lnk" type="button" data-adopt="${esc(b.id)}">خد منه</button>` : ''}</span></li>`).join('')}</ul>
    <button class="tbtn" type="button" data-act="cmpbranches">قارن البدائل بنفس المعايير</button>` : '<p class="sub">مفيش بدائل لسه. من أي فصل دوس «استكشف بديل من هنا».</p>';
  return `<div class="set"><h3>البدائل (فروع)</h3>${list}</div>`;
}
function branchDialog(seq) {
  modal('استكشف بديل من هنا', `<p class="sub">بيبدأ محادثة جديدة من النقطة دي بنفس التعليمات والقرارات والملفات لحد هنا. المسار الأساسي مابيتغيرش.</p>
    <label class="fld">اسم البديل<input id="brLabel" type="text" dir="auto" maxlength="60" placeholder="مثلا: هيكل حسب الدولة"></label>
    <label class="fld">البديل ده يستكشف إيه؟<textarea id="brReq" rows="4" dir="auto" placeholder="اكتب الفكرة اللي عايز تجرّبها في البديل ده"></textarea></label>`,
  `<button class="btn primary" type="button" data-brstart="${esc(seq)}">ابدأ البديل</button><button class="btn" type="button" data-act="closemodal">إلغاء</button>`);
}
async function startBranch(seq) {
  const label = ($('brLabel') || {}).value || '', request = ($('brReq') || {}).value || '';
  if (!request.trim()) { toast('اكتب البديل يستكشف إيه', true); return; }
  try { const r = await post(`/api/sessions/${S.sid}/branch`, { seq: Number(seq) || 0, label, request }); closeModal(); S.branches = null; openSession(r.id); } catch (e) { toast(e.message, true); }
}
function compareDialog() {
  const bs = ((S.branches && S.branches.d.branches) || []);
  modal('قارن البدائل', `<p class="sub">agent هيقارن النتايج النهائية بنفس المعايير، بالدليل من كل نسخة. المقارنة دي مش حكم نهائي.</p>
    ${bs.map((b) => `<label class="chk"><input type="checkbox" data-cmpid="${esc(b.id)}" checked> ${b.main ? 'المسار الأساسي' : esc(b.label || b.title)}</label>`).join('')}
    <label>المعايير (كل معيار في سطر)<textarea id="cmpCrit" rows="4" dir="auto" placeholder="التكلفة&#10;سرعة القرار&#10;المسؤوليات"></textarea></label>`,
  '<button class="btn primary" type="button" data-act="cmpgo">قارن</button><button class="btn" type="button" data-act="closemodal">إلغاء</button>');
}
async function compareGo() {
  const ids = [...document.querySelectorAll('[data-cmpid]')].filter((x) => x.checked).map((x) => x.dataset.cmpid);
  const criteria = (($('cmpCrit') || {}).value || '').split('\n').map((x) => x.trim()).filter(Boolean);
  try { const r = await post(`/api/sessions/${S.sid}/branches/compare`, { ids, criteria }); closeModal(); openSession(r.id); } catch (e) { toast(e.message, true); }
}
function adoptFrom(bid) {
  modal('خد من البديل ده', `<p class="sub">ده بيعمل اقتراح في المسار الأساسي بمصدره. مفيش حاجة بتتغير غير لما تعتمده.</p>
    <label>تاخد إيه؟ (سيبها فاضية للبديل كله)<textarea id="adoptParts" rows="3" dir="auto"></textarea></label>`,
  `<button class="btn primary" type="button" data-adoptgo="${esc(bid)}">اعمل الاقتراح</button><button class="btn" type="button" data-act="closemodal">إلغاء</button>`);
}
async function adoptGo(bid) {
  try { await post(`/api/sessions/${S.sid}/adopt`, { from: bid, parts: ($('adoptParts') || {}).value || '' }); closeModal(); toast('اتعمل اقتراح؛ تلاقيه في القرارات'); scheduleRefresh(); } catch (e) { toast(e.message, true); }
}
const CONT = { resume: 'بيكمّل محادثته', new: 'جلسة جديدة', none: 'من غير تاريخ عند الـ agent' };
function continuityOf(taskId) {
  const e = S.events.find((x) => x.type === 'native.continuity' && x.task_id === taskId);
  return e ? e.meta : null;
}
function memberOf(taskId) {
  const e = S.events.find((x) => x.type === 'assignment.dispatched' && x.task_id === taskId);
  return e && e.meta && e.meta.member_name ? e.meta : null;
}
const DEC_WORD = { confirm: 'محتاجة موافقتك قبل ما تبدأ', proposal: 'اقتراح مستني قرارك', agent_needs_decision: 'agent وقف عند حاجة محتاج قرارك فيها' };
function opText(o) { const ra = o.role ? roleAr(o.role) : ''; return [ra ? `${LABEL[o.agent] || o.agent || ''} (${ra})` : (o.agent ? LABEL[o.agent] || o.agent : ''), o.why, o.next ? 'الخطوة: ' + o.next : ''].filter(Boolean).join(' · '); }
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
    <h3>السجل</h3><p><a href="${withToken(`/api/sessions/${s.id}/export?format=md`)}" download>نزّل المحادثة كلها (Markdown)</a> · <a href="${withToken(`/api/sessions/${s.id}/export?format=json`)}" download>كل الأحداث (JSON)</a> <span class="sub">${esc(nAr(S.events.length, 'حدث واحد', 'حدثين', 'أحداث', 'حدث'))}</span></p>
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
      <button class="tbtn stop" data-act="delete" type="button">امسح المحادثة</button></p>${branchesHtml(s)}`;
}
const CMD_LABEL = { open: 'كمّلها في terminal', copy: 'افتح نسخة (الأصل مش هيتغير)', desktop: 'افتحها في Claude Desktop', list: 'شوفها في قايمة المحادثات' };
function historyHtml() {
  const n = S.native;
  if (!n) return '<p class="sub">بيحمّل…</p>';
  const order = S.focusAgent ? [S.focusAgent, ...AGENTS.filter((a) => a !== S.focusAgent)] : AGENTS;
  const cards = order.filter((a) => n.agents[a]).map((a) => {
    const th = n.agents[a];
    return `<section class="hist" id="hist-${a}"><div class="hist-h">${av(a)}<b>${LABEL[a]}</b><span class="sub">${esc(nAr(th.length, 'محادثة واحدة', 'محادثتين', 'محادثات', 'محادثة'))}</span></div>
      ${th.map((t) => `<div class="thread"><div><span class="badge ${t.saved_natively ? 'ok' : 'warn'}">${t.saved_natively ? 'محفوظة في تاريخ ' + LABEL[a] : 'مش موجودة'}</span> <span class="sub">${esc(t.kind)} · ${esc(nAr(t.calls, 'مكالمة واحدة', 'مكالمتين', 'مكالمات', 'مكالمة'))} · آخر استخدام ${esc(when(t.last_used))}</span></div>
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
  const body = { request: text, ...sendMode(o), attachments: S.newAtts, settings, acceptance: o.acceptance || '',
    sensitive: !!o.sensitive, sensitive_authorization: o.sensitive ? o.sensAuth : '', native_history_authorization: o.sensitive ? o.nativeAuth : '', unenforced_ack: true,
    spoken: !!S.spokenNext, project: o.project || '', native: nativeFor(text) || undefined };
  S.spokenNext = false;
  const btn = document.querySelector('[data-act=start]'); if (btn) btn.disabled = true;
  try {
    const r = await post('/api/sessions', body);
    if (o.project) { try { await api(`/api/sessions/${r.id}`, { method: 'PATCH', body: JSON.stringify({ project: o.project }) }); } catch (_) {} }
    clearTimeout(dT); if ($('box')) $('box').value = ''; S.draft = ''; pref('draft.new', null); S.newAtts = []; S.routeText = ''; S.newPop = false; SL.chosen = null;
    await loadSessions();
    openSession(r.id, true, true);
  } catch (e) {
    toast(e.message, true); if (btn) btn.disabled = false;
  }
}
async function sendMessage() {
  const text = $('box').value.trim();
  if (!text && !S.msgAtts.length) return;
  if (S.hold && !nativeFor(text)) {   // a picked "/" command runs now, even while the others wait
    if (!text) { toast('الملفات بتطلع مع رسالة حقيقية: دوس «ردّوا دلوقتي» عشان تبعتها.', true); return; }
    try {
      await post(`/api/sessions/${S.sid}/messages`, { text, kind: 'note', target: 'all', spoken: !!S.spokenNext });
      clearBox(); S.spokenNext = false; S.lastNote = text; S.nearBottom = true;
      renderComposer(); scheduleRefresh(); setTimeout(scrollBottom, 60);
    } catch (e) { toast(e.message, true); }
    return;
  }
  try {
    const nat = nativeFor(text);
    await post(`/api/sessions/${S.sid}/messages`, { text, target: nat ? 'all' : S.target, kind: /[?؟]\s*$/.test(text) ? 'question' : 'message', attachments: S.msgAtts, spoken: !!S.spokenNext, reply_to: S.replyTo || null, native: nativeFor(text) || undefined });
    if (nat) { toast(`«${SL.chosen.title}» اتبعتت لـ ${LABEL[SL.chosen.agent]} تشتغل بأداته الأصلية`); SL.chosen = null; }
    S.spokenNext = false; S.replyTo = null;
    if (S.target !== 'all') { toast(`اتبعتت لـ ${LABEL[S.target] || S.target} بس. الرسالة الجاية هتروح للكل.`); S.target = 'all'; }
    clearBox(); S.msgAtts = []; S.nearBottom = true;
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
async function uploadFiles(files, refocus = false) {
  for (const f of files) {
    const fd = new FormData(); fd.append('file', f, f.name);
    try { const r = await api('/api/uploads', { method: 'POST', body: fd }); (S.sid ? S.msgAtts : S.newAtts).push(r); } catch (e) { toast(e.message, true); }
  }
  if (S.sid) renderComposer(); else { renderNewBox(); previewRoute(); }
  const b = refocus && $('box'); if (b) { b.focus(); b.selectionStart = b.selectionEnd = b.value.length; }
}
function pickFiles() {
  const inp = document.createElement('input'); inp.type = 'file'; inp.multiple = true;
  inp.onchange = () => uploadFiles([...inp.files]);
  inp.click();
}
// 09-Nov (Tarek: "لصق الصور من خلال ctrl v لا يعمل"): a picture pasted into the message box becomes an attachment.
// Only when the clipboard holds no text: cells copied from Excel or Word carry a picture of themselves too, and there
// the text is what Tarek means to paste.
let pasteN = 0;
function pastedPictures(cd) {
  if (!cd || (cd.getData('text/plain') || '').trim()) return [];
  const d = new Date(), two = (n) => String(n).padStart(2, '0');
  const stamp = `${d.getFullYear()}${two(d.getMonth() + 1)}${two(d.getDate())}-${two(d.getHours())}${two(d.getMinutes())}${two(d.getSeconds())}`;
  return [...(cd.items || [])].filter((it) => it.kind === 'file' && /^image\//.test(it.type)).map((it) => {
    const f = it.getAsFile(); if (!f) return null;
    const ext = (it.type.split('/')[1] || 'png').replace('jpeg', 'jpg').replace(/[^a-z0-9]/g, '') || 'png';
    return new File([f], `pasted-${stamp}-${++pasteN}.${ext}`, { type: it.type });   // local time; the number keeps names apart
  }).filter(Boolean);
}
document.addEventListener('paste', (ev) => {
  if (!ev.target || ev.target.id !== 'box') return;
  const pics = pastedPictures(ev.clipboardData);
  if (!pics.length) return;
  ev.preventDefault(); keepDraft();
  toast(pics.length === 1 ? 'بنرفع الصورة…' : 'بنرفع الصور…');
  uploadFiles(pics, true);
});
async function sendSteer() {
  const text = $('box').value.trim();
  if (!text) { toast('اكتب الاتجاه الجديد الأول، وبعدين دوس «وجّه».', true); return; }
  try {
    await post(`/api/sessions/${S.sid}/steer`, { text, target: S.target === 'coordinator' ? 'all' : S.target });
    clearBox(); S.nearBottom = true; renderComposer(); scheduleRefresh(); setTimeout(scrollBottom, 60);
  } catch (e) { toast(e.message, true); }
}
async function control(action) { try { await post(`/api/sessions/${S.sid}/control`, { action }); scheduleRefresh(); } catch (e) { toast(e.message, true); } }
function modal(title, body, foot = '') { document.querySelector('.modal').classList.remove('wide'); $('modalTitle').textContent = title; $('modalBody').innerHTML = body; $('modalFoot').innerHTML = foot; $('modalBg').classList.add('open'); }
function closeModal() { $('modalBg').classList.remove('open'); }
const TEXT_PREVIEW = /\.(md|txt|csv|json|py|log)$/i;
async function openPath(path) {
  try { await post('/api/open-path', { path }); }
  catch (e) { toast(/outside/.test(e.message) ? 'الملف ده برّه الفولدرات اللي البرنامج مسموحله يفتحها.' : /missing|404/.test(e.message) ? 'الملف ده مش موجود.' : e.message, true); }
}
async function openArtifact(id) { try { await post(`/api/artifacts/${id}/open`); } catch (e) { toast(e.message, true); } }
// 12-Nov (Tarek: "ما اكتبه يتعمله rewrite as a prompt engineering ... ابدا بالاتنين"): optional, shown before it is used
async function improveRequest() {
  const b = $('box'), text = ((b && b.value) || '').trim(), btn = $('btnImprove');
  if (text.length < 10) { toast('اكتب الطلب الأول، وبعدين حسّنه', true); return; }
  const lab = btn && btn.querySelector('span'), idle = lab ? lab.textContent : '';   // home: «حسّن الطلب»; in a conversation: «حسّن»
  if (btn) { btn.disabled = true; btn.classList.add('busy'); if (lab) lab.textContent = 'بيحسّن...'; }
  try {
    const r = await post('/api/improve', { text });
    S.improveOrig = text;
    modal('الطلب بعد التحسين', `<p class="sub">${r.by === 'claude' ? 'حسّنه Claude لأن Codex كان مشغول.' : 'حسّنه Codex.'} راجعه وعدّل فيه براحتك. كلامك الأصلي هيتبعت معاه بالحرف.</p><label class="sr" for="impText">الطلب بعد التحسين</label><textarea id="impText" class="imp-text" dir="auto">${esc(r.text)}</textarea><details class="imp-orig"><summary>كلامك الأصلي</summary><div dir="auto">${esc(text)}</div></details>`,
      '<button class="tbtn" data-act="close-modal" type="button">إلغاء</button><button class="tbtn pri" data-act="improve-use" type="button">استخدمه</button>');
    document.querySelector('.modal').classList.add('wide');
  } catch (e) { toast(/short/.test(e.message) ? 'اكتب الطلب الأول، وبعدين حسّنه' : 'التحسين ما رجعش، جرّب تاني', true); }
  finally { if (btn) { btn.disabled = false; btn.classList.remove('busy'); if (lab) lab.textContent = idle; } }
}
function useImproved() {
  const t = (($('impText') && $('impText').value) || '').trim(), b = $('box');
  closeModal();
  if (!t || !b) return;
  b.value = `${t}\n\n---\nكلامي بالحرف:\n${S.improveOrig || ''}`;
  b.dispatchEvent(new Event('input', { bubbles: true }));
  b.focus();
}
// a long request lights the button up as a hint; it never runs by itself
document.addEventListener('input', (e) => {
  if (e.target && e.target.id === 'box' && $('btnImprove')) $('btnImprove').classList.toggle('suggest', e.target.value.trim().length > 280);
});
function openAgentFile(name, path) {
  const arts = ((S.sess && S.sess.artifacts) || []).filter((a) => a.name.toLowerCase() === String(name || '').toLowerCase());
  if (!arts.length) {
    if (path) return openPath(path);
    toast(`${name} لسه مش من ملفات المحادثة دي (شوف تبويب الملفات).`, true); return;
  }
  arts.sort((a, b) => (b.version || 0) - (a.version || 0) || (b.created || 0) - (a.created || 0));
  return TEXT_PREVIEW.test(arts[0].name) ? previewFile(arts[0].id) : openArtifact(arts[0].id);
}
async function previewFile(id) {
  try {
    const r = await api(`/api/artifacts/${id}/preview`);
    const name = (((S.sess && S.sess.artifacts) || []).find((a) => a.id === id) || {}).name || '';
    modal(name || 'معاينة', r.kind === 'text' ? (/\.md$/i.test(name) ? rich(r.text) : plain(r.text)) : `<p class="sub">مفيش معاينة للنوع ده؛ نزّله أو افتح الفولدر.</p>`,
      `<button class="tbtn" type="button" data-art-open="${esc(id)}">افتح</button><button class="tbtn" type="button" data-art-folder="${esc(id)}">افتح الفولدر</button><a class="tbtn" href="${withToken(`/api/artifacts/${id}/download`)}" download>تنزيل</a>`);
  } catch (e) { toast(e.message, true); }
}
// ---------------------------------------------------------------- settings page (08-Nov redesign: a page, not a modal)
// One draft of every setting; controls write into it; a save bar appears only when something changed.
const SET_SECTIONS = [['agents', 'الـ agents'], ['roles', 'مين بيعمل إيه'], ['speed', 'السرعة'], ['access', 'الصلاحيات والأمان'], ['voice', 'الصوت'],
  ['projects', 'المشاريع والقوالب'], ['limits', 'حدود المحادثات'], ['advanced', 'إعدادات متقدمة'], ['schedules', 'المهام المجدولة'], ['usage', 'الاستهلاك الأسبوعي'], ['eval', 'التقييم والمقارنة'], ['privacy', 'الخصوصية والنسخ الاحتياطي'],
  ['look', 'الشكل والإشعارات'], ['about', 'عن البرنامج']];
const EFFORT_AR = { '': 'الافتراضي', low: 'منخفض', medium: 'متوسط', high: 'عالي', xhigh: 'عالي جدًا', max: 'أقصى' };
async function openSettings(section) {
  if (S.view !== 'settings') S.prevView = S.view;
  setView('settings');
  const v = $('vSettings'); v.innerHTML = '<div class="set-loading sub">بيحمّل الإعدادات…</div>';
  const [st, , vs, u] = await Promise.all([api('/api/settings').catch(() => ({})), loadModels(), api('/api/voice/status').catch(() => null), api('/api/usage').catch(() => null)]);
  try { S.health = await api('/api/health'); } catch (_) {}
  const draft = JSON.parse(JSON.stringify(st));
  draft.agent_models = draft.agent_models || {}; [...AGENTS, 'deepseek'].forEach((a) => (draft.agent_models[a] = { model: '', effort: '', ...(draft.agent_models[a] || {}) }));
  draft.timeout_min = Math.round((st.timeout_s ?? 600) / 60);
  draft.voices = draft.voices || (vs && vs.chosen) || {};
  draft.voice_gemini_names = draft.voice_gemini_names || (vs && vs.gemini_names) || {};
  draft.voice_engine = draft.voice_engine || (vs && vs.engine) || 'gemini';
  draft.projects = draft.projects || []; draft.approved_roots = draft.approved_roots || [];
  draft.roles = { writer: 'claude', analyst: 'codex', designer: 'agy', reviewer: 'codex', ...(draft.roles || {}) };
  draft.allow_mcp = draft.allow_mcp || {}; AGENTS.forEach((a) => (draft.allow_mcp[a] = draft.allow_mcp[a] || []));
  draft.projects.forEach((p) => { const sc = p.scope || {}; p.scope = { folders: (sc.folders || []).join('\n'), web: sc.web == null ? '' : String(sc.web),
    mcp_all: mcpAll(sc), external: sc.external || '', decide: sc.decide || '' }; });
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
function dsHelp() {
  const d = S.ds || {};
  const st = !d.installed ? 'مش متسطب على الجهاز.' : !d.key ? 'المفتاح لسه متحفظش.' : 'متسطب والمفتاح محفوظ.';
  return `لما يكون شغال ومفتاحه محفوظ، بيشتغل بنفس صلاحيات باقي الأعضاء: صلاحيات كاملة وكل أدواته، وبيدخل المحادثات الحساسة كمان. بياناته بتروح لسيرفرات DeepSeek. ${st}`;
}
function renderSettings() {
  const v = $('vSettings'); if (!v || !S.set) return;
  const d = S.set.draft, vs = S.set.vs, hl = (S.health && S.health.agents) || {}, cat = S.models || {}, lim = S.limits || {}, ut = (S.set.usage && S.set.usage.today) || {};
  const agentCard = (a) => {
    const h = hl[a] || {}, c = cat[a] || {}, m = d.agent_models[a] || {};
    const list = c.models || [], known = !m.model || list.some((x) => x.id === m.model);
    const mo = [['', `الافتراضي (${c.own_model ? modelName(c.own_model) : c.default_model || 'بتاع الـ agent'})`], ...(known ? [] : [[m.model, modelName(m.model)]]), ...list.map((x) => [x.id, x.label])];
    const efforts = c.efforts || ['low', 'medium', 'high', 'xhigh', 'max'];
    const ds = a === 'deepseek' ? (S.ds || {}) : null;   // 10-Nov: DeepSeek's state comes from /api/deepseek
    const state = ds ? (!ds.installed ? ['bad', 'مش متسطّب'] : !ds.key ? ['bad', 'من غير مفتاح'] : !ds.enabled ? ['mute', 'مقفول'] : ['ok', 'جاهز'])
      : !S.health ? ['mute', 'بيتأكد…'] : !h.cli_found ? ['bad', 'مش متسطّب'] : lim[a] ? ['warn', 'خلص حده لحد ' + dayClock(lim[a].until)] : ['ok', 'جاهز'];
    const ver = String(h.version || '').match(/\d+(\.\d+)+/);
    return `<article class="acard"><header>${av(a)}<div><b>${LABEL[a]}</b><span class="mono" dir="ltr" title="${esc(h.version || '')}">${ver ? 'v' + ver[0] : ''}</span></div>
        <span class="pill ${state[0]}">${esc(state[1])}</span></header>
      <label class="fld">الموديل${selHtml('setModel_' + a, m.model || '', mo).replace('<select ', `<select data-set="agent_models.${a}.model" `)}</label>
      <div class="fld">الـ effort ${seg(`agent_models.${a}.effort`, m.effort || '', [['', 'الافتراضي'], ...efforts.map((e) => [e, EFFORT_AR[e] || e])], 'grid3')}</div>
      <footer><p class="hint2">${ut[a] ? `النهارده: ${esc(nAr(ut[a].calls, 'مكالمة واحدة', 'مكالمتين', 'مكالمات', 'مكالمة'))} · ${dur(ut[a].seconds)}` : 'مفيش مكالمات النهارده'}</p>${ds ? '' : `<button type="button" class="tbtn" data-check="${a}" title="بيعمل مكالمة صغيرة حقيقية">جرّب الاتصال</button>`}</footer></article>`;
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
    agents: `<p class="lead2">الموديل والـ effort هنا بيطبّقوا على كل المحادثات، إلا لو محادثة اختارت لنفسها. effort أقل = أسرع، وأعلى = بيفكر أكتر.</p><div class="agrid">${[...AGENTS, ...(S.ds && S.ds.installed ? ['deepseek'] : [])].map(agentCard).join('')}</div>`,
    speed: `${sw('voice_fast_replies', d.voice_fast_replies !== false, 'ردود أسرع وإنت بتتكلم', 'في وضع الكلام: Claude على Sonnet وCodex على gpt-6-luna بـ effort منخفض.')}
      ${sw('chat_fast_replies', d.chat_fast_replies !== false, 'ردود أسرع في الدردشة الجماعية', 'agy بـ effort منخفض في الدردشة (قسنا 05-Nov: 120 لـ 161 ثانية للرد على High). مهام الشغل بتفضل بالـ effort بتاعها.')}
      <div class="tip2">تقدر كمان تختار سريع / عادي / عميق لكل محادثة من تحت خانة الكتابة، أو تبعت أي طلب تنفيذ «كشغل متقسم».</div>`,
    access: `<div class="set-row"><div class="set-txt"><b>صلاحية تنفيذ كاملة لكل الـ agents</b><span>في كل محادثة من أول رسالة، ومعاها ملفات Excel وWord وPowerPoint وPDF. مفيش اختيار قراءة بس (قرارك 08-Nov).</span></div><span class="badge ok">دايمًا</span></div>
      ${sw('sensitive_check', !!d.sensitive_check, 'افحص البيانات الحساسة قبل ما تروح لأي agent', 'مقفول بقرارك 02-Nov. لو اتفتح: المحادثة اللي فيها مرتبات أو كشوف أو بيانات دخول محتاجة تصريح مكتوب.')}
      <div class="set-row col"><div class="set-txt"><b>فولدرات مسموح نرفق منها بالمسار</b><span>أي ملف جوه الفولدرات دي ينفع يتبعت للـ agents بمساره.</span></div>
        <div class="chips2">${d.approved_roots.map((r, i) => `<span class="chip2" dir="ltr">${esc(r)}<button type="button" data-rootdel="${i}" aria-label="شيل">×</button></span>`).join('') || '<span class="sub">مفيش فولدرات.</span>'}</div>
        <div class="addrow"><input id="rootNew" type="text" dir="ltr" placeholder="C:\\Users\\…\\Folder"><button class="tbtn" type="button" data-act="rootadd">ضيف</button></div></div>`,
    voice: voiceBlock,
    projects: `<div class="set-row col"><div class="set-txt"><b>المشاريع</b><span>كل مشروع ليه شروط ثابتة؛ بتتحط لوحدها كـ«الإجابة الكويسة لازم يكون فيها» في أي محادثة جديدة جواه.</span></div>
        ${d.projects.map((p, i) => { const sc = p.scope || {}; const has = sc.folders || sc.web !== '' || sc.mcp_all || sc.external || sc.decide;
          return `<div class="projrow"><input type="text" dir="auto" value="${esc(p.name)}" data-set="projects.${i}.name" aria-label="اسم المشروع"><textarea rows="2" dir="auto" data-set="projects.${i}.criteria" placeholder="الشروط الثابتة (اختياري)">${esc(p.criteria || '')}</textarea><button class="tbtn stop" type="button" data-projdel="${i}">امسح</button>
          <details class="pscope"${has ? ' open' : ''}><summary>حدود التنفيذ للمشروع ده</summary>
            <div class="fld">بحث الويب <small>بيتطبّق فعلًا على كل مكالمة في المشروع</small>${seg(`projects.${i}.scope.web`, sc.web, [['', 'زي الإعدادات العامة'], ['true', 'مسموح'], ['false', 'ممنوع']])}</div>
            <label class="fld">أدوات MCP المسموحة <small>أسماء مفصولة بفاصلة؛ بيتطبّق فعلًا: الأدوات التانية مابتشتغلش</small><input type="text" dir="ltr" data-set="projects.${i}.scope.mcp_all" value="${esc(sc.mcp_all)}"></label>
            <label class="fld">أفعال برا الجهاز مسموح بيها <small>بتتبعت للأداة كتصريح مكتوب منك، زي إرسال إيميل</small><input type="text" dir="auto" data-set="projects.${i}.scope.external" value="${esc(sc.external)}"></label>
            <label class="fld">الفولدرات اللي الشغل فيها <small>كل فولدر في سطر. مش منع تقني: البرنامج بيراجع كل خطوة بعدها ويقولك لو agent اشتغل براها</small><textarea rows="2" dir="ltr" data-set="projects.${i}.scope.folders">${esc(sc.folders)}</textarea></label>
            <label class="fld">قرارات لازم ترجعلي فيها <small>مش منع تقني: الـ agent بيقف ويقولك، والطلب بيظهر في القرارات</small><textarea rows="2" dir="auto" data-set="projects.${i}.scope.decide">${esc(sc.decide)}</textarea></label>
          </details><button class="tbtn" type="button" data-refs="${esc(p.name)}"${p.name ? '' : ' disabled'}>المراجع المعتمدة للمشروع</button><button class="tbtn" type="button" data-outside="${esc(p.name)}"${p.name ? '' : ' disabled'}>اشتغلوا برا حدوده فين؟</button><button class="tbtn" type="button" data-handover="${esc(p.name)}"${p.name ? '' : ' disabled'}>حزمة تسليم للمشروع</button></div>`; }).join('') || '<p class="sub">لسه مفيش مشاريع.</p>'}
        <button class="tbtn" type="button" data-act="projadd">+ مشروع</button></div>
      <div class="set-row col"><div class="set-txt"><b>قوالبك</b><span>بتتحفظ من «احفظ كقالب» في الرئيسية، وبتفضل على الجهاز ده. فيه كمان ${BUILTIN_TPL.length} قوالب جاهزة.</span></div>
        ${tpls.map((t, i) => `<div class="tplrow"><b dir="auto">${esc(t.name)}</b><span dir="auto">${esc(t.text.slice(0, 90))}</span><button class="tbtn stop" type="button" data-tpldel2="${i}">امسح</button></div>`).join('') || '<p class="sub">لسه محفظتش قوالب.</p>'}</div>`,
    limits: `<div class="set-row"><div class="set-txt"><b>حد الوقت للمكالمة</b><span>بعده المكالمة بتقف، والشغل اللي خلص بيتحفظ.</span></div>${num('timeout_min', d.timeout_min, 1, 60, 'دقيقة')}</div>
      <div class="set-row"><div class="set-txt"><b>أقصى عدد جولات</b><span>في النقاش والمراجعة. «من غير حد»: بيعملوا عدد الجولات اللي تطلبه في رسالتك (وإلا 2)، وحد المكالمات والوقت لسه شغالين.</span></div><span id="roundsStep"${Number(d.max_rounds) === 0 ? ' hidden' : ''}>${num('max_rounds', Number(d.max_rounds) === 0 ? 3 : (d.max_rounds ?? 3), 1, 99)}</span><span class="sub">من غير حد</span><button type="button" class="switch" role="switch" aria-checked="${Number(d.max_rounds) === 0}" data-setsw="_roundsFree" aria-label="عدد الجولات من غير حد"><i></i></button></div>
      <div class="set-row"><div class="set-txt"><b>اسألني قبل ما تبدأ أكتر من</b><span>لو الخطة محتاجة مكالمات أكتر، بتستنى موافقتك.</span></div>${num('confirm_calls', d.confirm_calls ?? 8, 1, 80, 'مكالمة')}</div>
      <div class="set-row"><div class="set-txt"><b>أقصى عدد مكالمات لكل رسالة منك</b><span>سقف أمان بيتحسب من أول كل رسالة؛ وتقدر تغيّره لمحادثة واحدة من خياراتها.</span></div>${num('max_calls_hard', d.max_calls_hard ?? 40, 1, 80, 'مكالمة')}</div>`,
    look: `<div class="set-row"><div class="set-txt"><b>اللغة</b><span>لغة الواجهة؛ ردود الـ agents بتفضل باللغة اللي بيكتبوا بيها.</span></div>${seg('_lang', document.documentElement.lang === 'en' ? 'en' : 'ar', [['ar', 'العربي'], ['en', 'English']])}</div>
      ${sw('ui_companions', d.ui_companions !== false, 'شخصيات المحادثة', 'شخصية واحدة جنب المحادثة عند تقدم مهم، قرار، أو نتيجة.')}
      <div class="set-row"><div class="set-txt"><b>الشكل</b><span>بيتحفظ على الجهاز ده.</span></div>${seg('_theme', document.documentElement.getAttribute('data-theme'), [['light', 'فاتح'], ['dark', 'داكن']])}</div>
      <div class="set-row"><div class="set-txt"><b>حجم الخط</b><span>بيكبّر أو يصغّر كل حاجة في الشاشة مع بعض، وبيفضل كده المرة الجاية. تلاقيه كمان في زرار «Aa» تحت.</span></div>${textCtl()}</div>
      <div class="set-row"><div class="set-txt"><b>الواجهة اللي البرنامج يفتح عليها</b><span>تقدر تبدّل في أي وقت من زرار «الواجهة القديمة».</span></div>${seg('_ui', (() => { try { return localStorage.getItem('as.ui') === 'classic' ? 'classic' : 'v2'; } catch (_) { return 'v2'; } })(), [['v2', 'الجديدة'], ['classic', 'القديمة']])}</div>
      <div class="set-row"><div class="set-txt"><b>إشعارات على الكمبيوتر</b><span>لما الشغل يخلص، أو يحتاج قرارك، أو agent يعلق.</span></div><button type="button" class="switch" role="switch" aria-checked="${!!S.notify}" data-act="notify" aria-label="الإشعارات"><i></i></button></div>`,
    roles: `<p class="lead2">التوزيع التلقائي بيطلب دور، وهنا بتحدد مين بيقوم بيه. لو الـ agent ده مش متاح، البرنامج بيختار غيره ويقولك ليه.</p>
      ${[['writer', 'الكتابة والصياغة'], ['analyst', 'الأرقام والتحليل والكود'], ['designer', 'التصميم والصور'], ['reviewer', 'المراجعة المستقلة']].map(([r, l]) => `<div class="set-row"><div class="set-txt"><b>${l}</b></div>${seg(`roles.${r}`, d.roles[r], [...AGENTS, ...(S.ds && S.ds.ready ? ['deepseek'] : [])].map((a) => [a, LABEL[a]]))}</div>`).join('')}
      <div class="set-row"><div class="set-txt"><b>فرق بتبنيها بنفسك</b><span>ملفات agents بأدوار وموديلات وأدوات، وفرق بهيكل وخطوات شغل بتتنفذ فعلًا.</span></div><button class="tbtn" type="button" data-act="openteams">افتح الفرق</button></div>`,
    advanced: `${sw('web', d.web !== false, 'بحث الويب للـ agents', 'المشروع يقدر يقفله لمحادثاته.')}
      ${sw('resume_sessions', d.resume_sessions !== false, 'الـ agent يكمّل نفس جلسته', 'Claude وagy بيكمّلوا جلستهم في نفس المحادثة لما ينفع؛ Codex دايمًا بيبدأ جلسة جديدة.')}
      ${sw('auto_organize', d.auto_organize !== false, 'سمّي ورتّب المحادثات تلقائي', 'بعد أول رد، المحادثة بتاخد اسم واضح وبتتحط في المشروع المناسب، ولو مفيش مشروع مناسب بيتعمل واحد. الاسم أو المشروع اللي تختاره بإيدك مبيتغيرش.')}
      ${sw('auto_join', d.auto_join !== false, 'كل الـ agents في كل محادثة', 'الرسايل القصيرة بتروح للدردشة الجماعية. DeepSeek معاهم لما يكون شغال.')}
      ${sw('chat_parallel_open', d.chat_parallel_open !== false, 'السؤال المفتوح يتجاوب من الكل مرة واحدة', 'وبعدين جولة رد قصيرة.')}
      ${sw('house_rules', d.house_rules !== false, 'قواعدي الثابتة على كل ملف', 'من غير em-dash، و«فلاورد» مش «فلورد»، والأكواد القديمة للدرجات تتعلّم عليها، ومعايير المسميات، وفحص هوية فلاورد على Word وPowerPoint. بتتقال للـ agents وبتتفحص على كل نسخة ملف.')}
      ${sw('deepseek_enabled', !!d.deepseek_enabled, 'DeepSeek كـ agent رابع', dsHelp())}
      <div class="set-row"><div class="set-txt"><b>مساحة الحوار بينهم</b><span>بعد رسالتك بيكمّلوا مع بعض طول ما حد بيسأل حد، ويقفوا لما الكلام يرجعلك أو تكتب إنت.</span></div>${seg('group_handoff_turns', String(d.group_handoff_turns ?? 8), [['2', 'قصير'], ['8', 'طبيعي'], ['20', 'مفتوح لحد ما أتدخل']])}</div>
      <div class="set-row"><div class="set-txt"><b>جولات الرد في الدردشة</b></div>${num('chat_reaction_turns', d.chat_reaction_turns ?? 2, 0, 6, 'جولة')}</div>
      <div class="set-row"><div class="set-txt"><b>مكالمات في نفس الوقت</b><span>للمحادثة الواحدة. Codex بيشتغل مكالمة واحدة في المرة على مستوى البرنامج كله.</span></div>${num('max_parallel', d.max_parallel ?? 3, 1, 3, 'مكالمة')}</div>
      <div class="set-row"><div class="set-txt"><b>مدة النقاش</b></div>${num('discussion_minutes', d.discussion_minutes ?? 3, 1, 15, 'دقيقة')}</div>
      <div class="set-row"><div class="set-txt"><b>أقصى أدوار في النقاش</b></div>${num('discussion_max_turns', d.discussion_max_turns ?? 12, 2, 30, 'دور')}</div>
      <div class="set-row"><div class="set-txt"><b>لما تقول «كملوا»: أقصى جولات</b></div>${num('mandate_max_rounds', d.mandate_max_rounds ?? 6, 1, 12, 'جولة')}</div>
      <div class="set-row"><div class="set-txt"><b>ولأقصى مدة</b></div>${num('mandate_minutes', d.mandate_minutes ?? 30, 5, 120, 'دقيقة')}</div>
      <div class="set-row"><div class="set-txt"><b>سقف صرف Claude للمكالمة</b><span>فاضي يعني من غير سقف. Claude بس اللي بيدعم السقف ده.</span></div><span class="stepper"><input type="number" min="0" step="0.5" value="${esc(d.claude_budget_usd ?? '')}" data-set="claude_budget_usd" aria-label="سقف صرف Claude"><em>دولار</em></span></div>
      <div class="set-row col"><div class="set-txt"><b>أدوات MCP المسموحة لكل agent</b><span>أسماء مفصولة بفاصلة. المشروع أو ملف الـ agent في الفريق يقدر يحدد غيرها.</span></div>
        ${AGENTS.map((a) => `<label class="fld">${LABEL[a]}<input type="text" dir="ltr" data-set="allow_mcp.${a}" value="${esc(lineList(d.allow_mcp[a]).join(', '))}"></label>`).join('')}</div>`,
    eval: '<div id="evalBox"><p class="sub">بيحمّل…</p></div>',
    schedules: '<div id="schedBox"><p class="sub">بيحمّل…</p></div>',
    usage: '<div id="usageBox"><p class="sub">بيحمّل…</p></div>',
    privacy: `<div id="privBox"><p class="sub">بيحمّل…</p></div><div id="storeBox"></div>`,
    about: `<dl class="kv2"><dt>بيشتغل على</dt><dd dir="ltr">127.0.0.1 (الجهاز ده بس)</dd><dt>فولدر البيانات</dt><dd class="mono" dir="ltr">${esc((S.health && S.health.data) || '')}</dd>
      <dt>المحادثات</dt><dd>${S.sessions.length}</dd><dt>الإعدادات بتتحفظ في</dt><dd class="mono" dir="ltr">settings.json</dd></dl>`,
  };
  v.innerHTML = `<div class="set-wrap"><nav class="set-nav" aria-label="أقسام الإعدادات"><h2>الإعدادات</h2>${SET_SECTIONS.map(([k, l]) => `<button type="button" data-setnav="${k}" class="${S.set.section === k ? 'on' : ''}">${l}</button>`).join('')}</nav>
    <div class="set-main" id="setMain">${SET_SECTIONS.map(([k, l]) => `<section class="set-sec" id="sec-${k}" data-sec="${k}"><h3>${l}</h3>${sections[k]}</section>`).join('')}<div class="set-end"></div></div></div>
    <div class="savebar" id="saveBar" hidden><span>عندك تغييرات مش محفوظة</span><button class="tbtn" type="button" data-act="set-discard">تجاهلها</button><button class="tbtn pri" type="button" data-act="save-settings">احفظ</button></div>`;
  renderSaveBar();
  loadPrivacy(); loadEval(); loadSchedules(); loadWeekUsage();
  const main = $('setMain');
  main.onscroll = () => { const top = main.getBoundingClientRect().top + 80; let cur = SET_SECTIONS[0][0]; main.querySelectorAll('.set-sec').forEach((s) => { if (s.getBoundingClientRect().top <= top) cur = s.dataset.sec; }); if (cur !== S.set.section) { S.set.section = cur; document.querySelectorAll('[data-setnav]').forEach((b) => b.classList.toggle('on', b.dataset.setnav === cur)); } };
}
function goSection(k) { const el = $('sec-' + k); if (el) { el.scrollIntoView({ block: 'start', behavior: 'smooth' }); S.set.section = k; document.querySelectorAll('[data-setnav]').forEach((b) => b.classList.toggle('on', b.dataset.setnav === k)); } }
function renderSaveBar() { const b = $('saveBar'); if (b) b.hidden = !setDirty(); }
async function saveSettings() {
  const d = S.set.draft;
  try {
    const body = {
      ui_companions: d.ui_companions !== false,
      full_access_standing: true, sensitive_check: !!d.sensitive_check, voice_fast_replies: d.voice_fast_replies !== false, chat_fast_replies: d.chat_fast_replies !== false,
      voice_engine: d.voice_engine, voice_gemini_names: d.voice_gemini_names, voice_egyptian_tashkeel: d.voice_egyptian_tashkeel !== false, agent_models: d.agent_models,
      voices: Object.fromEntries(Object.entries(d.voices || {}).filter(([, x]) => x)), max_rounds: Number(d.max_rounds ?? 3), timeout_s: Math.round(Number(d.timeout_min || 10) * 60),
      confirm_calls: Number(d.confirm_calls ?? 8), max_calls_hard: Number(d.max_calls_hard ?? 40), approved_roots: d.approved_roots, projects: d.projects.filter((p) => (p.name || '').trim()).map(projOut),
      roles: d.roles, deepseek_enabled: !!d.deepseek_enabled, web: d.web !== false, resume_sessions: d.resume_sessions !== false, auto_join: d.auto_join !== false,
      chat_parallel_open: d.chat_parallel_open !== false, chat_reaction_turns: Number(d.chat_reaction_turns ?? 2), group_handoff_turns: Number(d.group_handoff_turns ?? 8), max_parallel: Number(d.max_parallel ?? 3),
      discussion_minutes: Number(d.discussion_minutes ?? 3), discussion_max_turns: Number(d.discussion_max_turns ?? 12),
      mandate_max_rounds: Number(d.mandate_max_rounds ?? 6), mandate_minutes: Number(d.mandate_minutes ?? 30),
      claude_budget_usd: d.claude_budget_usd === '' || d.claude_budget_usd == null ? null : Number(d.claude_budget_usd),
      allow_mcp: Object.fromEntries(AGENTS.map((a) => [a, lineList(d.allow_mcp[a])])) };
    await api('/api/settings', { method: 'PUT', body: JSON.stringify(body) });
    try { S.appSt = await api('/api/settings'); S.newOpts = null; } catch (_) {}
    try { S.ds = await api('/api/deepseek'); } catch (_) {}
    toast('الإعدادات اتحفظت'); await openSettings(S.set.section);
  } catch (e) { toast(e.message, true); }
}
// settings controls: one delegated handler (clicks are routed here from the main click handler)
function settingsClick(t) {
  const d = t.dataset;
  if (d.setnav) { goSection(d.setnav); return true; }
  if (d.setsw === '_roundsFree') { const on = t.getAttribute('aria-checked') !== 'true'; t.setAttribute('aria-checked', String(on)); setPath('max_rounds', on ? 0 : 3); const s = $('roundsStep'); if (s) { s.hidden = on; const i = s.querySelector('input'); if (i) i.value = 3; } return true; }
  if (d.setsw) { const on = t.getAttribute('aria-checked') !== 'true'; t.setAttribute('aria-checked', String(on)); setPath(d.setsw, on); return true; }
  if (d.setseg) {
    const [path, val] = d.setseg.split('|');
    t.parentElement.querySelectorAll('button').forEach((b) => b.classList.toggle('on', b === t));
    if (path === '_theme') { pref('theme', val); applyTheme(val); return true; }
    if (path === '_lang') {
      api('/api/settings', { method: 'PUT', body: JSON.stringify({ ui_lang: val }) })
        .then(() => { location.href = (val === 'en' ? '/en' : '/v3') + (S.sid ? '#' + S.sid : ''); })
        .catch((e) => toast(e.message, true));
      return true;
    }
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
  if (d.act === 'openteams') { openTeamsArea(); return true; }
  if (d.act === 'backupnow') { t.disabled = true; post('/api/backups', {}).then((r) => { toast(`النسخة اتعملت: ${r.sessions} محادثة، واتشال منها ${r.sensitive_sessions_excluded} حساسة`); loadPrivacy(); }).catch((e) => { t.disabled = false; toast(e.message, true); }); return true; }
  if (d.bkverify) { post(`/api/backups/${encodeURIComponent(d.bkverify)}/verify`).then((r) => toast(r.ok ? 'النسخة سليمة' : `فيها مشاكل: ${(r.problems || []).join('، ')}`, !r.ok)).catch((e) => toast(e.message, true)); return true; }
  if (d.delfiles) { delFilesDialog(d.delfiles); return true; }
  if (d.refs) { openRefs(d.refs); return true; }
  if (d.outside) { openOutsideReport(d.outside); return true; }
  if (d.handover) { buildHandover(d.handover, t); return true; }
  if (d.act === 'schedadd') { scheduleDialog(); return true; }
  if (d.schedit) { scheduleDialog(d.schedit); return true; }
  if (d.schedon) { const [id, on] = d.schedon.split('|'); put(`/api/schedules/${encodeURIComponent(id)}`, { enabled: on === '1' }).then(() => { toast(on === '1' ? 'المهمة اتفعلت' : 'المهمة اتوقفت'); loadSchedules(); }).catch((e) => toast(e.message, true)); return true; }
  if (d.schedrun) { t.disabled = true; post(`/api/schedules/${encodeURIComponent(d.schedrun)}/run-now`).then((r) => { toast('بدأت دلوقتي'); loadSchedules(); openSession(r.session_id); }).catch((e) => { t.disabled = false; toast((e.detail && e.detail.message) || e.message, true); }); return true; }
  if (d.scheddel) { if (t.dataset.sure !== '1') { t.dataset.sure = '1'; t.textContent = 'متأكد؟ دوس تاني'; return true; } api(`/api/schedules/${encodeURIComponent(d.scheddel)}`, { method: 'DELETE' }).then(() => { toast('المهمة اتمسحت'); loadSchedules(); }).catch((e) => toast(e.message, true)); return true; }
  if (d.schedhist) { scheduleHistory(d.schedhist); return true; }
  if (d.act === 'schedpause') { const on = t.getAttribute('aria-checked') !== 'true'; post('/api/schedules/pause', { paused: on }).then(() => { toast(on ? 'كل المهام المجدولة وقفت' : 'المهام المجدولة رجعت تشتغل'); loadSchedules(); }).catch((e) => toast(e.message, true)); return true; }
  if (d.act === 'usageweek') { S.usageDays = Number(t.dataset.days) || 7; loadWeekUsage(); return true; }
  if (d.evscore) { const [id, n] = d.evscore.split('|'); post(`/api/eval/results/${encodeURIComponent(id)}/score`, { score: Number(n) }).then(() => { toast('التقييم اتسجل'); loadEval(); }).catch((e) => toast(e.message, true)); return true; }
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
    ['محادثة جديدة', '+', newConversation], ['الرئيسية', '⌂', newConversation], ['الإعدادات', '⚙', openSettings], ['محادثات من برّه البرنامج', '↩', openOutside], ['فاتح أو داكن', '◐', toggleTheme], ['كبّر الخط', 'A+', () => stepText(1)], ['صغّر الخط', 'A−', () => stepText(-1)],
    ...(S.sid ? [['المحادثة المفتوحة', '💬', () => setView('session')], ['وضع التركيز', '◎', toggleFocus], ['الملفات', '📄', () => setWs(true, 'files')], ['اقتراحات الفريق', '!', () => setWs(true, 'props')],
      ['الخط الزمني', '⋮', () => setWs(true, 'tl')], ['اللوحة', '▦', () => setWs(true, 'board')], ['التفاصيل وتاريخ الـ agents', 'i', () => setWs(true, 'details')], ['خيارات المحادثة', '⚙', () => { setView('session'); S.pop = true; renderSessPop(true); }]] : []),
    ...(S.sess && S.sess.live && S.sess.live.busy ? [['إيقاف الكل', '■', () => control('cancel')]] : []),
    ['الواجهة القديمة', '↺', () => goClassic()],
  ].filter(([t]) => hit(t)).map(([t, ic, run]) => ({ g: 'أوامر', ic, t, s: '', run }));
  const sess = S.sessions.filter((s) => hit(s.title)).slice(0, ql ? 12 : 6).map((s) => ({ g: 'محادثات', ic: '💬', t: s.title || 'محادثة', s: statusWord(s)[0], run: () => openSession(s.id) }));
  const arts = ((S.sess && S.sess.artifacts) || []).filter((a) => hit(a.name)).slice(0, 8).map((a) => ({ g: 'ملفات المحادثة المفتوحة', ic: '📄', t: a.name, s: `v${a.version}`, run: () => previewFile(a.id) }));
  const props = pendingProposals().filter((p) => hit(p.title)).map((p) => ({ g: 'مستني قرارك', ic: '!', t: p.title || 'اقتراح', s: 'اقتراح', run: () => setWs(true, 'props') }));
  const team = S.sid && !ql ? [{ g: 'كلّم', ic: '@', t: '@claude … / @codex … / @agy …', s: 'اكتب الرسالة بعد الاسم', run: () => { $('palIn').value = '@claude '; renderPal(); } }] : [];
  // 09-Nov: words inside every conversation's messages and files (server search; sensitive conversations are never searched)
  const KW = { title: 'عنوان', message: 'في الكلام', file_name: 'اسم ملف', file_text: 'جوه ملف' };
  const deep = PAL.deep && PAL.deep.q === q ? PAL.deep.results.filter((r) => r.kind !== 'title').slice(0, 12).map((r) => ({
    g: 'في الكلام والملفات', ic: r.artifact_id ? '📄' : '💬', t: r.snippet || r.file_name || '', s: `${KW[r.kind] || ''} · ${cleanTitle(r.session_title)}`,
    run: async () => { await openSession(r.session_id); if (r.artifact_id) previewFile(r.artifact_id); else if (r.seq) setTimeout(() => jumpTo(r.seq), 400); } })) : [];
  const wait = ql.length >= 2 && !(PAL.deep && PAL.deep.q === q) ? [{ g: 'في الكلام والملفات', ic: '…', t: 'بيدوّر في الكلام والملفات…', s: '', run: () => {} }] : [];
  return [...props, ...cmds, ...sess, ...arts, ...deep, ...wait, ...team];
}
let palT = 0;
function palDeep() {
  clearTimeout(palT);
  const q = String($('palIn').value || '').trim();
  if (q.length < 2 || q.startsWith('@')) return;
  palT = setTimeout(async () => {
    try { const r = await api('/api/search?q=' + encodeURIComponent(q) + '&limit=40'); PAL.deep = { q, results: r.results || [] }; }
    catch (_) { PAL.deep = { q, results: [] }; }
    if (!$('pal').hidden && String($('palIn').value || '').trim() === q) renderPal();
  }, 280);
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
function openPal(pre = '') { $('pal').hidden = false; $('palIn').value = pre; PAL.idx = 0; renderPal(); palDeep(); setTimeout(() => $('palIn').focus(), 10); }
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
    clearBox();
    toast('بدأ شغل متقسم في محادثة جديدة فيها السياق');
    await loadSessions(); openSession(r.id);
  } catch (e) { toast(e.message, true); }
}
// a call with no activity for a while
const STUCK_AFTER = 600;
// 09-Nov: the usual time of this kind of step for this agent, measured from finished calls (none under 5 runs)
function roleKind(r) { return String(r || '').trim().toLowerCase().replace(/^round \d+:\s*/, '').replace(/\s*\([^)]*\)\s*$/, '').trim(); }
function usualFor(it) {
  const tm = S.timing;
  if (!tm || Date.now() - (S.timingAt || 0) > 600000) { if (!S.timingBusy) { S.timingBusy = true; api('/api/timing').then((r) => { S.timing = r; S.timingAt = Date.now(); }).catch(() => {}).finally(() => { S.timingBusy = false; }); } }
  if (!tm) return 0;
  const k = (tm.by_kind || []).find((x) => x.agent === it.agent && x.kind === roleKind(it.role));
  return k ? k.median_s : 0;
}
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
    if (nw.kind !== 'text' || od.kind !== 'text') { nativeDiff(newId, oldId); return; }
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
// 09-Nov: house-rule findings on a file go back to the agent that wrote it, word for word, as a correction
async function askHouseFix(name, btn) {
  const f = S.reviews && S.reviews.sid === S.sid ? (S.reviews.d.files || []).find((x) => x.name === name) : null;
  if (!f || !f.house_fix) return;
  btn.disabled = true;
  try { await post(`/api/sessions/${S.sid}/messages`, { text: f.house_fix, target: LABEL[f.owner] ? f.owner : 'all', kind: 'correction' }); toast(`اتبعت طلب التصحيح لـ ${LABEL[f.owner] || 'الفريق'}`); scheduleRefresh(); }
  catch (e) { toast(e.message, true); btn.disabled = false; }
}
// 09-Nov: an approved decision becomes a reference of this conversation's project (Tarek's click only, server-checked)
function referenced(pid) { const e = S.events.find((x) => x.type === 'proposal.referenced' && (x.meta || {}).proposal_id === pid); return e ? (e.meta.project || '') : ''; }
async function referenceProposal(pid, btn) {
  if (!S.sess.project) { toast('حط المحادثة دي تحت مشروع الأول (من قائمة ⋯ ← انقلها لمشروع)', true); return; }
  btn.disabled = true;
  try { const r = await post(`/api/sessions/${S.sid}/proposals/${pid}/reference`); toast(r.duplicate ? 'كان مرجع للمشروع قبل كده' : `اتضاف لمراجع «${r.project}»`); scheduleRefresh(); }
  catch (e) { toast(PERR[e.code] || e.message, true); btn.disabled = false; }
}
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
    <div class="usage"><table class="plain"><tr><th>Agent</th><th>النهارده</th><th>آخر 7 أيام</th><th>الحد</th></tr>${AGENTS.map((a) => `<tr><td><b>${LABEL[a]}</b></td><td>${cell(u.today[a])}</td><td>${cell(u.week[a])}</td><td>${lim[a] ? `<span class="badge warn">خلص لحد ${esc(dayClock(lim[a].until))}</span>` : '<span class="badge ok">متاح</span>'}</td></tr>`).join('')}</table></div>`;
}

// ---------------------------------------------------------------- events
document.addEventListener('click', async (ev) => {
  const t = ev.target.closest('button, a');
  if (t && t.matches('a[data-agentfile]')) { ev.preventDefault(); return openAgentFile(t.getAttribute('data-agentfile'), t.getAttribute('data-agentpath')); }
  if (t && t.matches('[data-art-open]')) { ev.preventDefault(); return openArtifact(t.getAttribute('data-art-open')); }
  if (t && t.matches('[data-art-folder]')) { ev.preventDefault(); return post(`/api/artifacts/${t.getAttribute('data-art-folder')}/open-folder`).catch((e) => toast(e.message, true)); }
  if (S.menuFor && !ev.target.closest('.sess-menu') && !ev.target.closest('.more')) { S.menuFor = null; renderSessList(); }
  if (S.pop && !ev.target.closest('#sessPop') && !(t && t.dataset.act === 'opts')) { S.pop = false; renderSessPop(); }
  if (!t || t.closest('.rich')) return;     // inside rendered agent text only ordinary link navigation happens
  if (t.id === 'companionPeek' || t.closest('#companion')) {
    if (companionClick(t)) return;
  }
  const d = t.dataset;
  if (S.view === 'settings' && t.closest('#vSettings') && settingsClick(t)) return;
  if (d.pal != null) return runPal(Number(d.pal));
  if (d.speed) return setSpeed(d.speed);
  if (d.view) return viewFile(d.view);
  if (d.tedit) return teditDialog(d.tedit);
  if (d.tego) return teditGo(d.tego);
  if (d.diff) { const [n, o] = d.diff.split('|'); return diffFiles(n, o); }
  if (d.remember) return rememberProposal(d.remember, t);
  if (d.proref) return referenceProposal(d.proref, t);
  if (d.housefix) return askHouseFix(d.housefix, t);
  if (d.hint) {
    const h = S.modeHint; if (!h) return;
    if (d.hint === 'yes') { if ($('optsPanel')) readOpts(); const o = S.newOpts || (S.newOpts = defaultOpts()); o.mode = h.mode; keepDraft(); renderNewBox(); previewRoute(); toast('اتغيّرت طريقة الشغل حسب نتايج التقييم'); return; }
    S.hintOff = [...(S.hintOff || []), h.task_type]; if ($('modeHint')) $('modeHint').innerHTML = ''; return;
  }
  if (d.tpl != null) return useTemplate(Number(d.tpl));
  if (d.tplDel != null) { deleteTemplate(Number(d.tplDel)); return; }
  if (d.projFilter != null) { S.proj = d.projFilter; pref('proj', S.proj || null); renderSessList(); return; }
  if (d.inboxDismiss) {
    try { const r = await post('/api/inbox/dismiss', d.inboxDismiss === 'all' ? { all: true } : { task_id: d.inboxDismiss }); toast(r.removed > 1 ? `اتشالت ${r.removed} محاولات من القايمة` : 'اتشالت من القايمة'); } catch (e) { toast(e.message, true); }
    await loadInbox(); renderSessList(); return;
  }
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
  if (d.know) return editKnow(d.know);
  if (d.refsave != null) { return saveRef(d.refsave); }
  if (d.refnew) { return drawRefs(d.refnew); }
  if (d.refwd) { try { await api(`/api/references/${encodeURIComponent(d.refwd)}`, { method: 'PUT', body: JSON.stringify({ status: 'withdrawn' }) }); toast('المرجع اتسحب'); await drawRefs(); } catch (e) { toast(e.message, true); } return; }
  if (d.delfilesgo) {
    try { const r = await post(`/api/sessions/${encodeURIComponent(d.delfilesgo)}/delete-files`, { deliverables: !!($('dfDeliv') || {}).checked, uploads: !!($('dfUp') || {}).checked });
      closeModal(); toast(`اتمسح ${fmtBytes(r.bytes_freed ?? r.freed_bytes ?? 0)}`); loadPrivacy(); } catch (e) { toast(e.message, true); }
    return;
  }
  if (d.knowsave) { try { await post(`/api/sessions/${S.sid}/state/items`, { seq: Number(d.knowsave), action: 'edit', text: ($('knowText') || {}).value || '' }); closeModal(); await loadKnow(true); toast('اتسجّلت الصياغة الجديدة'); } catch (e) { toast(e.message, true); } return; }
  if (d.withdraw) {
    t.disabled = true;
    try { await post(`/api/sessions/${S.sid}/messages/${Number(d.withdraw)}/withdraw`, {}); toast('اتسحبت الرسالة؛ محدش هيستلمها'); }
    catch (e) { toast(/already|409/.test(e.message) ? 'متأخر: الرسالة وصلت لـ agent خلاص' : e.message, true); t.disabled = false; }
    return;
  }
  if (t.dataset.branch !== undefined) return branchDialog(d.branch);
  if (d.brstart !== undefined && t.dataset.brstart !== undefined) return startBranch(d.brstart);
  if (d.adopt) return adoptFrom(d.adopt);
  if (d.adoptgo) return adoptGo(d.adoptgo);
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
  if (d.copycmd) { copyText(d.copycmd, 'الأمر اتنسخ'); return; }
  switch (d.act) {
    case 'elsewhere': return elsewhereDialog();
    case 'gooutside': closeModal(); return openOutside();
    case 'start': return startSession();
    case 'modesmore': keepDraft(); S.modesOpen = !S.modesOpen; renderNewBox(); return;
    case 'resumeall': return control('resume');
    case 'recheck': await control('recheck'); toast('agent هيراجع النسخة الحالية بالظبط'); return;
    case 'cmpbranches': return compareDialog();
    case 'cmpgo': return compareGo();
    case 'closemodal': return closeModal();
    case 'sincehide': S.sinceHidden = true; if ($('homeSince')) $('homeSince').innerHTML = ''; return;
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
    case 'ref-final': { const f = model().final; saveRefDialog(stripContract((f && f.body && f.body.text) || ''), cleanTitle((S.sess && S.sess.title) || '').slice(0, 120)); return; }
    case 'srsave': saveRefFromDialog(); return;
    case 'sidesend': sideSend(); return;
    case 'awayok': S.away = null; renderConv(); return;
    case 'copy-final': { const f = model().final; copyText(stripContract((f && f.body && f.body.text) || ''), 'الإجابة النهائية اتنسخت'); return; }
    case 'save-settings': return saveSettings();
    case 'pin-yes': return confirmPin();
    case 'aswork': return asWork();
    case 'savetpl': return saveTemplate();
    case 'improve': return improveRequest();
    case 'improve-use': return useImproved();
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
    updateSlashPop();
    if ($('msgHint')) $('msgHint').textContent = composerHint(); if ($('sendBtn') && !S.hold) $('sendBtn').textContent = sendLabel();
    clearTimeout(dT); dT = setTimeout(saveDraft, 300);
    if (!S.sid) previewRoute();
  }
  if (el.id === 'homeSearch') { S.q = el.value; clearTimeout(S._qT); S._qT = setTimeout(loadSessions, 250); }
  if (el.id === 'palIn') { PAL.idx = 0; renderPal(); palDeep(); }
});
document.addEventListener('change', (ev) => {
  const el = ev.target;
  if (el.id === 'homeSort') { S.sort = el.value; pref('sort', S.sort); renderSessList(); return; }
  if (el.dataset && el.dataset.checkSid) { el.checked ? S.selected.add(el.dataset.checkSid) : S.selected.delete(el.dataset.checkSid); renderSessList(); return; }
  if (el.closest && el.closest('#sessOptsForm')) { readSessDraft(); return; }
  if (el.closest && el.closest('#optsPanel')) { readOpts(); keepDraft(); if (el.id === 'optSens') renderNewPop(true); previewRoute(); }
});
document.addEventListener('keydown', (ev) => {
  if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'k') { ev.preventDefault(); $('pal').hidden ? openPal() : closePal(); return; }
  if (!$('pal').hidden && ev.target.id === 'palIn') {
    if (ev.key === 'ArrowDown' || ev.key === 'ArrowUp') { ev.preventDefault(); const n = PAL.items.length; if (n) { PAL.idx = (PAL.idx + (ev.key === 'ArrowDown' ? 1 : n - 1)) % n; renderPal(); } return; }
    if (ev.key === 'Enter') { ev.preventDefault(); runPal(PAL.idx); return; }
  }
  if (ev.target.id === 'box' && SL.open) {   // the "/" menu
    const n = SL.rows.length;
    if ((ev.key === 'ArrowDown' || ev.key === 'ArrowUp') && n) { ev.preventDefault(); SL.idx = (SL.idx + (ev.key === 'ArrowDown' ? 1 : n - 1)) % n; renderSlash(); return; }
    if ((ev.key === 'Enter' || ev.key === 'Tab') && n && !ev.shiftKey) { ev.preventDefault(); pickSlash(SL.rows[SL.idx]); return; }
    if (ev.key === 'Escape') { ev.preventDefault(); ev.stopPropagation(); closeSlash(); return; }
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
// ---------------------------------------------------------------- v3 interactions (capture phase: runs before the shared handler)
function closeCmore() { S.cmore = false; const m = $('cmenu'); if (m) m.remove(); const b = document.querySelector('[data-act=cmore]'); if (b) b.setAttribute('aria-expanded', 'false'); }
function closeMore() { S.moreOpen = false; const m = $('moreMenu'); if (m) { m.hidden = true; m.innerHTML = ''; } const b = $('btnMore'); if (b) b.setAttribute('aria-expanded', 'false'); }
function openMore() {
  const s = S.sess; if (!s) return;
  S.moreOpen = true;
  $('moreMenu').innerHTML = `<button type="button" role="menuitem" data-sess-act="rename" data-for="${esc(s.id)}">غيّر الاسم</button>
    <button type="button" role="menuitem" data-sess-act="pin" data-for="${esc(s.id)}">${(S.sessions.find((x) => x.id === s.id) || s).pinned ? 'شيل التثبيت' : 'ثبّت فوق'}</button>
    <button type="button" role="menuitem" data-sess-act="project" data-for="${esc(s.id)}">${s.project ? 'غيّر المشروع' : 'حطها في مشروع'}</button>
    <button type="button" role="menuitem" data-sess-act="continue" data-for="${esc(s.id)}">كمّل في محادثة جديدة بالسياق ده</button>
    <button type="button" role="menuitem" data-act="elsewhere">كمّل في Claude Code أو Codex أو agy</button>
    <button type="button" role="menuitem" data-act="opts">خيارات المحادثة (صلاحيات وموديلات)</button><hr>
    <a role="menuitem" href="${withToken(`/api/sessions/${s.id}/export?format=md`)}" download>نزّل المحادثة (Markdown)</a>
    <a role="menuitem" href="${withToken(`/api/sessions/${s.id}/export?format=json`)}" download>نزّل كل الأحداث (JSON)</a><hr>
    <button type="button" role="menuitem" data-act="goclassic">الواجهة الإنجليزي القديمة</button>
    <button type="button" role="menuitem" class="danger" data-act="delete">امسح المحادثة</button>`;
  $('moreMenu').hidden = false; $('btnMore').setAttribute('aria-expanded', 'true');
}
document.addEventListener('click', (ev) => {
  const t = ev.target.closest('button, a');
  if (S.moreOpen && !ev.target.closest('#moreMenu') && !ev.target.closest('#btnMore')) closeMore();
  if (S.cmore && !ev.target.closest('#cmenu') && !(t && t.dataset.act === 'cmore')) closeCmore();
  if (!t || t.closest('.rich')) return;
  const d = t.dataset;
  const stop = () => { ev.preventDefault(); ev.stopPropagation(); };
  if (t.closest('#moreMenu') && t.tagName === 'BUTTON') closeMore();
  if (d.sid && SMALL.matches) setSide(false);
  if (d.agent) { stop(); S.focusAgent = d.agent; setWs(true, 'agents'); setTimeout(() => { const el = $('ag-' + d.agent); if (el) el.scrollIntoView({ block: 'nearest' }); }, 30); return; }
  if (d.wstab) { stop(); if (d.wstab !== 'agents') S.focusAgent = null; setWs(true, d.wstab); return; }
  if (d.chap) { stop(); const C = chapterModel(); const c = C.chs.find((x) => x.key === d.chap); if (c) { S.chOpen.set(c.key, !chapOpen(c, C.chs.length)); S.nearBottom = false; renderConv(); } return; }
  if (d.openchap) { stop(); const [key, seq] = d.openchap.split('|'); S.chOpen.set(key, true); S.nearBottom = false; renderConv(); jumpTo(Number(seq)); return; }
  if (d.compare) { stop(); S.compare.has(d.compare) ? S.compare.delete(d.compare) : S.compare.add(d.compare); S.nearBottom = false; renderConv(); return; }
  if (d.askfull) { stop(); S.askFull.add(d.askfull); S.nearBottom = false; renderConv(); return; }
  if (d.filter) { stop(); S.filter = d.filter; S.nearBottom = false; renderConv(); renderPulse(); $('conv').scrollTop = 0; return; }
  if (d.goto) { stop(); goChap(d.goto); return; }
  if (d.tstep != null) { stop(); stepText(Number(d.tstep)); return; }
  if (d.listby) { stop(); setListBy(d.listby); return; }
  if (d.librefs != null) { stop(); openRefs(d.librefs); return; }
  if (d.side) { stop(); openSide(d.side); return; }
  if (d.switchmode) { stop(); keepDraft(); switchMode(d.switchmode); return; }
  if (d.mode) { stop(); if ($('optsPanel')) readOpts(); const o = S.newOpts || (S.newOpts = defaultOpts()); o.mode = d.mode; keepDraft(); renderNewBox(); previewRoute(); const b = $('box'); if (b) b.focus(); return; }
  if (d.projtoggle != null) { stop(); S.projClosed.has(d.projtoggle) ? S.projClosed.delete(d.projtoggle) : S.projClosed.add(d.projtoggle); pref('projClosed', JSON.stringify([...S.projClosed])); renderSessList(); return; }
  if (d.ask2) {
    stop(); const [from, seq] = d.ask2.split('|');
    const other = participants().filter((a) => a !== from && !(S.limits || {})[a]);
    if (!other.length) { toast('مفيش agent تاني متاح في المحادثة دي.', true); return; }
    keepDraft(); S.target = other[0]; S.replyTo = Number(seq);
    S.draft = `راجع رد ${LABEL[from]} ده لوحدك ومن غير ما تتأثر بيه: إيه الصح، وإيه الغلط أو الناقص، وإيه اللي كنت هتعمله بشكل مختلف؟`;
    renderComposer(); const b = $('box'); if (b) { b.focus(); b.setSelectionRange(b.value.length, b.value.length); }
    toast(`هتروح لـ ${LABEL[other[0]]} بس؛ غيّر من «لمين» لو عايز حد تاني.`); return;
  }
  if (d.target && !t.closest('.to')) { stop(); keepDraft(); S.target = d.target; renderComposer(); if (NARROW.matches) setWs(false, null, false); const b = $('box'); if (b) b.focus(); return; }
  switch (d.act) {
    case 'cmore': stop(); keepDraft(); S.cmore = !S.cmore; S.modePick = false; renderComposer(); return;
    case 'knowfull': stop(); S.knowFull = !S.knowFull; renderWs(true); return;
    case 'modepick': stop(); keepDraft(); S.modePick = !S.modePick; S.cmore = false; renderComposer(); return;
    case 'outtoggle': stop(); S.outOpen = !S.outOpen; S.nearBottom = false; renderConv(); return;
    case 'sidemore': stop(); S.sideAll = true; renderSessList(); return;
    case 'goclassic': stop(); goClassic(); return;
    case 'opts': closeCmore(); if (S.view === 'session') { stop(); keepDraft(); S.pop = !S.pop; renderComposer(); renderSessPop(true); } return;
    case 'steer': case 'aswork': case 'hold': closeCmore(); return;
    default:
  }
}, true);
$('goNew').onclick = () => { newConversation(); if (SMALL.matches) setSide(false); };
$('goPal').onclick = () => openPal();
$('goTheme').onclick = toggleTheme;
if ($('goText')) {
  $('goText').onclick = (ev) => { ev.stopPropagation(); toggleTextPop(); };
  document.addEventListener('click', (ev) => { const p = $('textPop'); if (p && !p.hidden && !p.contains(ev.target) && ev.target !== $('goText')) toggleTextPop(false); });
  document.addEventListener('keydown', (ev) => { if (ev.key === 'Escape' && $('textPop') && !$('textPop').hidden) toggleTextPop(false); });
}
$('goSettings').onclick = () => { openSettings(); if (SMALL.matches) setSide(false); };
$('goOutside').onclick = openOutside;
if ($('goTeams')) $('goTeams').onclick = openTeamsArea;
if ($('goLib')) $('goLib').onclick = () => { openLibrary(); if (SMALL.matches) setSide(false); };
outsideEvents();
$('sideHide').onclick = () => setSide(false);
$('sideShow').onclick = () => setSide(true);
$('btnInsp').onclick = () => setWs(!S.wsOpen);
$('btnMore').onclick = () => (S.moreOpen ? closeMore() : openMore());
$('wsClose').onclick = () => setWs(false, null, false);
$('scrim').onclick = () => { if ($('app').classList.contains('side-open')) setSide(false); else setWs(false, null, false); };
function goClassic() { try { localStorage.setItem('as.ui', 'classic'); } catch (_) {} location.href = '/' + (S.sid ? '#' + S.sid : ''); }
$('pal').onclick = (e) => { if (e.target === $('pal')) closePal(); };
$('modalClose').onclick = closeModal;
$('modalBg').onclick = (e) => { if (e.target === $('modalBg')) closeModal(); };
$('jump').onclick = () => { S.nearBottom = true; scrollBottom(); };
let tkT = null;
$('conv').addEventListener('scroll', () => {
  const c = $('conv'); const near = c.scrollHeight - c.scrollTop - c.clientHeight < 80;
  S.nearBottom = near; $('jump').hidden = near || !S.sid;
  if (!tkT) tkT = requestAnimationFrame(() => { tkT = null; trackChapter(); });
});
$('scrub').addEventListener('mouseover', (e) => {
  const b = e.target.closest('.tick'); const tip = $('scrubTip');
  if (!b) { tip.hidden = true; return; }
  tip.textContent = b.dataset.tip; tip.hidden = false;
  const r = b.getBoundingClientRect(), w = tip.offsetWidth;
  tip.style.top = Math.max(8, r.top + r.height / 2 - tip.offsetHeight / 2) + 'px';
  tip.style.left = (document.documentElement.dir === 'ltr' ? r.right + 10 : r.left - w - 10) + 'px';
});
$('scrub').addEventListener('mouseleave', () => { $('scrubTip').hidden = true; });
document.addEventListener('keydown', (ev) => {
  const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(ev.target.tagName);
  if ((ev.ctrlKey || ev.metaKey) && !ev.shiftKey && ev.key.toLowerCase() === 'b') { ev.preventDefault(); toggleSide(); return; }
  if ((ev.ctrlKey || ev.metaKey) && !ev.shiftKey && ev.key.toLowerCase() === 'i' && S.view === 'session') { ev.preventDefault(); setWs(!S.wsOpen); return; }
  if (ev.altKey && (ev.key === 'ArrowUp' || ev.key === 'ArrowDown') && S.view === 'session') {
    ev.preventDefault();
    const keys = [...document.querySelectorAll('.chap')].map((el) => el.dataset.key);
    const i = Math.max(0, keys.indexOf(S.curChap));
    const k = keys[Math.min(keys.length - 1, Math.max(0, i + (ev.key === 'ArrowDown' ? 1 : -1)))];
    if (k) goChap(k); return;
  }
  if (ev.key === 'Escape') {
    const focusedVisitor = document.activeElement?.closest('.companion-visitor');
    if (focusedVisitor?.dataset.id) { dismissVisitor(focusedVisitor.dataset.id, true); ev.stopPropagation(); return; }
    if (VISITORS.openCompact) { VISITORS.openCompact = false; renderCompanion(); ev.stopPropagation(); return; }
    if (S.moreOpen) { closeMore(); ev.stopPropagation(); return; }
    if (S.cmore) { closeCmore(); ev.stopPropagation(); return; }
    if (SMALL.matches && $('app').classList.contains('side-open')) { setSide(false); ev.stopPropagation(); return; }
  }
  if (!typing && ev.key === '/' && S.view !== 'settings') { const b = $('box'); if (b) { ev.preventDefault(); b.focus(); } }
}, true);
document.addEventListener('toggle', (ev) => { const d = ev.target; if (d && d.dataset && d.dataset.dk) { if (d.open) S.detOpen.add(d.dataset.dk); else S.detOpen.delete(d.dataset.dk); } }, true);
document.addEventListener('change', (ev) => {
  if (ev.target.id === 'optMode' && S.newOpts) document.querySelectorAll('.mode').forEach((b) => { const on = b.dataset.mode === S.newOpts.mode; b.classList.toggle('on', on); b.setAttribute('aria-checked', String(on)); });
  if (ev.target.id === 'chapJump' && ev.target.value) { const k = ev.target.value; S.chOpen.set(k, true); renderConv(); goChap(k); ev.target.value = ''; }
});
NARROW.addEventListener('change', () => setWs(S.wsOpen && !NARROW.matches, null, false));
SMALL.addEventListener('change', () => { $('app').classList.remove('side-open'); if (!SMALL.matches) setSide(pref('side') !== '0'); });
// ---------------------------------------------------------------- voice mode
// Hands-free: listens all the time while on; a phrase ends after ~0.9 s of silence; the recording (16 kHz WAV) goes to
// the LOCAL speech worker; the text is sent as a normal message (mentions work by voice too). Replies are spoken in
// each agent's own voice in arrival order. Speaking while an agent talks stops it (barge-in).
const VM = { hold: new Set(), on: false, state: 'off', fromSeq: 0, queue: [], playing: null, preview: null, level: 0, ctx: null, stream: null, node: null,
  buf: [], pre: [], hearing: false, loud: 0, quiet: 0, floor: 0.01, speaker: '', interimAt: 0, interimBusy: false, interimText: '', specLen: 0, specPromise: null };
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
VM.requestListen = function (chunks, interim = false) {
  const wav = encodeWav16k(chunks, VM.ctx.sampleRate);
  const fd = new FormData(); fd.append('file', new Blob([wav], { type: 'audio/wav' }), 'speech.wav');
  if (S.sid) fd.append('session_id', S.sid);
  if (interim) fd.append('interim', '1');
  return api('/api/voice/listen', { method: 'POST', body: fd });
};
VM.livePreview = function () {
  if (!VM.hearing || VM.interimBusy || !VM.ctx || !VM.buf.length) return;
  VM.interimBusy = true; VM.interimAt = Date.now();
  const snap = VM.buf.slice();
  VM.requestListen(snap, true).then((r) => {
    const t = (r && r.text || '').trim();
    if (t && r.reason !== 'silence' && VM.hearing) {
      VM.interimText = t;
      const b = $('box');
      if (b) { b.value = t; b.style.height = 'auto'; b.style.height = Math.min(b.scrollHeight, 220) + 'px'; b.setAttribute('dir', dirOf(t) === 'rtl' ? 'rtl' : 'auto'); }
    }
  }).catch(() => {}).finally(() => { VM.interimBusy = false; });
};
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
  VM.interimText = ''; VM.specLen = 0; VM.specPromise = null;
  rerenderInput();
};
VM.stop = function () {
  VM.on = false; VM.state = 'off'; VM.stopPlayback(); VM.queue = []; VM.hold.clear();
  try { VM.node && VM.node.disconnect(); } catch (_) {}
  try { VM.ctx && VM.ctx.close(); } catch (_) {}
  if (VM.stream) VM.stream.getTracks().forEach((t) => t.stop());
  VM.stream = VM.ctx = VM.node = null; VM.hearing = false; VM.buf = []; VM.pre = [];
  VM.interimText = ''; VM.specLen = 0; VM.specPromise = null;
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
  if (rms > thr) { VM.loud += step; VM.quiet = 0; VM.specLen = 0; VM.specPromise = null; } else { VM.quiet += step; if (!VM.hearing) VM.loud = 0; }
  if (!VM.hearing && VM.loud > 0.16) {
    VM.hearing = true; VM.buf = VM.pre.slice(); VM.pre = []; VM.state = 'hearing';
    VM.interimText = ''; VM.interimAt = Date.now(); VM.specLen = 0; VM.specPromise = null;
    if (speaking) { VM.stopPlayback(); VM.queue = []; VM.hold.clear(); }                      // barge-in: Tarek talks, the agent stops
  }
  if (VM.hearing) {
    VM.buf.push(chunk);
    const dur = VM.buf.length * step;
    if (dur >= 0.65 && Date.now() - VM.interimAt >= 850 && !VM.interimBusy && VM.quiet < 0.18) VM.livePreview();
    if (VM.quiet >= 0.18 && dur > 0.45 && !VM.specPromise) {
      VM.specLen = VM.buf.length;
      VM.specPromise = VM.requestListen(VM.buf.slice(), false).catch(() => null);
    }
    if ((VM.quiet > 0.48 && dur > 0.45) || dur > 30) { const b = VM.buf; VM.buf = []; VM.hearing = false; VM.loud = 0; VM.finish(b); }
  }
};
VM.finish = async function (chunks) {
  VM.state = 'thinking'; voiceRefresh();
  try {
    let r = null;
    if (VM.specPromise && Math.abs(chunks.length - VM.specLen) <= 10) {
      r = await VM.specPromise;
    }
    VM.specPromise = null; VM.specLen = 0;
    if (!r) r = await VM.requestListen(chunks, false);
    const text = ((r && r.text) || VM.interimText || '').trim();
    VM.interimText = '';
    if (text && (!r || r.reason !== 'silence')) {
      S.spokenNext = true;
      if ($('box')) $('box').value = text;
      const ok = S.sid && S.view === 'session' ? await sendMessage() : await startSession();
      if (ok) {
        fetch('/api/voice/ack', { method: 'POST', headers: { 'X-Studio-Token': TOKEN, 'Content-Type': 'application/json' }, body: JSON.stringify({ text, session_id: S.sid || '' }) })
          .then((res) => (res.status === 200 ? res.blob() : null))
          .then((blob) => { if (blob && VM.on && !VM.playing && !VM.queue.length) { const au = new Audio(URL.createObjectURL(blob)); VM.preview = au; au.play().catch(() => {}); } })
          .catch(() => {});
      }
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
    const limit = out.length ? 260 : 85;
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
  if (VM.preview) { try { VM.preview.pause(); } catch (_) {} VM.preview = null; }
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
function renderAll() { renderHeader(); renderConv(); if (S.view === 'session' && S.sid) renderComposer(); if (S.view === 'home') renderHome(); renderWs(); tickElapsed(); renderCompanion(); }
(async function init() {
  $('companionPeek')?.addEventListener('click', (e) => {
    e.stopPropagation();
    companionClick(e.currentTarget);
  });
  $('companion')?.addEventListener('click', (e) => {
    const button = e.target.closest('button');
    // 14-Nov: stop the click only when the figure handled it itself (close, tip); "Open file", "View result" and
    // "View activity" are handled by the page, and stopping them here made those buttons do nothing
    if (button && companionClick(button)) e.stopPropagation();
  });
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) {
      for (const v of VISITORS.active) {
        if (v.timer) { clearInterval(v.timer); v.timer = null; }
      }
    } else {
      for (const v of VISITORS.active) {
        startPoseTimer(v);
      }
    }
  });
  const companionLayout = new ResizeObserver(renderCompanion);
  for (const id of ['vSession', 'conv', 'inner']) companionLayout.observe($(id));
  window.addEventListener('resize', renderCompanion, { passive: true });
  if (window.ResizeObserver && $('conv')) new ResizeObserver(() => { if (VISITORS.active.length) renderCompanion(); }).observe($('conv'));
  if (!SMALL.matches) setSide(pref('side') !== '0');
  S.wsOpen = !NARROW.matches && pref('insp') === '1';
  setView('home');
  renderAll();
  loadHealth();
  await loadSessions();
  const sid = location.hash.slice(1) || new URLSearchParams(location.search).get('sid');
  if (sid && S.sessions.some((s) => s.id === sid)) openSession(sid, false);
  setInterval(() => { if (!S.sid || !(S.sess && S.sess.live && S.sess.live.busy)) loadSessions(); }, 15000);
})();

// ---------------------------------------------------------------- 09-Nov settings: lists, privacy, backups, references
function lineList(v) { return Array.isArray(v) ? v.map((x) => String(x).trim()).filter(Boolean) : String(v || '').split(/[\n,،]/).map((x) => x.trim()).filter(Boolean); }
function mcpAll(sc) { const m = (sc && sc.mcp) || {}; return [...new Set(Object.values(m).flat())].join(', '); }
function projOut(p) {
  const sc = p.scope || {}, out = { name: p.name, criteria: p.criteria || '' }, s2 = {};
  const folders = lineList(sc.folders), mcp = lineList(sc.mcp_all);
  if (folders.length) s2.folders = folders;
  if (sc.web === 'true' || sc.web === 'false') s2.web = sc.web === 'true';
  if (mcp.length) s2.mcp = Object.fromEntries(AGENTS.map((a) => [a, mcp]));
  if (String(sc.external || '').trim()) s2.external = String(sc.external).trim();
  if (String(sc.decide || '').trim()) s2.decide = String(sc.decide).trim();
  if (Object.keys(s2).length) out.scope = s2;
  return out;
}
function fmtBytes(n) { n = Number(n || 0); if (n < 1024) return `${n} بايت`; if (n < 1048576) return `${(n / 1024).toFixed(0)} ك.ب`; if (n < 1073741824) return `${(n / 1048576).toFixed(1)} م.ب`; return `${(n / 1073741824).toFixed(2)} ج.ب`; }
const LEVEL_AR = { 'not retained': ['مابيتحفظش', 'ok'], 'processed locally': ['بيتحفظ على الجهاز', 'warn'], 'kept by the agent': ['الـ agent بيحتفظ بيه', 'warn'], 'sent out': ['بيخرج من الجهاز', 'bad'] };
async function loadPrivacy() {
  if (!$('privBox')) return;
  const [g, st, bk] = await Promise.all([api('/api/privacy').catch(() => null), api('/api/storage').catch(() => null), api('/api/backups').catch(() => null)]);
  const box = $('privBox'), sb = $('storeBox'); if (!box || !sb) return;
  box.innerHTML = !g ? '<p class="sub">مقدرتش أقرا ضمانات الخصوصية.</p>' : `<div class="set-row col"><div class="set-txt"><b>المحادثة الحساسة بتضمن إيه بالظبط</b><span>كل سطر اتراجع على الكود. «مابيتحفظش» حاجة، و«بيتحفظ على الجهاز» حاجة تانية.</span></div>
    <ul class="privlist">${(g.areas || []).map((x) => { const l = LEVEL_AR[x.level] || [x.level, 'mute']; return `<li><span class="badge ${l[1]}">${esc(l[0])}</span> <b dir="ltr">${esc(x.area)}</b><div class="sub" dir="ltr">${esc(x.detail)}</div></li>`; }).join('')}</ul></div>`;
  const tot = (st && st.totals) || {};
  sb.innerHTML = `<div class="set-row col"><div class="set-txt"><b>النسخ الاحتياطي</b><span>بيشمل المحادثات العادية بس. المحادثات الحساسة وملفاتها مابتتنسخش، ومفيش أي مفاتيح دخول في النسخة.</span></div>
      <div class="addrow"><button class="tbtn pri" type="button" data-act="backupnow">اعمل نسخة دلوقتي</button>${bk && bk.root ? `<span class="sub mono" dir="ltr">${esc(bk.root)}</span>` : ''}</div>
      ${((bk && bk.backups) || []).slice(0, 8).map((b) => `<div class="tplrow"><b dir="ltr">${esc(b.name)}</b><span>${esc(`${b.sessions ?? 0} محادثة · ${fmtBytes(b.bytes)}`)}${b.sensitive_sessions_excluded ? esc(` · من غير ${b.sensitive_sessions_excluded} حساسة`) : ''}</span><button class="tbtn" type="button" data-bkverify="${esc(b.name)}">اتأكد منها</button></div>`).join('') || '<p class="sub">لسه مفيش نسخ.</p>'}</div>
    <div class="set-row col"><div class="set-txt"><b>المساحة</b><span>${esc(`فولدر البيانات: ${fmtBytes(tot.data_folder_bytes)} · قواعد البيانات: ${fmtBytes(tot.databases_bytes)}`)}</span></div>
      ${((st && st.sessions) || []).slice(0, 6).map((x) => `<div class="tplrow"><b dir="auto">${esc(x.title || x.id)}</b><span>${esc(fmtBytes((x.files_bytes || 0) + (x.content_bytes || 0)))}</span>${x.files_bytes ? `<button class="tbtn stop" type="button" data-delfiles="${esc(x.id)}">امسح ملفاتها</button>` : ''}</div>`).join('')}</div>`;
}
function delFilesDialog(sid) {
  modal('امسح ملفات المحادثة دي', `<p>المحادثة نفسها بتفضل؛ اللي بيتمسح الملفات بس. المسح مابيترجعش.</p>
    <label class="chk"><input type="checkbox" id="dfDeliv" checked> الملفات اللي الـ agents عملوها</label>
    <label class="chk"><input type="checkbox" id="dfUp"> المرفقات اللي إنت رفعتها (لو مش مستخدمة في محادثة تانية)</label>
    <p class="sub">نسخ الـ agents نفسهم من المحادثة (زي تاريخ agy) مش في إيد البرنامج يمسحها.</p>`,
  `<button class="btn primary" type="button" data-delfilesgo="${esc(sid)}">امسح</button><button class="btn" type="button" data-act="closemodal">إلغاء</button>`);
}
const REF_KIND = { document: 'مستند', decision: 'قرار', terminology: 'مصطلحات', template: 'قالب', guideline: 'إرشادات' };
const REF_ST = { current: ['ساري', 'ok'], superseded: ['اتبدل بأحدث', 'mute'], withdrawn: ['اتسحب', 'mute'], needs_review: ['محتاج مراجعة', 'warn'] };
async function openRefs(project) {
  S.refsProj = project;
  modal(project === '*' ? 'المراجع العامة (لكل المحادثات)' : `المراجع المعتمدة: ${project}`, '<p class="sub">بيحمّل…</p>', '<button class="btn" type="button" data-act="closemodal">اقفل</button>');
  await drawRefs();
}
async function drawRefs(sup) {
  const p = S.refsProj; let r;
  try { r = await api(`/api/projects/${encodeURIComponent(p)}/references`); } catch (e) { $('modalBody').innerHTML = `<p class="sub">${esc(e.message)}</p>`; return; }
  const list = r.references || [];
  $('modalBody').innerHTML = `<p class="sub">الـ agents بياخدوا المراجع السارية بس. لو فيه مرجعين ساريين لنفس الموضوع، البرنامج مابيختارش بينهم وبيقول للـ agents إن فيه تعارض.</p>
    ${(r.conflicts || []).map((c) => `<div class="tm-err">${esc(`تعارض محتاج قرارك: ${c.titles.join(' / ')}`)}</div>`).join('')}
    <ul class="reflist">${list.map((x) => { const st = REF_ST[x.status] || [x.status, 'mute']; return `<li><span class="badge ${st[1]}">${esc(st[0])}</span> <b dir="auto">${esc(x.title)}</b>${x.version ? ` <span class="sub">${esc(x.version)}</span>` : ''} <span class="sub">${esc(REF_KIND[x.kind] || x.kind)}</span>
      ${x.status === 'current' ? `<button class="lnk" type="button" data-refnew="${esc(x.id)}">نسخة أحدث</button> <button class="lnk" type="button" data-refwd="${esc(x.id)}">اسحبه</button>` : ''}</li>`; }).join('') || '<li class="sub">مفيش مراجع لسه.</li>'}</ul>
    <fieldset class="refform"><legend>${sup ? 'نسخة أحدث بتحل محل القديمة' : 'مرجع جديد'}</legend>
      <label class="fld">النوع<select id="refKind">${Object.entries(REF_KIND).map(([k, l]) => `<option value="${k}">${l}</option>`).join('')}</select></label>
      <label class="fld">العنوان<input id="refTitle" type="text" dir="auto"></label>
      <label class="fld">النسخة أو التاريخ<input id="refVer" type="text" dir="auto"></label>
      <label class="fld">المحتوى أو الملخص<textarea id="refBody" rows="4" dir="auto"></textarea></label>
      <label class="fld">مسار الملف (اختياري)<input id="refPath" type="text" dir="ltr"></label>
      <button class="btn primary" type="button" data-refsave="${esc(sup || '')}">احفظ المرجع</button></fieldset>`;
  if (sup) { const o = list.find((x) => x.id === sup); if (o) { $('refKind').value = o.kind; $('refTitle').value = o.title; } }
}
async function saveRef(sup) {
  const title = ($('refTitle').value || '').trim();
  if (!title) { toast('اكتب عنوان للمرجع', true); return; }
  try {
    await post(`/api/projects/${encodeURIComponent(S.refsProj)}/references`, { kind: $('refKind').value, title, version: $('refVer').value, content: $('refBody').value, path: $('refPath').value, supersedes: sup || null });
    toast(sup ? 'النسخة الجديدة بقت السارية' : 'المرجع اتضاف'); await drawRefs();
  } catch (e) { toast(e.message, true); }
}

// ---------------------------------------------------------------- 11-Nov "while you were away" (Tarek: "ضيف 2")
// What moved in this conversation since he last looked at it, counted from its own record (no agent call).
const AWAY_MIN_S = 600;
function awayCompute(seen, evs, s) {
  if (!seen || !seen.seq || !seen.at || Date.now() / 1000 - seen.at < AWAY_MIN_S) return null;
  const fresh = evs.filter((e) => e.seq > seen.seq);
  const replies = fresh.filter((e) => e.type === 'agent.message' && e.body && e.body.text);
  const files = [...new Set(fresh.filter((e) => e.type === 'artifact.created' && e.meta && e.meta.name).map((e) => e.meta.name))];
  const fails = fresh.filter((e) => ['task.failed', 'task.timeout', 'runtime.error'].includes(e.type));
  const needs = fresh.filter((e) => e.type === 'task.blocked' && e.meta && e.meta.needs === 'you');
  if (!replies.length && !files.length && !fails.length && !needs.length) return null;
  const by = {};
  replies.forEach((e) => { const a = e.sender; (by[a] = by[a] || { n: 0, last: '' }).n += 1; by[a].last = stripContract(e.body.text); });
  const first = (replies[0] || fresh.find((e) => e.type !== 'output.chunk') || fresh[0]);
  return { since: seen.at, firstSeq: first ? first.seq : 0, by, files, fails: fails.length, needs: needs.length,
    final: fresh.some((e) => e.type === 'final.result'), waiting: ['awaiting_confirmation', 'blocked', 'paused'].includes((s || {}).status) || pendingProposals().length > 0 };
}
function gist(t) { const l = String(t || '').split('\n').map((x) => x.replace(/^[#>*\-\s]+/, '').replace(/\*\*/g, '').trim()).find((x) => x.length > 3) || ''; return l.length > 150 ? l.slice(0, 150) + '…' : l; }
function awayHtml() {
  const a = S.away; if (!a || a.sid !== S.sid) return '';
  const d = a.data, who = Object.keys(d.by);
  const mins = Math.max(1, Math.round((Date.now() / 1000 - d.since) / 60));
  const ago = mins < 60 ? nAr(mins, 'دقيقة واحدة', 'دقيقتين', 'دقايق', 'دقيقة') : (() => { const h = Math.floor(mins / 60), m = mins % 60; return nAr(h, 'ساعة واحدة', 'ساعتين', 'ساعات', 'ساعة') + (m ? ' و' + nAr(m, 'دقيقة واحدة', 'دقيقتين', 'دقايق', 'دقيقة') : ''); })();
  const rows = [];
  if (d.needs || d.waiting) rows.push(`<li class="aw-need"><b>مستني قرارك:</b> ${d.needs ? esc(nAr(d.needs, 'agent وقف وطلب رأيك', 'اتنين agents وقفوا وطلبوا رأيك', 'agents وقفوا وطلبوا رأيك', 'agent وقف وطلب رأيك')) : 'فيه حاجة في المحادثة دي محتاجة موافقتك'}</li>`);
  if (d.final) rows.push('<li><b>الإجابة النهائية اتكتبت أو اتحدّثت.</b></li>');
  who.forEach((x) => rows.push(`<li>${av(x)}<span><b>${esc(LABEL[x] || x)}</b> ${esc(nAr(d.by[x].n, 'رد مرة', 'رد مرتين', 'ردود', 'رد'))}: <span dir="auto">${esc(gist(d.by[x].last))}</span></span></li>`));
  if (d.files.length) rows.push(`<li><b>ملفات جديدة أو اتعدّلت (${d.files.length}):</b> <span dir="ltr">${esc(d.files.slice(0, 6).join(', '))}</span>${d.files.length > 6 ? ' …' : ''}</li>`);
  if (d.fails) rows.push(`<li class="aw-fail"><b>مشاكل:</b> ${esc(nAr(d.fails, 'مكالمة واحدة فشلت أو خلص وقتها', 'مكالمتين فشلوا أو خلص وقتهم', 'مكالمات فشلت أو خلص وقتها', 'مكالمة فشلت أو خلص وقتها'))}</li>`);
  return `<aside class="away" aria-label="اللي حصل وإنت مش موجود"><div class="aw-h"><b>اللي حصل من آخر مرة شفتها</b><span class="sub">بقالك بعيد عنها ${esc(ago)}</span>
    <button class="lnk" type="button" data-jump="${d.firstSeq}">روح لأول جديد</button><button class="lnk" type="button" data-act="awayok">تمام</button></div><ul>${rows.join('')}</ul></aside>`;
}
let seenT = 0;
function markSeen(now) {
  if (!S.sid || S.view !== 'session' || !S.lastSeq) return;
  clearTimeout(seenT);
  const go = () => { if (!document.hasFocus() || !S.sid) return; const sid = S.sid, seq = S.lastSeq; post(`/api/sessions/${sid}/seen`, { seq }).then((r) => { if (S.sid === sid) S.seenBase = r; }).catch(() => {}); };
  if (now) go(); else seenT = setTimeout(go, 8000);
}
function awayCheck() {
  if (!S.sid || !S.sess) return;
  const d = awayCompute(S.seenBase, S.events, S.sess);
  if (d) { S.away = { sid: S.sid, data: d }; renderConv(); }
  markSeen(true);
}
window.addEventListener('focus', () => { if (S.view === 'session') awayCheck(); });

// ---------------------------------------------------------------- 11-Nov side chat (Tarek: "ارد على كل موديل بشكل برايفيت")
// A private note to one agent: outside the conversation, the other agents never see it; the agent keeps it in mind.
function sideThread(a) { return S.events.filter((e) => (e.type === 'side.message' || e.type === 'side.failed') && e.meta && e.meta.agent === a); }
function sideRows(a) {
  const th = sideThread(a), last = th[th.length - 1];
  const rows = th.map((e) => {
    if (e.type === 'side.failed') return `<div class="sd fail">ماقدرش يرد دلوقتي. ملاحظتك محفوظة وهتوصله مع مكالمته الجاية.</div>`;
    const mine = e.sender === 'you', txt = (e.body && e.body.text) || '';
    return `<div class="sd ${mine ? 'me' : 'ag'}"><b>${mine ? 'إنت' : esc(LABEL[a] || a)}</b><div dir="auto">${mine ? esc(txt) : rich(txt)}</div>${mine && e.meta.queued ? '<span class="sub">هو شغال دلوقتي، فهتوصله مع مكالمته الجاية من غير رد هنا.</span>' : ''}</div>`;
  }).join('');
  const waiting = last && last.type === 'side.message' && last.sender === 'you' && !last.meta.queued;
  return (rows || '<p class="sub">لسه مفيش كلام جانبي معاه في المحادثة دي.</p>') + (waiting ? `<div class="sd ag wait"><b>${esc(LABEL[a] || a)}</b><div class="sub">بيكتب رده…</div></div>` : '');
}
function openSide(a) {
  if (!S.sid || !LABEL[a]) return;
  S.sideAgent = a;
  modal(`دردشة جانبية مع ${LABEL[a]}`, `<p class="sub">الكلام هنا بينك وبين ${esc(LABEL[a])} بس. باقي الـ agents مش بيشوفوه، ومش بيتضاف للمحادثة ولا بيغيّر مسارها. ${esc(LABEL[a])} بياخده في اعتباره في شغله الجاي.</p>
    <div class="sdlist" id="sdThread">${sideRows(a)}</div>
    <label class="fld">ملاحظتك الخاصة<textarea id="sideText" rows="3" dir="auto" placeholder="وضّحله حاجة، صحّحله فهم، أو اشكره…"></textarea></label>`,
  '<button class="btn primary" type="button" data-act="sidesend">ابعت له بس</button><button class="btn" type="button" data-act="closemodal">اقفل</button>');
  const l = $('sdThread'); if (l) l.scrollTop = l.scrollHeight;
  const t = $('sideText'); if (t) t.focus();
}
function sideRedraw(a) {
  const l = $('sdThread');
  if (!l || S.sideAgent !== a || !$('modalBg').classList.contains('open')) return;
  l.innerHTML = sideRows(a); l.scrollTop = l.scrollHeight;
}
async function sideSend() {
  const t = $('sideText'), a = S.sideAgent, text = ((t && t.value) || '').trim();
  if (!a || !text) { toast('اكتب ملاحظتك الأول', true); return; }
  try { t.value = ''; await post(`/api/sessions/${S.sid}/side`, { agent: a, text }); sidePoll(a, S.sid, 0); } catch (e) { t.value = text; toast(e.message, true); }
}
// a finished conversation has no live stream, so the side window fetches its own new events until the reply is in
async function sidePoll(a, sid, n) {
  if (S.sid !== sid) return;
  try {
    const r = await api(`/api/sessions/${sid}/events?after=${S.lastSeq}`);
    for (const e of (Array.isArray(r) ? r : r.events || [])) { if (e.seq > S.lastSeq) { S.lastSeq = e.seq; S.events.push(e); } }
  } catch (_) {}
  sideRedraw(a);
  const th = sideThread(a), last = th[th.length - 1];
  if (n < 150 && last && last.type === 'side.message' && last.sender === 'you' && !last.meta.queued) setTimeout(() => sidePoll(a, sid, n + 1), 2000);
}

// ---------------------------------------------------------------- 11-Nov library (Tarek: knowledge base -> "نفذ")
// One window with everything agents rely on as reference: the SAP extract in use, general references (project "*"),
// each project's references and the house rules. Only current references reach agents.
function refLine(x) {
  const st = REF_ST[x.status] || [x.status, 'mute'];
  return `<li data-libtext="${esc((x.title + ' ' + (x.content || '') + ' ' + (x.version || '')).toLowerCase())}"><span class="badge ${st[1]}">${esc(st[0])}</span> <b dir="auto">${esc(x.title)}</b>${x.version ? ` <span class="sub">${esc(x.version)}</span>` : ''} <span class="sub">${esc(REF_KIND[x.kind] || x.kind)}${x.ref_date ? ` · <span dir="ltr">${esc(x.ref_date)}</span>` : ''}</span>${x.content ? `<div class="sub libc" dir="auto">${esc(x.content.slice(0, 220))}${x.content.length > 220 ? '…' : ''}</div>` : ''}</li>`;
}
async function openLibrary() {
  modal('المكتبة', '<p class="sub">بيحمّل…</p>', '<button class="btn" type="button" data-act="closemodal">اقفل</button>');
  document.querySelector('.modal').classList.add('wide');
  let r;
  try { r = await api('/api/library'); } catch (e) { $('modalBody').innerHTML = `<p class="sub">${esc(e.message)}</p>`; return; }
  const by = {}; (r.references || []).forEach((x) => { (by[x.project] = by[x.project] || []).push(x); });
  const names = [...new Set([...(r.projects || []), ...Object.keys(by)])].filter((p) => p !== '*');
  const sec = (title, note, list, proj) => `<section class="libsec"><div class="libh"><h4 dir="auto">${esc(title)}</h4><button class="tbtn" type="button" data-librefs="${esc(proj)}">أضف أو عدّل</button></div>${note ? `<p class="sub">${esc(note)}</p>` : ''}
    <ul class="reflist">${(list || []).map(refLine).join('') || '<li class="sub libempty">مفيش مراجع هنا لسه.</li>'}</ul></section>`;
  $('modalBody').innerHTML = `<p class="sub">ده كل اللي الـ agents بيعتمدوا عليه كمرجع. المراجع السارية بس هي اللي بتوصلهم، وإنت الوحيد اللي بيضيف أو يعتمد.</p>
    <input id="libQ" type="search" dir="auto" placeholder="دوّر في المراجع" aria-label="دوّر في المراجع">
    <section class="libsec"><div class="libh"><h4>بيانات SAP المعتمدة</h4></div>
      ${r.sap ? `<div class="libsap"><b>نسخة <span dir="ltr">${esc(r.sap.date)}</span></b><span class="sub" dir="ltr">${esc(r.sap.file)}</span><span class="sub">أحدث ملف في فولدر SAP. الـ agents بيتقالهم التاريخ ده، وبيذكروه لما يستخدموا أرقام الموظفين.</span></div>`
    : '<p class="sub">مش لاقي ملف SAP في الفولدر المعتاد.</p>'}</section>
    ${sec('مراجع عامة', 'بتتطبّق على كل المحادثات، بمشروع أو من غير.', by['*'], '*')}
    ${names.map((p) => sec(`مشروع: ${p}`, '', by[p], p)).join('')}
    <section class="libsec"><div class="libh"><h4>قواعد البيت</h4></div><p class="sub">بتتبعت لكل agent، وكل ملف بيتراجع عليها تلقائي.</p><pre class="librules" dir="ltr">${esc(r.house_rules || '')}</pre></section>`;
  const q = $('libQ');
  if (q) q.addEventListener('input', () => {
    const t = q.value.trim().toLowerCase();
    document.querySelectorAll('#modalBody [data-libtext]').forEach((li) => { li.hidden = !!t && !li.dataset.libtext.includes(t); });
  });
}
function saveRefDialog(text, title) {
  const s = S.sess; if (!s || !text) return;
  if (s.sensitive || s.retention === 'ephemeral') { toast('المحادثة الحساسة مبتتحفظش كمرجع ولا في الذاكرة.', true); return; }
  const proj = (s.project || '').trim();
  modal('احفظها كمرجع', `<p class="sub">المرجع بيتحفظ بقرارك إنت، والـ agents هياخدوه في الشغل الجاي كمعلومة معتمدة. راجع النص قبل الحفظ.</p>
    <label class="fld">العنوان<input id="srTitle" type="text" dir="auto" maxlength="200" value="${esc(title || '')}"></label>
    <label class="fld">يتطبّق على<select id="srScope">${proj ? `<option value="${esc(proj)}">مشروع: ${esc(proj)}</option>` : ''}<option value="*">كل المحادثات (مرجع عام)</option></select></label>
    <label class="fld">النوع<select id="srKind">${Object.entries(REF_KIND).map(([k, l]) => `<option value="${k}"${k === 'decision' ? ' selected' : ''}>${l}</option>`).join('')}</select></label>
    <label class="fld">المحتوى<textarea id="srBody" rows="9" dir="auto">${esc(text.slice(0, 20000))}</textarea></label>`,
  '<button class="btn primary" type="button" data-act="srsave">احفظ المرجع</button><button class="btn" type="button" data-act="closemodal">إلغاء</button>');
}
async function saveRefFromDialog() {
  const title = ($('srTitle').value || '').trim();
  if (!title) { toast('اكتب عنوان للمرجع', true); return; }
  try {
    await post(`/api/sessions/${S.sid}/reference`, { title, scope: $('srScope').value, kind: $('srKind').value, content: $('srBody').value });
    closeModal(); toast('اتحفظ في المكتبة');
  } catch (e) { toast(e.message, true); }
}

// ---------------------------------------------------------------- 09-Nov teams: the Teams area and a running team
function teamsCtx() {
  return { api, toast, lang: document.documentElement.lang === 'en' ? 'en' : 'ar',
    openSession: (sid) => { openSession(sid); } };
}
function openTeamsArea() {
  setView('teams'); if (SMALL.matches) setSide(false);
  openTeams($('vTeams'), teamsCtx());
}
let teamRunAt = 0, teamRunTimer = null;
async function loadTeamRun() {
  const now = Date.now();
  if (now - teamRunAt < 1200) { clearTimeout(teamRunTimer); teamRunTimer = setTimeout(loadTeamRun, 1300); return; }
  teamRunAt = now;
  const sid = S.sid, box = $('teamRunBox'); if (!sid || !box) return;
  try {
    const run = await api(`/api/sessions/${encodeURIComponent(sid)}/team`);
    if (S.sid === sid && $('teamRunBox')) renderTeamRun($('teamRunBox'), { ...run, session_id: sid }, teamsCtx());
    if (run.status === 'running') { clearTimeout(teamRunTimer); teamRunTimer = setTimeout(() => { if (S.wsTab === 'team' && S.sid === sid) loadTeamRun(); }, 2500); }
  } catch (e) { if ($('teamRunBox')) $('teamRunBox').innerHTML = `<p class="sub">${esc(e.message)}</p>`; }
}
// 09-Nov: the model a call was asked to use (dispatch record) next to the model the agent reported running
function askedModel(tid) { const e = (S.events || []).find((x) => x.type === 'assignment.dispatched' && x.task_id === tid); return ((e && e.meta) || {}).model || ''; }
function sameModel(asked, actual) { const a = String(asked).toLowerCase().replace(/\s*\(.*\)$/, ''), b = String(actual).toLowerCase(); return !a || b.includes(a) || a.includes(b); }

// ---------------------------------------------------------------- 09-Nov files: change only this part, native diffs
const TEDIT_RX = /\.(docx|xlsx|pptx|md|txt|csv|json|py|html|css|js|png|jpe?g)$/i;
function clip2(v) { return (v != null && typeof v === 'object' ? JSON.stringify(v) : String(v ?? '')).slice(0, 220); }
async function nativeDiff(newId, oldId) {
  try {
    const r = await api(`/api/artifacts/${encodeURIComponent(newId)}/diff?against=${encodeURIComponent(oldId)}`);
    const ch = r.changes || [];
    modal(`${(r.new || {}).name || ''}: v${(r.old || {}).version} ← v${(r.new || {}).version}`,
      `<p class="sub" dir="ltr">${esc(r.summary || r.error || '')}</p><ul class="ndiff">${ch.map((c) => `<li><b dir="ltr">${esc(c.kind || '')}</b> <span dir="ltr">${esc([c.sheet, c.cell, c.index != null ? '#' + (Number(c.index) + 1) : '', c.property].filter((x) => x != null && x !== '').join(' '))}</span>
        ${c.old != null || c.new != null ? `<div dir="auto"><span class="del">${esc(clip2(c.old))}</span> ← <span class="add">${esc(clip2(c.new))}</span></div>` : ''}${c.note ? `<div class="sub" dir="ltr">${esc(c.note)}</div>` : ''}</li>`).join('')}</ul>${r.truncated ? '<p class="sub">فيه تغييرات أكتر من اللي ظاهرة هنا.</p>' : ''}`);
    document.querySelector('.modal').classList.add('wide');
  } catch (e) { toast(e.message, true); }
}
async function teditDialog(aid) {
  const a = ((S.sess && S.sess.artifacts) || []).find((x) => x.id === aid) || {};
  modal(`غيّر جزء بس: ${a.name || ''}`, '<p class="sub">بيحمّل…</p>', '<button class="btn" type="button" data-act="closemodal">إلغاء</button>');
  let o;
  try { o = await api(`/api/artifacts/${encodeURIComponent(aid)}/outline`); } catch (e) { $('modalBody').innerHTML = `<p class="sub">${esc(e.message)}</p>`; return; }
  S.tedit = { aid, fmt: o.format };
  let pick = '';
  if (o.format === 'docx') pick = `<label class="fld">الفقرة<select id="teLoc">${(o.paragraphs || []).map((p, i) => `<option value="${p.index ?? i}">${esc(`${(p.index ?? i) + 1}. ${String(p.text || '').slice(0, 90)}`)}</option>`).join('')}</select></label>`;
  else if (o.format === 'xlsx') pick = `<label class="fld">الشيت<select id="teSheet">${(o.sheets || []).map((x) => `<option>${esc(x.name)}</option>`).join('')}</select></label><label class="fld">الخلايا<input id="teRange" type="text" dir="ltr" placeholder="B2:C4"></label>`;
  else if (o.format === 'pptx') pick = `<label class="fld">الشريحة<select id="teLoc">${(o.slides || []).map((x, i) => `<option value="${x.index ?? i}">${esc(`${(x.index ?? i) + 1}. ${String(x.title || ((x.shapes || []).find((h) => h.text) || {}).text || '').slice(0, 90)}`)}</option>`).join('')}</select></label>`;
  else if (o.format === 'text') pick = `<label class="fld">من سطر<input id="teFrom" type="number" min="1" value="1"></label><label class="fld">لحد سطر<input id="teTo" type="number" min="1" value="1"></label><p class="sub">${esc(`الملف ${o.line_count} سطر.`)}</p>`;
  else if (o.format === 'image') pick = `<p class="sub" dir="ltr">${esc(`${o.width} x ${o.height}`)}</p>` + [['x', 0], ['y', 0], ['w', o.width], ['h', o.height]].map(([k, v]) => `<label class="fld" dir="ltr">${k}<input id="te_${k}" type="number" min="0" value="${v}"></label>`).join('');
  else { $('modalBody').innerHTML = '<p class="sub">الملف ده مينفعش فيه تعديل جزء بس؛ اطلب التعديل في رسالة عادية.</p>'; return; }
  $('modalBody').innerHTML = `<p class="sub">الـ agent بيتطلب منه يغيّر الجزء ده بس. لما النسخة الجديدة توصل، البرنامج بيقارن الملفين ويقولك لو اتغيرت حاجة تانية.</p>${pick}<label class="fld">التعديل المطلوب<textarea id="teReq" rows="3" dir="auto"></textarea></label>`;
  $('modalFoot').innerHTML = `<button class="btn primary" type="button" data-tego="${esc(aid)}">ابعت للـ agent</button><button class="btn" type="button" data-act="closemodal">إلغاء</button>`;
}
function teLocator() {
  const f = S.tedit.fmt, n = (id) => Number(($(id) || {}).value || 0);
  if (f === 'docx') return { kind: 'paragraph', index: n('teLoc') };
  if (f === 'pptx') return { kind: 'slide', index: n('teLoc') };
  if (f === 'xlsx') return { kind: 'cells', sheet: ($('teSheet') || {}).value || '', range: (($('teRange') || {}).value || '').trim() };
  if (f === 'text') return { kind: 'lines', start: n('teFrom'), end: n('teTo') };
  return { kind: 'region', x: n('te_x'), y: n('te_y'), w: n('te_w'), h: n('te_h') };
}
async function teditGo(aid) {
  const req = (($('teReq') || {}).value || '').trim();
  if (!req) { toast('اكتب التعديل المطلوب', true); return; }
  const loc = teLocator();
  if (loc.kind === 'cells' && !loc.range) { toast('اكتب الخلايا، مثلًا B2:C4', true); return; }
  try {
    const found = await post(`/api/artifacts/${encodeURIComponent(aid)}/locate`, { locator: loc });
    if (found.error) { toast(found.error, true); return; }
    const r = await post(`/api/artifacts/${encodeURIComponent(aid)}/edit-instructions`, { locator: loc, request: req });
    const a = ((S.sess && S.sess.artifacts) || []).find((x) => x.id === aid) || {};
    await post(`/api/sessions/${S.sid}/messages`, { text: r.instructions, target: LABEL[a.owner] ? a.owner : 'all' });
    S.tedits = S.tedits || {};
    S.tedits[String(a.name).toLowerCase()] = { from: aid, version: a.version, locator: loc, sid: S.sid, result: null, busy: false };
    closeModal(); toast('اتبعت. نتيجة الفحص هتظهر تحت الملف لما النسخة الجديدة توصل.');
  } catch (e) { toast(e.message, true); }
}
function editCheckHtml(a) {
  const t = (S.tedits || {})[String(a.name).toLowerCase()];
  if (!t || t.sid !== S.sid) return '';
  if (Number(a.version) <= Number(t.version)) return '<div class="rv"><span class="badge mute">مستني النسخة الجديدة عشان يتأكد إن الجزء ده بس اتغير</span></div>';
  if (!t.result && !t.busy) {
    t.busy = true;
    post(`/api/artifacts/${encodeURIComponent(a.id)}/check-edit`, { locator: t.locator, against: t.from })
      .then((r) => { t.result = r; }).catch((e) => { t.result = { ok: false, error: e.message, unexpected: [] }; })
      .finally(() => { t.busy = false; renderWs(true); });
    return '<div class="rv"><span class="badge mute">بيقارن النسختين…</span></div>';
  }
  if (!t.result) return '';
  const r = t.result, un = r.unexpected || [];
  if (r.ok) return '<div class="rv"><span class="badge ok">اتغير الجزء المطلوب بس</span></div>';
  return `<div class="rv"><span class="badge warn">${esc(!r.target_changed ? 'الجزء المطلوب ماتغيرش' : 'اتغيرت حاجات تانية كمان')}</span>
    ${un.length ? `<ul class="ndiff">${un.slice(0, 8).map((x) => `<li dir="ltr">${esc(clip2(x))}</li>`).join('')}</ul>` : ''}${r.error || r.summary ? `<div class="sub" dir="ltr">${esc(r.error || r.summary)}</div>` : ''}</div>`;
}

// ---------------------------------------------------------------- 09-Nov evaluation: measured results per task type
async function loadEval() {
  if (!$('evalBox')) return;
  const [sum, res] = await Promise.all([api('/api/eval/summary').catch(() => null), api('/api/eval/results?limit=12').catch(() => [])]);
  const box = $('evalBox'); if (!box) return;
  const tts = Object.entries((sum && sum.task_types) || {});
  const pct = (x) => (x == null ? 'مش متاح' : `${Math.round(x * 100)}%`);
  box.innerHTML = `<p class="lead2">كل تجربة بتشغّل نفس المهمة بطريقة شغل معينة على agents حقيقيين، وبتقيس الوقت والمكالمات ونتيجة فحوص ثابتة. التوصية بتظهر بس لما الأدلة تكون واضحة، ومابتغيّرش التوزيع التلقائي لوحدها.</p>
    ${tts.length ? tts.map(([tt, x]) => `<div class="set-row col"><div class="set-txt"><b dir="ltr">${esc(tt)}</b><span>${x.recommended_mode ? esc(`الأنسب لحد دلوقتي: ${HOW_WORD[x.recommended_mode] || x.recommended_mode}`) : 'لسه مفيش توصية'} <span class="sub" dir="ltr">${esc(x.basis || '')}</span></span></div>
      <ul class="privlist">${Object.entries(x.modes || {}).map(([m, a]) => `<li><b>${esc(HOW_WORD[m] || m)}</b> <span class="sub">${esc(`${a.n} تجربة · الفحوص ${pct(a.check_pass_rate)} · الفشل ${pct(a.failure_rate)} · الوقت ${a.median_time_s == null ? 'مش متاح' : dur(a.median_time_s)}`)}</span></li>`).join('')}</ul></div>`).join('')
      : '<p class="sub">لسه مفيش تجارب. التجارب بتستهلك استخدام حقيقي، فبتشتغل بس من سطر الأوامر:</p><p class="mono" dir="ltr">python tools/run_eval.py --live --yes</p>'}
    ${(res || []).length ? `<div class="set-row col"><div class="set-txt"><b>قيّم آخر النتايج</b><span>من 1 لـ 5؛ تقييمك بيدخل في المقارنة.</span></div>
      ${(res || []).slice(-8).reverse().map((t) => `<div class="tplrow"><b dir="ltr">${esc(t.task_id || t.task_type || '')}</b><span>${esc(HOW_WORD[(t.config || {}).mode] || (t.config || {}).mode || '')}</span><span class="segc">${[1, 2, 3, 4, 5].map((n) => `<button type="button" data-evscore="${esc(t.trial_id)}|${n}" class="${(((t.metrics || {}).manual_score || {}).value) === n ? 'on' : ''}">${n}</button>`).join('')}</span></div>`).join('')}</div>` : ''}`;
}

// ---------------------------------------------------------------- 09-Nov: continue this conversation in the agent's own tool
const ELSE_NOTE = {
  claude: 'Claude Code مابيعرضش الجلسات دي في ‎/resume‎، فافتحها من هنا أو بالأمر.',
  codex: 'Codex بيبدأ جلسة جديدة مع كل مكالمة، فكل جلسة فيها مكالمتها بس. كلهم بيظهروا بالأمر ده:',
  agy: 'جوه agy اكتب ‎/resume‎ ودوّر عليها بالوقت، أو افتحها من هنا.',
};
async function elsewhereDialog() {
  closeMore();
  modal('كمّل المحادثة في أداة الـ agent', '<p class="sub">بيحمّل…</p>', '<button class="btn" type="button" data-act="closemodal">اقفل</button>');
  let r;
  try { r = await api(`/api/sessions/${S.sid}/native`); } catch (e) { $('modalBody').innerHTML = `<p class="sub">${esc(e.message)}</p>`; return; }
  const ag = r.agents || {};
  const row = (a, t) => {
    const c = t.commands || {};
    return `<div class="elsew-row"><span>${esc(`${nAr(t.calls, 'مكالمة واحدة', 'مكالمتين', 'مكالمات', 'مكالمة')} · ${when(t.last_used)}`)}</span>${t.saved_natively ? '' : ' <span class="badge warn">مش موجودة في تاريخه</span>'}
      <span class="elsew-a"><button class="btn small primary" type="button" data-open-native="${a}|${esc(t.native_id)}|open"${t.saved_natively ? '' : ' disabled'}>افتح في ${LABEL[a]}</button>
      ${a === 'claude' ? `<button class="btn small" type="button" data-open-native="${a}|${esc(t.native_id)}|copy"${t.saved_natively ? '' : ' disabled'}>افتح نسخة منفصلة</button>` : ''}
      ${c.open ? `<button class="btn small" type="button" data-copycmd="${esc(c.open)}">انسخ الأمر</button>` : ''}</span></div>`;
  };
  const blocks = AGENTS.filter((a) => (ag[a] || []).length).map((a) => {
    const list = ag[a].slice().sort((x, y) => (y.last_used || 0) - (x.last_used || 0));
    const listCmd = a === 'codex' ? (list[0].commands || {}).list : '';
    return `<section class="set-row col"><div class="set-txt"><b>${LABEL[a]}</b><span>${esc(ELSE_NOTE[a])}</span>
      ${listCmd ? `<span class="addrow"><code dir="ltr">${esc(listCmd)}</code><button class="btn small" type="button" data-copycmd="${esc(listCmd)}">انسخ</button></span>` : ''}</div>
      ${row(a, list[0])}${list.length > 1 ? `<details class="more"><summary>${esc(nAr(list.length - 1, 'جلسة أقدم', 'جلستين أقدم', 'جلسات أقدم', 'جلسة أقدم'))}</summary>${list.slice(1).map((t) => row(a, t)).join('')}</details>` : ''}</section>`;
  }).join('');
  $('modalBody').innerHTML = (blocks || `<p class="sub">${esc(r.native_history && r.native_history.startsWith('off') ? 'المحادثة دي حساسة، فالـ agents مش محتفظين بنسخة منها.' : 'لسه مفيش جلسات للـ agents في المحادثة دي.')}</p>`)
    + '<p class="sub">بتكمّل نفس الجلسة الأصلية. لما تخلّص هناك، رجّعها من «محادثات من برّه البرنامج».</p>';
  $('modalFoot').innerHTML = '<button class="btn" type="button" data-act="gooutside">محادثات من برّه البرنامج</button><button class="btn" type="button" data-act="closemodal">اقفل</button>';
}
// ---------------------------------------------------------------- 09-Nov: schedules, weekly usage, handover pack, out-of-bounds report
function durAr(sec) {
  if (sec == null) return 'مش متقاس';
  const m = Math.round(sec / 60), h = Math.floor(m / 60), r = m % 60;
  if (!h) return `${r} دقيقة`;
  const hw = h === 1 ? 'ساعة' : h === 2 ? 'ساعتين' : h <= 10 ? `${h} ساعات` : `${h} ساعة`;
  return r ? `${hw} و${r} دقيقة` : hw;
}
async function put(path, body) { return api(path, { method: 'PUT', body: JSON.stringify(body) }); }
const WDAY = ['الاتنين', 'التلات', 'الأربع', 'الخميس', 'الجمعة', 'السبت', 'الحد'];
function whenAr(w) { return !w ? '' : w.kind === 'daily' ? `كل يوم الساعة ${hhmm12(w.time)}` : w.kind === 'weekly' ? `كل ${WDAY[w.weekday]} الساعة ${hhmm12(w.time)}` : `كل ${w.hours} ساعة`; }
function outcomeAr(o) {
  o = String(o || '');
  if (o === 'started') return 'بدأت';
  if (o === 'missed') return 'فاتت: الجهاز أو البرنامج كان مقفول';
  if (o.startsWith('skipped')) return 'اتخطّت: ' + o.replace(/^skipped:?\s*/, '');
  if (o.startsWith('waiting')) return 'مستنية: ' + o.replace(/^waiting:?\s*/, '');
  if (o.startsWith('failed')) return 'مابدأتش: ' + o.replace(/^failed to start:?\s*/, '');
  return o;
}
async function loadSchedules() {
  const box = $('schedBox'); if (!box) return;
  let d; try { d = await api('/api/schedules'); } catch (e) { box.innerHTML = `<p class="sub">${esc(e.message)}</p>`; return; }
  S.schedules = d;
  const rows = d.schedules.map((x) => `<div class="schrow"><div class="x"><b dir="auto">${esc(x.name)}</b><span class="sub">${esc(whenAr(x.when))} · ${x.kind === 'team' ? 'فريق' : 'محادثة'} · أقصى ${esc(x.max_calls)} مكالمة${x.project ? ` · <span class="projtag" dir="auto">${esc(x.project)}</span>` : ''}</span>
      <span class="sub">${x.enabled ? (x.next_run_local ? `الجاية: <span dir="ltr">${esc(x.next_run_local)}</span>` : '') : 'متوقفة'}${x.last_run_local ? ` · آخر مرة: <span dir="ltr">${esc(x.last_run_local)}</span> (${esc(outcomeAr(x.last_status))})` : ''}</span></div>
    <span class="a"><button type="button" class="switch" role="switch" aria-checked="${!!x.enabled}" data-schedon="${esc(x.id)}|${x.enabled ? '0' : '1'}" aria-label="شغّل ${esc(x.name)}"><i></i></button>
    <button class="tbtn" type="button" data-schedrun="${esc(x.id)}">شغّلها دلوقتي</button><button class="tbtn" type="button" data-schedhist="${esc(x.id)}">اللي حصل</button><button class="tbtn" type="button" data-schedit="${esc(x.id)}">عدّل</button><button class="tbtn stop" type="button" data-scheddel="${esc(x.id)}">امسح</button></span></div>`).join('');
  box.innerHTML = `<p class="lead2">مهمة بتبدأ محادثة أو تشغيل فريق لوحدها في معاد ثابت. كل مهمة جديدة بتبدأ متوقفة لحد ما تشغّلها، وليها سقف مكالمات، ومابتتعملش حساسة، وبتتخطّى لو الـ agent اللي محتاجه خلص حده. لو الجهاز كان مقفول في المعاد، مابتتعوّضش.</p>
    <div class="set-row"><div class="set-txt"><b>وقّف كل المهام المجدولة</b><span>زرار واحد يوقف أي بداية مجدولة. «شغّلها دلوقتي» بيفضل شغال لأنه ضغطتك إنت.</span></div><button type="button" class="switch" role="switch" aria-checked="${!!d.paused}" data-act="schedpause" aria-label="وقّف كل المهام المجدولة"><i></i></button></div>
    <p class="sub">النهارده بدأ ${esc(d.limits.started_today)} من ${esc(d.limits.per_day)} كحد أقصى في اليوم.</p>
    ${rows || '<p class="sub">لسه مفيش مهام مجدولة.</p>'}<button class="tbtn" type="button" data-act="schedadd">+ مهمة مجدولة</button>`;
}
async function scheduleDialog(id) {
  const x = id ? ((S.schedules && S.schedules.schedules) || []).find((y) => y.id === id) : null;
  let teams = []; try { teams = (await api('/api/teams')).filter((t) => !t.archived); } catch (_) {}
  const w = (x && x.when) || { kind: 'weekly', weekday: 0, time: '09:00' };
  const opt = (v, l, cur) => `<option value="${esc(v)}"${String(cur) === String(v) ? ' selected' : ''}>${esc(l)}</option>`;
  modal(x ? 'عدّل المهمة المجدولة' : 'مهمة مجدولة جديدة', `<label>الاسم<input id="scName" type="text" dir="auto" maxlength="120" value="${esc(x ? x.name : '')}"></label>
    <label>الطلب اللي بيتبعت كل مرة<textarea id="scReq" rows="4" dir="auto">${esc(x ? x.request : '')}</textarea></label>
    <label>مين يشتغل<select id="scKind">${opt('conversation', 'محادثة عادية', x ? x.kind : 'conversation')}${teams.length ? opt('team', 'فريق محفوظ', x ? x.kind : '') : ''}</select></label>
    <label id="scModeL">طريقة الشغل<select id="scMode">${MODES.map(([v, l]) => opt(v, l, x ? x.mode || 'auto' : 'auto')).join('')}</select></label>
    <label id="scTeamL">الفريق<select id="scTeam">${teams.map((t) => opt(t.id, t.name, x ? x.team_id : '')).join('')}</select></label>
    <label>إمتى<select id="scWhen">${opt('daily', 'كل يوم', w.kind)}${opt('weekly', 'كل أسبوع', w.kind)}${opt('interval', 'كل كام ساعة', w.kind)}</select></label>
    <label id="scDayL">اليوم<select id="scDay">${WDAY.map((l, i) => opt(i, l, w.weekday ?? 0)).join('')}</select></label>
    <label id="scTimeL">الساعة<input id="scTime" type="time" value="${esc(w.time || '09:00')}"></label>
    <label id="scHoursL">كل كام ساعة<input id="scHours" type="number" min="1" max="168" value="${esc(w.hours || 24)}"></label>
    <label>أقصى عدد مكالمات للمرة الواحدة<input id="scCalls" type="number" min="1" max="40" value="${esc(x ? x.max_calls : 10)}"></label>
    <label>المشروع (اختياري)<select id="scProj">${opt('', 'من غير مشروع', x ? x.project : '')}${projects().map((p) => opt(p.name, p.name, x ? x.project : '')).join('')}</select></label>
    ${x ? '' : '<p class="sub">هتتحفظ متوقفة؛ شغّلها من الزرار جنبها لما تكون جاهز.</p>'}`,
  `<button class="btn primary" type="button" data-act="schedsave"${x ? ` data-id="${esc(x.id)}"` : ''}>احفظ</button><button class="btn" type="button" data-act="closemodal">إلغاء</button>`);
  const sync = () => { const k = $('scKind').value, wk = $('scWhen').value; $('scModeL').hidden = k === 'team'; $('scTeamL').hidden = k !== 'team'; $('scDayL').hidden = wk !== 'weekly'; $('scTimeL').hidden = wk === 'interval'; $('scHoursL').hidden = wk !== 'interval'; };
  $('scKind').addEventListener('change', sync); $('scWhen').addEventListener('change', sync); sync();
}
document.addEventListener('click', async (ev) => {
  const b = ev.target.closest('[data-act="schedsave"]'); if (!b) return;
  const wk = $('scWhen').value;
  const when = wk === 'interval' ? { kind: 'interval', hours: Number($('scHours').value) } : wk === 'weekly' ? { kind: 'weekly', weekday: Number($('scDay').value), time: $('scTime').value } : { kind: 'daily', time: $('scTime').value };
  const kind = $('scKind').value;
  const body = { name: $('scName').value, request: $('scReq').value, kind, when, max_calls: Number($('scCalls').value), project: $('scProj').value,
    ...(kind === 'team' ? { team_id: $('scTeam').value } : { mode: $('scMode').value }) };
  b.disabled = true;
  try { if (b.dataset.id) await put(`/api/schedules/${encodeURIComponent(b.dataset.id)}`, body); else await post('/api/schedules', body); closeModal(); toast(b.dataset.id ? 'اتعدّلت' : 'اتحفظت متوقفة'); loadSchedules(); }
  catch (e) { b.disabled = false; toast((e.detail && e.detail.message) || e.message, true); }
});
async function scheduleHistory(id) {
  try {
    const h = await api(`/api/schedules/${encodeURIComponent(id)}/history`);
    modal(`اللي حصل: ${h.name}`, h.history.length ? `<ul class="klist">${h.history.map((e) => `<li><span class="x" dir="ltr">${esc(e.at ? stamp12(e.at) : '')}</span><span class="sub" dir="auto">${esc(outcomeAr(e.outcome))}${e.note ? ' · ' + esc(e.note) : ''}</span>${e.session_id ? `<button class="lnk" type="button" data-sid="${esc(e.session_id)}">افتح</button>` : ''}</li>`).join('')}</ul>` : '<p class="sub">لسه ماحصلش حاجة.</p>');
  } catch (e) { toast(e.message, true); }
}
async function loadWeekUsage() {
  const box = $('usageBox'); if (!box) return;
  const days = S.usageDays || 7;
  let u; try { u = await api(`/api/usage/week?days=${days}`); } catch (e) { box.innerHTML = `<p class="sub">${esc(e.message)}</p>`; return; }
  const cell = (c) => c ? `${esc(c.calls.value)} مكالمة<br><span class="sub">${esc(durAr(c.busy_seconds.label === 'measured' ? c.busy_seconds.value : null))} · ${c.tokens.value == null ? 'التوكنز مش متقاسة' : `${esc(Number(c.tokens.value).toLocaleString('en-US'))} توكن`}</span>` : '<span class="sub">مفيش</span>';
  const ag = (o) => AGENTS.map((a) => `<td>${cell((o || {})[a])}</td>`).join('');
  box.innerHTML = `<p class="lead2">الأرقام المقاسة بس: عدد المكالمات من سجلها، والوقت من بداية ونهاية كل مكالمة، والتوكنز لما أداة الـ agent نفسها بتبلّغ عنها. مفيش أي رقم متقدّر، ولا فلوس. المحادثات الحساسة محسوبة من غير أسماء (${esc(u.sensitive_calls_included)} مكالمة).</p>
    <div class="segc" role="group">${[7, 30].map((n) => `<button type="button" class="${days === n ? 'on' : ''}" data-act="usageweek" data-days="${n}">${n === 7 ? 'آخر أسبوع' : 'آخر 30 يوم'}</button>`).join('')}</div>
    <div class="tblwrap"><table class="utbl"><thead><tr><th></th>${AGENTS.map((a) => `<th>${LABEL[a]}</th>`).join('')}</tr></thead><tbody>
      <tr class="tot"><th>الإجمالي</th>${ag(u.totals)}</tr>
      ${u.by_project.map((p) => `<tr><th dir="auto">${esc(p.private ? 'محادثات حساسة أو في الذاكرة بس (من غير اسم)' : (p.project || 'من غير مشروع'))}</th>${ag(p.agents)}</tr>`).join('')}
    </tbody></table></div>
    <details class="more"><summary>يوم بيوم</summary><div class="tblwrap"><table class="utbl"><tbody>${u.by_day.map((d) => `<tr><th dir="ltr">${esc(d.date)}</th>${ag(d.agents)}</tr>`).join('')}</tbody></table></div></details>`;
}
async function buildHandover(project, btn) {
  btn.disabled = true;
  try {
    const r = await post(`/api/projects/${encodeURIComponent(project)}/handover`);
    const ex = r.excluded || {};
    modal(`حزمة تسليم: ${project}`, `<p>فيها ${esc(r.files.length)} ملف (آخر نسخة من كل ملف)، و${esc(r.decisions)} قرار اعتمدته، و${esc(r.references)} مرجع معتمد، من ${esc(r.conversations)} محادثة، وفهرس بيشرح كل حاجة.</p>
      ${ex.sensitive_sessions || ex.memory_only_sessions ? `<p class="sub">اتشال منها ${esc(ex.sensitive_sessions || 0)} محادثة حساسة و${esc(ex.memory_only_sessions || 0)} محادثة محفوظة في الذاكرة بس.</p>` : ''}
      ${(ex.missing_files || []).length ? `<p class="sub">ملفات مش موجودة على الجهاز: ${esc(ex.missing_files.length)}</p>` : ''}`,
    `<a class="btn primary" href="${withToken(r.download)}" download>نزّل الحزمة</a><button class="btn" type="button" data-act="closemodal">قفل</button>`);
  } catch (e) { toast(e.message, true); }
  btn.disabled = false;
}
async function openOutsideReport(project) {
  try {
    const r = await api(`/api/projects/${encodeURIComponent(project)}/outside-report`);
    const body = r.events ? r.agents.map((a) => `<h4>${esc(LABEL[a.agent] || a.agent)} · ${esc(a.events)} مرة</h4><ul class="klist">${a.folders.map((f) => `<li><span class="x mono" dir="ltr">${esc(f.folder)}</span><span class="sub">${esc(f.count)} مرة · من ${esc(when(f.first))} لـ ${esc(when(f.last))}</span>${f.session_ids[0] ? `<button class="lnk" type="button" data-sid="${esc(f.session_ids[0])}">افتح</button>` : ''}</li>`).join('')}</ul>${a.sensitive_events ? `<p class="sub">و${esc(a.sensitive_events)} مرة في محادثات حساسة (من غير مسارات).</p>` : ''}`).join('')
      : '<p>مفيش ولا مرة: كل الشغل اللي اتشاف كان جوه فولدرات المشروع.</p>';
    modal(`برا حدود «${project}»`, `<p class="sub">ده اللي اتشاف بعد ما حصل، مش منع: أداة agent لمست مسار برا فولدرات المشروع. اتراجعت ${esc(r.conversations)} محادثة.</p>${body}`);
  } catch (e) { toast(e.message, true); }
}
