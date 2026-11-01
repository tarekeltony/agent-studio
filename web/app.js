// Agent Studio front end. Every agent card is one real invocation (task_id); nothing here invents agent content.
const TOKEN = document.querySelector('meta[name=studio-token]').content;
const FIXTURE = document.querySelector('meta[name=studio-fixture]').content === '1';
const AG = { claude: { label: 'Claude', cls: 'c-claude', ini: 'C' }, codex: { label: 'Codex', cls: 'c-codex', ini: 'X' }, agy: { label: 'agy', cls: 'c-agy', ini: 'A' } };
const AGENTS = ['claude', 'codex', 'agy'];
const TERMINAL = ['verified', 'completed_unverified', 'partial', 'blocked', 'failed', 'cancelled', 'interrupted'];
const STATUS_LABEL = { created: 'starting', running: 'running', paused: 'paused', awaiting_confirmation: 'awaiting confirmation', verified: 'verified', completed_unverified: 'completed, not verified', partial: 'partial', blocked: 'blocked', failed: 'failed', cancelled: 'cancelled', interrupted: 'interrupted', queued: 'queued', completed: 'completed (self-reported)', timeout: 'timed out', waiting: 'waiting', idle: 'not in session' };
const S = { sessions: [], filter: 'all', q: '', sid: null, sess: null, events: [], lastSeq: 0, es: null, view: 'timeline', hidden: new Set(), health: null, settings: null, newAtts: [], ivAtts: [], replyTo: null, insTab: 'brief', collapsed: new Set(), openKeys: new Set(), finalCollapsed: false, nearBottom: true, pending: false, conn: 'idle', unseen: 0 };
const $ = (id) => document.getElementById(id);

// ------------------------------------------------------------------ utilities
function esc(s) { return String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])); }
function fmtTime(ts) { if (!ts) return ''; const d = new Date(ts * 1000); return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' }); }
function fmtDate(ts) { const d = new Date(ts * 1000); return d.toLocaleDateString([], { day: '2-digit', month: 'short' }) + ' ' + d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }); }
function dur(s) { if (s == null) return ''; s = Math.max(0, Math.round(s)); return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${s % 60}s`; }
function pill(status) { return `<span class="pill st-${esc(status)}">${esc(STATUS_LABEL[status] || status)}</span>`; }
function toast(msg, err) { const t = $('toast'); t.textContent = msg; t.className = 'toast show' + (err ? ' err' : ''); clearTimeout(t._h); t._h = setTimeout(() => (t.className = 'toast'), 4200); }
async function api(path, opts = {}) {
  const headers = { 'X-Studio-Token': TOKEN, ...(opts.headers || {}) };
  if (opts.body && !(opts.body instanceof FormData)) { headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(opts.body); }
  const r = await fetch(path, { ...opts, headers });
  if (!r.ok) { let m = r.statusText; try { const j = await r.json(); m = j.detail || j.error || m; } catch (e) { /* not json */ } throw new Error(m); }
  return (r.headers.get('content-type') || '').includes('json') ? r.json() : r.text();
}
function stripContract(t) { return String(t || '').replace(/```peer-result[\s\S]*?```/g, '').trim(); }
function md(src) {
  const text = stripContract(src);
  const parts = text.split(/```/);
  let out = '';
  parts.forEach((p, i) => {
    if (i % 2) { out += `<pre><code>${esc(p.replace(/^[a-z]*\n/, ''))}</code></pre>`; return; }
    const lines = p.split('\n');
    let html = '', list = null, table = [];
    const inline = (s) => esc(s).replace(/\*\*(.+?)\*\*/g, '<b>$1</b>').replace(/`([^`]+)`/g, '<code>$1</code>');
    const flushList = () => { if (list) { html += `</${list}>`; list = null; } };
    const flushTable = () => {
      if (!table.length) return;
      const rows = table.filter((r) => !/^\s*\|?\s*:?-{2,}/.test(r));
      html += '<table>' + rows.map((r, k) => '<tr>' + r.replace(/^\s*\||\|\s*$/g, '').split('|').map((c) => k === 0 ? `<th>${inline(c.trim())}</th>` : `<td>${inline(c.trim())}</td>`).join('') + '</tr>').join('') + '</table>';
      table = [];
    };
    for (const l of lines) {
      if (/^\s*\|.*\|\s*$/.test(l)) { flushList(); table.push(l); continue; }
      flushTable();
      const h = l.match(/^(#{1,4})\s+(.*)/);
      const ul = l.match(/^\s*[-*•]\s+(.*)/);
      const ol = l.match(/^\s*\d+[.)]\s+(.*)/);
      if (h) { flushList(); html += `<h${h[1].length}>${inline(h[2])}</h${h[1].length}>`; }
      else if (ul) { if (list !== 'ul') { flushList(); html += '<ul>'; list = 'ul'; } html += `<li>${inline(ul[1])}</li>`; }
      else if (ol) { if (list !== 'ol') { flushList(); html += '<ol>'; list = 'ol'; } html += `<li>${inline(ol[1])}</li>`; }
      else if (!l.trim()) { flushList(); }
      else { flushList(); html += `<p>${inline(l)}</p>`; }
    }
    flushList(); flushTable();
    out += html;
  });
  return out || '<p class="empty">(empty answer)</p>';
}

// ------------------------------------------------------------------ sidebar
const FILTERS = [['all', 'All'], ['active', 'Active'], ['attention', 'Needs attention'], ['verified', 'Verified'], ['cancelled', 'Cancelled']];
function renderFilters() {
  $('filters').innerHTML = FILTERS.map(([k, l]) => `<button class="chip ${S.filter === k ? 'on' : ''}" data-f="${k}" type="button">${l}</button>`).join('');
}
async function loadSessions() {
  try { S.sessions = await api(`/api/sessions?q=${encodeURIComponent(S.q)}&status=${S.filter}`); } catch (e) { toast(e.message, true); }
  const dotFor = (st) => ['running', 'created'].includes(st) ? 'run' : st === 'verified' ? 'ok' : ['blocked', 'failed'].includes(st) ? 'err' : ['cancelled'].includes(st) ? '' : 'warn';
  $('sessList').innerHTML = S.sessions.length ? S.sessions.map((s) => `
    <button class="sess ${s.id === S.sid ? 'on' : ''}" data-sid="${esc(s.id)}" type="button">
      <span class="t"><span class="dot ${dotFor(s.status)}"></span> ${esc(s.title)}</span>
      <span class="m">${esc(STATUS_LABEL[s.status] || s.status)} · ${esc(s.mode)} · ${esc(AG[s.coordinator]?.label || s.coordinator)} · ${fmtDate(s.created)}
      ${s.fixture ? '<span class="badge fx">TEST FIXTURE</span>' : ''}${s.sensitive ? '<span class="badge">sensitive</span>' : ''}${!s.content_available ? '<span class="badge">metadata only</span>' : ''}</span>
    </button>`).join('') : '<div class="empty" style="color:#9FBDBE;padding:8px 10px">No sessions yet.</div>';
}
async function loadHealth(force) {
  try { S.health = await api('/api/health' + (force ? '?force=1' : '')); } catch (e) { toast(e.message, true); return; }
  $('agentList').innerHTML = AGENTS.map((a) => {
    const h = S.health.agents[a];
    const ver = h.registry?.counts?.verified || 0;
    return `<div class="ag-row"><span class="dot ${h.cli_found ? 'ok' : 'err'}" title="${h.cli_found ? 'CLI found' : 'CLI missing'}"></span>
      <div><div class="n">${AG[a].label}</div><div class="v" title="${esc(h.version)}">${esc(h.version)} · ${esc(h.model || 'model reported per call')}</div><div class="v">${ver} verified capabilities · CLI headless</div></div>
      <button type="button" data-check="${a}">Check</button></div>`;
  }).join('');
}

// ------------------------------------------------------------------ session load and live stream
async function openSession(sid) {
  if (S.es) { S.es.close(); S.es = null; }
  Object.assign(S, { sid, events: [], lastSeq: 0, sess: null, replyTo: null, collapsed: new Set(), openKeys: new Set(), finalCollapsed: false, unseen: 0, nearBottom: true });
  document.querySelectorAll('.sess').forEach((b) => b.classList.toggle('on', b.dataset.sid === sid));
  $('app').classList.remove('side-open');
  if (!sid) { renderAll(); return; }
  await refreshSession();
  try { const ev = await api(`/api/sessions/${sid}/events?after=0`); ev.forEach(addEvent); } catch (e) { toast(e.message, true); }
  renderAll();
  connect();
}
function connect() {
  if (!S.sid) return;
  const es = new EventSource(`/api/sessions/${S.sid}/stream?token=${encodeURIComponent(TOKEN)}&after=${S.lastSeq}`);
  S.es = es; S.conn = 'connecting';
  es.addEventListener('studio', (m) => { S.conn = 'live'; const e = JSON.parse(m.data); if (addEvent(e)) schedule(e); });
  es.onopen = () => { S.conn = 'live'; renderTop(); };
  es.onerror = () => { S.conn = 'reconnecting'; renderTop(); };   // EventSource reconnects with Last-Event-ID: no duplicates
}
function addEvent(e) {
  if (e.seq <= S.lastSeq) return false;            // de-duplicate on reconnect
  S.events.push(e); S.lastSeq = e.seq;
  return true;
}
let refreshT = null;
function schedule(e) {
  if (!S.nearBottom && ['agent.message', 'user.message', 'final.result', 'assignment.dispatched'].includes(e.type)) S.unseen++;
  if (/^(task\.|artifact\.|final\.|control\.|session\.|brief\.|confirmation\.|user\.|runtime\.session|agent\.started|round\.|plan\.)/.test(e.type)) {
    clearTimeout(refreshT); refreshT = setTimeout(async () => { await refreshSession(); renderTop(); renderStrip(); renderInspector(); renderComposerState(); }, 250);
  }
  if (!S.pending) { S.pending = true; requestAnimationFrame(() => { S.pending = false; renderTimeline(); }); }
  if (e.type === 'final.result' || e.type.startsWith('session.')) loadSessions();
}
async function refreshSession() {
  if (!S.sid) return;
  try { S.sess = await api(`/api/sessions/${S.sid}`); } catch (e) { toast(e.message, true); }
}

// ------------------------------------------------------------------ model built from events (both views use it)
function buildModel() {
  const tasks = new Map(), items = [], roundLabels = {};
  let route = null, final = null;
  const taskOf = (e) => {
    if (!tasks.has(e.task_id)) {
      const t = { id: e.task_id, agent: e.sender, round: e.round, seq: e.seq, chunks: [], tools: [], denials: [], reasoning: 0, status: 'queued', events: [] };
      tasks.set(e.task_id, t); items.push({ kind: 'task', seq: e.seq, round: e.round, t });
    }
    return tasks.get(e.task_id);
  };
  for (const e of S.events) {
    const ty = e.type;
    if (ty === 'session.routed') { route = e; continue; }
    if (ty === 'final.result') { final = e; continue; }
    if (ty === 'round.completed' && e.meta?.label) roundLabels[e.round] = e.meta.label;
    if (ty === 'assignment.dispatched') { const t = taskOf({ ...e, sender: e.recipient }); t.agent = e.recipient; t.assign = e; t.role = e.meta.role; t.perm = e.meta.perm_mode; continue; }
    if (e.task_id && tasks.has(e.task_id) && !['checkpoint.reused', 'consult.routed', 'consult.refused', 'plan.accepted', 'plan.unusable', 'artifact.missing', 'dispatch.refused'].includes(ty)) {
      const t = tasks.get(e.task_id);
      t.events.push(e);
      if (ty === 'agent.started') { t.status = 'running'; t.started = e.ts; t.granularity = e.meta.granularity; t.pid = e.meta.pid; }
      else if (ty === 'runtime.session') { t.model = e.meta.model; t.modelSource = e.meta.model_source; }
      else if (ty === 'output.chunk') { if (e.meta?.withheld) t.withheld = true; else if (e.body) t.chunks.push(e.body.text); }
      else if (ty === 'tool.started' || ty === 'tool.completed') t.tools.push(e);
      else if (ty === 'runtime.denial') t.denials.push(e);
      else if (ty === 'runtime.reasoning_step') t.reasoning++;
      else if (ty === 'runtime.error') t.tools.push(e);
      else if (ty === 'agent.message') t.message = e;
      else if (ty.startsWith('task.')) { t.status = ty.slice(5); t.outcome = e; t.ended = e.ts; }
      else if (ty === 'user.applied') { (t.applied = t.applied || []).push(e.meta.message_seq); }
      continue;
    }
    if (['agent.started', 'output.chunk', 'tool.started', 'tool.completed', 'runtime.session', 'runtime.denial', 'runtime.error', 'runtime.reasoning_step', 'user.applied'].includes(ty)) continue;
    items.push({ kind: ty === 'user.message' ? 'user' : 'sys', seq: e.seq, round: e.round, e });
  }
  return { tasks, items, route, final, roundLabels };
}

// ------------------------------------------------------------------ rendering: top, strip
function renderTop() {
  const s = S.sess;
  $('title').textContent = s ? s.title : 'New session';
  if (!s) { $('topMeta').innerHTML = ''; $('controls').innerHTML = `<button class="btn" data-act="toggle-ins" type="button">Inspector</button>`; return; }
  const live = s.live || {};
  const connLabel = { live: 'live', connecting: 'connecting', reconnecting: 'reconnecting', idle: '' }[S.conn];
  $('topMeta').innerHTML = `${pill(s.status)} <span class="pill">${esc(s.mode)}</span> <span class="pill">coordinator ${esc(AG[s.coordinator]?.label || s.coordinator)}</span>
    <span class="pill" title="Conversation retention">${s.retention === 'ephemeral' ? 'ephemeral content' : 'content stored'}</span>${connLabel ? `<span class="hint">${connLabel}</span>` : ''}`;
  const busy = live.busy, paused = live.paused || s.status === 'paused';
  const btns = [];
  if (s.status === 'awaiting_confirmation') btns.push(`<button class="btn copper" data-act="confirm" type="button">Confirm and start</button>`);
  if (busy && !paused) btns.push(`<button class="btn" data-act="pause" type="button" title="No new dispatches; running calls continue">Pause</button>`);
  if (paused || s.status === 'interrupted') btns.push(`<button class="btn primary" data-act="resume" type="button" title="Continue from the last checkpoint">Resume</button>`);
  if (busy || paused || s.status === 'awaiting_confirmation') btns.push(`<button class="btn danger" data-act="cancel" type="button" title="Terminate this session's running processes">Cancel</button>`);
  if (s.mode !== 'direct' && S.events.some((e) => e.type === 'agent.message')) btns.push(`<button class="btn" data-act="synthesize" type="button" title="Skip remaining rounds and write the final result">Final synthesis</button>`);
  btns.push(`<span class="seg" role="group" aria-label="View"><button type="button" data-view="timeline" class="${S.view === 'timeline' ? 'on' : ''}">Timeline</button><button type="button" data-view="lanes" class="${S.view === 'lanes' ? 'on' : ''}">Lanes</button></span>`);
  btns.push(`<button class="btn" data-act="export-md" type="button">Export</button><button class="btn" data-act="toggle-ins" type="button">Inspector</button>`);
  $('controls').innerHTML = btns.join('');
}
function agentUsage(tasks) {
  let cost = 0, costRep = false, tok = 0, tokRep = false;
  for (const t of tasks) {
    const u = t.usage || {};
    if (u.total_cost_usd != null) { cost += Number(u.total_cost_usd); costRep = true; }
    let k = u.tokens;
    if (k && typeof k === 'object') k = (k.input_tokens || 0) + (k.output_tokens || 0) + (k.cache_read_input_tokens || 0) + (k.cache_creation_input_tokens || 0);
    if (u.usage && typeof u.usage === 'object' && u.usage.total_tokens) k = u.usage.total_tokens;
    if (typeof k === 'number') { tok += k; tokRep = true; }
  }
  return { cost, costRep, tok, tokRep };
}
function renderStrip() {
  const s = S.sess;
  if (!s) { $('strip').innerHTML = AGENTS.map((a) => { const h = S.health?.agents?.[a]; return `<div class="acard ${AG[a].cls}"><div class="h"><span class="nm">${AG[a].label}</span>${h ? `<span class="pill ${h.cli_found ? 'st-completed' : 'st-failed'}">${h.cli_found ? 'CLI connected' : 'CLI missing'}</span>` : ''}</div><div class="role">${h ? esc(h.streaming) + ' streaming' : ''}</div><div class="kv">${h ? `<span>${esc(h.version)}</span>` : ''}</div></div>`; }).join(''); return; }
  const roles = s.routing?.roles || {};
  $('strip').innerHTML = AGENTS.map((a) => {
    const ts = (s.tasks || []).filter((t) => t.agent === a);
    const running = ts.find((t) => t.status === 'running');
    const last = ts[ts.length - 1];
    let st = running ? 'running' : last ? last.status : 'idle';
    if (!running && roles[a] && s.live?.busy && (!last || TERMINAL.concat(['completed']).includes(last.status))) st = 'waiting';
    const el = running ? (Date.now() / 1000 - running.started) : ts.reduce((n, t) => n + ((t.ended && t.started) ? t.ended - t.started : 0), 0);
    const u = agentUsage(ts);
    const model = (last && last.model) ? `${last.model} (reported)` : (S.health?.agents?.[a]?.model ? `${S.health.agents[a].model} (configured)` : 'not reported');
    const usage = a === 'claude' ? (u.costRep ? `$${u.cost.toFixed(2)} reported` : 'cost not reported yet') : (u.tokRep ? `${u.tok.toLocaleString()} tokens reported; no cost` : 'usage not reported yet');
    return `<div class="acard ${AG[a].cls} ${roles[a] ? '' : 'inactive'}" data-elapsed="${running ? running.started : ''}">
      <div class="h"><span class="nm">${AG[a].label}</span>${pill(st)}</div>
      <div class="role" title="${esc(roles[a] || 'not in this session')}">${esc(roles[a] || 'not in this session')}</div>
      <div class="kv"><span>model <b>${esc(model)}</b></span><span>calls <b>${ts.length}</b></span><span class="el">time <b>${dur(el)}</b></span><span>${esc(usage)}</span></div></div>`;
  }).join('');
}
setInterval(() => {   // live elapsed time for running agents and tasks (observed, from process start)
  document.querySelectorAll('[data-elapsed]').forEach((n) => { const t0 = Number(n.dataset.elapsed); if (!t0) return; const b = n.querySelector('.el b'); if (b) b.textContent = dur(Date.now() / 1000 - t0); });
}, 1000);

// ------------------------------------------------------------------ rendering: timeline
function sysText(e) {
  const m = e.meta || {};
  const L = (a) => AG[a]?.label || a;
  switch (e.type) {
    case 'session.created': return ['', `Session created. ${m.content_note || ''}${m.fixture ? ' TEST FIXTURE adapters: no real agent is called.' : ''}`];
    case 'confirmation.required': return ['warn', `Planned agent calls (${m.planned_calls}) exceed your confirmation threshold (${m.threshold}). Nothing has been dispatched. ${m.note}`];
    case 'confirmation.given': return ['ok', 'You confirmed the workflow.'];
    case 'dispatch.held': return ['warn', `Dispatch held: ${m.reason}`];
    case 'dispatch.waiting': return ['warn', `${L(m.agent)} queued: ${m.note}`];
    case 'round.completed': return ['ok', `Round ${e.round} complete: ${m.label}`];
    case 'user.queued': return ['', `Your message is queued. ${m.note}${m.in_flight?.length ? ` In flight: ${m.in_flight.join(', ')}.` : ''}`];
    case 'brief.updated': return ['warn', `Brief updated to v${m.version} (${(m.changed || []).join(', ')}). ${m.in_flight_affected?.length ? 'In-flight calls finishing with their original brief: ' + m.in_flight_affected.map((t) => `${L(t.agent)} (v${t.brief_version})`).join(', ') + '. ' : 'No call was in flight. '}Completed work kept: ${m.completed_kept}.`];
    case 'control.paused': return ['warn', `Paused by you. ${m.note}${m.running_continue?.length ? ` Still running: ${m.running_continue.length}.` : ''}`];
    case 'control.resumed': return ['ok', `Resumed from checkpoint: ${m.checkpoint?.completed_steps?.length || 0} completed step(s) kept${m.checkpoint?.marked_interrupted?.length ? `, ${m.checkpoint.marked_interrupted.length} marked interrupted` : ''}.`];
    case 'control.cancelled': return ['err', `Cancelled by you. ${m.terminated?.length ? `Terminated: ${m.terminated.join(', ')}. ` : ''}${m.note}`];
    case 'control.synthesis_requested': return ['', `Final synthesis requested: ${m.note}`];
    case 'checkpoint.reused': return ['ok', `${L(m.agent)} step ${m.step}: ${m.note}`];
    case 'checkpoint.unavailable': return ['warn', m.note];
    case 'consult.routed': return ['', `${L(m.from)} asked to consult ${L(e.recipient)}; the router dispatches it (${m.note}).`];
    case 'consult.refused': return ['warn', `Consultation refused: ${m.reason}`];
    case 'plan.accepted': return ['ok', `Coordinator plan accepted: ${(m.workstreams || []).map((w) => `${w.id} to ${L(w.owner)}`).join(', ')}.`];
    case 'plan.unusable': return ['warn', m.note];
    case 'discussion.converged': return ['ok', 'Discussion converged: every respondent agreed.'];
    case 'discussion.limit': return ['warn', `Discussion stopped with unresolved objections: ${(m.unresolved || []).length}.`];
    case 'limit.reached': return ['err', m.note];
    case 'dispatch.refused': return ['err', m.note];
    case 'artifact.created': return ['ok', `File created: ${m.name} v${m.version} (owner ${L(m.owner)}, ${m.kind}${m.pii ? ', may contain personal information' : ''}).`];
    case 'artifact.missing': return ['err', `${L(m.owner)} reported a file that does not exist: ${m.path}`];
    case 'session.interrupted': return ['warn', `${m.note}. ${(m.notes || []).join(' ')}`];
    case 'session.error': return ['err', `Session error: ${m.error}`];
    case 'source.added': return ['', `Source added: ${(m.files || []).join(', ')} (brief v${m.brief_version}).`];
    default:
      if (e.type.startsWith('task.')) return ['', `${e.type} ${m.agent || ''}`];
      return ['', `${e.type}`];
  }
}
function selfReport(pr) {
  if (!pr || !Object.keys(pr).length) return '<div class="note">No result contract block: the agent did not self-report a status.</div>';
  const rows = [];
  const add = (k, v) => { if (v == null || (Array.isArray(v) && !v.length) || v === '') return; rows.push(`<div class="row"><b>${k}</b><span>${esc(Array.isArray(v) ? v.map((x) => typeof x === 'object' ? JSON.stringify(x) : x).join('; ') : (typeof v === 'object' ? JSON.stringify(v) : v))}</span></div>`); };
  add('status', pr.status); add('verdict', pr.verdict); add('position', pr.position); add('summary', pr.summary); add('evidence', pr.evidence);
  add('checks run', pr.checks); add('objections', pr.objections); add('unresolved', pr.unresolved); add('limitations', pr.limitations);
  if (Array.isArray(pr.criteria) && pr.criteria.length) add('criteria', pr.criteria.map((c) => `${c.met ? 'met' : 'NOT met'}: ${c.criterion}`));
  add('consult request', pr.consult); add('artifacts', pr.artifacts);
  return `<div class="label">Agent's self-report (claims, not observations)</div><div class="selfrep">${rows.join('')}</div>`;
}
function taskCard(t) {
  const a = AG[t.agent] || { label: t.agent, cls: 'c-you', ini: '?' };
  const msg = t.message, as = t.assign;
  const key = (k) => `${t.id}:${k}`;
  const open = (k) => S.openKeys.has(key(k)) ? 'open' : '';
  const mtype = msg ? msg.msg_type : (as ? 'assignment' : '');
  const to = msg ? `to ${AG[msg.recipient]?.label || msg.recipient}` : (as ? `assigned by the ${as.sender === 'router' ? 'router' : (AG[as.sender]?.label || as.sender)}` : '');
  const el = t.started ? ((t.ended || Date.now() / 1000) - t.started) : null;
  let body = '';
  if (msg && msg.body) body = `<div class="msg">${md(msg.body.text)}</div>${selfReport(msg.body.peer_result)}`;
  else if (msg && !msg.body) body = '<div class="note">Content not retained for this message (ephemeral or cleared history). Metadata is shown below.</div>';
  else if (t.status === 'running' || t.status === 'queued') {
    const live = t.chunks.join('');
    if (t.withheld) body = '<div class="waiting"><span class="dot run"></span>Running. Live text is withheld from disk for sensitive runs; the answer appears when the call completes.</div>';
    else if (live) body = `<div class="label">Live output streamed by the runtime (${esc(t.granularity || '')})</div><div class="live">${esc(stripContract(live))}</div>`;
    else body = `<div class="waiting"><span class="dot run"></span>${t.status === 'queued' ? 'Queued' : 'Running'}. This runtime reports ${esc(t.granularity || 'events')}; text appears only when the runtime emits it.</div>`;
  } else {
    const o = t.outcome?.meta?.observed || {};
    body = `<div class="note">No answer. ${esc(t.outcome?.meta?.note || '')}${o.error ? '<br>' + esc(o.error) : ''}${o.stderr_tail ? '<br><code>' + esc(o.stderr_tail) + '</code>' : ''}</div>`;
  }
  const tools = t.tools.map((e) => {
    const m = e.meta || {}, b = e.body || {};
    const err = m.status && m.status !== 'ok' && e.type !== 'tool.started';
    return `<div class="tool ${err ? 'err' : ''}"><span class="tn">${esc(e.type === 'runtime.error' ? 'error' : (m.tool || 'tool'))}</span> ${esc(e.type === 'tool.started' ? 'started' : (m.status || 'done'))}${m.exit_code != null ? ` (exit ${m.exit_code})` : ''} ${esc(b.summary || '')}${b.output ? `<div style="color:var(--muted)">${esc(b.output)}</div>` : ''}</div>`;
  }).join('') + t.denials.map((e) => `<div class="tool err"><span class="tn">denied</span> ${esc(e.meta?.tool || '')} ${esc(e.body?.summary || '')}</div>`).join('')
    + (t.reasoning ? `<div class="tool"><span class="tn">reasoning</span> the runtime reported ${t.reasoning} reasoning step(s); content is not shown</div>` : '');
  const o = (t.outcome?.meta?.observed) || (msg?.meta?.observed) || {};
  const ctx = as?.body ? `<div class="label">Task sent by the router</div><div class="pre">${esc(as.body.text)}</div>${as.body.context ? `<div class="label" style="margin-top:8px">Context included (only what this task needs)</div><div class="pre">${esc(as.body.context)}</div>` : '<div class="hint" style="margin-top:6px">No other agent\'s output was included in this assignment.</div>'}${t.applied?.length ? `<div class="hint">Includes your message(s) #${t.applied.join(', #')}</div>` : ''}` : '<div class="note">Assignment content not retained.</div>';
  return `<article class="task ${a.cls}" id="task-${esc(t.id)}" data-agent="${esc(t.agent)}" ${t.status === 'running' ? `data-elapsed="${t.started || ''}"` : ''}>
    <div class="th"><span class="avatar" aria-hidden="true">${a.ini}</span><span class="who">${a.label}</span><span class="arrow">${esc(to)}</span>${mtype ? `<span class="mtype">${esc(mtype)}</span>` : ''}
      <span class="meta"><span>${esc(t.role || '')}</span>${t.round != null ? `<span>round ${t.round}</span>` : ''}<span>${fmtTime(as?.ts || t.started)}</span><span class="el"><b>${dur(el)}</b></span>${pill(t.status)}</span></div>
    <div class="tb">${body}</div>
    <details class="sub" data-key="${esc(key('ctx'))}" ${open('ctx')}><summary>Assignment and context this agent received</summary>${ctx}</details>
    ${(t.tools.length || t.denials.length || t.reasoning) ? `<details class="sub" data-key="${esc(key('tools'))}" ${open('tools')}><summary>Tool and runtime activity (${t.tools.length + t.denials.length})</summary>${tools}</details>` : ''}
    <div class="obs"><span>Observed by the studio:</span><span>task <b>${esc(t.id)}</b></span>${t.model ? `<span>model <b>${esc(t.model)}</b> (${esc(t.modelSource || '')})</span>` : ''}<span>permission <b>${esc(t.perm || '')}</b></span>${o.transport ? `<span>process <b>${esc(o.transport)}</b></span>` : ''}${o.duration_s != null ? `<span>duration <b>${dur(o.duration_s)}</b></span>` : ''}${o.enforcement ? `<span>enforcement <b>${esc(o.enforcement)}</b></span>` : ''}${o.tripwire ? `<span>inputs <b>${esc(o.tripwire)}</b></span>` : ''}</div>
    ${msg ? `<div class="tf"><button class="linkbtn" type="button" data-reply="${msg.seq}" data-agent="${esc(t.agent)}">Ask ${a.label} about this</button></div>` : ''}
  </article>`;
}
function userCard(e) {
  return `<div class="umsg" id="ev-${e.seq}"><div class="h"><b>You</b><span>to ${esc(AG[e.recipient]?.label || e.recipient)}</span><span class="mtype" style="--c:var(--you)">${esc(e.msg_type)}</span><span>${fmtTime(e.ts)}</span>${e.meta?.reply_to ? `<span>re #${e.meta.reply_to}</span>` : ''}</div>${e.body ? `<div class="msg">${md(e.body.text)}</div>` : '<div class="note">Content not retained.</div>'}</div>`;
}
function sysRow(e) { const [cls, txt] = sysText(e); return `<div class="sys ${cls}"><span class="k">#${e.seq} ${fmtTime(e.ts)}</span><span class="x">${esc(txt)}</span></div>`; }
function routeCard(route) {
  if (!route) return '';
  const m = route.meta;
  return `<section class="route"><h3>Pattern: ${esc(m.pattern)} · coordinator ${esc(AG[m.coordinator]?.label)}</h3>
    <div class="roles">${Object.entries(m.roles || {}).map(([a, r]) => `<span class="role-tag ${AG[a]?.cls}"><b>${AG[a]?.label}</b> ${esc(r)}</span>`).join('')}</div>
    <div class="hint">Planned agent calls: ${esc(m.planned_calls)} (a count, not a cost estimate). Agents not listed are not called.</div>
    <ul>${(m.reasons || []).map((r) => `<li>${esc(r)}</li>`).join('')}</ul></section>`;
}
function finalCard(fin) {
  if (!fin) return '';
  const o = fin.body?.outcome || {};
  const v = o.verification;
  const arts = (S.sess?.artifacts || []);
  const st = fin.meta?.status || o.status;
  return `<section class="final ${st === 'verified' ? 'verified' : ''} ${S.finalCollapsed ? 'collapsed' : ''}" id="final">
    <div class="fh"><h3 style="margin:0">Final result</h3>${pill(st)}${v ? `<span class="pill ${v.verdict === 'PASS' ? 'st-verified' : 'st-failed'}">verifier ${esc(AG[v.by]?.label)}: ${esc(v.verdict)}</span>` : '<span class="pill">not independently verified</span>'}
      ${o.final_agent ? `<span class="hint">${esc(o.final_label || '')} by ${esc(AG[o.final_agent]?.label)}</span>` : ''}<span style="flex:1"></span><button class="btn" type="button" data-act="toggle-final">${S.finalCollapsed ? 'Expand' : 'Collapse'}</button></div>
    <div class="fbody">${fin.body ? (fin.body.text ? `<div class="msg">${md(fin.body.text)}</div>` : '<div class="note">No final deliverable was produced.</div>') : '<div class="note">Content not retained.</div>'}
      ${arts.length ? `<div class="label" style="margin-top:10px">Files</div>${arts.map(artRow).join('')}` : ''}
      ${o.unresolved?.length ? `<div class="label" style="margin-top:10px">Unresolved issues and visible failures</div><ul class="issues">${o.unresolved.map((u) => `<li>${esc(u)}</li>`).join('')}</ul>` : ''}</div></section>`;
}
function artRow(a) {
  return `<div class="art"><div class="nm">${esc(a.name)} <span class="hint">v${a.version} · ${esc(AG[a.owner]?.label || a.owner)} · ${esc(a.verification)} · ${(a.bytes / 1024).toFixed(1)} KB</span> ${a.pii ? '<span class="pii" title="Pattern scan found possible personal information">possible personal data</span>' : ''}</div>
    <div class="acts"><button class="btn" type="button" data-preview="${esc(a.id)}">Preview</button><a class="btn" href="/api/artifacts/${encodeURIComponent(a.id)}/download?token=${encodeURIComponent(TOKEN)}">Download</a><button class="btn" type="button" data-openf="${esc(a.id)}">Open folder</button></div></div>`;
}
function renderTimeline() {
  const inner = $('inner'), content = $('content');
  document.querySelectorAll('details[data-key]').forEach((d) => { if (d.open) S.openKeys.add(d.dataset.key); else S.openKeys.delete(d.dataset.key); });
  if (!S.sid) { inner.innerHTML = welcome(); return; }
  const m = buildModel();
  let html = FIXTURE || S.sess?.fixture ? '<div class="fx-banner">TEST FIXTURE adapters are active. Agent answers here are deterministic fixtures, not real Claude, Codex or agy output.</div>' : '';
  html += finalCard(m.final) + routeCard(m.route);
  html += `<div class="filterbar"><span>Show:</span>${AGENTS.map((a) => `<button type="button" class="fchip ${S.hidden.has(a) ? '' : 'on'}" data-fa="${a}">${AG[a].label}</button>`).join('')}<button type="button" class="fchip ${S.hidden.has('sys') ? '' : 'on'}" data-fa="sys">system events</button></div>`;
  if (S.view === 'lanes') {
    html += `<div class="lanes">${AGENTS.map((a) => `<section class="lane"><h4 class="${AG[a].cls}"><span class="avatar" style="width:22px;height:22px;font-size:11px">${AG[a].ini}</span>${AG[a].label}</h4>
      ${m.items.filter((it) => (it.kind === 'task' && it.t.agent === a) || (it.kind === 'user' && [a, 'all'].includes(it.e.recipient))).map((it) => it.kind === 'task' ? taskCard(it.t) : userCard(it.e)).join('') || '<div class="empty">No activity for this agent.</div>'}</section>`).join('')}</div>`;
  } else {
    const groups = [];
    let cur = null;
    for (const it of m.items) {
      const r = it.round;
      if (!cur || (r != null && r !== cur.round)) { cur = { round: r ?? 'setup', items: [] }; groups.push(cur); }
      cur.items.push(it);
    }
    for (const g of groups) {
      const label = g.round === 'setup' ? 'Session' : (m.roundLabels[g.round] ? `Round ${g.round} · ${m.roundLabels[g.round]}` : (g.round >= 50 ? 'Follow-up' : `Round ${g.round}`));
      const coll = S.collapsed.has(String(g.round));
      const rows = g.items.map((it) => {
        if (it.kind === 'task') return S.hidden.has(it.t.agent) ? '' : taskCard(it.t);
        if (it.kind === 'user') return userCard(it.e);
        if (S.hidden.has('sys')) return '';
        if (it.e.type.startsWith('task.') || it.e.type === 'session.routed') return '';
        return sysRow(it.e);
      }).join('');
      html += `<section class="round ${coll ? 'collapsed' : ''}"><button class="rh" type="button" data-round="${esc(g.round)}"><span class="caret">&#9662;</span>${esc(label)}</button><div class="rb">${rows}</div></section>`;
    }
  }
  const atBottom = S.nearBottom;
  const prevTop = content.scrollTop;
  inner.innerHTML = html;
  if (atBottom) { content.scrollTop = content.scrollHeight; S.unseen = 0; } else content.scrollTop = prevTop;
  const j = $('jump'); j.classList.toggle('show', !S.nearBottom); j.textContent = S.unseen ? `${S.unseen} new · jump to latest ↓` : 'Jump to latest ↓';
}
function welcome() {
  return `<div class="welcome">${FIXTURE ? '<div class="fx-banner">TEST FIXTURE adapters are active: no real agent is called.</div>' : ''}<h3>One request, three real agents</h3>
  <p>Describe the task below. In Auto mode the studio chooses the lightest pattern that fits and explains why. Every card in a session is a real call to Claude, Codex or agy through your existing hand-off layer, with its permissions enforced by the runtime, not by instructions.</p>
  <div class="modes">
    <div class="mode-card"><b>Auto</b>Direct, one hand-off, independent review or a team, chosen by capability, complexity and consequence.</div>
    <div class="mode-card"><b>Team</b>The coordinator plans bounded workstreams with owners; it integrates, another agent verifies.</div>
    <div class="mode-card"><b>Independent review</b>Agents answer blind first; comparison starts only after every first answer exists.</div>
    <div class="mode-card"><b>Discussion</b>Proposal, critique and response rounds through the router, with round limits.</div>
    <div class="mode-card"><b>Direct</b>Address one agent; the others are not called.</div>
  </div></div>`;
}

// ------------------------------------------------------------------ composer
function renderComposer() {
  const c = $('composer');
  if (!S.sid) {
    const st = S.settings || {};
    c.innerHTML = `<label class="sr" for="req">Task</label><textarea id="req" placeholder="Describe the task. Paste text, or attach files. Example: Count the unique active units in units.csv and their total capacity."></textarea>
    <div class="atts" id="newAtts"></div>
    <div class="row">
      <button class="btn" type="button" data-act="attach-new">Attach files</button>
      <label class="lbl" for="mode">Mode</label><select id="mode"><option value="auto">Auto</option><option value="team">Team execution</option><option value="review">Independent review</option><option value="discussion">Discussion</option><option value="direct">Direct</option></select>
      <label class="lbl" for="coord">Coordinator</label><select id="coord"><option value="auto">Auto</option><option value="claude">Claude</option><option value="codex">Codex</option><option value="agy">agy</option></select>
      <button class="btn" type="button" data-act="toggle-brief">Brief and limits</button>
      <span class="spacer"></span><button class="btn copper" type="button" data-act="start">Start</button>
    </div>
    <div class="preview" id="preview"></div>
    <div class="brief-x" id="briefX">
      <div class="grid2">
        <label class="field">Constraints<textarea id="constraints" placeholder="e.g. use only the attached file; no em dashes"></textarea></label>
        <label class="field">Acceptance criteria (used by the verifier)<textarea id="acceptance" placeholder="e.g. states the unique active unit count and total capacity, with the exclusions"></textarea></label>
        <div class="field"><span>Sensitive data</span>
          <label class="field inline"><input type="checkbox" id="sensitive"> Contains personal or confidential data</label>
          <input id="sensAuth" placeholder="Your authorization for this transfer (who, what, scope)">
          <select id="retention"><option value="">Retention: ephemeral if sensitive, stored otherwise</option><option value="ephemeral">Ephemeral (memory only)</option><option value="persist">Store content (approved persistence)</option></select>
          <span class="hint">Authorization does not waive execution boundaries: sensitive inputs only go to enforced read or work modes.</span></div>
        <div class="field"><span>External actions</span><input id="extAuth" placeholder="Leave empty: no sending, posting or remote changes">
          <span class="hint">Authorizes an action only; it never unlocks tools. External actions are never retried automatically.</span></div>
        <label class="field">Max rounds<input id="lRounds" type="number" min="1" max="8" value="${st.max_rounds ?? 3}"></label>
        <label class="field">Max parallel calls<input id="lPar" type="number" min="1" max="3" value="${st.max_parallel ?? 3}"></label>
        <label class="field">Per-call timeout (seconds)<input id="lTimeout" type="number" min="60" max="3600" value="${st.timeout_s ?? 600}"></label>
        <label class="field">Claude budget per call (USD, optional)<input id="lBudget" type="number" step="0.1" min="0" value="${st.claude_budget_usd ?? ''}"></label>
        <label class="field">Confirm when planned calls exceed<input id="lConfirm" type="number" min="1" max="80" value="${st.confirm_calls ?? 8}"></label>
        <div class="field"><span>Permission modes (enforced by each runtime)</span>${AGENTS.map((a) => `<label class="field inline">${AG[a].label}<select data-perm="${a}">${['read', 'work', 'full'].map((m) => `<option value="${m}" ${(st.modes?.[a] || 'read') === m ? 'selected' : ''}>${m}</option>`).join('')}</select></label>`).join('')}
          <label class="field inline"><input type="checkbox" id="lWeb" ${st.web ? 'checked' : ''}> Allow web search (data leaves the machine)</label>
          <span class="hint">read: enforced for all three. work: enforced for Claude (no shell) and agy; NOT enforced for Codex. full: never enforced.</span>
          <label class="field inline"><input type="checkbox" id="lAck"> I accept that Codex work and any full mode have no enforced write boundary for this session</label></div>
      </div></div>`;
    renderAtts('newAtts', S.newAtts);
    let t = null;
    const prev = () => { clearTimeout(t); t = setTimeout(previewRoute, 450); };
    ['req', 'mode', 'coord', 'constraints', 'acceptance'].forEach((id) => $(id).addEventListener('input', prev));
    $('req').addEventListener('keydown', (e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) startSession(); });
  } else {
    c.innerHTML = `<div class="row" style="margin-bottom:6px">
      <label class="lbl" for="ivTarget">To</label><select id="ivTarget"><option value="coordinator">@Coordinator</option><option value="claude">@Claude</option><option value="codex">@Codex</option><option value="agy">@agy</option><option value="all">@Everyone</option></select>
      <label class="lbl" for="ivKind">Type</label><select id="ivKind"><option value="message">Message</option><option value="correction">Correction</option><option value="source">Source or fact</option><option value="constraint">Change of direction</option><option value="question">Question</option></select>
      <span id="replyChip"></span><span class="spacer"></span>
      <button class="btn" type="button" data-act="attach-iv">Attach</button><button class="btn" type="button" data-act="edit-brief">Edit criteria</button><button class="btn primary" type="button" data-act="send">Send</button></div>
    <label class="sr" for="iv">Message</label><textarea id="iv" placeholder="Add information, correct an agent, or change direction. Start with @codex, @claude or @agy to address one agent."></textarea>
    <div class="atts" id="ivAtts"></div><div class="hint" id="ivHint"></div>`;
    renderAtts('ivAtts', S.ivAtts);
    $('iv').addEventListener('input', (e) => { const m = e.target.value.match(/^@(claude|codex|agy|coordinator|everyone)\b/i); if (m) $('ivTarget').value = m[1].toLowerCase() === 'everyone' ? 'all' : m[1].toLowerCase(); });
    $('iv').addEventListener('keydown', (e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) sendMessage(); });
    renderComposerState();
  }
}
function renderComposerState() {
  if (!S.sid || !$('ivHint')) return;
  const s = S.sess || {};
  const busy = s.live?.busy;
  $('ivHint').textContent = busy ? 'Delivered at the next dispatch boundary: calls already running cannot receive new input (no runtime supports mid-generation updates).'
    : 'The session is idle: your message starts a follow-up call to the addressed agent' + (s.mode === 'direct' ? '' : ' (the coordinator if none is chosen)') + '.';
  $('replyChip').innerHTML = S.replyTo ? `<span class="replyto">re message #${S.replyTo}<button type="button" data-act="clear-reply" aria-label="Clear reply">x</button></span>` : '';
}
function renderAtts(id, list) {
  const el = $(id); if (!el) return;
  el.innerHTML = list.map((a, i) => `<span class="att">${esc(a.name)} <span class="hint">${(a.bytes / 1024).toFixed(1)} KB</span><button type="button" data-rmatt="${id}:${i}" aria-label="Remove">x</button></span>`).join('');
}
async function previewRoute() {
  const req = $('req')?.value.trim();
  if (!req) { $('preview').textContent = ''; return; }
  try {
    const r = await api('/api/route-preview', { method: 'POST', body: { request: req, mode: $('mode').value, coordinator: $('coord').value, constraints: $('constraints').value, acceptance: $('acceptance').value, attachments: S.newAtts } });
    $('preview').innerHTML = `Plan: <b>${esc(r.pattern)}</b>, coordinator <b>${esc(AG[r.coordinator].label)}</b>, agents <b>${r.participants.map((a) => AG[a].label).join(', ')}</b>, about ${r.planned_calls} call(s). ${esc(r.reasons[0] || '')}`;
  } catch (e) { $('preview').textContent = ''; }
}
function pickFiles(cb) {
  const inp = document.createElement('input'); inp.type = 'file'; inp.multiple = true;
  inp.onchange = async () => {
    for (const f of inp.files) {
      const fd = new FormData(); fd.append('file', f);
      try { cb(await api('/api/uploads', { method: 'POST', body: fd })); } catch (e) { toast(e.message, true); }
    }
  };
  inp.click();
}
async function startSession() {
  const req = $('req').value.trim();
  if (!req) { toast('Describe the task first.', true); return; }
  const modes = {}; document.querySelectorAll('[data-perm]').forEach((s) => (modes[s.dataset.perm] = s.value));
  const body = { request: req, mode: $('mode').value, coordinator: $('coord').value, constraints: $('constraints').value, acceptance: $('acceptance').value,
    attachments: S.newAtts, sensitive: $('sensitive').checked, sensitive_authorization: $('sensAuth').value, external_authorization: $('extAuth').value,
    retention: $('retention').value || null, persistence_approved: $('retention').value === 'persist', unenforced_ack: $('lAck').checked,
    settings: { max_rounds: +$('lRounds').value, max_parallel: +$('lPar').value, timeout_s: +$('lTimeout').value, claude_budget_usd: $('lBudget').value || null, confirm_calls: +$('lConfirm').value, web: $('lWeb').checked, modes } };
  try {
    const r = await api('/api/sessions', { method: 'POST', body });
    S.newAtts = [];
    await loadSessions(); await openSession(r.id); renderComposer();
  } catch (e) { toast(e.message, true); }
}
async function sendMessage() {
  const text = $('iv').value.trim();
  if (!text && !S.ivAtts.length) return;
  try {
    await api(`/api/sessions/${S.sid}/messages`, { method: 'POST', body: { target: $('ivTarget').value, kind: $('ivKind').value, text: text.replace(/^@\w+\s*/, ''), reply_to: S.replyTo, attachments: S.ivAtts } });
    $('iv').value = ''; S.ivAtts = []; S.replyTo = null; renderAtts('ivAtts', []); renderComposerState();
  } catch (e) { toast(e.message, true); }
}

// ------------------------------------------------------------------ inspector
const TABS = [['brief', 'Brief'], ['tasks', 'Tasks'], ['files', 'Sources & files'], ['checks', 'Checks'], ['usage', 'Usage']];
function renderInspector() {
  $('insTabs').innerHTML = TABS.map(([k, l]) => `<button type="button" role="tab" class="${S.insTab === k ? 'on' : ''}" data-tab="${k}">${l}</button>`).join('') + '<button type="button" class="ins-close" data-act="toggle-ins" aria-label="Close inspector">Close</button>';
  const s = S.sess, b = $('insBody');
  if (!s) { b.innerHTML = inspectorIdle(); return; }
  const ob = s.original_brief, cb = s.brief;
  if (S.insTab === 'brief') {
    b.innerHTML = `<h4>Original request</h4>${ob ? `<div class="pre">${esc(ob.request)}</div>` : '<div class="note">Content not retained.</div>'}
      <h4>Acceptance criteria ${cb && cb.version > 1 ? `(current v${cb.version})` : ''}</h4><div class="pre">${esc(cb?.acceptance || '(none: the verifier checks correctness against the request and sources)')}</div>
      <h4>Constraints</h4><div class="pre">${esc(cb?.constraints || '(none)')}</div>
      ${cb && ob && cb.version > 1 ? `<div class="note">Brief versions: ${s.brief_versions.join(', ')}. Original criteria: ${esc(ob.acceptance || 'none')}</div>` : ''}
      <h4>Update criteria</h4><label class="field">Constraints<textarea id="ebC">${esc(cb?.constraints || '')}</textarea></label><label class="field" style="margin-top:6px">Acceptance criteria<textarea id="ebA">${esc(cb?.acceptance || '')}</textarea></label>
      <div style="margin-top:8px"><button class="btn primary" type="button" data-act="save-brief">Update brief</button></div>
      <h4>Permissions for this session</h4><table class="kvt">${AGENTS.map((a) => `<tr><td>${AG[a].label}</td><td>${esc(s.settings.modes?.[a] || 'read')}${(s.settings.allow_mcp?.[a] || []).length ? ' + tools: ' + esc(s.settings.allow_mcp[a].join(', ')) : ''}</td></tr>`).join('')}
      <tr><td>Web egress</td><td>${s.settings.web ? 'allowed' : 'off'}</td></tr><tr><td>Sensitive transfer authorized</td><td>${s.settings.sensitive_authorized ? 'yes (scope: this session)' : 'no'}</td></tr>
      <tr><td>External actions authorized</td><td>${s.settings.external_authorized ? 'yes (action only; tools stay locked)' : 'no'}</td></tr><tr><td>Retention</td><td>${esc(s.retention)}${s.content_available ? '' : ' (content lost)'}</td></tr>
      <tr><td>Limits</td><td>${s.settings.max_rounds} rounds · ${s.settings.max_parallel} parallel · ${s.settings.timeout_s}s per call · confirm above ${s.settings.confirm_calls} calls</td></tr></table>
      <h4>Session</h4><table class="kvt"><tr><td>Session id</td><td><code>${esc(s.id)}</code></td></tr><tr><td>Created</td><td>${fmtDate(s.created)}</td></tr></table>
      <div style="margin-top:10px;display:flex;gap:6px;flex-wrap:wrap"><button class="btn" type="button" data-act="export-json">Export JSON</button><button class="btn danger" type="button" data-act="delete-session">Delete session</button></div>`;
  } else if (S.insTab === 'tasks') {
    const ts = s.tasks || [];
    const plan = S.events.find((e) => e.type === 'plan.accepted');
    b.innerHTML = (plan ? `<h4>Workstreams (from the coordinator's plan)</h4>${plan.meta.workstreams.map((w) => `<div class="trow"><div class="a"><b>${esc(w.id)} · ${esc(AG[w.owner]?.label)}</b></div><div>${esc(w.objective)}</div>${w.acceptance ? `<div class="hint">acceptance: ${esc(w.acceptance)}</div>` : ''}</div>`).join('')}` : '')
      + `<h4>Agent calls (${ts.length})</h4>` + (ts.map((t) => `<div class="trow" data-goto="${esc(t.id)}"><div class="a"><b>${esc(AG[t.agent].label)} · ${esc(t.role)}</b>${pill(t.status)}</div>
        <div class="id">${esc(t.id)}</div><div class="hint">round ${t.round} · permission ${esc(t.perm_mode)} · brief v${t.brief_version}${t.started && t.ended ? ' · ' + dur(t.ended - t.started) : ''}</div>
        ${t.enforcement ? `<div class="hint">enforcement: ${esc(t.enforcement)}</div>` : ''}${t.outcome?.error ? `<div class="hint" style="color:var(--err)">${esc(t.outcome.error)}</div>` : ''}</div>`).join('') || '<div class="empty">No calls yet.</div>')
      + (s.live?.queued_messages?.length ? `<h4>Queued messages</h4>${s.live.queued_messages.map((q) => `<div class="hint">#${q.seq} to ${esc(q.target)} (${esc(q.kind)})</div>`).join('')}` : '');
  } else if (S.insTab === 'files') {
    const atts = cb?.attachments || [];
    b.innerHTML = `<h4>Sources</h4>${atts.length ? atts.map((a) => `<div class="art"><div class="nm">${esc(a.name)}</div><div class="hint">${esc(a.path)}</div></div>`).join('') : '<div class="empty">No source files.</div>'}
      <div class="hint">Agents receive copies or read-only access; ask_peer checks that originals are unchanged.</div>
      <h4>Files and deliverables</h4>${(s.artifacts || []).map(artRow).join('') || '<div class="empty">No files yet.</div>'}
      <div class="note">Deliverables are kept under data/deliverables and are not removed when agent workspaces expire.</div>`;
  } else if (S.insTab === 'checks') {
    const o = s.outcome || {}, v = o.verification;
    b.innerHTML = `<h4>Verification</h4>${v ? `<table class="kvt"><tr><td>Verifier</td><td>${esc(AG[v.by]?.label)} (task ${esc(v.task)})</td></tr><tr><td>Verdict</td><td>${esc(v.verdict)}</td></tr><tr><td>Call status</td><td>${esc(v.status)}</td></tr></table>
      ${(v.criteria || []).map((c) => `<div class="crit"><span>${c.met ? '✓' : '✗'}</span><span>${esc(c.criterion)}<div class="hint">${esc(c.evidence || '')}</div></span></div>`).join('')}` : `<div class="note">${s.mode === 'direct' ? 'Direct mode: no other agent was called, so the result is not independently verified.' : 'No verification yet.'}</div>`}
      <h4>System checks (observed)</h4><table class="kvt"><tr><td>Input integrity</td><td>${o.system_checks ? (o.system_checks.tripwire_violations?.length ? 'VIOLATION: ' + esc(o.system_checks.tripwire_violations.join(', ')) : 'originals unchanged in every call') : 'pending'}</td></tr>
      <tr><td>Calls</td><td>${o.system_checks ? Object.values(o.system_checks.task_statuses).reduce((m, x) => (m[x] = (m[x] || 0) + 1, m), {}) && Object.entries(Object.values(o.system_checks.task_statuses).reduce((m, x) => (m[x] = (m[x] || 0) + 1, m), {})).map(([k, n]) => `${n} ${k}`).join(', ') : 'pending'}</td></tr></table>
      <h4>Unresolved issues</h4>${o.unresolved?.length ? `<ul class="issues">${o.unresolved.map((u) => `<li>${esc(u)}</li>`).join('')}</ul>` : '<div class="empty">None recorded.</div>'}
      <div class="note">'Verified' requires a different agent's PASS against the acceptance criteria plus clean system checks. A process that exits normally is only 'completed (self-reported)'.</div>`;
  } else {
    const ts = s.tasks || [];
    b.innerHTML = `<h4>Measured usage (as reported by each runtime)</h4><table class="kvt">${AGENTS.map((a) => { const u = agentUsage(ts.filter((t) => t.agent === a)); const n = ts.filter((t) => t.agent === a).length; return `<tr><td>${AG[a].label} (${n} call${n === 1 ? '' : 's'})</td><td>${a === 'claude' ? (u.costRep ? `$${u.cost.toFixed(4)} reported cost` : 'cost not reported') : 'cost not reported by this runtime'}<br>${u.tokRep ? `${u.tok.toLocaleString()} tokens reported` : 'tokens not reported'}</td></tr>`; }).join('')}</table>
      <div class="note">Claude Code reports a cost (total_cost_usd) and tokens including cache reads and writes. Codex reports input, cached input and output tokens, no cost. agy reports input, output and thinking tokens, no cost. Token totals are therefore not comparable across agents, and nothing here is an estimate.</div>
      <h4>Calls</h4><table class="kvt"><tr><td>Planned (routing)</td><td>${esc(s.routing?.planned_calls ?? '')}</td></tr><tr><td>Made</td><td>${ts.length}</td></tr><tr><td>Hard ceiling</td><td>${esc(s.settings.max_calls_hard ?? 40)}</td></tr></table>`;
  }
}
function inspectorIdle() {
  const h = S.health;
  if (!h) return '<div class="empty">Loading agent status...</div>';
  return `<h4>Connected environments</h4>` + AGENTS.map((a) => { const x = h.agents[a]; return `<div class="art"><div class="nm">${AG[a].label} <span class="hint">${esc(x.version)}</span></div><table class="kvt">${Object.entries(x.environments).map(([k, v]) => `<tr><td>${esc(k)}</td><td>${esc(v)}</td></tr>`).join('')}<tr><td>model</td><td>${esc(x.model || 'reported per call')} <span class="hint">(${esc(x.model_source)})</span></td></tr><tr><td>live events</td><td>${esc(x.streaming)}</td></tr><tr><td>continuity</td><td>${esc(x.continuity)}</td></tr><tr><td>authentication</td><td>${esc(x.auth)}</td></tr></table></div>`; }).join('')
    + `<div class="note">Hand-off layer: ${esc(h.agents._meta.ask_peer)} ${h.agents._meta.ask_peer_found ? '' : '(NOT FOUND)'}. Service bound to ${esc(h.bind)} (loopback only). Adapter: ${esc(h.adapter)}.</div>`;
}

// ------------------------------------------------------------------ modals
function modal(title, bodyHtml, foot = '') { $('modalTitle').textContent = title; $('modalBody').innerHTML = bodyHtml; $('modalFoot').innerHTML = foot; $('modalBg').classList.add('open'); }
function closeModal() { $('modalBg').classList.remove('open'); }
async function openSettings() {
  const st = S.settings = await api('/api/settings');
  modal('Settings', `<div class="grid2">
    <label class="field">Default max rounds<input id="sR" type="number" min="1" max="8" value="${st.max_rounds}"></label>
    <label class="field">Default max parallel calls<input id="sP" type="number" min="1" max="3" value="${st.max_parallel}"></label>
    <label class="field">Default per-call timeout (s)<input id="sT" type="number" min="60" max="3600" value="${st.timeout_s}"></label>
    <label class="field">Claude budget per call (USD)<input id="sB" type="number" step="0.1" value="${st.claude_budget_usd ?? ''}"></label>
    <label class="field">Confirm above planned calls<input id="sC" type="number" min="1" max="80" value="${st.confirm_calls}"></label>
    <label class="field">Hard call ceiling per session<input id="sH" type="number" min="1" max="80" value="${st.max_calls_hard}"></label>
    <div class="field"><span>Default permission modes</span>${AGENTS.map((a) => `<label class="field inline">${AG[a].label}<select data-sperm="${a}">${['read', 'work', 'full'].map((m) => `<option ${st.modes[a] === m ? 'selected' : ''}>${m}</option>`).join('')}</select></label>`).join('')}</div>
    <div class="field"><span>Named tools (one per line; Claude: exact tool names, Codex: configured MCP servers; agy cannot enable single tools)</span>${['claude', 'codex'].map((a) => `<label class="field">${AG[a].label}<textarea data-smcp="${a}">${esc((st.allow_mcp[a] || []).join('\n'))}</textarea></label>`).join('')}</div>
    <label class="field inline"><input type="checkbox" id="sW" ${st.web ? 'checked' : ''}> Web search by default</label>
    <label class="field inline"><input type="checkbox" id="sRes" ${st.resume_sessions ? 'checked' : ''}> Continue Claude and agy sessions on follow-ups (Codex stays stateless)</label>
    <label class="field">Approved source folders (files inside may be attached by path)<textarea id="sRoots">${esc((st.approved_roots || []).join('\n'))}</textarea></label>
    </div><h4 style="font-family:var(--serif)">History</h4><div class="note">Clearing content keeps session metadata (history then shows "metadata only"). Deleting sessions keeps deliverable files on disk.</div>
    <div style="display:flex;gap:8px;flex-wrap:wrap"><button class="btn" type="button" data-act="clear-content">Clear conversation content</button><button class="btn danger" type="button" data-act="delete-all">Delete all sessions</button></div>`,
    '<button class="btn primary" type="button" data-act="save-settings">Save settings</button>');
}
async function saveSettings() {
  const modes = {}, allow = { claude: [], codex: [], agy: [] };
  document.querySelectorAll('[data-sperm]').forEach((s) => (modes[s.dataset.sperm] = s.value));
  document.querySelectorAll('[data-smcp]').forEach((t) => (allow[t.dataset.smcp] = t.value.split('\n').map((x) => x.trim()).filter(Boolean)));
  try {
    S.settings = await api('/api/settings', { method: 'PUT', body: { max_rounds: +$('sR').value, max_parallel: +$('sP').value, timeout_s: +$('sT').value, claude_budget_usd: $('sB').value || null, confirm_calls: +$('sC').value, max_calls_hard: +$('sH').value, modes, allow_mcp: allow, web: $('sW').checked, resume_sessions: $('sRes').checked, approved_roots: $('sRoots').value.split('\n').map((x) => x.trim()).filter(Boolean) } });
    toast('Settings saved.'); closeModal(); if (!S.sid) renderComposer();
  } catch (e) { toast(e.message, true); }
}
async function checkAgent(a) {
  modal(`Check ${AG[a].label}`, `<p>This runs a real minimal call to ${AG[a].label} through the hand-off layer in read mode (prompt: reply READY).${a === 'claude' ? ' Claude Code calls have a reported cost of roughly 0.3 USD each on this account.' : ''}</p><div id="chk"></div>`, `<button class="btn primary" type="button" data-act="run-check" data-agent="${a}">Run check</button>`);
}
async function runCheck(a) {
  $('chk').innerHTML = '<div class="waiting"><span class="dot run"></span>Calling... (real process)</div>';
  try {
    const r = await api(`/api/agents/${a}/check`, { method: 'POST' });
    $('chk').innerHTML = `<table class="kvt"><tr><td>Connected</td><td>${r.connected ? 'yes: answered READY' : 'no'}</td></tr><tr><td>Process</td><td>${esc(r.transport)} / ${esc(r.task_status)}</td></tr><tr><td>Duration</td><td>${dur(r.duration_s)}</td></tr><tr><td>Model reported</td><td>${esc(r.model_reported || 'not reported by this runtime')}</td></tr><tr><td>Usage</td><td>${esc(JSON.stringify(r.usage || {}))}</td></tr>${r.error ? `<tr><td>Error</td><td>${esc(r.error)}</td></tr>` : ''}<tr><td>Task</td><td><code>${esc(r.task_id)}</code></td></tr></table>`;
  } catch (e) { $('chk').innerHTML = `<div class="note">${esc(e.message)}</div>`; }
}
async function showHandoffs() {
  const r = await api('/api/history/handoffs');
  modal('Hand-off log (metadata only)', `<div class="note">${esc(r.note)}. Earlier hand-offs made outside the studio appear here without message content; nothing is reconstructed.</div>` + r.records.slice(0, 80).map((x) => `<div class="trow"><div class="a"><b>${esc(x.from)} to ${esc(AG[x.peer]?.label || x.peer)}</b>${pill(x.task_status === 'done' ? 'completed' : (x.task_status || '').startsWith('blocked') ? 'blocked' : x.transport === 'ok' ? 'partial' : 'failed')}</div><div class="id">${esc(x.task_id)} · ${esc(x.ts)}</div><div class="hint">${esc(x.mode)} · ${esc(x.task_status)} · ${dur(x.duration_s)} · ${esc(x.objective_preview || '')}</div></div>`).join(''));
}
async function preview(aid) {
  const r = await api(`/api/artifacts/${aid}/preview`);
  modal('Preview', `${r.pii ? '<div class="note" style="color:var(--err)">A pattern scan found possible personal information in this file. Handle it accordingly.</div>' : ''}${r.kind === 'text' ? `<div class="pre" style="max-height:60vh;overflow:auto">${esc(r.text)}</div>` : `<div class="note">${esc(r.note)}</div>`}`);
}

// ------------------------------------------------------------------ events wiring
document.addEventListener('click', async (ev) => {
  const t = ev.target.closest('button, a'); if (!t) return;
  const d = t.dataset;
  try {
    if (d.f) { S.filter = d.f; renderFilters(); loadSessions(); }
    else if (d.sid) { await openSession(d.sid); renderComposer(); }
    else if (d.check) checkAgent(d.check);
    else if (d.view) { S.view = d.view; S.nearBottom = false; renderTop(); renderTimeline(); $('content').scrollTop = 0; }
    else if (d.fa) { S.hidden.has(d.fa) ? S.hidden.delete(d.fa) : S.hidden.add(d.fa); renderTimeline(); }
    else if (d.round != null && t.classList.contains('rh')) { const k = String(d.round); S.collapsed.has(k) ? S.collapsed.delete(k) : S.collapsed.add(k); renderTimeline(); }
    else if (d.reply) { S.replyTo = +d.reply; if ($('ivTarget')) $('ivTarget').value = d.agent; renderComposerState(); $('iv')?.focus(); }
    else if (d.goto) { document.getElementById('task-' + d.goto)?.scrollIntoView({ behavior: 'smooth', block: 'start' }); }
    else if (d.preview) preview(d.preview);
    else if (d.openf) { await api(`/api/artifacts/${d.openf}/open-folder`, { method: 'POST' }); toast('Folder opened in Explorer.'); }
    else if (d.rmatt) { const [id, i] = d.rmatt.split(':'); (id === 'newAtts' ? S.newAtts : S.ivAtts).splice(+i, 1); renderAtts(id, id === 'newAtts' ? S.newAtts : S.ivAtts); }
    else if (d.tab) { S.insTab = d.tab; renderInspector(); }
    else if (d.act) await action(d.act, t);
  } catch (e) { toast(e.message, true); }
});
async function action(a, el) {
  const sid = S.sid;
  const ctl = (x) => api(`/api/sessions/${sid}/control`, { method: 'POST', body: { action: x } });
  switch (a) {
    case 'start': return startSession();
    case 'send': return sendMessage();
    case 'attach-new': return pickFiles((f) => { S.newAtts.push(f); renderAtts('newAtts', S.newAtts); previewRoute(); });
    case 'attach-iv': return pickFiles((f) => { S.ivAtts.push(f); renderAtts('ivAtts', S.ivAtts); $('ivKind').value = 'source'; });
    case 'toggle-brief': return $('briefX').classList.toggle('open');
    case 'toggle-ins': return $('app').classList.toggle('no-inspector');
    case 'toggle-final': S.finalCollapsed = !S.finalCollapsed; return renderTimeline();
    case 'clear-reply': S.replyTo = null; return renderComposerState();
    case 'pause': case 'resume': case 'cancel': case 'synthesize': case 'confirm': await ctl(a); toast({ pause: 'Paused: no new dispatches.', resume: 'Resumed from checkpoint.', cancel: 'Cancellation sent: running processes are terminated.', synthesize: 'Final synthesis requested.', confirm: 'Confirmed.' }[a]); await refreshSession(); renderTop(); return;
    case 'export-md': return void window.open(`/api/sessions/${sid}/export?format=md&token=${encodeURIComponent(TOKEN)}`);
    case 'export-json': return void window.open(`/api/sessions/${sid}/export?format=json&token=${encodeURIComponent(TOKEN)}`);
    case 'edit-brief': S.insTab = 'brief'; $('app').classList.remove('no-inspector'); return renderInspector();
    case 'save-brief': { const r = await api(`/api/sessions/${sid}/brief`, { method: 'POST', body: { constraints: $('ebC').value, acceptance: $('ebA').value } }); toast(`Brief updated to v${r.version}.`); return; }
    case 'delete-session': modal('Delete session', '<p>This removes the session metadata and conversation content. Deliverable files stay on disk unless you also remove them.</p>', '<button class="btn danger" type="button" data-act="do-delete" data-keep="1">Delete, keep files</button><button class="btn danger" type="button" data-act="do-delete" data-keep="0">Delete session and files</button>'); return;
    case 'do-delete': await api(`/api/sessions/${sid}?keep_deliverables=${el.dataset.keep}`, { method: 'DELETE' }); closeModal(); await loadSessions(); await openSession(null); renderComposer(); renderInspector(); return;
    case 'save-settings': return saveSettings();
    case 'clear-content': await api('/api/history?content_only=1', { method: 'DELETE' }); toast('Conversation content cleared; metadata kept.'); closeModal(); return loadSessions();
    case 'delete-all': await api('/api/history?content_only=0', { method: 'DELETE' }); toast('All sessions deleted; deliverable files kept.'); closeModal(); await loadSessions(); return openSession(null);
    case 'run-check': return runCheck(el.dataset.agent);
    default: return undefined;
  }
}
$('content').addEventListener('scroll', () => {
  const c = $('content'); S.nearBottom = c.scrollHeight - c.scrollTop - c.clientHeight < 140;
  if (S.nearBottom) { S.unseen = 0; $('jump').classList.remove('show'); } else $('jump').classList.add('show');
});
$('jump').addEventListener('click', () => { const c = $('content'); c.scrollTop = c.scrollHeight; S.nearBottom = true; S.unseen = 0; $('jump').classList.remove('show'); });
$('btnNew').addEventListener('click', async () => { await openSession(null); renderComposer(); renderInspector(); });
$('btnSettings').addEventListener('click', openSettings);
$('btnHandoffs').addEventListener('click', showHandoffs);
$('btnHealth').addEventListener('click', () => loadHealth(true).then(() => { renderStrip(); renderInspector(); }));
$('btnHam').addEventListener('click', () => $('app').classList.toggle('side-open'));
$('modalClose').addEventListener('click', closeModal);
$('modalBg').addEventListener('click', (e) => { if (e.target === $('modalBg')) closeModal(); });
let st = null;
$('search').addEventListener('input', (e) => { clearTimeout(st); st = setTimeout(() => { S.q = e.target.value; loadSessions(); }, 250); });
document.addEventListener('keydown', (e) => { if (e.key === 'Escape') closeModal(); });

function renderAll() { renderTop(); renderStrip(); renderTimeline(); renderInspector(); }
(async function init() {
  if (window.innerWidth < 1240) $('app').classList.add('no-inspector');   // overlay drawer starts closed on narrow screens
  renderFilters();
  try { S.settings = await api('/api/settings'); } catch (e) { toast(e.message, true); }
  await Promise.all([loadSessions(), loadHealth(false)]);
  renderAll(); renderComposer();
  setInterval(loadSessions, 15000);
})();
