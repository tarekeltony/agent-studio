// Agent Studio: the Teams area (agent profiles, teams, workflow designer, versions, import and export, running a team,
// projects of several teams, the comparison arena) and the live view of a running team inside a conversation.
// Plain ES module, no framework. CSP-safe: no inline handlers; one delegated listener per root, actions in data-tm
// attributes (never data-act/data-view, which the main screen's own click handler reads). Arabic is the source text;
// the English screen is generated from these strings, so every sentence stays one whole Arabic run where possible.

// ================================================================ labels
const EFFORT_AR = { '': 'افتراضي الأداة', low: 'منخفض', medium: 'متوسط', high: 'عالي', xhigh: 'عالي جدًا', max: 'أقصى' };
const KINDS = ['task', 'review', 'decision', 'deliver'];
const KIND_AR = { task: 'مهمة', review: 'مراجعة', decision: 'قرار ليك', deliver: 'تسليم' };
const ROUTES = ['pass', 'fail', 'insufficient', 'default'];
const ROUTE_AR = { pass: 'لو نجحت', fail: 'لو محتاجة تعديل', insufficient: 'لو المعلومات مش كفاية', default: 'في أي حالة تانية' };
const ROUTE_SHORT = { pass: 'نجحت', fail: 'تعديل', insufficient: 'مش كفاية', default: 'غير كده', exhausted: 'خلصت اللفّات' };
const ROUTE_EXTRA = { exhausted: 'لو خلص عدد اللفّات' };
const RESERVED_ON = ['default', 'exhausted'];
const ON_FAIL = [['ask', 'اسألني (أعيد، أتخطى، أوقف)'], ['stop', 'وقّف الشغل'], ['skip', 'كمّل من غيرها']];
const COMM = [['open', 'مفتوح', 'الكل يكلّم الكل'], ['via_leader', 'عن طريق القائد', 'كل الكلام بيعدّي على القائد'], ['subteam', 'جوه الفريق الفرعي', 'كل فريق فرعي يتكلم جواه، والقادة بينهم'],
  ['independent_then_share', 'كل واحد لوحده', 'كل واحد يشتغل لوحده وبعدين يشاركوا'], ['explicit', 'قواعد محددة', 'إنت بتحدد مين يكلّم مين وفي إيه']];
const MSG_TYPES = [['question', 'سؤال'], ['evidence', 'معلومة أو دليل'], ['assign', 'تكليف'], ['review_request', 'طلب مراجعة'], ['scope_change', 'تغيير في النطاق']];
const MEMBER_STATE = { idle: ['مستني شغل', 'mute'], working: ['شغال', 'run'], queued: ['في الطابور', 'warn'], waiting: ['مستني', 'warn'], done: ['خلص', 'ok'],
  failed: ['فشل', 'bad'], replaced: ['اتبدّل', 'mute'], temporary: ['مؤقت', 'mute'] };
const STEP_STATE = { pending: ['لسه', 'mute'], ready: ['جاهزة', 'mute'], waiting: ['مستنية', 'warn'], queued: ['في الطابور', 'warn'], running: ['شغالة', 'run'],
  done: ['خلصت', 'ok'], failed: ['فشلت', 'bad'], skipped: ['اتعدّت', 'mute'] };
const PROGRAM_STATE = { running: ['شغال', 'run'], working: ['شغال', 'run'], waiting: ['مستني فريق تاني', 'warn'], blocked_on_team: ['مستني فريق تاني', 'warn'],
  reviewing: ['بيراجع تسليم', 'warn'], review: ['بيراجع تسليم', 'warn'], blocked: ['متوقف', 'bad'], stopped: ['متوقف', 'bad'], failed: ['متوقف', 'bad'],
  done: ['خلص', 'ok'], completed: ['خلص', 'ok'], pending: ['لسه مابدأش', 'mute'], queued: ['لسه مابدأش', 'mute'] };
const USAGE_KIND = { measured: 'متقاس', estimated: 'تقديري', unavailable: 'مش متاح' };
const CODE_AR = {
  missing_profile: 'العضو ده من غير ملف.', unknown_profile: 'الملف بتاع العضو ده مش موجود.', archived_profile: 'العضو ده على ملف مؤرشف.',
  self_reports_to: 'العضو مينفعش يرفع لنفسه.', unknown_reports_to: 'العضو بيرفع لحد مش في الفريق.', circular_reporting: 'فيه دايرة في مين بيرفع لمين.',
  self_review: 'العضو مينفعش يراجع شغله.', unknown_review_target: 'العضو بيراجع شغل حد مش في الفريق.', unknown_leader: 'القائد مش من أعضاء الفريق.',
  leader_required: 'الفريق محتاج قائد: فيه تقارير أو فرق فرعية أو التواصل عن طريق القائد.', unknown_comm_member: 'قاعدة تواصل فيها حد مش في الفريق.',
  no_rules: 'التواصل بقواعد محددة من غير ولا قاعدة: محدش هيقدر يكلّم حد.', no_subteams: 'التواصل جوه الفرق الفرعية، والفريق مفيهوش فرق فرعية.',
  subteam_lead_missing: 'الفريق الفرعي ده من غير قائد.', subteam_lead_unknown: 'قائد الفريق الفرعي مش من الأعضاء.', subteam_lead_not_in_subteam: 'قائد الفريق الفرعي لازم يبقى عضو فيه.',
  model_unavailable: 'الموديل ده مش متاح على الأداة دي.', invalid_model: 'الموديل أو الـ effort ده مش مقبول.', model_unverified: 'مقدرتش أتأكد من الموديل؛ قايمة الموديلات مش متاحة دلوقتي.',
  flat_team_large: 'فريق كبير من غير قائد: فكّر تحدد قائد.', no_members: 'الفريق مفيهوش أعضاء.', duplicate_member_id: 'فيه عضوين بنفس الرقم.',
  missing_assignee: 'الخطوة دي من غير مسؤول.', unmapped_role: 'مفيش عضو في الفريق ماسك الدور ده.', unknown_assignee: 'المسؤول عن الخطوة مش من أعضاء الفريق.',
  unknown_reference: 'الخطوة مربوطة بخطوة مش موجودة.', unknown_route: 'المسار بيروح لخطوة مش موجودة.', bad_max_iterations: 'عدد اللفّات لازم يبقى 1 أو أكتر.',
  bad_on_failure: 'اختار هيحصل إيه لو الخطوة فشلت.', decision_without_options: 'القرار محتاج اختيارات.', review_without_fail_route: 'المراجعة محتاجة مسار لو الشغل محتاج تعديل.',
  static_cycle: 'فيه دايرة في «يبدأ بعد» و«بياخد من»؛ استخدم مسار رجوع بدلها.', no_deliver_step: 'مفيش خطوة تسليم.', no_start_step: 'كل الخطوات مستنية بعض، فمفيش حاجة هتبدأ.',
  unreachable_step: 'الخطوة دي عمرها ما هتبدأ.', unbounded_loop: 'اللفّة دي مالهاش طريق للخروج لتسليم أو نهاية.', no_share_step: 'كل واحد بيشتغل لوحده ومفيش خطوة مشاركة: محدش هيشوف شغل التاني.',
  duplicate_step: 'فيه خطوتين بنفس الرقم.', no_steps: 'الـ workflow مفيهوش خطوات.',
};
const SOON = 'الجزء ده لسه مش متاح في الخدمة؛ هيشتغل أول ما يتضاف.';
const TABS = [['teams', 'الفرق'], ['profiles', 'ملفات الـ agents'], ['workflows', 'الـ workflows'], ['programs', 'مشروع بأكتر من فريق'], ['arena', 'ساحة المقارنة']];

// ================================================================ state and helpers
const T = { ctx: null, root: null, tab: 'teams', providers: null, provErr: '', profiles: null, profErr: '', profQ: '', profArch: false, pe: null,
  teams: null, teamsErr: '', te: null, wfs: null, wfErr: '', pgList: null, pg: null, pgView: null, arList: null, ar: null, arView: null, timer: null };

function esc(s) { return String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])); }
let SEQ = 0;
function uid(p) { SEQ += 1; return p + Date.now().toString(36).slice(-4) + SEQ.toString(36) + Math.random().toString(36).slice(2, 5); }
const clone = (o) => JSON.parse(JSON.stringify(o ?? null));
function getP(o, path) { return String(path).split('.').reduce((x, k) => (x == null ? undefined : x[k]), o); }
function setP(o, path, v) {
  const ks = String(path).split('.'); let x = o;
  for (let i = 0; i < ks.length - 1; i++) { const k = ks[i]; if (x[k] == null || typeof x[k] !== 'object') x[k] = /^\d+$/.test(ks[i + 1]) ? [] : {}; x = x[k]; }
  x[ks[ks.length - 1]] = v;
}
const arr = (x) => (Array.isArray(x) ? x : x == null || x === '' ? [] : [x]);
const lines = (t) => String(t || '').split('\n').map((s) => s.trim()).filter(Boolean);
const isRtl = () => (document.documentElement.dir || 'rtl') === 'rtl';
const backArrow = () => (isRtl() ? '→' : '←');
function langOf(ctx) { return (ctx && ctx.lang) || (document.documentElement.lang === 'en' ? 'en' : 'ar'); }
function toMs(ts) { if (ts == null || ts === '') return null; if (typeof ts === 'number') return ts < 1e12 ? ts * 1000 : ts; const n = Date.parse(ts); return Number.isNaN(n) ? null : n; }
function fmtWhen(ts, ctx = T.ctx) {
  const ms = toMs(ts); if (ms == null) return '';
  return new Date(ms).toLocaleString(langOf(ctx) === 'en' ? 'en-GB' : 'ar-EG', { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit', hour12: true, timeZone: 'Africa/Cairo' });   // 11-Nov: Cairo, 12-hour
}
function dur(s) { if (s == null || Number.isNaN(Number(s))) return ''; s = Math.max(0, Math.round(Number(s))); return s < 60 ? `${s} ث` : `${Math.floor(s / 60)} د ${s % 60} ث`; }
function clip(t, n) { t = String(t || ''); return t.length > n ? t.slice(0, n - 1) + '…' : t; }
function badge(word, cls) { return `<span class="badge ${cls || 'mute'}">${esc(word)}</span>`; }
function letter(name) { const t = String(name || '').trim(); return t ? t[0].toUpperCase() : '?'; }
function toast(msg, err) { if (T.ctx && T.ctx.toast) T.ctx.toast(msg, err); }
function note(text, cls = '') { return `<p class="tm-note ${cls}">${esc(text)}</p>`; }

// ---------------------------------------------------------------- the service
const MISSING_RX = /^(not found|not implemented|method not allowed)$/i;
function missing(e) { return !!e && (e.status === 404 || e.status === 405 || e.status === 501 || MISSING_RX.test(String(e.message || '').trim())); }
function q(ctx, path, method, body) {
  if (!method) return ctx.api(path);
  return ctx.api(path, { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body ?? {}) });
}
const get = (path, ctx = T.ctx) => q(ctx, path);
const post = (path, body, ctx = T.ctx) => q(ctx, path, 'POST', body);
const put = (path, body, ctx = T.ctx) => q(ctx, path, 'PUT', body);
// field errors from a refused save: the error may carry them (errors/detail) or the message may be JSON
function errList(e) {
  let d = e && (e.errors || e.detail);
  if (!d && e && /^[[{]/.test(String(e.message || '').trim())) { try { d = JSON.parse(e.message); } catch (_) { d = null; } }
  if (d && !Array.isArray(d) && typeof d === 'object') d = arr(d.errors).length ? d.errors : d.detail && typeof d.detail === 'object' ? d.detail : [d];
  if (Array.isArray(d) && d.length) return d.map(normErr);
  return [{ field: '', message: (e && e.message) || 'حصل خطأ' }];
}
function normErr(x) {
  if (typeof x === 'string') return { field: '', message: x };
  const loc = Array.isArray(x.loc) ? x.loc.filter((k) => k !== 'body').join('.') : '';
  let field = x.field || x.path || loc || '';
  const msg = x.message || x.msg || x.error || JSON.stringify(x);
  if (!field && x.code === 'invalid_field') field = (String(msg).match(/^([a-z_]+)[.\s:]/) || [])[1] || '';   // "tools.mcp must be ..."
  return { field, code: x.code || '', message: (x.code && CODE_AR[x.code]) || msg, detail: msg, member: x.member || x.member_id, subteam: x.subteam, step: x.step || x.step_id, edge: x.edge };
}
function normVal(r) {
  r = r || {};
  const errors = arr(r.errors || r.problems).map(normErr), warnings = arr(r.warnings).map(normErr);
  return { ok: r.ok ?? r.valid ?? errors.length === 0, errors, warnings, unmapped: arr(r.unmapped_roles || r.unmapped) };
}
function normProviders(r) {
  let list = [];
  if (Array.isArray(r)) list = r;
  else if (r && Array.isArray(r.providers)) list = r.providers;
  else if (r && typeof r === 'object') list = Object.entries(r.providers || r).filter(([, v]) => v && typeof v === 'object').map(([id, v]) => ({ id, ...v }));
  return list.map((p) => ({
    id: p.id || p.name, label: p.label || p.title || p.id || p.name,
    models: arr(p.models).map((m) => (typeof m === 'string' ? { id: m, label: m } : { id: m.id || m.slug, label: m.label || m.name || m.id, efforts: m.efforts, ok: m.supported !== false && m.available !== false, reason: m.reason || '' })),
    efforts: arr(p.efforts).length ? arr(p.efforts) : ['low', 'medium', 'high', 'xhigh', 'max'],
    supports: p.supports || {}, notes: p.notes || {}, loading: !!(p.models_loading || p.loading), modelsError: p.models_error || '',
    default_model: p.default_model || p.own_model || '', default_effort: p.default_effort || p.own_effort || '',
    serial: p.serial ?? p.one_at_a_time ?? p.id === 'codex', available: p.available !== false, reason: p.reason || p.error || '',
  }));
}
// supports[key]: true = supported; false or a sentence = not supported (the sentence is the reason)
// supports[key]: true = supported; false or a sentence = not supported. The service calls the MCP list "mcp_allowlist".
const SUP_KEY = { mcp: ['mcp', 'mcp_allowlist'] };
const SUP_AR = { skills: 'الأداة دي مابتقدرش تحمّل skills لمكالمة؛ اللي تكتبه بيتحفظ كملاحظة في التعليمات بس.', mcp: 'الأداة دي مابتقبلش قايمة أدوات MCP.',
  web: 'الأداة دي مابتقبلش إعداد البحث على النت.', model: 'الأداة دي مابتقبلش اختيار موديل.', effort: 'الأداة دي مابتقبلش اختيار الـ effort.' };
function sup(p, key) {
  if (!p) return { ok: false, reason: 'الأداة دي مش متاحة' };
  const s = p.supports, keys = SUP_KEY[key] || [key];
  if (Array.isArray(s)) return keys.some((k) => s.includes(k)) ? { ok: true } : { ok: false, reason: SUP_AR[key] || 'الأداة دي مابتدعمش ده' };
  const k = keys.find((x) => s && s[x] !== undefined), v = k ? s[k] : undefined;
  if (v === undefined || v === true) return { ok: true };
  if (v && typeof v === 'object') return v.supported === false || v.ok === false ? { ok: false, reason: v.reason || SUP_AR[key] || 'الأداة دي مابتدعمش ده' } : { ok: true };
  return { ok: false, reason: typeof v === 'string' && v ? v : SUP_AR[key] || 'الأداة دي مابتدعمش ده' };
}
const prov = (id) => (T.providers || []).find((p) => p.id === id);
const PROV_NAME = { claude: 'Claude', codex: 'Codex', agy: 'agy', gemini: 'Gemini' };
const provLabel = (id) => (prov(id) || {}).label || PROV_NAME[id] || id || '';
async function loadProviders(force) {
  if (T.providers && !force) return T.providers;
  try { T.providers = normProviders(await get('/api/providers')); T.provErr = ''; } catch (e) { T.providers = T.providers || []; T.provErr = missing(e) ? SOON : e.message; }
  return T.providers;
}
async function loadProfiles(force) {
  if (T.profiles && !force) return T.profiles;
  try { const r = await get('/api/profiles?include_archived=1'); T.profiles = arr(r.profiles || r).map(normProfile); T.profErr = ''; } catch (e) { T.profiles = T.profiles || []; T.profErr = missing(e) ? SOON : e.message; }
  return T.profiles;
}
function normProfile(p) {
  p = { ...p };
  p.tools = { mcp: [], web: null, skills: [], ...(p.tools || {}) };
  for (const k of ['responsibilities', 'references']) p[k] = arr(p[k]);
  p.tools.mcp = arr(p.tools.mcp); p.tools.skills = arr(p.tools.skills);
  p.permissions = p.permissions && typeof p.permissions === 'object' ? p.permissions : { mode: 'full' };
  return p;
}
const profileOf = (id) => (T.profiles || []).find((p) => p.id === id);
function modelText(model, effort) {
  if (!model && !effort) return 'افتراضي الأداة';
  return [model || 'الموديل الافتراضي', effort ? (EFFORT_AR[effort] || effort) : ''].filter(Boolean).join(' · ');
}

// ---------------------------------------------------------------- dialog (own, so the module works on any page)
const D = { el: null, ret: null, onAction: null, ctx: null, state: {}, render: null, onChange: null };
function dlg(title, body, foot, opts = {}) {
  closeDlg();
  const bg = document.createElement('div');
  bg.className = 'tm-dlg-bg';
  bg.innerHTML = `<div class="tm-dlg${opts.wide ? ' wide' : ''}" role="dialog" aria-modal="true" aria-labelledby="tmDlgT"><div class="tm-dlg-h"><h3 id="tmDlgT" dir="auto">${esc(title)}</h3>
    <button class="tbtn" type="button" data-tm="dlg-close">اقفل</button></div><div class="tm-dlg-b" id="tmDlgB">${body}</div><div class="tm-dlg-f" id="tmDlgF">${foot || ''}</div></div>`;
  D.ret = document.activeElement; D.el = bg; D.onAction = opts.onAction || null; D.ctx = opts.ctx || T.ctx;
  bg.addEventListener('click', (ev) => { if (ev.target === bg) return closeDlg(); onClick(ev, 'dlg'); });
  bg.addEventListener('input', onInput); bg.addEventListener('change', onInput);
  bg.addEventListener('keydown', (ev) => {
    if (ev.key === 'Escape') { ev.stopPropagation(); closeDlg(); return; }
    if (ev.key === 'Tab') {   // keep focus inside the dialog
      const f = [...bg.querySelectorAll('button, input, select, textarea, [tabindex="0"]')].filter((x) => !x.disabled && x.offsetParent);
      if (!f.length) return; const i = f.indexOf(document.activeElement);
      if (ev.shiftKey && i <= 0) { ev.preventDefault(); f[f.length - 1].focus(); } else if (!ev.shiftKey && i === f.length - 1) { ev.preventDefault(); f[0].focus(); }
    }
  });
  document.body.appendChild(bg);
  const first = bg.querySelector('.tm-dlg-b textarea, .tm-dlg-b input:not([type=checkbox]), .tm-dlg-b select') || bg.querySelector('[data-tm=dlg-close]');
  setTimeout(() => first && first.focus(), 20);
  return bg;
}
function closeDlg() { D.render = null; D.onChange = null; if (!D.el) return; D.el.remove(); D.el = null; D.onAction = null; const r = D.ret; D.ret = null; if (r && r.isConnected && r.focus) r.focus(); }
const dlgBody = (html) => { const b = document.getElementById('tmDlgB'); if (b) b.innerHTML = html; };
const dlgFoot = (html) => { const b = document.getElementById('tmDlgF'); if (b) b.innerHTML = html; };
function confirmDlg(title, text, yesLabel, onYes, danger) {
  dlg(title, `<p dir="auto">${esc(text)}</p>`, `<button class="tbtn" type="button" data-tm="dlg-close">لأ</button><button class="tbtn ${danger ? 'stop' : 'pri'}" type="button" data-tm="dlg-yes">${esc(yesLabel)}</button>`,
    { onAction: (a) => { if (a === 'dlg-yes') { closeDlg(); onYes(); return true; } return false; } });
}

// ================================================================ diagrams (SVG, shared by the editor and the live run)
// ---------------------------------------------------------------- hierarchy: leader on top, subteams as groups, reporting lines
const HW = 168, HH = 82, HGX = 22, HGY = 58;
function hierLayout(h) {
  const members = arr(h.members), ids = members.map((m) => m.id), rt = h.reports_to || {}, cyc = new Set();
  const leader = ids.includes(h.leader) ? h.leader : '';
  const parent = {};
  for (const id of ids) { let p = rt[id]; if (!ids.includes(p) || p === id) p = id !== leader && leader ? leader : ''; parent[id] = p; }
  for (const id of ids) {   // a reporting circle cannot be drawn as a tree: attach it to the leader and flag it
    const seen = new Set([id]); let p = parent[id];
    while (p) { if (seen.has(p)) { cyc.add(id); parent[id] = id !== leader && leader ? leader : ''; break; } seen.add(p); p = parent[p]; }
  }
  const sub = {}; arr(h.subteams).forEach((s, i) => { arr(s.members).concat(s.lead ? [s.lead] : []).forEach((m) => { if (sub[m] == null) sub[m] = i; }); });
  const kids = {}; ids.forEach((id) => (kids[id] = []));
  const roots = [];
  ids.forEach((id) => (parent[id] ? kids[parent[id]].push(id) : roots.push(id)));
  const order = (list) => list.slice().sort((a, b) => (sub[a] ?? 999) - (sub[b] ?? 999) || ids.indexOf(a) - ids.indexOf(b));
  const W = {};
  const width = (id, guard = 0) => { if (guard > ids.length) return HW; const k = order(kids[id]); const w = k.reduce((s, c) => s + width(c, guard + 1), 0) + Math.max(0, k.length - 1) * HGX; return (W[id] = Math.max(HW, w)); };
  const pos = {};
  const place = (id, x0, depth) => {
    pos[id] = { x: x0 + (W[id] - HW) / 2, y: 28 + depth * (HH + HGY) };
    const k = order(kids[id]); const tot = k.reduce((s, c) => s + W[c], 0) + Math.max(0, k.length - 1) * HGX;
    let x = x0 + (W[id] - tot) / 2; k.forEach((c) => { place(c, x, depth + 1); x += W[c] + HGX; });
  };
  let x = 16; const rs = order(roots).sort((a, b) => (a === leader ? -1 : b === leader ? 1 : 0));
  rs.forEach((r) => { width(r); place(r, x, 0); x += W[r] + HGX * 2; });
  const ps = Object.values(pos);
  return { pos, parent, cyc, leader, w: Math.max(320, ...ps.map((p) => p.x + HW + 16)), h: Math.max(140, ...ps.map((p) => p.y + HH + 24)) };
}
function hierSvg(h, opts = {}) {
  const members = arr(h.members);
  if (!members.length) return `<div class="tm-empty">${esc(opts.empty || 'لما تضيف أعضاء، الهيكل هيظهر هنا.')}</div>`;
  const L = hierLayout(h);
  const boxes = arr(h.subteams).map((s, i) => {
    const ms = [...new Set(arr(s.members).concat(s.lead ? [s.lead] : []))].filter((m) => L.pos[m]);
    if (!ms.length) return '';
    const x1 = Math.min(...ms.map((m) => L.pos[m].x)) - 8, y1 = Math.min(...ms.map((m) => L.pos[m].y)) - 30, x2 = Math.max(...ms.map((m) => L.pos[m].x)) + HW + 8, y2 = Math.max(...ms.map((m) => L.pos[m].y)) + HH + 8;
    return `<g class="tm-sub s${i % 4}"><rect x="${x1}" y="${y1}" width="${x2 - x1}" height="${y2 - y1}" rx="14"/><text x="${(x1 + x2) / 2}" y="${y2 - 0}" dy="-0" class="tm-sub-t" transform="translate(0 14)">${esc(clip(s.name || 'فريق فرعي', 26))}</text></g>`;
  }).join('');
  const links = members.map((m) => {
    const p = L.parent[m.id]; if (!p || !L.pos[p]) return '';
    const a = L.pos[p], b = L.pos[m.id], x1 = a.x + HW / 2, y1 = a.y + HH, x2 = b.x + HW / 2, y2 = b.y - 15, my = y1 + (y2 - y1) / 2;
    return `<path class="tm-hl${L.cyc.has(m.id) ? ' bad' : ''}" d="M${x1} ${y1} V${my} H${x2} V${y2}"/>`;
  }).join('');
  const nodes = members.map((m) => {
    const p = L.pos[m.id], st = m.state ? (MEMBER_STATE[m.state] || [m.state, 'mute']) : null, lead = m.id === L.leader;
    const model = m.model_actual || m.model || 'افتراضي الأداة';
    return `<g class="tm-hn${st ? ' st-' + esc(st[1]) : ''}${lead ? ' lead' : ''}${m.temporary ? ' temp' : ''}${L.cyc.has(m.id) ? ' cyc' : ''}" transform="translate(${p.x} ${p.y})" data-tm-member="${esc(m.id)}">
      <title>${esc([m.name, m.role, provLabel(m.provider), model, st ? st[0] : ''].filter(Boolean).join(' · '))}</title>
      <rect class="tm-hb" width="${HW}" height="${HH}" rx="14"/>
      <circle class="tm-hav p-${esc(m.provider || 'x')}" cx="${HW / 2}" cy="0" r="15"/><text class="tm-havt" x="${HW / 2}" y="5">${esc(letter(m.name))}</text>
      ${lead ? `<g class="tm-hlead" transform="translate(${HW - 30} 0)"><rect x="-24" y="-9" width="48" height="18" rx="9"/><text y="4">القائد</text></g>` : ''}
      <text class="tm-hn1" x="${HW / 2}" y="32">${esc(clip(m.name || 'عضو', 20))}</text>
      <text class="tm-hn2" x="${HW / 2}" y="50">${esc(clip(m.role || 'من غير دور', 24))}</text>
      <text class="tm-hn3" x="${HW / 2}" y="68">${esc(clip([provLabel(m.provider), model].filter(Boolean).join(' · '), 28))}</text>
      ${st ? `<circle class="tm-hst ${esc(st[1])}" cx="14" cy="14" r="5"/>` : ''}</g>`;
  }).join('');
  return `<div class="tm-svgbox"><svg class="tm-svg tm-hier" viewBox="0 -20 ${L.w} ${L.h + 24}" width="${L.w}" height="${L.h + 24}" role="img" aria-label="${esc(opts.label || 'هيكل الفريق')}">${boxes}${links}${nodes}</svg></div>
    ${L.cyc.size ? note('فيه دايرة في مين بيرفع لمين؛ اتعرضت تحت القائد لحد ما تتصلح.', 'bad') : ''}`;
}

// ---------------------------------------------------------------- workflow graph: steps are nodes; after/inputs solid, routes labelled and coloured
const NW = 180, NH = 64, GX = 44, GY = 74;
let SVGN = 0;
function stepDeps(s, ids) { return [...new Set(arr(s.after).concat(arr(s.inputs)))].filter((d) => ids.includes(d) && d !== s.id); }
function autoLayout(spec) {
  const steps = arr(spec.steps), ids = steps.map((s) => s.id), lvl = {}, by = Object.fromEntries(steps.map((s) => [s.id, s]));
  const upstream = (sid) => { const seen = new Set(), st = [sid]; while (st.length) { const x = st.pop(); for (const d of stepDeps(by[x] || {}, ids)) if (!seen.has(d)) { seen.add(d); st.push(d); } } return seen; };
  const deps = {};
  steps.forEach((s) => (deps[s.id] = new Set(stepDeps(s, ids))));
  steps.forEach((s) => Object.values(s.on || {}).forEach((t) => { if (t && ids.includes(t) && t !== s.id && !upstream(s.id).has(t)) deps[t].add(s.id); }));
  ids.forEach((id) => (lvl[id] = 0));
  for (let pass = 0; pass <= steps.length; pass++) {
    let changed = false;
    for (const s of steps) {
      const d = [...deps[s.id]], l = d.length ? Math.min(steps.length, Math.max(...d.map((x) => lvl[x] + 1))) : 0;
      if (l !== lvl[s.id]) { lvl[s.id] = l; changed = true; }
    }
    if (!changed) break;
  }
  const rows = {}; steps.forEach((s) => (rows[lvl[s.id]] = rows[lvl[s.id]] || []).push(s.id));
  const widest = Math.max(1, ...Object.values(rows).map((r) => r.length)), full = widest * NW + (widest - 1) * GX;
  const pos = {};
  Object.entries(rows).forEach(([l, r]) => { const w = r.length * NW + (r.length - 1) * GX; r.forEach((id, i) => (pos[id] = { x: 30 + (full - w) / 2 + i * (NW + GX), y: 24 + Number(l) * (NH + GY) })); });
  return pos;
}
function flowPos(spec) {
  const auto = autoLayout(spec), lay = spec.layout || {}, pos = {};
  arr(spec.steps).forEach((s) => { const p = lay[s.id]; pos[s.id] = p && Number.isFinite(+p.x) && Number.isFinite(+p.y) ? { x: +p.x, y: +p.y } : auto[s.id] || { x: 30, y: 24 }; });
  return pos;
}
function flowEdges(spec) {
  const steps = arr(spec.steps), ids = steps.map((s) => s.id), out = [];
  steps.forEach((s) => {
    const after = arr(s.after), inputs = arr(s.inputs);
    [...new Set(after.concat(inputs))].filter((d) => { const src = steps.find((x) => x.id === d); return !(src && ROUTES.some((k) => (src.on || {})[k] === s.id)); }).forEach((d) => out.push({ from: d, to: s.id, kind: after.includes(d) ? 'after' : 'input', broken: !ids.includes(d) }));
    Object.entries(s.on || {}).forEach(([k, t]) => { if (t && t !== 'end') out.push({ from: s.id, to: t, kind: k, broken: !ids.includes(t) }); });
  });
  return out;
}
const edgeKey = (e) => `${e.from}>${e.to}:${e.kind}`;
const edgeKind = (k) => (ROUTES.includes(k) || k === 'exhausted' ? k : 'default');   // decision options draw like routes
function edgesSvg(spec, pos, bad = new Set()) {
  const seen = {};
  return flowEdges(spec).filter((e) => pos[e.from] && pos[e.to]).map((e) => {
    const a = pos[e.from], b = pos[e.to], pair = [e.from, e.to].sort().join('|'), n = (seen[pair] = (seen[pair] || 0) + 1) - 1;
    let d, lx, ly;
    if (e.from === e.to) {   // a step routed back to itself
      const x = a.x + NW, y = a.y + NH / 2; d = `M${x} ${y - 12} C${x + 60} ${y - 40}, ${x + 60} ${y + 40}, ${x} ${y + 12}`; lx = x + 46; ly = y;
    } else if (b.y > a.y + NH / 2) {   // forward: bottom of the source to the top of the target
      const off = n * 16, x1 = a.x + NW / 2 + off, y1 = a.y + NH, x2 = b.x + NW / 2 + off, y2 = b.y, c = Math.max(30, (y2 - y1) / 2);
      d = `M${x1} ${y1} C${x1} ${y1 + c}, ${x2} ${y2 - c}, ${x2} ${y2}`; lx = (x1 + x2) / 2; ly = (y1 + y2) / 2;
    } else {   // back or sideways: out of the side and around
      const side = b.x >= a.x - 4 ? 1 : -1, sx = side > 0 ? a.x + NW : a.x, tx = side > 0 ? b.x + NW : b.x, bulge = side * (56 + n * 26);
      const y1 = a.y + NH / 2 + n * 6, y2 = b.y + NH / 2 - n * 6, cx = (side > 0 ? Math.max(sx, tx) : Math.min(sx, tx)) + bulge;
      d = `M${sx} ${y1} C${cx} ${y1}, ${cx} ${y2}, ${tx} ${y2}`; lx = (sx + 6 * cx + tx) / 8; ly = (y1 + y2) / 2;
    }
    const kc = e.kind === 'after' || e.kind === 'input' ? e.kind : edgeKind(e.kind), lab = ROUTE_SHORT[e.kind] || (kc === 'default' && e.kind !== 'default' ? clip(e.kind, 12) : '');
    const k = edgeKey(e), isBad = e.broken || bad.has(k) || bad.has(`${e.from}>${e.to}`);
    return `<g class="tm-e k-${kc}${isBad ? ' bad' : ''}" data-tm-edge="${esc(k)}"><path d="${d}" marker-end="url(#tmArr-${kc})"/>${lab ? `<g class="tm-el" transform="translate(${lx} ${ly})"><rect x="-36" y="-10" width="72" height="20" rx="10"/><text y="4">${esc(lab)}</text></g>` : ''}</g>`;
  }).join('');
}
function assigneeLabel(a, members) {
  if (!a) return 'من غير مسؤول';
  if (String(a).startsWith('role:')) return String(a).slice(5);
  const m = arr(members).find((x) => x.id === a); return m ? (m.name || m.role || a) : a;
}
function nodesSvg(spec, pos, o) {
  return arr(spec.steps).map((s) => {
    const p = pos[s.id], st = o.status ? o.status[s.id] : null, stc = st ? (STEP_STATE[st.status] || [st.status, 'mute']) : null;
    const nIt = st ? Number(st.iteration ?? st.iterations ?? 0) : 0, it = nIt > 1 ? nIt : 0, kind = KINDS.includes(s.kind) ? s.kind : 'task';
    const cls = ['tm-n', 'k-' + kind, stc ? 'st-' + stc[1] : '', o.sel === s.id ? 'sel' : '', o.bad && o.bad.has(s.id) ? 'bad' : '', o.current && o.current.includes(s.id) ? 'cur' : ''].filter(Boolean).join(' ');
    const sub = [KIND_AR[kind], assigneeLabel(st && st.member ? st.member : s.assignee, o.members)].join(' · ');
    return `<g class="${cls}" transform="translate(${p.x} ${p.y})" data-tm-node="${esc(s.id)}"${o.readonly ? '' : ' tabindex="0" role="button"'} aria-label="${esc((s.name || s.id) + ' · ' + sub + (stc ? ' · ' + stc[0] : ''))}">
      <rect class="tm-nb" width="${NW}" height="${NH}" rx="12"/><rect class="tm-nk" x="0" y="10" width="5" height="${NH - 20}" rx="2.5"/>
      <text class="tm-nt" x="${NW / 2}" y="27">${esc(clip(s.name || 'خطوة من غير اسم', 22))}</text>
      <text class="tm-ns" x="${NW / 2}" y="47">${esc(clip(sub, 28))}</text>
      ${stc ? `<text class="tm-nst" x="${NW / 2}" y="${NH + 15}">${esc(stc[0])}</text>` : ''}
      ${it ? `<g class="tm-loop" transform="translate(${NW - 6} 2)"><circle r="12"/><text y="4">×${it}</text></g>` : ''}</g>`;
  }).join('');
}
function flowSvg(spec, o = {}) {
  spec = spec || {}; const steps = arr(spec.steps);
  if (!steps.length) return `<div class="tm-empty">${esc(o.empty || 'مفيش خطوات لسه. ضيف خطوة أو ابدأ من قالب.')}</div>`;
  const pos = flowPos(spec), id = ++SVGN;
  const w = Math.max(o.minW ?? 560, ...steps.map((s) => pos[s.id].x + NW + 130)), h = Math.max(220, ...steps.map((s) => pos[s.id].y + NH + 44));
  const mk = ['after', 'input', ...ROUTES, 'exhausted'].map((k) => `<marker id="tmArr-${k}" class="tm-mk k-${k}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z"/></marker>`).join('');
  return `<svg class="tm-svg tm-flow${o.readonly ? ' ro' : ''}" data-tm-flow="${id}" viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" role="${o.readonly ? 'img' : 'group'}" aria-label="${esc(o.label || 'خطوات الشغل')}">
    <defs>${mk}</defs><g class="tm-edges">${edgesSvg(spec, pos, o.badEdges)}</g><g class="tm-nodes">${nodesSvg(spec, pos, o)}</g></svg>`;
}
function flowLegend() {
  return `<div class="tm-legend"><span class="lg k-after">يبدأ بعد أو بياخد من</span>${ROUTES.map((k) => `<span class="lg k-${k}">${esc(ROUTE_AR[k])}</span>`).join('')}</div>`;
}

// ================================================================ the Teams area
export function openTeams(root, ctx) {
  T.root = root; T.ctx = ctx;
  if (!root._tmBound) {
    root._tmBound = true;
    root.addEventListener('click', (ev) => onClick(ev, 'root'));
    root.addEventListener('input', onInput); root.addEventListener('change', onInput);
    root.addEventListener('keydown', onKey);
    root.addEventListener('pointerdown', onPointerDown);
  }
  root.classList.add('tm');
  draw();
  Promise.all([loadProviders(), loadProfiles()]).then(() => draw());
  loadTab();
}
const loading = () => '<div class="tm-loading"><span class="spin"></span> بيحمّل…</div>';
function draw() {
  const r = T.root; if (!r) return;
  const top = r.scrollTop;
  r.innerHTML = `<div class="tm-wrap"><header class="tm-head"><div class="tm-title"><h2>الفرق</h2><p class="sub">جهّز فرق من الـ agents: كل عضو له ملف، وللفريق هيكل وطريقة شغل، وكل حفظ بيعمل نسخة جديدة.</p></div></header>
    <nav class="tm-tabs" role="tablist" aria-label="أقسام الفرق">${TABS.map(([k, l]) => `<button type="button" role="tab" aria-selected="${T.tab === k}" class="${T.tab === k ? 'on' : ''}" data-tm="tab" data-tm-k="${k}">${esc(l)}</button>`).join('')}</nav>
    <div class="tm-body" id="tmBody">${bodyHtml()}</div></div>`;
  r.scrollTop = top;
  afterDraw();
}
function bodyHtml() {
  switch (T.tab) {
    case 'profiles': return T.pe ? profileEditorHtml() : profilesListHtml();
    case 'workflows': return workflowsHtml();
    case 'programs': return T.pgView ? programViewHtml() : T.pg ? programFormHtml() : programsListHtml();
    case 'arena': return T.arView ? arenaViewHtml() : T.ar ? arenaFormHtml() : arenaListHtml();
    default: return T.te ? teamEditorHtml() : teamsListHtml();
  }
}
function afterDraw() { if (T.tab === 'programs' || T.tab === 'arena') schedulePoll(); }
async function loadTab() {
  if (T.tab === 'teams' && !T.teams) await loadTeams();
  if (T.tab === 'workflows' && !T.wfs) await Promise.all([loadWorkflows(), T.teams ? null : loadTeams()]);
  if (T.tab === 'programs' && !T.pgList) await loadPrograms();
  if (T.tab === 'arena' && !T.arList) await loadArenas();
  draw();
}
function errSlot(errs, key) { const m = errs && errs[key]; return m && m.length ? `<div class="tm-err" role="alert" data-tm-err="${esc(key)}">${m.map((x) => `<div>${esc(x)}</div>`).join('')}</div>` : ''; }
function groupErrs(list, keyFn) { const o = {}; list.forEach((e) => { const k = keyFn(e) || '_'; (o[k] = o[k] || []).push(e.message); }); return o; }
function errSummary(errs, known) {
  const rest = Object.entries(errs || {}).filter(([k]) => !known.includes(k)).flatMap(([, v]) => v);
  return rest.length ? `<div class="tm-err tm-err-top" role="alert">${rest.map((x) => `<div>${esc(x)}</div>`).join('')}</div>` : '';
}
function sel(bind, val, opts, extra = '') {
  return `<select data-tm-bind="${esc(`${bind}`)}" ${extra}>${opts.map((o) => { const [v, l, dis, title] = o; return `<option value="${esc(v)}"${String(v) === String(val ?? '') ? ' selected' : ''}${dis ? ' disabled' : ''}${title ? ` title="${esc(title)}"` : ''}>${esc(l)}</option>`; }).join('')}</select>`;
}
function segBtns(bind, cur, opts, re) {
  return `<span class="segc wrap" role="group">${opts.map(([v, l]) => `<button type="button" class="${JSON.stringify(cur ?? null) === JSON.stringify(v) ? 'on' : ''}" aria-pressed="${JSON.stringify(cur ?? null) === JSON.stringify(v)}" data-tm="seg" data-tm-path="${esc(`${bind}`)}" data-tm-val="${esc(JSON.stringify(v))}"${re ? ` data-tm-re="${esc(`${re}`)}"` : ''}>${esc(l)}</button>`).join('')}</span>`;
}
function chips(bind, list, opts = {}) {
  const dis = opts.disabled;
  return `<div class="tm-chips${dis ? ' dis' : ''}">${arr(list).map((c, i) => `<span class="tm-chip" dir="ltr">${esc(c)}${dis ? '' : `<button type="button" data-tm="chip-del" data-tm-path="${esc(`${bind}`)}" data-tm-i="${i}" aria-label="شيل">×</button>`}</span>`).join('')}
    ${dis ? '' : `<span class="tm-addchip"><input type="text" dir="ltr" data-tm-chipin="${esc(`${bind}`)}" placeholder="${esc(opts.ph || '')}" aria-label="${esc(opts.label || '')}"><button type="button" class="tbtn" data-tm="chip-add" data-tm-path="${esc(`${bind}`)}">ضيف</button></span>`}</div>`;
}
function modelSelects(bind, provId, model, effort, opts = {}) {
  const p = prov(provId), dis = !p ? ' disabled' : '';
  const sm = sup(p, 'model'), se = sup(p, 'effort');
  const models = p ? p.models : [], known = !model || models.some((m) => m.id === model);
  const mo = [['', opts.mDef || (p && p.default_model ? `افتراضي الأداة (${p.default_model})` : 'افتراضي الأداة')], ...(known ? [] : [[model, `${model} · مش في القايمة`, true]]),
    ...models.map((m) => [m.id, m.ok ? m.label : `${m.label} · ${m.reason || 'مش متاح'}`, !m.ok, m.reason])];
  const mm = models.find((m) => m.id === model), allowed = mm && arr(mm.efforts).length ? mm.efforts : null;
  const eo = [['', opts.eDef || (p && p.default_effort ? `افتراضي الأداة (${EFFORT_AR[p.default_effort] || p.default_effort})` : 'افتراضي الأداة')],
    ...(p ? p.efforts : []).map((e) => (allowed && !allowed.includes(e) ? [e, `${EFFORT_AR[e] || e} · الموديل ده مابيدعمهوش`, true] : [e, EFFORT_AR[e] || e]))];
  const mAttr = `data-tm-re="${esc(`${opts.re || ''}`)}"${sm.ok ? dis : ' disabled'}`, eAttr = `data-tm-re="${esc(`${opts.re || ''}`)}"${se.ok ? dis : ' disabled'}`;
  return `<label class="tm-f"><span>الموديل</span>${sel(`${bind}${opts.mKey || 'model'}`, model || '', mo, mAttr)}${sm.ok ? '' : `<small class="tm-why">${esc(sm.reason)}</small>`}</label>
    <label class="tm-f"><span>الـ effort</span>${sel(`${bind}${opts.eKey || 'effort'}`, effort || '', eo, eAttr)}${se.ok ? '' : `<small class="tm-why">${esc(se.reason)}</small>`}</label>`;
}

// ---------------------------------------------------------------- 1. profiles
function profilesListHtml() {
  if (!T.profiles) return loading();
  return `<div class="tm-bar"><input type="search" class="tm-search" dir="auto" placeholder="دوّر في الملفات" aria-label="دوّر في الملفات" value="${esc(T.profQ)}" data-tm-bind="ui|profQ" data-tm-re="profgrid">
    <label class="tm-check"><input type="checkbox" data-tm-bind="ui|profArch" data-tm-type="bool" data-tm-re="profgrid"${T.profArch ? ' checked' : ''}> اعرض المؤرشف</label>
    <span class="tm-sp"></span><button type="button" class="btn primary" data-tm="pe-new">ملف جديد</button></div>
    ${T.profErr ? note(T.profErr, 'warn') : ''}${T.provErr ? note('قايمة الأدوات والموديلات: ' + T.provErr, 'warn') : ''}
    <div class="tm-grid" id="tmProfGrid">${profGridHtml()}</div>`;
}
function profGridHtml() {
  const qq = T.profQ.trim().toLowerCase();
  const list = (T.profiles || []).filter((p) => (T.profArch || !p.archived) && (!qq || [p.name, p.description, p.specialization, p.provider, p.model].join(' ').toLowerCase().includes(qq)));
  if (!list.length) return `<div class="tm-empty">${esc(T.profiles && T.profiles.length ? 'مفيش ملفات بالبحث ده.' : 'مفيش ملفات لسه. الملف بيوصف agent متخصص: الأداة، والموديل، والتخصص، والتعليمات.')}</div>`;
  return list.map((p) => `<article class="tm-card${p.archived ? ' arch' : ''}">
    <header><span class="tm-av p-${esc(p.provider || 'x')}" aria-hidden="true">${esc(letter(p.name))}</span><div class="tm-ct"><b dir="auto">${esc(p.name || 'من غير اسم')}</b><span class="sub">${esc(provLabel(p.provider))}</span></div>${p.archived ? badge('مؤرشف', 'mute') : ''}</header>
    <div class="tm-meta" dir="auto">${esc(modelText(p.model, p.effort))}</div>
    ${p.specialization ? `<p class="tm-spec" dir="auto">${esc(p.specialization)}</p>` : ''}
    <footer><button type="button" class="tbtn" data-tm="pe-edit" data-tm-id="${esc(p.id)}">افتح</button><button type="button" class="tbtn" data-tm="pe-dup" data-tm-id="${esc(p.id)}">اعمل نسخة</button>
      <button type="button" class="tbtn" data-tm="pe-arch" data-tm-id="${esc(p.id)}">${p.archived ? 'رجّعه من الأرشيف' : 'أرشفه'}</button></footer></article>`).join('');
}
function blankProfile() {
  const p0 = (T.providers || []).find((p) => p.available) || (T.providers || [])[0];
  return normProfile({ name: '', description: '', provider: p0 ? p0.id : '', model: '', effort: '', specialization: '', responsibilities: [], instructions: '', output_format: '', completion_criteria: '', tools: { mcp: [], web: null, skills: [] }, references: [], permissions: { mode: 'full' } });
}
function openProfileEditor(p) { const d = p ? normProfile(clone(p)) : blankProfile(); T.pe = { id: p ? p.id : null, d, orig: JSON.stringify(d), errs: {} }; draw(); }
function profileEditorHtml() {
  return `<div class="tm-edhead"><button type="button" class="tbtn" data-tm="pe-cancel">${backArrow()} الملفات</button><h3 dir="auto">${esc(T.pe.id ? (T.pe.d.name || 'ملف') : 'ملف جديد')}</h3></div>
    <div id="tmPeForm">${peFormHtml()}</div>`;
}
function peFormHtml() {
  const d = T.pe.d, E = T.pe.errs, p = prov(d.provider);
  const provOpts = [['', 'اختار الأداة', true], ...(T.providers || []).map((x) => [x.id, x.available ? x.label : `${x.label} · ${x.reason || 'مش متاحة'}`, !x.available, x.reason])];
  const sMcp = sup(p, 'mcp'), sWeb = sup(p, 'web'), sSk = sup(p, 'skills');
  return `${errSummary(E, ['name', 'provider', 'model', 'effort', 'description', 'specialization', 'responsibilities', 'instructions', 'output_format', 'completion_criteria', 'tools', 'references'])}
  <section class="tm-sec"><h4>الأساسيات</h4><div class="tm-form">
    <label class="tm-f"><span>الاسم</span><input type="text" dir="auto" maxlength="80" data-tm-bind="pe|name" value="${esc(d.name)}">${errSlot(E, 'name')}</label>
    <label class="tm-f"><span>الأداة</span>${sel('pe|provider', d.provider, provOpts, 'data-tm-re="pe"')}${errSlot(E, 'provider')}</label>
    ${T.providers && T.providers.length ? modelSelects('pe|', d.provider, d.model, d.effort, { re: 'pe' }) : `<div class="tm-f full">${note(T.provErr || 'قايمة الموديلات مش متاحة دلوقتي.', 'warn')}</div>`}
    ${p && p.loading ? `<div class="tm-f full">${note('قايمة موديلات الأداة دي لسه بتحمّل؛ افتح الملف تاني بعد شوية.', 'warn')}</div>` : ''}${p && p.modelsError && !p.models.length ? `<div class="tm-f full">${note('مقدرتش أقرا قايمة موديلات الأداة دي؛ الافتراضي بس متاح.', 'warn')}</div>` : ''}
    ${errSlot(E, 'model')}${errSlot(E, 'effort')}
    <label class="tm-f full"><span>وصف قصير</span><input type="text" dir="auto" maxlength="200" data-tm-bind="pe|description" value="${esc(d.description)}"></label>
    <label class="tm-f full"><span>التخصص</span><input type="text" dir="auto" maxlength="200" placeholder="مثلًا: بحث وتحليل بيانات السوق" data-tm-bind="pe|specialization" value="${esc(d.specialization)}">${errSlot(E, 'specialization')}</label>
  </div></section>
  <section class="tm-sec"><h4>الشغل</h4><div class="tm-form">
    <label class="tm-f full"><span>المسؤوليات <small>كل مسؤولية في سطر</small></span><textarea rows="3" dir="auto" data-tm-bind="pe|responsibilities" data-tm-type="lines">${esc(arr(d.responsibilities).join('\n'))}</textarea>${errSlot(E, 'responsibilities')}</label>
    <label class="tm-f full"><span>التعليمات</span><textarea rows="4" dir="auto" data-tm-bind="pe|instructions">${esc(d.instructions)}</textarea>${errSlot(E, 'instructions')}</label>
    <label class="tm-f"><span>شكل المخرجات</span><textarea rows="2" dir="auto" data-tm-bind="pe|output_format">${esc(d.output_format)}</textarea></label>
    <label class="tm-f"><span>إمتى يعتبر الشغل خلص</span><textarea rows="2" dir="auto" data-tm-bind="pe|completion_criteria">${esc(d.completion_criteria)}</textarea></label>
  </div></section>
  <details class="tm-adv"${T.pe.advOpen ? ' open' : ''} data-tm-open="pe"><summary>خيارات متقدمة: الأدوات والمراجع والصلاحيات</summary>
    <div class="tm-form">
      <div class="tm-f full"><span>أدوات MCP المسموحة</span>${sMcp.ok ? chips('pe|tools.mcp', d.tools.mcp, { ph: 'server-name', label: 'اسم أداة MCP' }) : `${chips('pe|tools.mcp', d.tools.mcp, { disabled: true })}<small class="tm-why">${esc(sMcp.reason)}</small>`}</div>
      <div class="tm-f full"><span>البحث على النت</span>${sWeb.ok ? segBtns('pe|tools.web', d.tools.web, [[null, 'زي إعداد الأداة'], [true, 'مسموح'], [false, 'ممنوع']], 'pe') : `<small class="tm-why">${esc(sWeb.reason)}</small>`}</div>
      <div class="tm-f full"><span>الـ skills</span>${sSk.ok ? chips('pe|tools.skills', d.tools.skills, { ph: 'skill-name', label: 'اسم skill' }) : `${chips('pe|tools.skills', d.tools.skills, { disabled: true })}<small class="tm-why">${esc(sSk.reason)}</small>`}</div>
      ${errSlot(E, 'tools')}
      <div class="tm-f full"><span>مراجع <small>ملفات يرجع لها</small></span>
        ${arr(d.references).map((r, i) => `<div class="tm-row2"><input type="text" dir="auto" placeholder="الاسم" aria-label="اسم المرجع" data-tm-bind="${esc(`pe|references.${i}.name`)}" value="${esc(r.name)}"><input type="text" dir="ltr" placeholder="C:\\path\\file.md" aria-label="مسار المرجع" data-tm-bind="${esc(`pe|references.${i}.path`)}" value="${esc(r.path)}"><button type="button" class="tbtn" data-tm="list-del" data-tm-path="pe|references" data-tm-i="${i}" data-tm-re="pe" aria-label="شيل المرجع">×</button></div>`).join('')}
        <div><button type="button" class="tbtn" data-tm="list-add" data-tm-path="pe|references" data-tm-tpl="ref" data-tm-re="pe">ضيف مرجع</button></div>${errSlot(E, 'references')}</div>
      <div class="tm-f full"><span>الصلاحيات</span><label class="tm-check"><input type="radio" checked disabled> تنفيذ كامل</label>
        <small class="sub">ده الاختيار الوحيد: كل agent في الفريق بيشتغل بصلاحية كاملة زي باقي المحادثات في البرنامج، ومفيش وضع قراية بس.</small></div>
    </div></details>
  <div class="tm-actions"><button type="button" class="btn primary" data-tm="pe-save">احفظ</button><button type="button" class="btn" data-tm="pe-cancel">إلغاء</button>
    ${T.pe.id ? `<span class="tm-sp"></span><button type="button" class="btn" data-tm="pe-dup" data-tm-id="${esc(T.pe.id)}">اعمل نسخة</button><button type="button" class="btn" data-tm="pe-arch" data-tm-id="${esc(T.pe.id)}">${T.pe.d.archived ? 'رجّعه من الأرشيف' : 'أرشفه'}</button>` : ''}</div>`;
}
async function saveProfile() {
  const pe = T.pe, d = pe.d, errs = {};
  d.references = arr(d.references).filter((r) => (r.name || '').trim() || (r.path || '').trim());
  if (!String(d.name || '').trim()) errs.name = ['اكتب اسم للملف.'];
  if (!d.provider) errs.provider = ['اختار الأداة اللي هيشتغل بيها.'];
  if (Object.keys(errs).length) { pe.errs = errs; rerender('pe'); focusErr(); return; }
  try {
    if (pe.id) await put(`/api/profiles/${encodeURIComponent(pe.id)}`, d); else await post('/api/profiles', d);
    const r = pe.id ? await get(`/api/profiles/${encodeURIComponent(pe.id)}`).catch(() => null) : null;
    toast(r && r.warning ? `الملف اتحفظ، بس: ${r.warning}` : 'الملف اتحفظ'); await loadProfiles(true); T.pe = null; draw();
  } catch (e) { pe.errs = groupErrs(errList(e), (x) => String(x.field || '').split('.')[0]); rerender('pe'); focusErr(); }
}
async function dupProfile(id) {
  const p = profileOf(id); if (!p) return;
  try { await post(`/api/profiles/${encodeURIComponent(id)}/duplicate`, {}); }
  catch (e) {
    if (!missing(e)) return toast(e.message, true);
    try { const c = clone(p); delete c.id; c.name = `${p.name} (نسخة)`; c.archived = false; await post('/api/profiles', c); } catch (e2) { return toast(e2.message, true); }
  }
  toast('اتعملت نسخة من الملف'); await loadProfiles(true); if (T.pe) T.pe = null; draw();
}
async function archProfile(id) {
  const p = profileOf(id); if (!p) return;
  try { await post(`/api/profiles/${encodeURIComponent(id)}/archive`, { archived: !p.archived }); }
  catch (e) { if (!missing(e)) return toast(e.message, true); try { await put(`/api/profiles/${encodeURIComponent(id)}`, { ...p, archived: !p.archived }); } catch (e2) { return toast(e2.message, true); } }
  toast(p.archived ? 'الملف رجع من الأرشيف' : 'الملف اتأرشف'); await loadProfiles(true); if (T.pe) T.pe = null; draw();
}
function focusErr() { setTimeout(() => { const e = (T.root || document).querySelector('.tm-err'); if (e) e.scrollIntoView({ block: 'center', behavior: 'smooth' }); }, 30); }

// ---------------------------------------------------------------- 2. teams: list and editor
// The editor keeps relations where they are edited (reporting lines, subteam membership and reviews as maps and lists);
// the service keeps them on each member. These two functions are the only place that knows both shapes.
// older drafts used short ids; anything else is the service's own id
const COMM_FROM = { leader: 'via_leader', independent: 'independent_then_share', rules: 'explicit' };
function fromServer(raw) {
  const r = clone(raw) || {}, d = { ...r }, ms = arr(r.members);
  d.reports_to = { ...(r.reports_to || {}) }; ms.forEach((m) => { if (m.reports_to) d.reports_to[m.id] = m.reports_to; });
  d.subteams = arr(r.subteams).map((st) => ({ ...st, members: arr(st.members).length ? st.members : ms.filter((m) => m.subteam === st.id).map((m) => m.id) }));
  d.reviews = arr(r.reviews).length ? r.reviews : ms.filter((m) => arr(m.reviews).length).map((m) => ({ reviewer: m.id, of: arr(m.reviews) }));
  d.decisions_to_me = arr(r.decisions_to_me ?? r.decisions_to_tarek);
  const c = r.communication || {};
  d.communication = { mode: COMM_FROM[c.mode] || c.mode || 'open', rules: arr(c.rules || c.allow).map((a) => ({ from: a.from === 'any' ? '*' : a.from || '*', to: a.to === 'any' ? '*' : a.to || '*', types: arr(a.types) })) };
  const sp = r.temp_specialists || r.specialists || {};
  d.temp_specialists = { ...sp, policy: sp.policy === 'leader' || sp.policy === 'leader_within_limits' ? 'leader_within_limits' : 'ask' };
  delete d.decisions_to_tarek; delete d.specialists;
  return { name: r.name || '', data: ensureData(d) };
}
function toServer(name, d) {
  const out = clone(d), int = (v, def) => (Number.isFinite(Number(v)) && v !== null && v !== '' ? Math.round(Number(v)) : def);
  out.name = name;
  out.members = d.members.map((m) => {
    const st = d.subteams.find((x) => x.lead === m.id) || d.subteams.find((x) => arr(x.members).includes(m.id)), rv = d.reviews.find((x) => x.reviewer === m.id);
    return { ...clone(m), reports_to: d.reports_to[m.id] || null, subteam: st ? st.id : null, reviews: rv ? arr(rv.of) : [] };
  });
  out.subteams = d.subteams.map((st) => ({ id: st.id, name: st.name, lead: st.lead || null, deliverables: arr(st.deliverables) }));
  out.decisions_to_tarek = arr(d.decisions_to_me);
  out.communication = { mode: COMM_FROM[d.communication.mode] || d.communication.mode,
    allow: arr(d.communication.rules).map((x) => ({ from: !x.from || x.from === 'any' ? '*' : x.from, to: !x.to || x.to === 'any' ? '*' : x.to, ...(arr(x.types).length ? { types: arr(x.types) } : {}) })) };
  const ts = d.temp_specialists || {};
  out.specialists = { policy: ts.policy === 'leader_within_limits' ? 'leader_within_limits' : 'ask', max_count: int(ts.max_count, 2), max_depth: int(ts.max_depth, 1), max_minutes: int(ts.max_minutes, 30), max_calls: int(ts.max_calls, 10) };
  ['reports_to', 'reviews', 'decisions_to_me', 'temp_specialists'].forEach((k) => delete out[k]);
  return out;
}
const teamPayload = (te) => toServer(te.d.name, te.d.data);
async function loadTeams() {
  try { const r = await get('/api/teams'); T.teams = arr(r.teams || r); T.teamsErr = ''; } catch (e) { T.teams = []; T.teamsErr = missing(e) ? SOON : e.message; }
}
function normStep(s) {
  s = s || {};
  return { ...s, id: s.id || uid('s'), name: s.name || '', kind: KINDS.includes(s.kind) ? s.kind : 'task', assignee: s.assignee || '', inputs: arr(s.inputs), after: arr(s.after),
    outputs: arr(s.outputs), acceptance: s.acceptance || '', share: !!s.share, on: { ...(s.on || {}) }, max_iterations: s.max_iterations ?? 3, timeout_s: s.timeout_s ?? null,
    on_failure: ['stop', 'skip', 'ask'].includes(s.on_failure) ? s.on_failure : 'ask' };
}
function ensureData(d) {
  d = clone(d) || {};
  d.members = arr(d.members).map((m) => ({ ...m, id: m.id || uid('m'), profile_id: m.profile_id || '', role: m.role || '', overrides: m.overrides || {} }));
  d.leader = d.leader || ''; d.reports_to = d.reports_to || {}; d.subteams = arr(d.subteams).map((s) => ({ id: s.id || uid('t'), name: s.name || '', lead: s.lead || '', members: arr(s.members), deliverables: arr(s.deliverables) }));
  d.reviews = arr(d.reviews); d.decisions_to_me = arr(d.decisions_to_me);
  d.communication = { mode: 'open', rules: [], ...(d.communication || {}) }; d.communication.rules = arr(d.communication.rules);
  d.temp_specialists = { policy: 'ask', max_count: 2, max_depth: 1, max_minutes: 30, max_calls: 10, ...(d.temp_specialists || {}) };
  d.workflow = { version: 1, steps: [], layout: {}, ...(d.workflow || {}) }; d.workflow.steps = arr(d.workflow.steps).map(normStep); d.workflow.layout = d.workflow.layout || {};
  return d;
}
function memberProfile(m) { return profileOf(m.profile_id); }
function memberName(m, d) {
  const p = memberProfile(m), n = p ? p.name : 'عضو من غير ملف';
  const same = d && arr(d.members).filter((x) => x.profile_id && x.profile_id === m.profile_id).length > 1;
  return same && m.role ? `${n} (${m.role})` : n;
}
function memberView(m, d) {
  const p = memberProfile(m) || {}, o = m.overrides || {};
  return { id: m.id, name: memberName(m, d), role: m.role, provider: p.provider, model: modelText(o.model || p.model, o.effort || p.effort) };
}
function teamsListHtml() {
  if (!T.teams) return loading();
  const cards = T.teams.map((t) => {
    const lr = t.last_run, at = lr && typeof lr === 'object' ? lr.at || lr.started || lr.created : lr;
    const n = typeof t.members === 'number' ? t.members : t.members_count ?? (t.data ? arr(t.data.members).length : Array.isArray(t.members) ? t.members.length : 0);
    return `<article class="tm-card"><header><span class="tm-av" aria-hidden="true">${esc(letter(t.name))}</span><div class="tm-ct"><b dir="auto">${esc(t.name || 'فريق من غير اسم')}</b>
      <span class="sub">الأعضاء: ${esc(n)} · النسخة ${esc(t.version ?? t.current_version ?? 1)}</span>${t.description ? `<span class="sub" dir="auto">${esc(clip(t.description, 90))}</span>` : ''}</div></header>
      <div class="tm-meta">${at ? `آخر تشغيل: ${esc(fmtWhen(at))}` : t.last_run === null ? 'لسه ماشتغلش' : t.updated ? `آخر تعديل: ${esc(fmtWhen(t.updated))}` : ''}</div>
      <footer><button type="button" class="tbtn" data-tm="te-open" data-tm-id="${esc(t.id)}">افتح</button><button type="button" class="tbtn pri" data-tm="run-open" data-tm-id="${esc(t.id)}">شغّل الفريق</button></footer></article>`;
  }).join('');
  return `<div class="tm-bar"><button type="button" class="btn primary" data-tm="te-new">فريق جديد</button><button type="button" class="btn" data-tm="tpl-open">ابدأ من فريق جاهز</button><button type="button" class="btn" data-tm="imp-open">استورد فريق</button></div>
    ${T.teamsErr ? note(T.teamsErr, 'warn') : ''}
    <div class="tm-grid">${cards || `<div class="tm-empty">${esc('مفيش فرق لسه. ابدأ بفريق من عضوين: واحد بيعمل وواحد بيراجع.')}</div>`}</div>`;
}
async function openTeam(id, sub) {
  T.te = { loading: true }; draw();
  try {
    const r = await get(`/api/teams/${encodeURIComponent(id)}`);
    let versions = arr(r.versions);
    if (!versions.length) { try { const v = await get(`/api/teams/${encodeURIComponent(id)}/versions`); versions = arr(v.versions || v); } catch (_) { /* optional */ } }
    const d = fromServer({ ...(r.data || (r.current && r.current.data) || r.spec || {}), name: (r.data && r.data.name) || r.name || '' });
    T.te = { id: r.id || id, version: r.version ?? r.current_version ?? 1, versions, d, orig: JSON.stringify(d), sub: sub || 'team', errs: {}, warns: [], wf: null, sel: null };
  } catch (e) { T.te = null; toast(e.message, true); }
  draw();
}
function newTeam() {
  const ps = (T.profiles || []).filter((p) => !p.archived);
  const m1 = { id: uid('m'), profile_id: ps[0] ? ps[0].id : '', role: 'بيعمل الشغل', overrides: {} }, m2 = { id: uid('m'), profile_id: ps[1] ? ps[1].id : ps[0] ? ps[0].id : '', role: 'بيراجع', overrides: {} };
  const d = { name: '', data: ensureData({ members: [m1, m2], leader: m1.id, reviews: [{ reviewer: m2.id, of: [m1.id] }] }) };
  T.te = { id: null, version: 0, versions: [], d, orig: JSON.stringify(d), sub: 'team', errs: {}, warns: [], wf: null, sel: null };
  draw();
}
const teDirty = () => T.te && T.te.d && JSON.stringify(T.te.d) !== T.te.orig;
function teamEditorHtml() {
  const te = T.te; if (te.loading) return loading();
  const subs = [['team', 'الفريق'], ['flow', 'طريقة الشغل'], ['versions', 'النسخ'], ['export', 'تصدير']];
  const nErr = Object.values(te.errs).flat().length;
  return `<div class="tm-edhead"><button type="button" class="tbtn" data-tm="te-back">${backArrow()} الفرق</button>
      <input class="tm-name" type="text" dir="auto" maxlength="80" placeholder="اسم الفريق" aria-label="اسم الفريق" data-tm-bind="te|name" value="${esc(te.d.name)}">
      ${te.id ? badge(`النسخة ${te.version}`, 'mute') : badge('مش محفوظ لسه', 'warn')}
      <span class="tm-dirty" id="tmDirty" aria-live="polite">${teDirty() && te.id ? 'فيه تغييرات مش محفوظة' : ''}</span><span class="tm-sp"></span>
      <button type="button" class="btn" data-tm="te-validate">تحقق</button><button type="button" class="btn primary" data-tm="te-save">احفظ</button>
      ${te.id ? '<button type="button" class="btn" data-tm="run-open">شغّل الفريق</button>' : ''}</div>
    ${errSlot(te.errs, 'name')}
    ${te.checked ? (nErr ? `<div class="tm-err tm-err-top" role="alert"><b>${esc(`فيه مشاكل محتاجة تتصلح: ${nErr}`)}</b>${Object.entries(te.errs).filter(([k]) => !te.placed || !te.placed.has(k)).flatMap(([, v]) => v).map((x) => `<div>${esc(x)}</div>`).join('')}</div>`
      : `<div class="tm-okline" role="status">${esc(te.checkNote || 'الفريق جاهز: مفيش مشاكل.')}</div>`) : ''}
    ${te.warns.length ? `<div class="tm-warnline">${te.warns.map((w) => `<div>${esc(w.message)}</div>`).join('')}</div>` : ''}
    <nav class="tm-subtabs" role="tablist">${subs.map(([k, l]) => `<button type="button" role="tab" aria-selected="${te.sub === k}" class="${te.sub === k ? 'on' : ''}" data-tm="te-sub" data-tm-k="${k}">${esc(l)}</button>`).join('')}</nav>
    <div id="tmTeamTab">${teamSubHtml()}</div>`;
}
function teamSubHtml() {
  const te = T.te;
  if (te.sub === 'flow') return flowTabHtml();
  if (te.sub === 'versions') return versionsHtml();
  if (te.sub === 'export') return exportHtml();
  te.placed = new Set(['name', 'members', 'leader', 'subteams', 'reviews', 'decisions_to_me', 'communication', 'temp_specialists',
    ...te.d.data.members.flatMap((m) => ['member:' + m.id, 'reports_to:' + m.id]), ...te.d.data.subteams.map((s, i) => 'subteam:' + i)]);
  return `<div class="tm-split"><div class="tm-col">
      <section class="tm-sec"><label class="tm-f"><span>وصف الفريق <small>اختياري</small></span><input type="text" dir="auto" maxlength="400" data-tm-bind="te|data.description" value="${esc(te.d.data.description || '')}"></label></section>
      <section class="tm-sec"><h4>الأعضاء</h4><div id="tmMembers">${membersHtml()}</div></section>
      <details class="tm-adv" data-tm-open="te"${te.advOpen ? ' open' : ''}><summary>خيارات متقدمة: فرق فرعية، مراجعات، تواصل، متخصصين مؤقتين</summary><div id="tmAdv">${advHtml()}</div></details>
    </div><aside class="tm-diagram" aria-label="هيكل الفريق"><h4>الهيكل</h4><div id="tmHier">${hierHtml()}</div></aside></div>`;
}
function hierHtml() { const d = T.te.d.data; return hierSvg({ members: d.members.map((m) => memberView(m, d)), leader: d.leader, reports_to: d.reports_to, subteams: d.subteams }); }
function memberOpts(d, first) { return [...(first ? [first] : []), ...d.members.map((m) => [m.id, memberName(m, d)])]; }
function membersHtml() {
  const te = T.te, d = te.d.data, E = te.errs;
  const profs = (T.profiles || []).filter((p) => !p.archived);
  const rows = d.members.map((m, i) => {
    const p = memberProfile(m), o = m.overrides || {}, pre = `te|data.members.${i}.`;
    const pOpts = [['', 'اختار ملف'], ...(p && p.archived ? [[p.id, `${p.name} · مؤرشف`]] : []), ...profs.map((x) => [x.id, `${x.name} · ${provLabel(x.provider)}`])];
    const others = [['', m.id === d.leader ? 'محدش (هو القائد)' : 'القائد'], ...d.members.filter((x) => x.id !== m.id).map((x) => [x.id, memberName(x, d)])];
    const nOvr = ['model', 'effort', 'instructions', 'output_format'].filter((k) => o[k] != null && o[k] !== '').length;
    const ovrMark = (k) => (o[k] != null && o[k] !== '' ? `<span class="tm-ovr-b">تعديل خاص بالفريق</span><button type="button" class="lnk" data-tm="ovr-reset" data-tm-i="${i}" data-tm-k="${k}">ارجع لقيمة الملف</button>` : '<span class="sub">من الملف</span>');
    return `<div class="tm-member${E['member:' + m.id] || E['reports_to:' + m.id] ? ' has-err' : ''}">
      <div class="tm-mrow"><span class="tm-av p-${esc(p ? p.provider : 'x')}" aria-hidden="true">${esc(letter(p && p.name))}</span>
        <label class="tm-f"><span>الملف</span>${sel(pre + 'profile_id', m.profile_id, pOpts, 'data-tm-re="members"')}</label>
        <label class="tm-f"><span>الدور في الفريق</span><input type="text" dir="auto" maxlength="80" data-tm-bind="${esc(`${pre}role`)}" value="${esc(m.role)}"></label>
        <label class="tm-f"><span>بيرفع لـ</span>${sel(`te|data.reports_to.${m.id}`, d.reports_to[m.id] || '', others)}</label>
        <button type="button" class="ibtn tm-x" data-tm="list-del" data-tm-path="te|data.members" data-tm-i="${i}" data-tm-re="members" aria-label="شيل العضو" title="شيل العضو">×</button></div>
      <div class="tm-mline">${p ? `<span dir="auto">${esc(provLabel(p.provider))} · ${esc(modelText(o.model || p.model, o.effort || p.effort))}</span>` : '<span class="sub">اختار ملف عشان يبان الموديل</span>'}${nOvr ? '<span class="tm-ovr-b">تعديل خاص بالفريق</span>' : ''}</div>
      ${errSlot(E, 'member:' + m.id)}${errSlot(E, 'reports_to:' + m.id)}
      ${p ? `<details class="tm-ovr" data-tm-mid="${esc(m.id)}"${te.ovrOpen === m.id || (te.ovrSet && te.ovrSet.has(m.id)) ? ' open' : ''}><summary>تعديلات للفريق ده بس</summary><div class="tm-form">
        ${modelSelects(pre + 'overrides.', p.provider, o.model || '', o.effort || '', { re: 'members', mDef: `زي الملف: ${p.model || 'افتراضي الأداة'}`, eDef: `زي الملف: ${EFFORT_AR[p.effort || ''] || p.effort}` })}
        <div class="tm-f full tm-ovrrow"><span>الموديل والـ effort</span>${ovrMark('model')}${o.effort ? ovrMark('effort') : ''}</div>
        <label class="tm-f full"><span>تعليمات إضافية للفريق ده</span><textarea rows="2" dir="auto" data-tm-bind="${esc(`${pre}overrides.instructions`)}" data-tm-type="opt" placeholder="${esc(clip(p.instructions || 'من غير تعليمات في الملف', 120))}">${esc(o.instructions || '')}</textarea><span class="tm-ovrrow">${ovrMark('instructions')}</span></label>
        <label class="tm-f full"><span>شكل المخرجات في الفريق ده</span><textarea rows="2" dir="auto" data-tm-bind="${esc(`${pre}overrides.output_format`)}" data-tm-type="opt" placeholder="${esc(clip(p.output_format || 'زي الملف', 120))}">${esc(o.output_format || '')}</textarea><span class="tm-ovrrow">${ovrMark('output_format')}</span></label>
      </div></details>` : ''}</div>`;
  }).join('');
  return `${errSlot(E, 'members')}${rows || `<div class="tm-empty">${esc('مفيش أعضاء. ضيف عضو واختار له ملف.')}</div>`}
    <div class="tm-actions"><button type="button" class="tbtn" data-tm="list-add" data-tm-path="te|data.members" data-tm-tpl="member" data-tm-re="members">ضيف عضو</button>
      ${profs.length ? '' : '<span class="sub">لازم يبقى عندك ملف agent واحد على الأقل. اعمله من «ملفات الـ agents».</span>'}</div>
    <div class="tm-f"><span>قائد الفريق</span>${sel('te|data.leader', d.leader, memberOpts(d, ['', 'اختار القائد']))}${errSlot(E, 'leader')}</div>
    <div id="tmShare">${shareHtml()}</div>`;
}
function shareHtml() {
  const d = T.te.d.data, by = {};
  d.members.forEach((m) => { const p = memberProfile(m); if (p && p.provider) (by[p.provider] = by[p.provider] || []).push(m); });
  return Object.entries(by).filter(([, ms]) => ms.length > 1).map(([pid, ms]) => {
    const pr = prov(pid);
    return `<div class="tm-share"><b>${esc(provLabel(pid))}</b>: <span>${esc(`${ms.length} أعضاء بيستخدموا نفس الأداة، فبيشتركوا في اشتراك واحد وحدوده.`)}</span>${pr && pr.serial ? ` <span>${esc(`${provLabel(pid)} بيشغّل عضو واحد بس في نفس الوقت، والباقيين بيستنوا دورهم.`)}</span>` : ''}</div>`;
  }).join('');
}
function advHtml() {
  const d = T.te.d.data, E = T.te.errs, c = d.communication, ts = d.temp_specialists;
  const mo = memberOpts(d, ['', 'اختار']);
  const subs = d.subteams.map((s, i) => `<div class="tm-subteam"><div class="tm-row2">
      <input type="text" dir="auto" placeholder="اسم الفريق الفرعي" aria-label="اسم الفريق الفرعي" data-tm-bind="${esc(`te|data.subteams.${i}.name`)}" value="${esc(s.name)}">
      <label class="tm-inl">القائد ${sel(`te|data.subteams.${i}.lead`, s.lead, mo)}</label>
      <button type="button" class="tbtn" data-tm="list-del" data-tm-path="te|data.subteams" data-tm-i="${i}" data-tm-re="adv" aria-label="شيل الفريق الفرعي">×</button></div>
      <div class="tm-checks" role="group" aria-label="أعضاء الفريق الفرعي">${d.members.map((m) => `<label class="tm-check"><input type="checkbox" data-tm-multi="${esc(`te|data.subteams.${i}.members`)}" value="${esc(m.id)}"${s.members.includes(m.id) ? ' checked' : ''}> ${esc(memberName(m, d))}</label>`).join('')}</div>
      <label class="tm-f"><span>التسليمات <small>كل تسليم في سطر</small></span><textarea rows="2" dir="auto" data-tm-bind="${esc(`te|data.subteams.${i}.deliverables`)}" data-tm-type="lines">${esc(s.deliverables.join('\n'))}</textarea></label>
      ${errSlot(E, 'subteam:' + i)}</div>`).join('');
  const reviews = d.members.map((m) => {
    const r = d.reviews.find((x) => x.reviewer === m.id), of = r ? arr(r.of) : [];
    const others = d.members.filter((x) => x.id !== m.id);
    return others.length ? `<div class="tm-revrow"><b dir="auto">${esc(memberName(m, d))}</b> <span class="sub">بيراجع شغل:</span><div class="tm-checks">${others.map((x) => `<label class="tm-check"><input type="checkbox" data-tm-multi="${esc(`te|reviews:${esc(m.id)}`)}" value="${esc(x.id)}"${of.includes(x.id) ? ' checked' : ''}> ${esc(memberName(x, d))}</label>`).join('')}</div></div>` : '';
  }).join('');
  const anyOpts = [['*', 'أي حد'], ...d.members.map((m) => [m.id, memberName(m, d)])];
  const rules = c.mode === 'explicit' ? `<div class="tm-rules">${c.rules.map((r, i) => `<div class="tm-rule"><label class="tm-inl">من ${sel(`te|data.communication.rules.${i}.from`, r.from || '*', anyOpts)}</label>
      <label class="tm-inl">لـ ${sel(`te|data.communication.rules.${i}.to`, r.to || '*', anyOpts)}</label>
      <div class="tm-checks">${MSG_TYPES.map(([k, l]) => `<label class="tm-check"><input type="checkbox" data-tm-multi="${esc(`te|data.communication.rules.${i}.types`)}" value="${k}"${arr(r.types).includes(k) ? ' checked' : ''}> ${esc(l)}</label>`).join('')}</div>
      <button type="button" class="tbtn" data-tm="list-del" data-tm-path="te|data.communication.rules" data-tm-i="${i}" data-tm-re="adv" aria-label="شيل القاعدة">×</button></div>`).join('')}
      <p class="sub">لو مختارتش نوع رسالة، كل الأنواع مسموحة في القاعدة دي.</p>
      <button type="button" class="tbtn" data-tm="list-add" data-tm-path="te|data.communication.rules" data-tm-tpl="rule" data-tm-re="adv">ضيف قاعدة</button></div>` : '';
  const numF = (k, l, min, max) => `<label class="tm-f"><span>${esc(l)}</span><input type="number" min="${min}" max="${max}" data-tm-bind="${esc(`te|data.temp_specialists.${k}`)}" data-tm-type="num" value="${esc(ts[k] ?? '')}"></label>`;
  return `<section class="tm-sec"><h4>فرق فرعية</h4>${subs}${errSlot(E, 'subteams')}<button type="button" class="tbtn" data-tm="list-add" data-tm-path="te|data.subteams" data-tm-tpl="subteam" data-tm-re="adv">ضيف فريق فرعي</button></section>
    <section class="tm-sec"><h4>مين بيراجع شغل مين</h4>${reviews || '<p class="sub">ضيف عضوين على الأقل.</p>'}${errSlot(E, 'reviews')}</section>
    <section class="tm-sec"><h4>شروط قبول الشغل كله</h4><label class="tm-f"><span>الفريق يعتبر الشغل خلص لما</span><textarea rows="2" dir="auto" data-tm-bind="te|data.acceptance">${esc(d.acceptance || '')}</textarea></label>${errSlot(E, 'acceptance')}</section>
    <section class="tm-sec"><h4>قرارات بترجع لك</h4><label class="tm-f"><span>كل قرار في سطر</span><textarea rows="3" dir="auto" placeholder="مثلًا: أي صرف فلوس" data-tm-bind="te|data.decisions_to_me" data-tm-type="lines">${esc(d.decisions_to_me.join('\n'))}</textarea></label>${errSlot(E, 'decisions_to_me')}</section>
    <section class="tm-sec"><h4>التواصل بين الأعضاء</h4>${segBtns('te|data.communication.mode', c.mode, COMM.map(([k, l]) => [k, l]), 'adv')}
      <p class="sub">${esc((COMM.find((x) => x[0] === c.mode) || COMM[0])[2])}</p>${rules}${errSlot(E, 'communication')}</section>
    <section class="tm-sec"><h4>المتخصصين المؤقتين</h4>${segBtns('te|data.temp_specialists.policy', ts.policy, [['ask', 'اسألني الأول'], ['leader_within_limits', 'القائد يقرر في حدود']], 'adv')}
      ${ts.policy === 'leader_within_limits' ? `<div class="tm-form">${numF('max_count', 'أقصى عدد', 0, 20)}${numF('max_depth', 'أقصى عمق', 0, 3)}${numF('max_minutes', 'أقصى دقايق لكل واحد', 1, 600)}${numF('max_calls', 'أقصى عدد مكالمات', 1, 200)}</div>` : '<p class="sub">أي متخصص مؤقت هيستنى موافقتك قبل ما يبدأ.</p>'}
      ${errSlot(E, 'temp_specialists')}</section>`;
}
// errors from the service and from local checks land on the field they talk about
const KEY_BY_CODE = { leader_required: 'leader', unknown_leader: 'leader', unknown_comm_member: 'communication', no_rules: 'communication', no_subteams: 'communication',
  invalid_specialists: 'temp_specialists', invalid_communication: 'communication', no_members: 'members', flat_team_large: 'leader' };
function errKey(e) {
  const d = T.te && T.te.d && T.te.d.data;
  if (e.code && /reports_to|circular_reporting/.test(e.code) && e.member) return 'reports_to:' + e.member;
  if (e.code && KEY_BY_CODE[e.code]) return KEY_BY_CODE[e.code];
  if (e.subteam && d) { const i = d.subteams.findIndex((s) => s.id === e.subteam); return i >= 0 ? 'subteam:' + i : 'subteams'; }
  if (e.member) return 'member:' + e.member;
  if (e.step) return 'step:' + e.step;
  const f = String(e.field || '').replace(/^data\./, '').replace(/\[(\w+)\]/g, '.$1');
  let m;
  if ((m = f.match(/^reports_to[.:](\w+)/))) return 'reports_to:' + m[1];
  if ((m = f.match(/^members[.:](\w+)/))) return 'member:' + (/^\d+$/.test(m[1]) && d && d.members[+m[1]] ? d.members[+m[1]].id : m[1]);
  if ((m = f.match(/^(?:workflow\.)?steps[.:](\w+)/))) return 'step:' + (/^\d+$/.test(m[1]) && d && d.workflow.steps[+m[1]] ? d.workflow.steps[+m[1]].id : m[1]);
  if ((m = f.match(/^subteams[.:](\d+)/))) return 'subteam:' + m[1];
  if (f === 'specialists') return 'temp_specialists';
  if (f === 'decisions_to_tarek') return 'decisions_to_me';
  return f.split('.')[0] || '_';
}
function localTeamErrors() {
  const d = T.te.d.data, E = [];
  if (!String(T.te.d.name || '').trim()) E.push({ field: 'name', message: 'اكتب اسم للفريق.' });
  if (!d.members.length) E.push({ field: 'members', message: 'ضيف عضو واحد على الأقل.' });
  d.members.forEach((m) => { if (!m.profile_id) E.push({ member: m.id, message: 'اختار ملف للعضو ده.' }); });
  if (d.members.length > 1 && !d.members.some((m) => m.id === d.leader)) E.push({ field: 'leader', message: 'اختار قائد للفريق.' });
  d.members.forEach((m) => {
    const seen = new Set([m.id]); let p = d.reports_to[m.id];
    while (p && d.members.some((x) => x.id === p)) { if (p === m.id || seen.has(p)) { E.push({ field: 'reports_to.' + m.id, message: 'فيه دايرة: العضو ده بيرفع، عن طريق غيره، لنفسه.' }); break; } seen.add(p); p = d.reports_to[p]; }
  });
  d.subteams.forEach((s, i) => { if (!s.name.trim()) E.push({ field: `subteams.${i}`, message: 'اكتب اسم للفريق الفرعي.' }); if (s.lead && !d.members.some((m) => m.id === s.lead)) E.push({ field: `subteams.${i}`, message: 'قائد الفريق الفرعي مش من الأعضاء.' }); });
  return E;
}
async function validateTeam(quiet) {
  const te = T.te; if (!te) return null;
  const d = te.d.data, errs = localTeamErrors().map(normErr); let warns = [], note2 = '';
  if (String(te.d.name || '').trim()) {   // the service checks the draft as it is on screen (saved or not)
    const url = te.id ? `/api/teams/${encodeURIComponent(te.id)}/validate` : '/api/teams/validate';
    try { const v = normVal(await post(url, { data: teamPayload(te) })); errs.push(...v.errors); warns = v.warnings; }
    catch (e) { if (missing(e)) note2 = 'التحقق من الخدمة لسه مش متاح؛ اتعمل تحقق محلي بس.'; else errs.push(...errList(e)); }
  }
  if (d.workflow.steps.length) { const w = await validateFlow(true); if (w) errs.push(...w.errors.map((x) => ({ ...x, step: x.step || (x.edge && x.edge.from) }))); }
  const seen = new Set(), uniq = errs.filter((e) => { const k = errKey(e) + '|' + e.message; if (seen.has(k)) return false; seen.add(k); return true; });
  te.errs = groupErrs(uniq, errKey); te.warns = warns; te.checked = true; te.checkNote = note2 ? `مفيش مشاكل. ${note2}` : 'الفريق جاهز: مفيش مشاكل.';
  if (!quiet) { draw(); if (uniq.length) focusErr(); }
  return { ok: !uniq.length, errors: uniq, warnings: warns, note: note2 };
}
async function saveTeam() {
  const te = T.te;
  const local = localTeamErrors().filter((e) => e.field === 'name');
  if (local.length) { te.errs = groupErrs(local, errKey); te.checked = true; draw(); focusErr(); return; }
  if (!te.id) return doSaveTeam('أول نسخة');
  D.state = { note: '' };
  dlg('احفظ نسخة جديدة', `<label class="tm-f"><span>ملاحظة على النسخة دي <small>اختياري</small></span><textarea rows="3" dir="auto" data-tm-bind="dlg|note" placeholder="مثلًا: ضفت مراجع تاني"></textarea></label>
    <p class="sub">كل حفظ بيعمل نسخة جديدة، والنسخ القديمة بتفضل موجودة وتقدر ترجع لها.</p>`,
  '<button class="tbtn" type="button" data-tm="dlg-close">إلغاء</button><button class="tbtn pri" type="button" data-tm="dlg-yes">احفظ</button>',
  { onAction: (a) => { if (a === 'dlg-yes') { const n = D.state.note; closeDlg(); doSaveTeam(n); return true; } return false; } });
}
async function doSaveTeam(noteText) {
  const te = T.te, body = { data: teamPayload(te), note: noteText || '' };
  try {
    const r = te.id ? await put(`/api/teams/${encodeURIComponent(te.id)}`, body) : await post('/api/teams', body);
    const id = te.id || (r && (r.id || (r.team && r.team.id)));
    const w = arr(r && r.warnings).map(normErr);
    toast(r && r.version ? `اتحفظت النسخة ${r.version}` : 'الفريق اتحفظ');
    if (w.length) setTimeout(() => toast(`اتحفظ، بس فيه ملاحظات: ${w.map((x) => x.message).join(' ')}`), 1600);
    T.teams = null; loadTeams();
    if (id) await openTeam(id, te.sub); else draw();
  } catch (e) { te.errs = groupErrs(errList(e), errKey); te.checked = true; draw(); focusErr(); }
}

// ---------------------------------------------------------------- 3. workflow designer
const memberViews = (d) => d.members.map((m) => memberView(m, d));
function flowTabHtml() {
  const te = T.te, wf = te.wf;
  return `<div class="tm-bar tm-flowbar"><button type="button" class="btn" data-tm="step-add">ضيف خطوة</button>
      <button type="button" class="btn" data-tm="flow-tpl">قالب: بحث ← تحليل ← مسودة ← مراجعة</button>
      <button type="button" class="btn" data-tm="flow-arrange">رتّبها تلقائي</button>
      <button type="button" class="btn" data-tm="flow-validate">تحقق من الـ workflow</button>
      <span class="tm-sp"></span><button type="button" class="tbtn" data-tm="wf-saveas">احفظه كـ workflow</button><button type="button" class="tbtn" data-tm="wf-use">استخدم workflow محفوظ</button></div>
    ${flowLegend()}
    <div id="tmFlowMsgs">${flowMsgsHtml(wf)}</div>
    <div class="tm-flowsplit"><div class="tm-canvas" id="tmFlowWrap">${canvasHtml()}</div><aside class="tm-stepform" id="tmStepForm" aria-label="الخطوة المختارة">${stepFormHtml()}</aside></div>
    <p class="sub">اسحب أي خطوة عشان ترتبها (أو اختارها واستخدم الأسهم). مكانها بيتحفظ مع الفريق لما تحفظ.</p>`;
}
function flowMsgsHtml(wf) {
  if (!wf) return '';
  if (wf.missing) return note(SOON, 'warn');
  return `${wf.msgs.length ? `<div class="tm-err tm-err-top" role="alert">${wf.msgs.map((x) => `<div>${esc(x)}</div>`).join('')}</div>` : '<div class="tm-okline" role="status">الـ workflow سليم.</div>'}
    ${wf.unmapped.length ? `<div class="tm-warnline">${esc('أدوار مالهاش عضو في الفريق ده: ' + wf.unmapped.join('، '))}</div>` : ''}`;
}
function canvasHtml() {
  const te = T.te, d = te.d.data, wf = te.wf || {};
  return flowSvg(d.workflow, { sel: te.sel, members: memberViews(d), bad: wf.steps, badEdges: wf.edges, label: 'مصمم خطوات الشغل' });
}
function redrawFlow() { const w = document.getElementById('tmFlowWrap'); if (w) { const sl = w.scrollLeft, st = w.scrollTop; w.innerHTML = canvasHtml(); w.scrollLeft = sl; w.scrollTop = st; } }
function stepIdx(id) { return T.te.d.data.workflow.steps.findIndex((s) => s.id === id); }
function stepFormHtml() {
  const te = T.te, d = te.d.data, steps = d.workflow.steps, i = stepIdx(te.sel);
  if (i < 0) return `<div class="tm-empty">${esc(steps.length ? 'اختار خطوة من الرسمة عشان تعدّلها.' : 'ابدأ بخطوة أو بالقالب.')}</div>`;
  const s = steps[i], pre = `te|data.workflow.steps.${i}.`, E = te.errs || {}, wfE = (te.wf && te.wf.byStep[s.id]) || [];
  const roles = [...new Set(d.members.map((m) => m.role).filter(Boolean))];
  const asg = [['', 'من غير مسؤول'], ...d.members.map((m) => [m.id, memberName(m, d)]), ...roles.map((r) => ['role:' + r, `دور: ${r}`]),
    ...(s.assignee && !s.assignee.startsWith('role:') && !d.members.some((m) => m.id === s.assignee) ? [[s.assignee, `${s.assignee} · مش في الفريق`]] : []),
    ...(s.assignee && s.assignee.startsWith('role:') && !roles.includes(s.assignee.slice(5)) ? [[s.assignee, `دور: ${s.assignee.slice(5)} · مالوش عضو`]] : [])];
  const others = steps.filter((x) => x.id !== s.id);
  const checks = (key) => (others.length ? `<div class="tm-checks">${others.map((x) => `<label class="tm-check"><input type="checkbox" data-tm-multi="${esc(`${pre}${key}`)}" value="${esc(x.id)}"${arr(s[key]).includes(x.id) ? ' checked' : ''}> ${esc(x.name || x.id)}</label>`).join('')}</div>` : '<span class="sub">مفيش خطوات تانية.</span>');
  const tgt = [['', 'مفيش'], ['end', 'خلّص المسار ده'], ...steps.map((x) => [x.id, x.id === s.id ? `${x.name || x.id} (نفس الخطوة)` : x.name || x.id])];
  return `<div class="tm-sfh"><b>الخطوة</b><button type="button" class="tbtn stop" data-tm="step-del" data-tm-id="${esc(s.id)}">امسح الخطوة</button></div>
    ${[...(E['step:' + s.id] || []), ...wfE].length ? `<div class="tm-err" role="alert">${[...new Set([...(E['step:' + s.id] || []), ...wfE])].map((x) => `<div>${esc(x)}</div>`).join('')}</div>` : ''}
    <label class="tm-f"><span>الاسم</span><input type="text" dir="auto" maxlength="60" data-tm-bind="${esc(`${pre}name`)}" value="${esc(s.name)}"></label>
    <div class="tm-f"><span>النوع</span>${segBtns(pre + 'kind', s.kind, KINDS.map((k) => [k, KIND_AR[k]]), 'step')}</div>
    <label class="tm-f"><span>مين مسؤول</span>${sel(pre + 'assignee', s.assignee, asg)}</label>
    <div class="tm-f"><span>يبدأ بعد</span>${checks('after')}</div>
    <div class="tm-f"><span>بياخد مخرجات من</span>${checks('inputs')}</div>
    <label class="tm-f"><span>المخرجات <small>كل واحدة في سطر</small></span><textarea rows="2" dir="auto" data-tm-bind="${esc(`${pre}outputs`)}" data-tm-type="lines">${esc(s.outputs.join('\n'))}</textarea></label>
    <label class="tm-f"><span>شروط القبول</span><textarea rows="2" dir="auto" data-tm-bind="${esc(`${pre}acceptance`)}">${esc(s.acceptance)}</textarea></label>
    <label class="tm-check"><input type="checkbox" data-tm-bind="${esc(`${pre}share`)}" data-tm-type="bool"${s.share ? ' checked' : ''}> نقطة مشاركة: مخرجات الخطوة دي بتوصل للباقيين</label>
    ${s.kind === 'decision' ? decisionOptsHtml(s, pre, tgt) : `<fieldset class="tm-routes"><legend>بعد الخطوة دي</legend>${ROUTES.map((k) => `<label class="tm-f tm-route k-${k}"><span>${esc(ROUTE_AR[k])}</span>${sel(`${pre}on.${k}`, (s.on || {})[k] || '', tgt)}</label>`).join('')}
      <label class="tm-f tm-route"><span>${esc(ROUTE_EXTRA.exhausted)}</span>${sel(`${pre}on.exhausted`, (s.on || {}).exhausted || '', tgt)}</label></fieldset>`}
    <div class="tm-form tm-form3">
      <label class="tm-f"><span>أقصى عدد لفّات</span><input type="number" min="1" max="20" data-tm-bind="${esc(`${pre}max_iterations`)}" data-tm-type="num" value="${esc(s.max_iterations ?? '')}"></label>
      <label class="tm-f"><span>المهلة بالدقايق</span><input type="number" min="1" max="600" data-tm-bind="${esc(`${pre}timeout_s`)}" data-tm-type="mins" value="${esc(s.timeout_s ? Math.round(s.timeout_s / 60) : '')}" placeholder="من غير"></label>
      <label class="tm-f"><span>لو فشلت</span>${sel(pre + 'on_failure', s.on_failure, ON_FAIL)}</label></div>`;
}
// a decision step asks Tarek: each option is a key of `on` that leads to a step (or ends the path)
function decisionOptsHtml(s, pre, tgt) {
  const opts = Object.entries(s.on || {}).filter(([k]) => !RESERVED_ON.includes(k));
  return `<fieldset class="tm-routes"><legend>الاختيارات اللي هتتعرض عليك</legend>
    ${opts.map(([k, v]) => `<div class="tm-row2"><input type="text" dir="auto" aria-label="اسم الاختيار" value="${esc(k)}" data-tm-optkey="${esc(k)}">${sel(`${pre}on.${k}`, v || '', tgt, 'aria-label="بيروح لـ"')}<button type="button" class="tbtn" data-tm="dec-opt-del" data-tm-k="${esc(k)}" aria-label="شيل الاختيار">×</button></div>`).join('') || '<p class="sub">ضيف اختيار واحد على الأقل.</p>'}
    <button type="button" class="tbtn" data-tm="dec-opt-add">ضيف اختيار</button>
    <label class="tm-f tm-route"><span>${esc(ROUTE_AR.default)}</span>${sel(`${pre}on.default`, (s.on || {}).default || '', tgt)}</label></fieldset>`;
}
function selectStep(id) {
  T.te.sel = id;
  const f = document.getElementById('tmStepForm'); if (f) f.innerHTML = stepFormHtml();
  document.querySelectorAll('#tmFlowWrap .tm-n').forEach((g) => g.classList.toggle('sel', g.dataset.tmNode === id));
}
function addStep() {
  const d = T.te.d.data, wf = d.workflow, pos = flowPos(wf);
  const s = normStep({ name: 'خطوة جديدة', after: T.te.sel && stepIdx(T.te.sel) >= 0 ? [T.te.sel] : [] });
  const ys = Object.values(pos).map((p) => p.y), ref = T.te.sel && pos[T.te.sel];
  wf.steps.push(s); wf.layout[s.id] = ref ? { x: ref.x, y: Math.max(...ys) + NH + GY } : { x: 30, y: ys.length ? Math.max(...ys) + NH + GY : 24 };
  T.te.sel = s.id; teChanged(); rerender('flowtab');
}
function delStep(id) {
  const wf = T.te.d.data.workflow;
  wf.steps = wf.steps.filter((s) => s.id !== id);
  wf.steps.forEach((s) => { s.after = s.after.filter((x) => x !== id); s.inputs = s.inputs.filter((x) => x !== id); Object.keys(s.on).forEach((k) => { if (s.on[k] === id) delete s.on[k]; }); });
  delete wf.layout[id]; if (T.te.sel === id) T.te.sel = null; teChanged(); rerender('flowtab');
}
function templateSteps(d) {
  const ms = d.members.map((m) => m.id), pick = (i) => (ms.length ? ms[i % ms.length] : '');
  const rv = (d.reviews.find((r) => arr(r.of).length) || {}).reviewer || d.leader || pick(1);
  const [r, a, dr, re, dl] = ['s', 's', 's', 's', 's'].map(uid);
  return [
    normStep({ id: r, name: 'بحث', kind: 'task', assignee: pick(0), outputs: ['ملخص المصادر'], acceptance: 'مصادر موثوقة ومذكورة' }),
    normStep({ id: a, name: 'تحليل', kind: 'task', assignee: pick(0), after: [r], inputs: [r], outputs: ['نتائج التحليل'] }),
    normStep({ id: dr, name: 'مسودة', kind: 'task', assignee: pick(0), after: [a], inputs: [a], outputs: ['المسودة'] }),
    normStep({ id: re, name: 'مراجعة', kind: 'review', assignee: rv, after: [dr], inputs: [dr], acceptance: 'المسودة بترد على المطلوب وكل رقم له مصدر', on: { pass: dl, fail: dr, insufficient: r }, max_iterations: 3 }),
    normStep({ id: dl, name: 'تسليم', kind: 'deliver', assignee: d.leader || pick(0), after: [re], inputs: [dr] }),
  ];
}
function applyTemplate() {
  const go = () => { const d = T.te.d.data; d.workflow.steps = templateSteps(d); d.workflow.layout = {}; T.te.sel = null; T.te.wf = null; teChanged(); rerender('flowtab'); };
  if (T.te.d.data.workflow.steps.length) confirmDlg('تستخدم القالب؟', 'القالب هيستبدل الخطوات الحالية. ده مش هيتحفظ غير لما تحفظ الفريق.', 'استبدلها', go); else go();
}
function arrange() { T.te.d.data.workflow.layout = {}; const pos = autoLayout(T.te.d.data.workflow); T.te.d.data.workflow.layout = clone(pos); teChanged(); redrawFlow(); }
function localFlowErrors(spec, d) {
  const steps = arr(spec.steps), ids = steps.map((s) => s.id), E = [];
  steps.forEach((s) => {
    if (!String(s.name || '').trim()) E.push({ step: s.id, message: 'الخطوة محتاجة اسم.' });
    if (!s.assignee && s.kind !== 'decision') E.push({ step: s.id, message: 'مين مسؤول عن الخطوة دي؟' });
    else if (!s.assignee.startsWith('role:') && d && !d.members.some((m) => m.id === s.assignee)) E.push({ step: s.id, message: 'المسؤول عن الخطوة مش من أعضاء الفريق.' });
    s.after.concat(s.inputs).forEach((x) => { if (!ids.includes(x)) E.push({ step: s.id, edge: { from: x, to: s.id }, message: 'الخطوة مربوطة بخطوة مش موجودة.' }); });
    Object.entries(s.on).forEach(([k, t]) => { if (t && t !== 'end' && !ids.includes(t)) E.push({ step: s.id, edge: { from: s.id, to: t, kind: k }, message: 'المسار بيروح لخطوة مش موجودة.' }); });
    if (s.kind === 'review' && !s.on.fail) E.push({ step: s.id, message: CODE_AR.review_without_fail_route });
    if (s.kind === 'decision' && !Object.keys(s.on).some((k) => !RESERVED_ON.includes(k))) E.push({ step: s.id, message: CODE_AR.decision_without_options });
  });
  return E.map(normErr);
}
async function validateFlow(quiet) {
  const te = T.te, d = te.d.data;
  const errs = localFlowErrors(d.workflow, d); let unmapped = [], isMissing = false;
  try { const v = normVal(await post('/api/workflows/validate', { spec: d.workflow, team: { ...(te.id ? { id: te.id } : {}), data: teamPayload(te) } })); errs.push(...v.errors); unmapped = v.unmapped; }
  catch (e) { if (missing(e)) isMissing = true; else errs.push({ field: '', message: e.message }); }
  const wf = { steps: new Set(), edges: new Set(), msgs: [], byStep: {}, unmapped, missing: isMissing && !errs.length };
  const names = Object.fromEntries(d.workflow.steps.map((s) => [s.id, s.name || s.id]));
  errs.forEach((e) => {
    if (e.step) { wf.steps.add(e.step); (wf.byStep[e.step] = wf.byStep[e.step] || []).push(e.message); }
    if (e.edge) { const g = e.edge; wf.edges.add(g.kind ? `${g.from}>${g.to}:${g.kind}` : `${g.from}>${g.to}`); }
    const where = e.step ? `${names[e.step] || e.step}: ` : '';
    if (!wf.msgs.includes(where + e.message)) wf.msgs.push(where + e.message);
  });
  if (isMissing && !wf.msgs.length) wf.msgs = [];
  te.wf = wf;
  if (!quiet && te.sub === 'flow') { rerender('flowtab'); if (errs.length) toast('فيه خطوات محتاجة تتصلح', true); else toast('الـ workflow سليم'); }
  return { ok: !errs.length, errors: errs, unmapped, missing: isMissing };
}
function wfForSharing(d) {
  const spec = clone(d.workflow);
  spec.steps.forEach((s) => { if (s.assignee && !s.assignee.startsWith('role:')) { const m = d.members.find((x) => x.id === s.assignee); s.assignee = m && m.role ? 'role:' + m.role : ''; } });
  return spec;
}
function saveAsWorkflow() {
  D.state = { name: T.te.d.name ? `${T.te.d.name}: طريقة الشغل` : '' };
  dlg('احفظه كـ workflow', `<label class="tm-f"><span>الاسم</span><input type="text" dir="auto" maxlength="80" data-tm-bind="dlg|name" value="${esc(D.state.name)}"></label>
    <p class="sub">المسؤول عن كل خطوة بيتحفظ كدور (مش كعضو)، عشان يتربط بأعضاء أي فريق تاني.</p><div id="tmDlgErr"></div>`,
  '<button class="tbtn" type="button" data-tm="dlg-close">إلغاء</button><button class="tbtn pri" type="button" data-tm="dlg-yes">احفظ</button>',
  { onAction: (a) => {
    if (a !== 'dlg-yes') return false;
    if (!String(D.state.name || '').trim()) { document.getElementById('tmDlgErr').innerHTML = '<div class="tm-err">اكتب اسم.</div>'; return true; }
    post('/api/workflows', { name: D.state.name, spec: wfForSharing(T.te.d.data) }).then(() => { closeDlg(); toast('الـ workflow اتحفظ'); T.wfs = null; })
      .catch((e) => { document.getElementById('tmDlgErr').innerHTML = `<div class="tm-err">${esc(missing(e) ? SOON : e.message)}</div>`; });
    return true;
  } });
}
async function loadWorkflows() {
  try { const r = await get('/api/workflows'); T.wfs = arr(r.workflows || r); T.wfErr = ''; } catch (e) { T.wfs = []; T.wfErr = missing(e) ? SOON : e.message; }
  return T.wfs;
}
function workflowsHtml() {
  if (!T.wfs) return loading();
  const cards = T.wfs.map((w) => {
    const steps = arr((w.spec || w).steps);
    return `<article class="tm-card"><header><span class="tm-av" aria-hidden="true">${esc(letter(w.name))}</span><div class="tm-ct"><b dir="auto">${esc(w.name || 'من غير اسم')}</b><span class="sub">${esc(`الخطوات: ${steps.length}`)}</span></div></header>
      <div class="tm-meta" dir="auto">${esc(clip(steps.map((s) => s.name).filter(Boolean).join(' ← '), 140))}</div>
      <footer><button type="button" class="tbtn pri" data-tm="wf-apply" data-tm-id="${esc(w.id)}">استخدمه في فريق</button></footer></article>`;
  }).join('');
  return `<p class="sub">الـ workflows المحفوظة بتتعمل من مصمم طريقة الشغل جوه أي فريق («احفظه كـ workflow»)، وتقدر تستخدمها مع فريق تاني.</p>
    ${T.wfErr ? note(T.wfErr, 'warn') : ''}<div class="tm-grid">${cards || `<div class="tm-empty">${esc('مفيش workflows محفوظة لسه.')}</div>`}</div>`;
}
// reuse a saved workflow with a team: check it against that team, map the roles nobody fills, then put it in the editor (not saved yet)
async function applyWorkflowDlg(w, teamId) {
  D.state = { team: teamId || (T.te && T.te.id) || '', map: {}, v: null, w };
  const teams = T.teams || (await loadTeams(), T.teams) || [];
  const body = () => {
    const st = D.state, v = st.v;
    return `<p dir="auto"><b>${esc(w.name || '')}</b></p>
      ${teamId ? '' : `<label class="tm-f"><span>الفريق</span>${sel('dlg|team', st.team, [['', 'اختار فريق'], ...teams.map((t) => [t.id, t.name])], 'data-tm-re="dlg"')}</label>`}
      ${!v ? (st.team ? '<div class="tm-loading"><span class="spin"></span> بيتأكد إن الـ workflow ماشي مع الفريق ده…</div>' : '') : `
        ${v.missing ? note('التحقق من الخدمة لسه مش متاح؛ اتعمل تحقق محلي بس.', 'warn') : ''}
        ${v.errors.length ? `<div class="tm-err">${v.errors.map((e) => `<div>${esc(e.message)}</div>`).join('')}</div>` : '<div class="tm-okline">مفيش مشاكل في الخطوات.</div>'}
        ${v.unmapped.length ? `<h4>أدوار مالهاش عضو</h4><p class="sub">اختار مين في الفريق ياخد كل دور.</p>${v.unmapped.map((r) => `<label class="tm-f"><span>${esc(`دور: ${r}`)}</span>${sel(`dlg|map.${r}`, st.map[r] || '', [['', 'سيبه من غير عضو'], ...v.members.map((m) => [m.id, m.name])])}</label>`).join('')}` : ''}`}`;
  };
  const check = async () => {
    const st = D.state; st.v = null; dlgBody(body()); if (!st.team) return;
    let data;
    let tname = '';
    if (T.te && T.te.d && (st.team === '__cur' || T.te.id === st.team)) { data = T.te.d.data; tname = T.te.d.name; } else { try { const r = await get(`/api/teams/${encodeURIComponent(st.team)}`); const f = fromServer({ ...(r.data || {}), name: r.name }); data = f.data; tname = f.name; } catch (e) { dlgBody(note(e.message, 'bad')); return; } }
    const spec = clone(w.spec || w); spec.steps = arr(spec.steps).map(normStep);
    const roles = new Set(data.members.map((m) => m.role).filter(Boolean));
    let unmapped = [...new Set(spec.steps.map((s) => s.assignee).filter((a) => a && a.startsWith('role:')).map((a) => a.slice(5)).filter((r) => !roles.has(r)))], errors = [], isMissing = false;
    try { const v = normVal(await post('/api/workflows/validate', { spec, team: { ...((st.team === '__cur' ? T.te.id : st.team) ? { id: st.team === '__cur' ? T.te.id : st.team } : {}), data: toServer(tname, data) } })); errors = v.errors; if (v.unmapped.length) unmapped = v.unmapped.map((x) => (typeof x === 'string' ? x : x.role || x.name)); }
    catch (e) { if (missing(e)) isMissing = true; else errors = [normErr(e.message)]; }
    st.v = { errors: errors.filter((e) => e.code !== 'unmapped_role' || !unmapped.length), unmapped, missing: isMissing, members: data.members.map((m) => ({ id: m.id, name: memberName(m, data) })), data, spec };
    dlgBody(body());
  };
  dlg('استخدم workflow محفوظ', body(), '<button class="tbtn" type="button" data-tm="dlg-close">إلغاء</button><button class="tbtn pri" type="button" data-tm="dlg-yes">حطه في الفريق</button>', {
    onAction: (a) => {
      if (a !== 'dlg-yes') return false;
      const st = D.state; if (!st.v) return true;
      const spec = st.v.spec, data = st.v.data;
      spec.steps.forEach((s) => {
        if (s.assignee && s.assignee.startsWith('role:')) { const r = s.assignee.slice(5); if (st.map[r]) s.assignee = st.map[r]; else { const m = data.members.find((x) => x.role === r); if (m) s.assignee = m.id; } }
      });
      closeDlg();
      const put2 = () => { T.te.d.data.workflow = { steps: spec.steps, layout: spec.layout || {} }; T.te.sel = null; T.te.wf = null; T.te.sub = 'flow'; T.tab = 'teams'; draw(); toast('الـ workflow اتحط في الفريق؛ احفظ الفريق عشان يتسجل كنسخة.'); };
      if (T.te && T.te.d && (st.team === '__cur' || T.te.id === st.team)) put2(); else openTeam(st.team, 'flow').then(() => { if (T.te && T.te.d) put2(); });
      return true;
    } });
  D.render = () => { dlgBody(body()); };
  D.onChange = (path) => { if (path === 'team') check(); };
  if (D.state.team) check();
}
async function useSavedWorkflow() {
  const list = await loadWorkflows();
  D.state = {};
  dlg('استخدم workflow محفوظ', T.wfErr ? note(T.wfErr, 'warn') : list.length ? `<div class="tm-pick">${list.map((w) => `<button type="button" class="tm-pickrow" data-tm="wf-pick" data-tm-id="${esc(w.id)}"><b dir="auto">${esc(w.name)}</b><span class="sub">${esc(`الخطوات: ${arr((w.spec || w).steps).length}`)}</span></button>`).join('')}</div>` : note('مفيش workflows محفوظة لسه.'),
    '<button class="tbtn" type="button" data-tm="dlg-close">إلغاء</button>');
}

// ---------------------------------------------------------------- 4. versions: history, compare, restore
const vnum = (v) => Number(v.version ?? v.v ?? v.number ?? 0);
const PATH_AR = { name: 'الاسم', members: 'الأعضاء', leader: 'القائد', reports_to: 'مين بيرفع لمين', subteams: 'الفرق الفرعية', reviews: 'المراجعات',
  decisions_to_me: 'القرارات اللي بترجع لك', communication: 'التواصل', temp_specialists: 'المتخصصين المؤقتين', workflow: 'طريقة الشغل', note: 'الملاحظة' };
function versionsHtml() {
  const te = T.te;
  if (!te.id) return note('احفظ الفريق الأول عشان يبقى له نسخ.');
  const vs = te.versions.slice().sort((a, b) => vnum(b) - vnum(a));
  if (!te.cmp) te.cmp = { a: String(vs[1] ? vnum(vs[1]) : vnum(vs[0] || { version: te.version })), b: String(te.version) };
  const vo = vs.map((v) => [String(vnum(v)), `النسخة ${vnum(v)}`]);
  return `<section class="tm-sec"><h4>قارن نسختين</h4>${vs.length > 1 ? `<div class="tm-bar"><label class="tm-inl">من ${sel('te_ui|cmp.a', te.cmp.a, vo)}</label><label class="tm-inl">لـ ${sel('te_ui|cmp.b', te.cmp.b, vo)}</label>
      <button type="button" class="btn" data-tm="ver-compare">قارن</button></div><div id="tmCmp">${te.cmpHtml || ''}</div>` : note('لسه فيه نسخة واحدة بس.')}</section>
    <section class="tm-sec"><h4>كل النسخ</h4>${vs.length ? `<ol class="tm-vers">${vs.map((v) => `<li><div class="tm-vh"><b>${esc(`النسخة ${vnum(v)}`)}</b>${vnum(v) === Number(te.version) ? badge('الحالية', 'ok') : ''}<span class="sub">${esc(fmtWhen(v.at || v.created || v.saved_at))}</span>
        <span class="tm-sp"></span>${vnum(v) === Number(te.version) ? '' : `<button type="button" class="tbtn" data-tm="ver-restore" data-tm-v="${vnum(v)}">رجّعها</button>`}</div>
        ${v.note ? `<p dir="auto">${esc(v.note)}</p>` : '<p class="sub">من غير ملاحظة</p>'}</li>`).join('')}</ol>` : note('مفيش سجل نسخ من الخدمة.')}</section>`;
}
function pretty(v) {
  if (v == null || v === '') return 'فاضي';
  if (Array.isArray(v)) return v.length ? v.map((x) => (typeof x === 'object' ? (x && (x.name || x.role || x.id)) || JSON.stringify(x) : x)).join('، ') : 'فاضية';
  if (typeof v === 'object') return clip(JSON.stringify(v), 160);
  if (v === true) return 'أيوه'; if (v === false) return 'لأ';
  return clip(String(v), 200);
}
function flatDiff(a, b, pre = '', out = []) {
  if (JSON.stringify(a) === JSON.stringify(b)) return out;
  const isObj = (x) => x && typeof x === 'object' && !Array.isArray(x);
  if (isObj(a) && isObj(b)) { [...new Set([...Object.keys(a), ...Object.keys(b)])].forEach((k) => flatDiff(a[k], b[k], pre ? `${pre}.${k}` : k, out)); return out; }
  if (Array.isArray(a) && Array.isArray(b) && a.every((x) => x && x.id) && b.every((x) => x && x.id)) {
    const ka = Object.fromEntries(a.map((x) => [x.id, x])), kb = Object.fromEntries(b.map((x) => [x.id, x]));
    [...new Set([...Object.keys(ka), ...Object.keys(kb)])].forEach((k) => flatDiff(ka[k], kb[k], `${pre}.${(kb[k] || ka[k]).name || (kb[k] || ka[k]).role || k}`, out)); return out;
  }
  out.push({ path: pre, before: a, after: b }); return out;
}
// the service answers compare with sections (members, roles, hierarchy, subteams, communication, workflow, policies)
function compareHtml(r, data) {
  if (!r || typeof r !== 'object' || !('members' in r || 'workflow' in r || 'policies' in r)) return diffHtml(r);
  if (r.changed === false) return note('مفيش فرق بين النسختين.');
  const ms = Object.fromEntries(arr(data && data.members).map((m) => [m.id, memberName(m, data)]));
  const who = (id) => (id ? ms[id] || id : 'محدش');
  const steps = Object.fromEntries(arr(data && data.workflow && data.workflow.steps).map((s) => [s.id, s.name || s.id]));
  const subs = Object.fromEntries(arr(data && data.subteams).map((x) => [x.id, x.name || x.id])), subName = (id) => (id ? subs[id] || id : 'فاضي');
  const POLICY = { ask: 'اسألني الأول', leader_within_limits: 'القائد يقرر في حدود' };
  const FIELD = { profile_id: 'الملف', role: 'الدور', reports_to: 'بيرفع لـ', subteam: 'الفريق الفرعي', reviews: 'بيراجع شغل', temporary: 'مؤقت', overrides: 'تعديلات الفريق',
    profile_version: 'نسخة الملف', name: 'الاسم', description: 'الوصف', lead: 'القائد', deliverables: 'التسليمات', policy: 'السياسة', max_count: 'أقصى عدد', max_depth: 'أقصى عمق',
    max_minutes: 'أقصى دقايق', max_calls: 'أقصى مكالمات', assignee: 'المسؤول', kind: 'النوع', on: 'المسارات', after: 'يبدأ بعد', inputs: 'بياخد من', acceptance: 'شروط القبول' };
  const val = (k, v) => (k === 'subteam' ? subName(v) : k === 'policy' ? POLICY[v] || pretty(v) : ['reports_to', 'lead'].includes(k) ? who(v) : k === 'reviews' ? arr(v).map(who).join('، ') || 'فاضي' : k === 'profile_id' ? ((profileOf(v) || {}).name || v || 'فاضي')
    : k === 'mode' ? ((COMM.find((c) => c[0] === v) || [])[1] || v) : pretty(v));
  const row = (label, from, to, k = '') => `<li><div><b>${esc(label)}</b></div><div class="tm-dv"><span class="old" dir="auto">${esc(val(k, from))}</span><span class="arr">${isRtl() ? '←' : '→'}</span><span class="new" dir="auto">${esc(val(k, to))}</span></div></li>`;
  const tag = (label, list, word, cls) => (arr(list).length ? `<li><div><b>${esc(label)}</b> ${badge(word, cls)}</div><div class="tm-dv" dir="auto">${esc(arr(list).join('، '))}</div></li>` : '');
  const fields = (prefix, f) => Object.entries(f || {}).map(([k, v]) => row(`${prefix}: ${FIELD[k] || k}`, v && v.from, v && v.to, k)).join('');
  const out = [];
  out.push(fields('الفريق', r.name));
  out.push(tag('أعضاء', arr(r.members && r.members.added).map(who), 'اتضافوا', 'ok'), tag('أعضاء', arr(r.members && r.members.removed).map(who), 'اتشالوا', 'bad'));
  arr(r.members && r.members.changed).forEach((c) => out.push(fields(who(c.id), c.fields)));
  if (r.leader) out.push(row('القائد', r.leader.from, r.leader.to, 'lead'));
  const sub = r.subteams || {};
  out.push(tag('فرق فرعية', arr(sub.added).map(subName), 'اتضافت', 'ok'), tag('فرق فرعية', arr(sub.removed).map(subName), 'اتشالت', 'bad'));
  arr(sub.changed).forEach((c) => out.push(fields(`فريق فرعي: ${subName(c.id)}`, c.fields)));
  if (r.communication) out.push(row('التواصل', (r.communication.from || {}).mode, (r.communication.to || {}).mode, 'mode'));
  const w = r.workflow || {};
  out.push(tag('خطوات', arr(w.steps_added).map((x) => steps[x] || x), 'اتضافت', 'ok'), tag('خطوات', arr(w.steps_removed).map((x) => steps[x] || x), 'اتشالت', 'bad'));
  arr(w.steps_changed).forEach((c) => out.push(fields(`الخطوة ${steps[c.id] || c.id}`, Object.fromEntries(Object.entries(c.fields || {}).filter(([k]) => k !== 'layout')))));
  if (w.other_changed) out.push(`<li><b>طريقة الشغل</b> ${badge('اتغيّر ترتيب الرسمة أو إعدادات عامة', 'warn')}</li>`);
  const p = r.policies || {};
  out.push(fields('المتخصصين المؤقتين', p.specialists));
  out.push(tag('قرارات بترجع لك', p.decisions_to_tarek && p.decisions_to_tarek.added, 'اتضافت', 'ok'), tag('قرارات بترجع لك', p.decisions_to_tarek && p.decisions_to_tarek.removed, 'اتشالت', 'bad'));
  if (p.acceptance) out.push(row('شروط القبول', p.acceptance.from, p.acceptance.to));
  const html = out.filter(Boolean).join('');
  return html ? `<ul class="tm-diff">${html}</ul>` : note('مفيش فرق بين النسختين.');
}
function diffHtml(r) {
  if (typeof r === 'string') return `<pre class="tm-pre" dir="ltr">${esc(r)}</pre>`;
  let ch = arr(r && (r.changes || r.diff || r.differences));
  if (!ch.length && r && r.a && r.b) ch = flatDiff(r.a.data || r.a, r.b.data || r.b);
  if (!ch.length) return note('مفيش فرق بين النسختين.');
  return `<ul class="tm-diff">${ch.map((c) => {
    if (typeof c === 'string') return `<li dir="auto">${esc(c)}</li>`;
    const path = String(c.path || c.field || ''), head = path.split('.')[0], rest = path.split('.').slice(1).join(' › ');
    const b = c.before ?? c.old ?? c.from, a = c.after ?? c.new ?? c.to, op = c.op || c.type || (b == null ? 'added' : a == null ? 'removed' : 'changed');
    const word = op === 'added' ? 'اتضاف' : op === 'removed' ? 'اتشال' : 'اتغيّر';
    return `<li class="op-${esc(op)}"><div><b>${esc(PATH_AR[head] || head)}</b>${rest ? ` <span class="mono">${esc(rest)}</span>` : ''} ${badge(word, op === 'added' ? 'ok' : op === 'removed' ? 'bad' : 'warn')}</div>
      <div class="tm-dv">${op !== 'added' ? `<span class="old" dir="auto">${esc(pretty(b))}</span>` : ''}${op === 'changed' ? `<span class="arr">${isRtl() ? '←' : '→'}</span>` : ''}${op !== 'removed' ? `<span class="new" dir="auto">${esc(pretty(a))}</span>` : ''}</div></li>`;
  }).join('')}</ul>`;
}
async function compareVersions() {
  const te = T.te, box = document.getElementById('tmCmp');
  if (box) box.innerHTML = loading();
  try { te.cmpHtml = compareHtml(await get(`/api/teams/${encodeURIComponent(te.id)}/compare?a=${encodeURIComponent(te.cmp.a)}&b=${encodeURIComponent(te.cmp.b)}`), te.d.data); }
  catch (e) { te.cmpHtml = note(missing(e) ? SOON : e.message, 'bad'); }
  if (box) box.innerHTML = te.cmpHtml;
}
function restoreVersion(v) {
  const te = T.te;
  confirmDlg(`ترجّع النسخة ${v}؟`, 'هتتعمل نسخة جديدة فيها محتوى النسخة دي، والنسخ اللي بعدها بتفضل في السجل.' + (teDirty() ? ' التغييرات اللي مش محفوظة هتضيع.' : ''), 'رجّعها', async () => {
    try { await post(`/api/teams/${encodeURIComponent(te.id)}/restore/${encodeURIComponent(v)}`, {}); toast('النسخة رجعت'); T.teams = null; loadTeams(); await openTeam(te.id, 'versions'); }
    catch (e) { toast(missing(e) ? SOON : e.message, true); }
  });
}

// ---------------------------------------------------------------- 5. export and import (nothing runs on import)
function exportHtml() {
  const te = T.te;
  if (!te.id) return note('احفظ الفريق الأول عشان تقدر تصدّره.');
  return `<section class="tm-sec"><h4>صدّر الفريق</h4><p class="sub">ملف JSON فيه الفريق والملفات والـ workflow، تقدر تستورده على جهاز تاني.</p>
    <label class="tm-check"><input type="checkbox" data-tm-bind="te_ui|inclRefs" data-tm-type="bool"${te.inclRefs ? ' checked' : ''}> ضمّن محتوى المراجع</label>
    <p class="sub">من غيرها الملف بيحتوي على أسماء ومسارات المراجع بس، مش محتواها.</p>
    <div class="tm-actions"><button type="button" class="btn primary" data-tm="exp-go">نزّل الملف</button></div></section>`;
}
function download(name, text) {
  const blob = new Blob([text], { type: 'application/json' }), url = URL.createObjectURL(blob), a = document.createElement('a');
  a.href = url; a.download = name; a.rel = 'noopener'; document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 2000);
}
async function exportTeam() {
  const te = T.te;
  try {
    const r = await get(`/api/teams/${encodeURIComponent(te.id)}/export?include_refs=${te.inclRefs ? 1 : 0}`);
    const safe = String(te.d.name || 'team').replace(/[^\w؀-ۿ.-]+/g, '-').slice(0, 60);
    download(`${safe}-v${te.version}.json`, typeof r === 'string' ? r : JSON.stringify(r, null, 2)); toast('الملف اتنزّل');
  } catch (e) { toast(missing(e) ? SOON : e.message, true); }
}
// 09-Nov: ready-made teams for recurring work. Each becomes a normal saved team (version 1) you can edit before running.
const TPL_AR = {
  policy: 'باحث يجيب الأدلة والمقارنات، وكاتب يصيغ السياسة بصيغة قواعد مش إجراءات، ومراجع مستقل يرجّعها لو فيها مشكلة، وبعدين قرارك قبل النسخة النهائية.',
  structure: 'محلل بيعد الأعداد والدرجات ونطاق الإشراف من الملف، ومراجع للمسميات والدرجات، وكاتب بيطلّع مذكرة نتايج بمكان كل ملحوظة.',
  deck: 'باحث للأرقام ومصادرها، وكاتب للقصة وعناوين الشرايح، ومصمم بهوية فلاورد الحالية، ومراجع بيرجّع الشرايح لو فيها رقم من غير مصدر.',
  sap: 'مدقق بيشغّل الفحوص الثابتة على ملف SAP، ومراجع بيعيد العد بنفسه من الملف الخام، وكاتب بيطلّع قائمة اللي يتصلّح في SAP بأرقام الموظفين.',
};
async function templatesDlg() {
  let list = [];
  try { list = arr(await get('/api/teams/templates')); } catch (e) { return toast(e.message, true); }
  const body = list.map((t) => `<article class="tm-card"><header><span class="tm-av" aria-hidden="true">${esc(letter(t.name))}</span><div class="tm-ct"><b dir="auto">${esc(t.name)}</b>
      <span class="sub" dir="auto">${esc(TPL_AR[t.key] || t.description)}</span><span class="sub">الأعضاء: ${esc(arr(t.members).length)} · الخطوات: ${esc(arr(t.steps).map((x) => x.name).join(' ← '))}</span></div></header>
      <footer><button type="button" class="tbtn pri" data-tm="tpl-make" data-tm-id="${esc(t.key)}">اعمله</button></footer></article>`).join('');
  dlg('ابدأ من فريق جاهز', `<p class="sub">بيتعمل فريق محفوظ عادي بالملفات الجاهزة وتعليمات خاصة بالفريق ده بس، والملفات نفسها مابتتغيرش. تقدر تعدّله قبل ما تشغّله، ومفيش حاجة بتشتغل دلوقتي.</p><div class="tm-grid">${body}</div>`,
    '<button class="tbtn" type="button" data-tm="dlg-close">إلغاء</button>', { wide: true });
}
async function makeFromTemplate(key, b) {
  if (b) b.disabled = true;
  try { const t = await post(`/api/teams/templates/${encodeURIComponent(key)}`); closeDlg(); toast(`اتعمل «${t.name}»`); T.teams = null; await openTeam(t.id); }
  catch (e) { if (b) b.disabled = false; toast(e.message, true); }
}
function importDlg() {
  D.state = { pkg: null, file: '', rep: null, map: {}, err: '', busy: false };
  const body = () => {
    const st = D.state, r = st.rep;
    return `<p class="sub">اختار ملف فريق متصدّر. هنعرض الأول إيه اللي ناقص على الجهاز ده، ومفيش حاجة هتشتغل وقت الاستيراد.</p>
      <div class="tm-bar"><button type="button" class="btn" data-tm="file-pick" data-tm-k="imp">اختار ملف</button><span class="sub" dir="auto">${esc(st.file)}</span>
        <input type="file" accept=".json,application/json" data-tm-file="imp" hidden></div>
      ${st.err ? `<div class="tm-err">${esc(st.err)}</div>` : ''}${st.busy ? loading() : ''}${r ? importReportHtml(r) : ''}`;
  };
  dlg('استورد فريق', body(), '<button class="tbtn" type="button" data-tm="dlg-close">إلغاء</button><button class="tbtn pri" type="button" data-tm="dlg-yes" id="tmImpGo" disabled>استورد</button>', {
    wide: true,
    onAction: (a) => {
      if (a !== 'dlg-yes' || !D.state.rep) return a === 'dlg-yes';
      const st = D.state; st.busy = true; D.render();
      post('/api/teams/import', { package: st.pkg, dry_run: false, model_map: cleanMap(st.map) })
        .then(async (r) => { closeDlg(); toast('الفريق اتستورد؛ مفيش حاجة اشتغلت.'); T.teams = null; T.profiles = null; await Promise.all([loadTeams(), loadProfiles()]); const id = r && ((r.created && r.created.team_id) || r.id || r.team_id || (r.team && r.team.id)); if (id) { T.tab = 'teams'; openTeam(id); } else draw(); })
        .catch((e) => { st.busy = false; const d = e && e.detail && e.detail.report; if (d) st.rep = d; st.err = missing(e) ? SOON : e.message; D.render(); });
      return true;
    } });
  D.render = () => { dlgBody(body()); const b = document.getElementById('tmImpGo'); if (b) b.disabled = !D.state.rep || D.state.busy || D.state.rep.ok === false; };
  D.onChange = (path) => { if (path.startsWith('map.')) dryRun(); };
}
function importReportHtml(r) {
  const txt = (x) => (typeof x === 'string' ? x : x.name || x.path || x.id || JSON.stringify(x));
  const list = (title, items, fmt) => (arr(items).length ? `<div class="tm-rep"><h4>${esc(title)}</h4><ul>${arr(items).map((x) => `<li dir="auto">${fmt ? fmt(x) : esc(txt(x))}</li>`).join('')}</ul></div>` : '');
  const um = arr(r.unavailable_models), uv = arr(r.unverified_models);
  const models = um.length ? `<div class="tm-rep"><h4>موديلات مش متاحة هنا</h4><p class="sub">اختار موديل بديل لكل واحد، وبعدين هنتأكد تاني قبل الاستيراد.</p>${um.map((m) => {
    const p = prov(m.provider), alts = arr(m.alternatives).length ? arr(m.alternatives).map((x) => (typeof x === 'string' ? [x, x] : [x.id, x.label || x.id])) : p ? p.models.filter((x) => x.ok).map((x) => [x.id, x.label]) : [];
    return `<label class="tm-f"><span dir="auto">${esc([provLabel(m.provider), m.model].join(' · '))}${arr(m.used_by).length ? ` <small>${esc(`بيستخدمه: ${arr(m.used_by).join('، ')}`)}</small>` : ''}</span>${sel(`dlg|map.${m.model}`, D.state.map[m.model] || '', [['', 'اختار موديل بديل'], ...alts], 'data-tm-re="impcheck"')}${m.note ? `<small class="tm-why" dir="auto">${esc(m.note)}</small>` : ''}</label>`;
  }).join('')}</div>` : '';
  const st = r.structure && arr(r.structure.errors).length ? list('مشاكل في هيكل الفريق', r.structure.errors.map(normErr), (e) => esc(e.message)) : '';
  return `<div class="tm-report">${r.error ? note(r.error, 'bad') : ''}${r.team_name ? `<p dir="auto">${esc(`الفريق هيتستورد باسم: ${r.team_name}`)}</p>` : ''}
    ${r.ok ? '<div class="tm-okline">كل حاجة جاهزة للاستيراد. مفيش حاجة هتشتغل.</div>' : '<div class="tm-warnline">فيه حاجات محتاجة تتحل قبل الاستيراد.</div>'}
    ${list('أدوات مش متاحة', r.missing_providers, (x) => esc(provLabel(txt(x))))}${models}${list('موديلات مقدرتش أتأكد منها', uv, (x) => esc(`${provLabel(x.provider)} · ${x.model}`))}
    ${list('أدوات MCP مش متظبطة على الجهاز ده', r.missing_tools, (x) => esc(typeof x === 'string' ? x : `${x.name}${x.status ? ' · ' + x.status : ''}`))}
    ${list('skills هتتحفظ كملاحظة بس', r.skills_not_supported)}${list('ملفات مراجع مش موجودة', r.missing_reference_files || r.missing_references)}
    ${list('ملفات هتتعمل', r.profiles_to_create, (x) => esc(`${x.name} · ${provLabel(x.provider)}`))}
    ${list('تعارضات في الأسماء', r.conflicts, (x) => esc(typeof x === 'string' ? x : x.will_be_named ? `${x.name} · الاسم الجديد: ${x.will_be_named}` : x.name))}
    ${list('ملفات فيها مشاكل', r.invalid_profiles, (x) => esc(`${x.name}: ${x.message}`))}${st}</div>`;
}
const cleanMap = (m) => Object.fromEntries(Object.entries(m || {}).filter(([, v]) => v));
async function importFile(file) {
  const st = D.state; st.file = file.name; st.err = ''; st.rep = null; st.map = {};
  try { st.pkg = JSON.parse(await file.text()); } catch (_) { st.err = 'الملف ده مش JSON سليم.'; D.render(); return; }
  await dryRun();
}
async function dryRun() {
  const st = D.state; if (!st.pkg) return;
  st.busy = true; st.err = ''; D.render();
  try { st.rep = (await post('/api/teams/import', { package: st.pkg, dry_run: true, model_map: cleanMap(st.map) })) || {}; }
  catch (e) { st.err = missing(e) ? SOON : e.message; }
  st.busy = false; if (D.el) D.render();
}
// ---------------------------------------------------------------- 6. run a team: task, attachments, version, readiness check first
async function openRun(teamId) {
  let info;
  if (T.te && T.te.id === teamId && T.te.d) info = { id: teamId, name: T.te.d.name, version: T.te.version, versions: T.te.versions, data: teDirty() ? ensureData(JSON.parse(T.te.orig).data) : T.te.d.data, dirty: teDirty() };   // a run uses the saved version
  else {
    try { const r = await get(`/api/teams/${encodeURIComponent(teamId)}`); info = { id: teamId, name: r.name, version: r.version ?? r.current_version ?? 1, versions: arr(r.versions), data: fromServer({ ...(r.data || {}), name: r.name }).data }; }
    catch (e) { toast(e.message, true); return; }
  }
  D.state = { info, request: '', atts: [], version: String(info.version), check: null, err: '', busy: false };
  const vs = info.versions.length ? info.versions.slice().sort((a, b) => vnum(b) - vnum(a)).map((v) => [String(vnum(v)), vnum(v) === Number(info.version) ? `النسخة ${vnum(v)} (الحالية)` : `النسخة ${vnum(v)}`]) : [[String(info.version), `النسخة ${info.version} (الحالية)`]];
  dlg(`شغّل الفريق: ${info.name || ''}`, `
    <label class="tm-f"><span>المهمة</span><textarea rows="5" dir="auto" data-tm-bind="dlg|request" placeholder="اكتب المطلوب من الفريق"></textarea></label>
    <div class="tm-f"><span>مرفقات <small>اختياري</small></span><div id="tmRunAtts">${runAttsHtml()}</div>
      <div><button type="button" class="tbtn" data-tm="file-pick" data-tm-k="run">ضيف ملفات</button><input type="file" multiple data-tm-file="run" hidden></div></div>
    <label class="tm-f"><span>النسخة</span>${sel('dlg|version', D.state.version, vs, 'data-tm-re="runcheck"')}</label>
    ${info.dirty ? note('عندك تغييرات مش محفوظة في الفريق؛ التشغيل بيستخدم النسخة المحفوظة.', 'warn') : ''}
    <section class="tm-sec"><h4>جاهزية الفريق</h4><div id="tmRunCheck"></div></section><div id="tmRunErr"></div>`,
  '<button class="tbtn" type="button" data-tm="dlg-close">إلغاء</button><button class="tbtn pri" type="button" data-tm="dlg-yes" id="tmRunGo" disabled>ابدأ</button>', {
    wide: true,
    onAction: (a) => { if (a === 'dlg-yes') { startRun(); return true; } if (a === 'run-recheck') { runCheck(); return true; } return false; } });
  D.onChange = (path) => { if (path === 'version') runCheck(); };
  runCheck();
}
function runAttsHtml() { const a = D.state.atts; return a.length ? `<div class="tm-chips">${a.map((x, i) => `<span class="tm-chip" dir="auto">${esc(x.name || x.path)}<button type="button" data-tm="run-att-del" data-tm-i="${i}" aria-label="شيل">×</button></span>`).join('')}</div>` : '<span class="sub">مفيش مرفقات.</span>'; }
function runFootState() {
  const st = D.state, b = document.getElementById('tmRunGo');
  if (b) b.disabled = st.busy || !st.check || st.check.running || (!st.check.ok && !st.check.missing);
}
async function runCheck() {
  const st = D.state, info = st.info, box = () => document.getElementById('tmRunCheck');
  st.check = { running: true }; if (box()) box().innerHTML = '<div class="tm-loading"><span class="spin"></span> بيتأكد إن الفريق جاهز…</div>'; runFootState();
  const errs = [], warns = []; let miss = 0;
  let vdata = info.data;
  if (Number(st.version) !== Number(info.version)) { try { const r = await get(`/api/teams/${encodeURIComponent(info.id)}/versions/${encodeURIComponent(st.version)}`); vdata = fromServer({ ...(r.data || {}), name: info.name }).data; } catch (_) { /* fall back to the current version */ } }
  try { const v = normVal(await post(`/api/teams/${encodeURIComponent(info.id)}/validate`, Number(st.version) === Number(info.version) && !info.dirty ? {} : { data: toServer(info.name, vdata) })); errs.push(...v.errors); warns.push(...v.warnings); }
  catch (e) { if (missing(e)) miss++; else errs.push(normErr(e.message)); }
  if (arr(vdata.workflow && vdata.workflow.steps).length) {
    try { const v = normVal(await post('/api/workflows/validate', { spec: vdata.workflow, team: { id: info.id, data: toServer(info.name, vdata) } })); errs.push(...v.errors); }
    catch (e) { if (missing(e)) miss++; else errs.push(normErr(e.message)); }
  }
  st.check = { ok: !errs.length, errors: errs, warnings: warns, missing: miss > 0 && !errs.length };
  if (!D.el) return;
  if (box()) box().innerHTML = `${errs.length ? `<div class="tm-err" role="alert"><b>الفريق مش جاهز:</b>${errs.map((e) => `<div>${esc(e.message)}</div>`).join('')}</div><p class="sub">صلّح المشاكل في محرر الفريق واحفظ، وبعدين جرّب تاني.</p>`
    : st.check.missing ? note('التحقق من الخدمة لسه مش متاح، فمقدرتش أتأكد. تقدر تبدأ على مسؤوليتك.', 'warn') : '<div class="tm-okline" role="status">الفريق جاهز يشتغل.</div>'}
    ${warns.length ? `<div class="tm-warnline">${warns.map((w) => `<div>${esc(w.message)}</div>`).join('')}</div>` : ''}<button type="button" class="lnk" data-tm="run-recheck">اتأكد تاني</button>`;
  runFootState();
}
async function runUpload(files) {
  for (const f of files) {
    const fd = new FormData(); fd.append('file', f, f.name);
    try { const r = await T.ctx.api('/api/uploads', { method: 'POST', body: fd }); D.state.atts.push(r); } catch (e) { toast(e.message, true); }
  }
  const b = document.getElementById('tmRunAtts'); if (b) b.innerHTML = runAttsHtml();
}
async function startRun() {
  const st = D.state, errBox = document.getElementById('tmRunErr');
  if (!String(st.request || '').trim()) { if (errBox) errBox.innerHTML = '<div class="tm-err">اكتب المهمة الأول.</div>'; return; }
  st.busy = true; runFootState();
  try {
    const r = await post(`/api/teams/${encodeURIComponent(st.info.id)}/run`, { request: st.request, version: Number(st.version), attachments: st.atts.map((a) => a.path) });
    const sid = r && (r.id || r.session_id); closeDlg(); toast('الفريق بدأ'); T.teams = null;
    if (sid && T.ctx.openSession) T.ctx.openSession(sid);
  } catch (e) { st.busy = false; runFootState(); if (errBox) errBox.innerHTML = `<div class="tm-err">${esc(missing(e) ? SOON : e.message)}</div>`; }
}

// ---------------------------------------------------------------- 7. projects of several teams
async function loadPrograms() {
  try { const r = await get('/api/programs'); T.pgList = arr(r.programs || r); T.pgErr = ''; } catch (e) { T.pgList = []; T.pgErr = missing(e) ? '' : e.message; }
  if (!T.teams) await loadTeams();
}
function stateBadge(s, map) { const x = map[s] || [s || 'مش معروف', 'mute']; return badge(x[0], x[1]); }
function programsListHtml() {
  if (!T.pgList) return loading();
  return `<p class="sub">مشروع واحد بيتقسم على أكتر من فريق: كل فريق له تكليف وشكل تسليم، وممكن يستنى تسليم فريق تاني قبل ما يبدأ.</p>
    <div class="tm-bar"><button type="button" class="btn primary" data-tm="pg-new">مشروع جديد</button></div>${T.pgErr ? note(T.pgErr, 'warn') : ''}
    <div class="tm-rows">${T.pgList.map((p) => `<button type="button" class="tm-rowbtn" data-tm="pg-open" data-tm-id="${esc(p.id)}"><b dir="auto">${esc(p.name || 'مشروع')}</b>${stateBadge(p.status || p.state, PROGRAM_STATE)}<span class="sub">${esc(fmtWhen(p.created || p.at))}</span></button>`).join('') || `<div class="tm-empty">${esc('مفيش مشاريع لسه.')}</div>`}</div>`;
}
function newProgram() {
  T.pg = { name: '', request: '', teams: [{ team_id: '', assignment: '', needs: [], required: [] }, { team_id: '', assignment: '', needs: [0], required: [] }], errs: {} };
  draw();
}
function programFormHtml() {
  const pg = T.pg, teams = T.teams || [], E = pg.errs;
  return `<div class="tm-edhead"><button type="button" class="tbtn" data-tm="pg-back">${backArrow()} المشاريع</button><h3>مشروع جديد بأكتر من فريق</h3></div>
  <div id="tmPgForm">${errSummary(E, ['name', 'request', ...pg.teams.map((t, i) => 'team:' + i)])}
    <div class="tm-form"><label class="tm-f full"><span>اسم المشروع</span><input type="text" dir="auto" data-tm-bind="pg|name" value="${esc(pg.name)}">${errSlot(E, 'name')}</label>
    <label class="tm-f full"><span>المطلوب كله</span><textarea rows="3" dir="auto" data-tm-bind="pg|request">${esc(pg.request)}</textarea>${errSlot(E, 'request')}</label></div>
    ${pg.teams.map((t, i) => `<section class="tm-sec tm-pgteam"><div class="tm-sfh"><b>${esc(`فريق ${i + 1}`)}</b>${pg.teams.length > 1 ? `<button type="button" class="tbtn" data-tm="pg-team-del" data-tm-i="${i}">شيله</button>` : ''}</div>
      <div class="tm-form"><label class="tm-f"><span>الفريق</span>${sel(`pg|teams.${i}.team_id`, t.team_id, [['', 'اختار فريق'], ...teams.map((x) => [x.id, x.name])])}</label>
      <label class="tm-f full"><span>التكليف</span><textarea rows="2" dir="auto" data-tm-bind="${esc(`pg|teams.${i}.assignment`)}">${esc(t.assignment)}</textarea></label>
      <label class="tm-f full"><span>شكل التسليم <small>الأقسام أو الملفات المطلوبة، كل واحد في سطر</small></span><textarea rows="2" dir="auto" data-tm-bind="${esc(`pg|teams.${i}.required`)}" data-tm-type="lines">${esc(t.required.join('\n'))}</textarea></label>
      <div class="tm-f full"><span>محتاج تسليم من</span>${pg.teams.length > 1 ? `<div class="tm-checks">${pg.teams.map((o, j) => (j === i ? '' : `<label class="tm-check"><input type="checkbox" data-tm-multi="${esc(`pg|teams.${i}.needs`)}" data-tm-num="1" value="${j}"${t.needs.includes(j) ? ' checked' : ''}> ${esc(`فريق ${j + 1}`)}${o.team_id ? ` <span class="sub">${esc((teams.find((x) => x.id === o.team_id) || {}).name || '')}</span>` : ''}</label>`)).join('')}</div>` : '<span class="sub">مفيش فرق تانية.</span>'}</div></div>
      ${errSlot(E, 'team:' + i)}</section>`).join('')}
    <div class="tm-actions"><button type="button" class="tbtn" data-tm="pg-team-add">ضيف فريق</button><span class="tm-sp"></span><button type="button" class="btn primary" data-tm="pg-start">ابدأ المشروع</button></div></div>`;
}
async function startProgram() {
  const pg = T.pg, E = [];
  if (!pg.name.trim()) E.push({ field: 'name', message: 'اكتب اسم للمشروع.' });
  if (!pg.request.trim()) E.push({ field: 'request', message: 'اكتب المطلوب.' });
  pg.teams.forEach((t, i) => { if (!t.team_id) E.push({ field: 'team:' + i, message: 'اختار الفريق.' }); if (!t.assignment.trim()) E.push({ field: 'team:' + i, message: 'اكتب تكليف الفريق ده.' }); });
  const cyc = pg.teams.some((t, i) => { const seen = new Set(); const walk = (j) => { if (seen.has(j)) return j === i; seen.add(j); return pg.teams[j].needs.some(walk); }; return pg.teams[i].needs.some(walk); });
  if (cyc) E.push({ field: '', message: 'فيه فرق مستنية بعض في دايرة؛ محدش فيهم هيبدأ.' });
  if (E.length) { pg.errs = groupErrs(E, (e) => e.field); draw(); focusErr(); return; }
  try {
    const r = await post('/api/programs', { name: pg.name, request: pg.request, teams: pg.teams.map((t) => ({ team_id: t.team_id, assignment: t.assignment, needs: t.needs, contract: { required: t.required } })) });
    T.pg = null; T.pgList = null; toast('المشروع بدأ'); openProgram(r.id || r.program_id);
  } catch (e) { pg.errs = missing(e) ? { _: [SOON] } : groupErrs(errList(e), (x) => { const m = String(x.field || '').match(/teams\.(\d+)/); return m ? 'team:' + m[1] : String(x.field || '').split('.')[0]; }); draw(); focusErr(); }
}
async function openProgram(id) {
  T.pgView = { id, data: null, err: '' }; draw();
  await refreshProgram();
}
async function refreshProgram() {
  const v = T.pgView; if (!v) return;
  try { v.data = await get(`/api/programs/${encodeURIComponent(v.id)}`); v.err = ''; } catch (e) { v.err = missing(e) ? SOON : e.message; }
  if (T.tab === 'programs' && T.pgView === v) { const b = document.getElementById('tmBody'); if (b) b.innerHTML = programViewHtml(); schedulePoll(); }
}
function programViewHtml() {
  const v = T.pgView, p = v.data;
  const head = `<div class="tm-edhead"><button type="button" class="tbtn" data-tm="pg-back">${backArrow()} المشاريع</button><h3 dir="auto">${esc((p && p.name) || 'مشروع')}</h3>${p ? stateBadge(p.status || p.state, PROGRAM_STATE) : ''}<span class="tm-sp"></span><button type="button" class="tbtn" data-tm="pg-refresh">حدّث</button></div>`;
  if (v.err) return head + note(v.err, 'bad');
  if (!p) return head + loading();
  const teams = arr(p.teams), esc2 = arr(p.escalations);
  return `${head}${p.request ? `<p class="tm-req" dir="auto">${esc(p.request)}</p>` : ''}
    ${esc2.length ? `<section class="tm-sec tm-needs"><h4>محتاج قرارك</h4>${esc2.map((e) => `<div class="tm-esc"><b dir="auto">${esc(e.team_name || e.team || '')}</b> <span dir="auto">${esc(e.message || e.reason || e.question || '')}</span> <span class="sub">${esc(fmtWhen(e.at))}</span>${e.session_id ? `<button type="button" class="lnk" data-tm="open-sess" data-tm-id="${esc(e.session_id)}">افتح المحادثة</button>` : ''}</div>`).join('')}</section>` : ''}
    <div class="tm-pgteams">${teams.map((t, i) => {
      const needs = arr(t.needs).map((j) => (teams[j] ? teams[j].team_name || teams[j].name || `فريق ${j + 1}` : j));
      return `<article class="tm-card"><header><span class="tm-av" aria-hidden="true">${esc(letter(t.team_name || t.name))}</span><div class="tm-ct"><b dir="auto">${esc(t.team_name || t.name || `فريق ${i + 1}`)}</b>${t.assignment ? `<span class="sub" dir="auto">${esc(clip(t.assignment, 120))}</span>` : ''}</div>${stateBadge(t.state || t.status, PROGRAM_STATE)}</header>
        ${needs.length ? `<div class="tm-meta">${esc(`محتاج تسليم من: ${needs.join('، ')}`)}</div>` : ''}
        ${arr(t.contract && t.contract.required).length ? `<div class="tm-meta">${esc(`المطلوب في التسليم: ${t.contract.required.join('، ')}`)}</div>` : ''}
        ${arr(t.deliveries).length ? `<ul class="tm-deliv">${arr(t.deliveries).map((d) => `<li>${d.accepted === true ? badge('اتقبل', 'ok') : d.accepted === false ? badge('اترفض', 'bad') : badge('بيتراجع', 'warn')} <span class="sub">${esc(fmtWhen(d.at))}</span>
          ${d.reason || d.why ? `<div dir="auto">${esc(d.reason || d.why)}</div>` : ''}${arr(d.missing).length ? `<div class="sub">${esc(`ناقص: ${arr(d.missing).join('، ')}`)}</div>` : ''}${arr(d.files).length ? `<div class="tm-chips">${arr(d.files).map((f) => `<span class="tm-chip" dir="auto">${esc(typeof f === 'string' ? f : f.name || f.path)}</span>`).join('')}</div>` : ''}</li>`).join('')}</ul>` : '<p class="sub">مفيش تسليمات لسه.</p>'}
        <footer>${t.session_id ? `<button type="button" class="tbtn" data-tm="open-sess" data-tm-id="${esc(t.session_id)}">افتح محادثة الفريق</button>` : '<span class="sub">لسه مابدأش</span>'}</footer></article>`;
    }).join('')}</div>`;
}

// ---------------------------------------------------------------- 8. the comparison arena
async function loadArenas() {
  try { const r = await get('/api/arena'); T.arList = arr(r.arenas || r.runs || r); T.arErr = ''; } catch (e) { T.arList = []; T.arErr = missing(e) ? '' : e.message; }
  if (!T.teams) await loadTeams();
}
const ARENA_NOTE = 'مقارنة واحدة مش دليل إن فريق أحسن من التاني في كل حاجة؛ دي نتيجة المهمة دي بس.';
function arenaListHtml() {
  if (!T.arList) return loading();
  return `<p class="sub">شغّل نفس المهمة على فريقين أو أكتر (أو نسختين من نفس الفريق) وقارن النتيجة بمعايير بتحددها قبل التشغيل.</p>
    <div class="tm-bar"><button type="button" class="btn primary" data-tm="ar-new">مقارنة جديدة</button></div>${T.arErr ? note(T.arErr, 'warn') : ''}
    <div class="tm-rows">${T.arList.map((a) => `<button type="button" class="tm-rowbtn" data-tm="ar-open" data-tm-id="${esc(a.id)}"><b dir="auto">${esc(clip(a.request || a.name || 'مقارنة', 90))}</b><span class="sub">${esc(fmtWhen(a.created || a.at))}</span></button>`).join('') || `<div class="tm-empty">${esc('مفيش مقارنات لسه.')}</div>`}</div>`;
}
function newArena() { T.ar = { request: '', entries: [{ team_id: '', version: '' }, { team_id: '', version: '' }], criteria: ['الدقة', 'الوضوح', 'الالتزام بالمطلوب'], blind: true, errs: {}, vers: {} }; draw(); }
function arenaFormHtml() {
  const ar = T.ar, teams = T.teams || [], E = ar.errs;
  return `<div class="tm-edhead"><button type="button" class="tbtn" data-tm="ar-back">${backArrow()} ساحة المقارنة</button><h3>مقارنة جديدة</h3></div>
  <div id="tmArForm">${errSummary(E, ['request', 'entries', 'criteria'])}
    <label class="tm-f"><span>المهمة</span><textarea rows="3" dir="auto" data-tm-bind="ar|request">${esc(ar.request)}</textarea>${errSlot(E, 'request')}</label>
    <section class="tm-sec"><h4>مين يتقارن</h4>${ar.entries.map((en, i) => {
      const vs = ar.vers[en.team_id] || [];
      return `<div class="tm-row2"><span class="tm-key">${String.fromCharCode(65 + i)}</span>${sel(`ar|entries.${i}.team_id`, en.team_id, [['', 'اختار فريق'], ...teams.map((x) => [x.id, x.name])], 'data-tm-re="ar" aria-label="الفريق"')}
        ${sel(`ar|entries.${i}.version`, en.version, [['', 'النسخة الحالية'], ...vs.map((v) => [String(vnum(v)), `النسخة ${vnum(v)}`])], 'aria-label="النسخة"')}
        ${ar.entries.length > 2 ? `<button type="button" class="tbtn" data-tm="list-del" data-tm-path="ar|entries" data-tm-i="${i}" data-tm-re="ar" aria-label="شيل">×</button>` : ''}</div>`;
    }).join('')}<button type="button" class="tbtn" data-tm="list-add" data-tm-path="ar|entries" data-tm-tpl="arentry" data-tm-re="ar">ضيف واحد كمان</button>${errSlot(E, 'entries')}</section>
    <section class="tm-sec"><h4>المعايير <small class="sub">بتتحدد قبل التشغيل، كل معيار في سطر</small></h4><textarea rows="4" dir="auto" data-tm-bind="ar|criteria" data-tm-type="lines" aria-label="المعايير">${esc(ar.criteria.join('\n'))}</textarea>${errSlot(E, 'criteria')}</section>
    <label class="tm-check"><input type="checkbox" data-tm-bind="ar|blind" data-tm-type="bool"${ar.blind ? ' checked' : ''}> مقارنة عمياء: النتايج بتظهر A وB من غير أسماء لحد ما تقيّم أو تختار</label>
    ${note(ARENA_NOTE)}
    <div class="tm-actions"><button type="button" class="btn primary" data-tm="ar-start">ابدأ المقارنة</button></div></div>`;
}
async function arenaVersions(teamId) {
  if (!teamId || T.ar.vers[teamId]) return;
  try { const r = await get(`/api/teams/${encodeURIComponent(teamId)}`); T.ar.vers[teamId] = arr(r.versions).slice().sort((a, b) => vnum(b) - vnum(a)); } catch (_) { T.ar.vers[teamId] = []; }
  rerender('ar');
}
async function startArena() {
  const ar = T.ar, E = [];
  if (!ar.request.trim()) E.push({ field: 'request', message: 'اكتب المهمة.' });
  const en = ar.entries.filter((e) => e.team_id);
  if (en.length < 2) E.push({ field: 'entries', message: 'اختار فريقين على الأقل (أو نسختين).' });
  const keys = en.map((e) => e.team_id + '@' + (e.version || 'cur'));
  if (new Set(keys).size !== keys.length) E.push({ field: 'entries', message: 'نفس الفريق بنفس النسخة متكرر.' });
  if (!ar.criteria.length) E.push({ field: 'criteria', message: 'حدد معيار واحد على الأقل قبل التشغيل.' });
  if (E.length) { ar.errs = groupErrs(E, (e) => e.field); draw(); focusErr(); return; }
  try {
    const r = await post('/api/arena', { request: ar.request, entries: en.map((e) => ({ team_id: e.team_id, version: e.version ? Number(e.version) : null })), criteria: ar.criteria, blind: !!ar.blind });
    T.ar = null; T.arList = null; toast('المقارنة بدأت'); openArena(r.id);
  } catch (e) { ar.errs = missing(e) ? { _: [SOON] } : groupErrs(errList(e), (x) => String(x.field || '').split('.')[0]); draw(); focusErr(); }
}
async function openArena(id) { T.arView = { id, data: null, err: '', rate: {} }; draw(); await refreshArena(); }
async function refreshArena() {
  const v = T.arView; if (!v) return;
  try { v.data = await get(`/api/arena/${encodeURIComponent(v.id)}`); v.err = ''; } catch (e) { v.err = missing(e) ? SOON : e.message; }
  if (T.tab === 'arena' && T.arView === v) {
    const b = document.getElementById('tmBody'), ae = document.activeElement;
    if (b && !(ae && b.contains(ae) && /^(TEXTAREA|INPUT)$/.test(ae.tagName))) b.innerHTML = arenaViewHtml();   // never wipe a note being typed
    schedulePoll();
  }
}
const entryKey = (e, i) => e.key || e.label || String.fromCharCode(65 + i);
function arenaViewHtml() {
  const v = T.arView, a = v.data;
  const head = `<div class="tm-edhead"><button type="button" class="tbtn" data-tm="ar-back">${backArrow()} ساحة المقارنة</button><h3>المقارنة</h3><span class="tm-sp"></span><button type="button" class="tbtn" data-tm="ar-refresh">حدّث</button></div>`;
  if (v.err) return head + note(v.err, 'bad');
  if (!a) return head + loading();
  const crit = arr(a.criteria), entries = arr(a.entries), revealed = !a.blind || a.revealed || a.preferred != null;
  return `${head}<p class="tm-req" dir="auto">${esc(a.request || '')}</p>${note(ARENA_NOTE)}
    ${a.blind && !revealed ? note('مقارنة عمياء: الأسماء هتظهر بعد ما تقيّم أو تختار الأحسن.') : ''}
    ${a.preferred != null ? `<div class="tm-okline">${esc(`اخترت: ${a.preferred}`)}</div>` : ''}
    <div class="tm-arena">${entries.map((e, i) => {
      const k = entryKey(e, i), r = v.rate[k] || (v.rate[k] = { scores: { ...(e.scores || {}) }, note: e.note || '' }), d = e.deliverable || {};
      const who = revealed && (e.team_name || e.team) ? `${e.team_name || e.team}${e.version ? ` · النسخة ${e.version}` : ''}` : '';
      const us = e.usage || {}, uk = us.kind || us.label || us.source || (us.value == null && !us.text ? 'unavailable' : '');
      return `<article class="tm-card tm-entry${a.preferred === k ? ' pref' : ''}"><header><span class="tm-key big">${esc(k)}</span><div class="tm-ct"><b dir="auto">${esc(who || `النتيجة ${k}`)}</b>${stateBadge(e.status, STEP_STATE)}</div></header>
        <dl class="tm-kv"><dt>الوقت</dt><dd>${e.time && e.time.seconds != null ? esc(`${dur(e.time.seconds)} · ${USAGE_KIND[e.time.kind || 'measured'] || e.time.kind}`) : e.seconds != null ? esc(dur(e.seconds)) : 'مش متاح'}</dd>
          <dt>الاستهلاك</dt><dd>${esc([us.text || (us.value != null ? `${us.value}${us.unit ? ' ' + us.unit : ''}` : ''), USAGE_KIND[uk] || uk].filter(Boolean).join(' · ') || 'مش متاح')}</dd></dl>
        <div class="tm-deliv-text" dir="auto">${d.text || e.text ? esc(clip(d.text || e.text, 4000)) : '<span class="sub">مفيش نص لسه.</span>'}</div>
        ${arr(d.files || e.files).length ? `<div class="tm-chips">${arr(d.files || e.files).map((f) => `<span class="tm-chip" dir="auto">${esc(typeof f === 'string' ? f : f.name || f.path)}</span>`).join('')}</div>` : ''}
        ${e.session_id ? `<button type="button" class="lnk" data-tm="open-sess" data-tm-id="${esc(e.session_id)}">سجل التنفيذ</button>` : ''}
        <fieldset class="tm-rate"><legend>قيّم</legend>${crit.map((c) => `<div class="tm-crit"><span dir="auto">${esc(c)}</span><span class="segc" role="radiogroup" aria-label="${esc(c)}">${[1, 2, 3, 4, 5].map((n) => `<button type="button" role="radio" aria-checked="${r.scores[c] === n}" class="${r.scores[c] === n ? 'on' : ''}" data-tm="ar-score" data-tm-k="${esc(k)}" data-tm-c="${esc(c)}" data-tm-n="${n}">${n}</button>`).join('')}</span></div>`).join('')}
          <textarea rows="2" dir="auto" placeholder="ملاحظة" aria-label="ملاحظة" data-tm-bind="${esc(`arv|rate.${k}.note`)}">${esc(r.note)}</textarea>
          <div class="tm-actions"><button type="button" class="tbtn" data-tm="ar-rate" data-tm-k="${esc(k)}">احفظ التقييم</button><button type="button" class="tbtn pri" data-tm="ar-prefer" data-tm-k="${esc(k)}">ده الأحسن</button></div></fieldset></article>`;
    }).join('')}</div>
    <label class="tm-f tm-tasktype"><span>نوع المهمة <small>بيتسجل مع اختيارك</small></span><input type="text" dir="auto" data-tm-bind="arv|taskType" value="${esc(v.taskType || '')}" placeholder="مثلًا: بحث سوق"></label>`;
}
async function rateEntry(k) {
  const v = T.arView, r = v.rate[k];
  try { await post(`/api/arena/${encodeURIComponent(v.id)}/rate`, { entry: k, scores: r.scores, note: r.note }); toast(`التقييم اتحفظ: ${k}`); await refreshArena(); }
  catch (e) { toast(missing(e) ? SOON : e.message, true); }
}
async function preferEntry(k) {
  const v = T.arView;
  try { await post(`/api/arena/${encodeURIComponent(v.id)}/prefer`, { entry: k, task_type: v.taskType || '' }); toast('اختيارك اتسجل؛ الأسماء ظهرت'); await refreshArena(); }
  catch (e) { toast(missing(e) ? SOON : e.message, true); }
}
// live pages (a project or an arena still running) refresh themselves while they are on screen
function schedulePoll() {
  clearTimeout(T.timer);
  const live = (x) => x && x.data && !['done', 'completed', 'failed', 'cancelled', 'stopped'].includes(x.data.status || x.data.state);
  if (T.tab === 'programs' && T.pgView && live(T.pgView)) T.timer = setTimeout(() => { if (T.root && T.root.isConnected) refreshProgram(); }, 5000);
  if (T.tab === 'arena' && T.arView && live(T.arView)) T.timer = setTimeout(() => { if (T.root && T.root.isConnected) refreshArena(); }, 5000);
}

// ================================================================ a running team, inside a conversation
// Called again on every update: each section is replaced only when its HTML changed, and scroll and focus are kept.
const RUN_SECS = ['head', 'needs', 'members', 'hier', 'flow', 'queue', 'log'];
function rtoast(ctx, msg, err) { if (ctx && ctx.toast) ctx.toast(msg, err); else toast(msg, err); }
function scrollParent(el) { for (let p = el; p && p !== document.body; p = p.parentElement) { const o = getComputedStyle(p).overflowY; if ((o === 'auto' || o === 'scroll') && p.scrollHeight > p.clientHeight) return p; } return document.scrollingElement; }
export function renderTeamRun(el, run, ctx) {
  if (!el) return;
  run = run || {};
  el._tm = { run, ctx: ctx || T.ctx || {} };
  if (!el._tmBound) {
    el._tmBound = true; el._tmOpen = new Set(); el._tmBusy = new Set();
    el.classList.add('tm', 'tm-run');
    el.innerHTML = RUN_SECS.map((k) => `<div class="tm-rsec" data-tm-sec="${k}"></div>`).join('');
    el.addEventListener('click', (ev) => runClick(ev, el));
    el.addEventListener('toggle', (ev) => { const k = ev.target && ev.target.dataset && ev.target.dataset.tmKeep; if (k) { if (ev.target.open) el._tmOpen.add(k); else el._tmOpen.delete(k); } }, true);
  }
  const html = runHtml(run, el);
  const sc = scrollParent(el), top = sc ? sc.scrollTop : 0, ae = document.activeElement, fk = ae && el.contains(ae) && ae.dataset ? ae.dataset.tmKey : null;
  RUN_SECS.forEach((k) => { const box = el.querySelector(`[data-tm-sec="${k}"]`); if (box && box._h !== html[k]) { box._h = html[k]; box.innerHTML = html[k]; box.hidden = !html[k]; } });
  if (sc && sc.scrollTop !== top) sc.scrollTop = top;
  if (fk && !el.contains(document.activeElement)) { const n = el.querySelector(`[data-tm-key="${CSS.escape(fk)}"]`); if (n) n.focus(); }
}
function runHtml(run, el) {
  const members = arr(run.members), team = run.team || {}, wf = run.workflow || {}, spec = wf.spec || {}, st = wf.steps || {};
  const byId = Object.fromEntries(members.map((m) => [m.id, m]));
  const mname = (id) => (byId[id] ? byId[id].name || byId[id].role || id : id || '');
  const sname = (id) => { const s = arr(spec.steps).find((x) => x.id === id); return s ? s.name || id : id || ''; };
  const busy = el._tmBusy, cnt = (s) => members.filter((m) => m.state === s).length;
  const head = `<div class="tm-rhead"><b dir="auto">${esc(team.name || 'الفريق')}</b>${team.version != null ? badge(`النسخة ${team.version}`, 'mute') : ''}
    <span class="sub">${esc(`شغالين: ${cnt('working')} · مستنيين: ${cnt('waiting') + cnt('queued')} · خلصوا: ${cnt('done')}`)}</span></div>`;
  const decisions = arr(run.decisions).map((d) => `<div class="tm-need"><div class="tm-nq"><b dir="auto">${esc(d.question || 'محتاج قرارك')}</b>${d.step ? `<span class="sub">${esc(`الخطوة: ${sname(d.step)}`)}</span>` : ''}</div>
      <div class="tm-actions">${arr(d.options).map((o, i) => { const val = typeof o === 'object' && o ? o.id ?? o.value ?? o.label : o, lab = typeof o === 'object' && o ? o.label || o.text || val : o;
        return `<button type="button" class="tbtn${i === 0 ? ' pri' : ''}" data-tm="rd-choose" data-tm-step="${esc(d.step || d.id)}" data-tm-choice="${esc(val)}" data-tm-key="dec-${esc(d.id || d.step)}-${i}"${busy.has('dec-' + (d.id || d.step)) ? ' disabled' : ''}>${esc(lab)}</button>`; }).join('')}</div></div>`).join('');
  const specs = arr(run.specialists).filter((s) => !s.state || ['pending', 'requested', 'asked'].includes(s.state)).map((s) => `<div class="tm-need"><div class="tm-nq">
      <b dir="auto">${esc(`متخصص مؤقت: ${typeof s.profile === 'object' && s.profile ? s.profile.name || s.profile.id : s.profile || ''}`)}</b>
      <span class="sub" dir="auto">${esc([s.requested_by ? `طلبه: ${mname(s.requested_by)}` : '', s.assignment || '', s.reason ? `السبب: ${s.reason}` : ''].filter(Boolean).join(' · '))}</span></div>
      <div class="tm-actions"><button type="button" class="tbtn pri" data-tm="rs-ok" data-tm-id="${esc(s.id)}" data-tm-key="sp-ok-${esc(s.id)}"${busy.has('sp-' + s.id) ? ' disabled' : ''}>وافق</button><button type="button" class="tbtn" data-tm="rs-no" data-tm-id="${esc(s.id)}" data-tm-key="sp-no-${esc(s.id)}"${busy.has('sp-' + s.id) ? ' disabled' : ''}>ارفض</button></div></div>`).join('');
  const needs = decisions || specs ? `<section class="tm-needs" aria-label="محتاج قرارك"><h4>محتاج قرارك</h4>${decisions}${specs}</section>` : '';
  const ctx = el._tm.ctx;
  const mem = `<section><h4>الأعضاء</h4><div class="tm-rmembers">${members.map((m) => {
    const s = MEMBER_STATE[m.state] || [m.state || 'مش معروف', 'mute'], diff = m.model_configured && m.model_actual && m.model_configured !== m.model_actual;
    return `<div class="tm-rm st-${esc(s[1])}"><span class="tm-av p-${esc(m.provider || 'x')}" aria-hidden="true">${esc(letter(m.name))}</span><div class="tm-ct">
        <div><b dir="auto">${esc(m.name || m.id)}</b> ${badge(s[0], s[1])}${m.temporary ? ' ' + badge('مؤقت', 'mute') : ''}</div>
        <span class="sub" dir="auto">${esc([m.role, provLabel(m.provider), m.model_actual || m.model_configured || 'افتراضي الأداة'].filter(Boolean).join(' · '))}</span>
        ${diff ? `<span class="tm-why" dir="auto">${esc(`مضبوط على ${m.model_configured}، وشغال فعلًا على ${m.model_actual}`)}</span>` : ''}
        ${m.current_step ? `<span class="sub">${esc(`الخطوة: ${sname(m.current_step)}`)}</span>` : ''}
        ${m.replaced_by ? `<span class="sub">${esc(`اتبدّل بـ ${mname(m.replaced_by)}`)}</span>` : ''}</div>
      <div class="tm-ra">${m.session_id && m.session_id !== run.session_id && ctx.openSession ? `<button type="button" class="lnk" data-tm="open-sess" data-tm-id="${esc(m.session_id)}" data-tm-key="os-${esc(m.id)}">شغله</button>` : ''}
        ${m.state !== 'replaced' ? `<button type="button" class="tbtn" data-tm="rm-replace" data-tm-id="${esc(m.id)}" data-tm-key="rp-${esc(m.id)}">استبدل</button>` : ''}</div></div>`;
  }).join('') || '<p class="sub">مفيش أعضاء.</p>'}</div></section>`;
  const h = run.hierarchy || {}, hm = arr(h.members), rt = { ...(h.reports_to || {}) };
  hm.concat(members).forEach((m) => { if (m.reports_to && !rt[m.id]) rt[m.id] = m.reports_to; });
  const subs = arr(h.subteams).map((st) => ({ ...st, members: arr(st.members).length ? st.members : hm.concat(members).filter((m) => m.subteam === st.id).map((m) => m.id) }));
  const hier = `<section><h4>الهيكل</h4>${hierSvg({ members: members.map((m) => ({ ...m, model: m.model_actual || m.model_configured })), leader: h.leader, reports_to: rt, subteams: subs }, { label: 'هيكل الفريق وحالة كل عضو' })}</section>`;
  const statusOf = {}; Object.entries(st).forEach(([id, x]) => (statusOf[id] = { ...x, member: x.member ? mname(x.member) : '' }));
  const flow = arr(spec.steps).length ? `<section><h4>خطوات الشغل</h4><div class="tm-canvas ro">${flowSvg(spec, { readonly: true, minW: 200, status: statusOf, current: arr(wf.current), members, label: 'خطوات الشغل وحالتها' })}</div>${flowLegend()}</section>` : '';
  const q = arr(run.queue), by = {};
  members.filter((m) => ['working', 'queued'].includes(m.state)).forEach((m) => (by[m.provider] = (by[m.provider] || 0) + 1));
  const cap = Object.entries(by).filter(([p, n]) => n > 1 && ((prov(p) || {}).serial ?? p === 'codex')).map(([p]) => `${provLabel(p)} بيشغّل عضو واحد بس في نفس الوقت؛ الباقيين بيستنوا دورهم.`);
  const queue = q.length || cap.length ? `<section><h4>الطابور</h4>${q.map((x) => `<div class="tm-qrow"><b dir="auto">${esc(mname(x.member))}</b> <span class="sub" dir="auto">${esc(x.reason || '')}</span></div>`).join('')}${cap.map((c) => note(c)).join('')}</section>` : '';
  const hand = arr(run.handoffs), tail = arr(run.events_tail);
  const log = hand.length || tail.length ? `<details class="tm-adv" data-tm-keep="log"${el._tmOpen.has('log') ? ' open' : ''}><summary>${esc(`التسليمات والأحداث (${hand.length + tail.length})`)}</summary>
    ${hand.length ? `<ul class="tm-log">${hand.map((x) => `<li><span class="sub">${esc(fmtWhen(x.at, ctx))}</span> <b dir="auto">${esc(mname(x.from))}</b> ${isRtl() ? '←' : '→'} <b dir="auto">${esc(mname(x.to))}</b>${x.step ? ` <span class="sub">${esc(sname(x.step))}</span>` : ''}${x.note ? `<div dir="auto">${esc(x.note)}</div>` : ''}</li>`).join('')}</ul>` : ''}
    ${tail.length ? `<ul class="tm-log">${tail.slice(-30).map((e) => (typeof e === 'string' ? `<li dir="auto">${esc(e)}</li>` : `<li><span class="sub">${esc(fmtWhen(e.at || e.ts, ctx))}</span> <span dir="auto">${esc(e.text || e.message || e.type || '')}</span></li>`)).join('')}</ul>` : ''}</details>` : '';
  return { head, needs, members: mem, hier, flow, queue, log };
}
async function runClick(ev, el) {
  const b = ev.target.closest('[data-tm]'); if (!b || !el.contains(b)) return;
  const { run, ctx } = el._tm, sid = run.session_id, a = b.dataset.tm;
  if (a === 'open-sess') { if (ctx.openSession) ctx.openSession(b.dataset.tmId); return; }
  if (!sid) { rtoast(ctx, 'مفيش رقم محادثة للفريق ده.', true); return; }
  const base = `/api/sessions/${encodeURIComponent(sid)}/team`;
  if (a === 'rd-choose') {
    const k = 'dec-' + b.dataset.tmStep; el._tmBusy.add(k); el.querySelectorAll(`[data-tm-step="${CSS.escape(b.dataset.tmStep)}"]`).forEach((x) => (x.disabled = true));
    try { await post(`${base}/decision`, { step: b.dataset.tmStep, choice: b.dataset.tmChoice }, ctx); rtoast(ctx, 'قرارك اتبعت'); }
    catch (e) { el._tmBusy.delete(k); el.querySelectorAll(`[data-tm-step="${CSS.escape(b.dataset.tmStep)}"]`).forEach((x) => (x.disabled = false)); rtoast(ctx, missing(e) ? SOON : e.message, true); }
    return;
  }
  if (a === 'rs-ok' || a === 'rs-no') {
    const id = b.dataset.tmId, k = 'sp-' + id; el._tmBusy.add(k); b.disabled = true;
    try { await post(`${base}/specialists/${encodeURIComponent(id)}`, { approve: a === 'rs-ok' }, ctx); rtoast(ctx, a === 'rs-ok' ? 'وافقت على المتخصص' : 'رفضت المتخصص'); }
    catch (e) { el._tmBusy.delete(k); b.disabled = false; rtoast(ctx, missing(e) ? SOON : e.message, true); }
    return;
  }
  if (a === 'rm-replace') replaceDlg(run, b.dataset.tmId, ctx, base);
}
async function replaceDlg(run, memberId, ctx, base) {
  const m = arr(run.members).find((x) => x.id === memberId) || { id: memberId };
  D.state = { profile_id: '', reason: '', list: null };
  const body = () => {
    const st = D.state;
    return `<p dir="auto">${esc(`العضو: ${m.name || m.id}`)}${m.role ? ` <span class="sub">${esc(m.role)}</span>` : ''}</p>
      <p class="sub">${esc(`دلوقتي: ${[provLabel(m.provider), m.model_actual || m.model_configured || 'افتراضي الأداة'].filter(Boolean).join(' · ')}`)}</p>
      ${st.list == null ? loading() : st.listErr ? note(st.listErr, 'bad') : `<label class="tm-f"><span>الملف البديل</span>${sel('dlg|profile_id', st.profile_id, [['', 'اختار ملف'], ...st.list.map((p) => [p.id, `${p.name} · ${provLabel(p.provider)} · ${modelText(p.model, p.effort)}`])])}</label>`}
      <label class="tm-f"><span>السبب</span><textarea rows="3" dir="auto" data-tm-bind="dlg|reason" placeholder="مثلًا: الموديل ده بطيء في المهمة دي">${esc(st.reason)}</textarea></label>
      <p class="sub">الخدمة بتتأكد إن الملف البديل يقدر ياخد نفس الدور؛ لو مينفعش هتقولك السبب.</p><div id="tmRepErr"></div>`;
  };
  dlg('استبدل عضو', body(), '<button class="tbtn" type="button" data-tm="dlg-close">إلغاء</button><button class="tbtn pri" type="button" data-tm="dlg-yes">استبدل</button>', {
    ctx,
    onAction: (a) => {
      if (a !== 'dlg-yes') return false;
      const st = D.state, err = (t) => { const x = document.getElementById('tmRepErr'); if (x) x.innerHTML = `<div class="tm-err" role="alert">${esc(t)}</div>`; };
      if (!st.profile_id) { err('اختار الملف البديل.'); return true; }
      if (!String(st.reason || '').trim()) { err('اكتب السبب.'); return true; }
      post(`${base}/replace`, { member_id: memberId, profile_id: st.profile_id, reason: st.reason }, ctx)
        .then(() => { closeDlg(); rtoast(ctx, 'العضو اتبدّل'); })
        .catch((e) => err(missing(e) ? SOON : `مينفعش: ${e.message}`));
      return true;
    } });
  try { const r = await get('/api/profiles', ctx); D.state.list = arr(r.profiles || r).map(normProfile).filter((p) => !p.archived); }
  catch (e) { D.state.list = []; D.state.listErr = missing(e) ? SOON : e.message; }
  if (D.el) dlgBody(body());
}

// ================================================================ events (one delegated set for the area and the dialog)
function bindRoot(r) {
  switch (r) {
    case 'pe': return T.pe && T.pe.d; case 'te': return T.te && T.te.d; case 'te_ui': return T.te; case 'ui': return T;
    case 'pg': return T.pg; case 'ar': return T.ar; case 'arv': return T.arView; case 'dlg': return D.state;
    default: return null;
  }
}
const TPL = { ref: () => ({ name: '', path: '' }), member: () => ({ id: uid('m'), profile_id: '', role: '', overrides: {} }),
  subteam: () => ({ id: uid('t'), name: '', lead: '', members: [], deliverables: [] }), rule: () => ({ from: '*', to: '*', types: [] }), arentry: () => ({ team_id: '', version: '' }) };
const SECTIONS = { pe: ['tmPeForm', () => peFormHtml()], profgrid: ['tmProfGrid', () => profGridHtml()], members: ['tmMembers', () => membersHtml()],
  adv: ['tmAdv', () => advHtml()], step: ['tmStepForm', () => stepFormHtml()], flowtab: ['tmTeamTab', () => teamSubHtml()], teamtab: ['tmTeamTab', () => teamSubHtml()] };
function redrawBody() { const b = document.getElementById('tmBody'); if (b) b.innerHTML = bodyHtml(); }
function redrawHier() { const h = document.getElementById('tmHier'); if (h && T.te && T.te.d) h.innerHTML = hierHtml(); }
function redrawShare() { const h = document.getElementById('tmShare'); if (h && T.te && T.te.d) h.innerHTML = shareHtml(); }
function rerender(name) {
  if (name === 'ar' || name === 'pg') return redrawBody();
  if (name === 'dlg') { if (D.render) D.render(); return; }
  const s = SECTIONS[name]; if (!s) return;
  const el = document.getElementById(s[0]); if (!el) return;
  if (T.te) T.te.ovrSet = new Set([...el.querySelectorAll('details.tm-ovr[open]')].map((x) => x.dataset.tmMid));   // keep open what was open
  el.innerHTML = s[1]();
  if (name === 'members' || name === 'adv') { redrawHier(); redrawShare(); }
  if (name === 'step') redrawFlow();
}
function teChanged() { const x = document.getElementById('tmDirty'); if (x) x.textContent = teDirty() && T.te.id ? 'فيه تغييرات مش محفوظة' : ''; }
function after(r, path, el, committed) {
  const re = committed || r === 'ui' ? el.dataset.tmRe : '';
  if (r === 'dlg') { if (committed && D.onChange) D.onChange(path); if (re === 'dlg') rerender('dlg'); return; }   // impcheck/runcheck: handled by onChange
  if (r === 'te') {
    teChanged();
    if (path.startsWith('data.workflow')) { redrawFlow(); if (re) rerender(re); return; }
    if (re) rerender(re); else redrawHier();
    if (committed && /profile_id|leader|reports_to/.test(path)) redrawShare();
    return;
  }
  if (r === 'ar' && committed && /^entries\.\d+\.team_id$/.test(path)) arenaVersions(getP(T.ar, path));
  if (re) rerender(re);
}
function onInput(ev) {
  const el = ev.target; if (!el || !el.dataset) return;
  const committed = ev.type === 'change';
  if (el.matches('input[type=file][data-tm-file]')) {
    if (!committed || !el.files || !el.files.length) return;
    const k = el.dataset.tmFile, fs = [...el.files]; el.value = '';
    if (k === 'run') runUpload(fs); else if (k === 'imp') importFile(fs[0]);
    return;
  }
  if (el.dataset.tmMulti) {
    if (!committed) return;
    const [r, path] = el.dataset.tmMulti.split('|'), obj = bindRoot(r); if (!obj) return;
    const val = el.dataset.tmNum ? Number(el.value) : el.value;
    let list;
    if (path.startsWith('reviews:')) {   // "who reviews whose work": one entry per reviewer
      const who = path.slice(8), d = obj.data; let e = d.reviews.find((x) => x.reviewer === who);
      if (!e) { e = { reviewer: who, of: [] }; d.reviews.push(e); }
      list = e.of = arr(e.of);
    } else { list = arr(getP(obj, path)); setP(obj, path, list); }
    const i = list.indexOf(val);
    if (el.checked && i < 0) list.push(val); else if (!el.checked && i >= 0) list.splice(i, 1);
    if (path.startsWith('reviews:')) obj.data.reviews = obj.data.reviews.filter((x) => arr(x.of).length);
    after(r, path.startsWith('reviews:') ? 'data.reviews' : path, el, true);
    return;
  }
  if (el.dataset.tmOptkey != null) {   // rename a decision option (a key of on), keeping its target and its place
    if (!committed) return;
    const s = T.te.d.data.workflow.steps[stepIdx(T.te.sel)], old = el.dataset.tmOptkey, nk = el.value.trim();
    if (!s || !nk || nk === old || RESERVED_ON.includes(nk) || nk in s.on) { el.value = old; return; }
    s.on = Object.fromEntries(Object.entries(s.on).map(([k, v]) => [k === old ? nk : k, v]));
    teChanged(); rerender('step'); return;
  }
  if (!el.dataset.tmBind) return;
  if ((el.tagName === 'SELECT' || el.type === 'checkbox' || el.type === 'radio') && !committed) return;
  if (el.tagName !== 'SELECT' && el.type !== 'checkbox' && committed && !['num', 'mins'].includes(el.dataset.tmType) && !el.dataset.tmRe) return;   // text already stored on input
  const [r, path] = el.dataset.tmBind.split('|'), obj = bindRoot(r); if (!obj) return;
  const t = el.dataset.tmType; let v = el.value;
  if (t === 'lines') v = lines(v); else if (t === 'num') v = v === '' ? null : Number(v); else if (t === 'mins') v = v === '' ? null : Math.round(Number(v) * 60); else if (t === 'bool') v = el.checked;
  else if ((t === 'opt' || path.includes('overrides.')) && v === '') v = undefined;
  setP(obj, path, v);
  after(r, path, el, committed || el.tagName === 'SELECT' || el.type === 'checkbox');
}
function onKey(ev) {
  const el = ev.target;
  if (el.dataset && el.dataset.tmChipin && ev.key === 'Enter') { ev.preventDefault(); chipAdd(el.dataset.tmChipin, el); return; }
  const g = el.closest && el.closest('#tmFlowWrap .tm-n');
  if (!g) return;
  const id = g.dataset.tmNode;
  if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); selectStep(id); return; }
  const dx = { ArrowLeft: -1, ArrowRight: 1 }[ev.key] || 0, dy = { ArrowUp: -1, ArrowDown: 1 }[ev.key] || 0;
  if (!dx && !dy) return;
  ev.preventDefault();
  const wf = T.te.d.data.workflow, pos = flowPos(wf), step = ev.shiftKey ? 40 : 10;
  wf.layout = { ...clone(pos), ...wf.layout };
  wf.layout[id] = { x: Math.max(0, pos[id].x + dx * step), y: Math.max(0, pos[id].y + dy * step) };
  teChanged(); redrawFlow();
  const n = document.querySelector(`#tmFlowWrap [data-tm-node="${CSS.escape(id)}"]`); if (n) n.focus();
}
function toSvg(svg, e) { const p = svg.createSVGPoint(); p.x = e.clientX; p.y = e.clientY; return p.matrixTransform(svg.getScreenCTM().inverse()); }
function onPointerDown(ev) {
  const g = ev.target.closest && ev.target.closest('#tmFlowWrap .tm-n');
  if (!g || ev.button > 0 || !T.te) return;
  const svg = g.ownerSVGElement, id = g.dataset.tmNode, wf = T.te.d.data.workflow, pos = flowPos(wf), start = pos[id];
  const p0 = toSvg(svg, ev), off = { x: p0.x - start.x, y: p0.y - start.y };
  let moved = false;
  try { g.setPointerCapture(ev.pointerId); } catch (_) { /* older engines */ }
  ev.preventDefault();
  const move = (e) => {
    const p = toSvg(svg, e), nx = Math.max(0, Math.round(p.x - off.x)), ny = Math.max(0, Math.round(p.y - off.y));
    if (!moved && Math.abs(nx - start.x) + Math.abs(ny - start.y) < 5) return;
    if (!moved) { wf.layout = { ...clone(pos), ...wf.layout }; g.classList.add('drag'); }   // freeze every position, so only this one moves
    moved = true;
    wf.layout[id] = { x: nx, y: ny };
    g.setAttribute('transform', `translate(${nx} ${ny})`);
    svg.querySelector('.tm-edges').innerHTML = edgesSvg(wf, flowPos(wf), (T.te.wf || {}).edges);
  };
  const up = () => {
    g.removeEventListener('pointermove', move); g.removeEventListener('pointerup', up); g.removeEventListener('pointercancel', up);
    if (moved) { teChanged(); redrawFlow(); selectStep(id); } else selectStep(id);
  };
  g.addEventListener('pointermove', move); g.addEventListener('pointerup', up); g.addEventListener('pointercancel', up);
}
function chipAdd(bind, input) {
  const [r, path] = bind.split('|'), obj = bindRoot(r); if (!obj) return;
  input = input || document.querySelector(`[data-tm-chipin="${esc(`${CSS.escape(bind)}`)}"]`);
  const v = input ? input.value.trim() : ''; if (!v) return;
  const list = arr(getP(obj, path)); if (!list.includes(v)) list.push(v); setP(obj, path, list);
  if (r === 'pe') { rerender('pe'); const n = document.querySelector(`[data-tm-chipin="${esc(`${CSS.escape(bind)}`)}"]`); if (n) n.focus(); }
}
function removeMember(i) {
  const d = T.te.d.data, m = d.members[i]; if (!m) return;
  d.members.splice(i, 1);
  if (d.leader === m.id) d.leader = d.members[0] ? d.members[0].id : '';
  delete d.reports_to[m.id]; Object.keys(d.reports_to).forEach((k) => { if (d.reports_to[k] === m.id) delete d.reports_to[k]; });
  d.reviews = d.reviews.filter((r) => r.reviewer !== m.id).map((r) => ({ ...r, of: arr(r.of).filter((x) => x !== m.id) })).filter((r) => r.of.length);
  d.subteams.forEach((s) => { s.members = s.members.filter((x) => x !== m.id); if (s.lead === m.id) s.lead = ''; });
  d.workflow.steps.forEach((s) => { if (s.assignee === m.id) s.assignee = m.role ? 'role:' + m.role : ''; });
}
function leaveEditor(kind, go) {
  const dirty = kind === 'te' ? teDirty() : T.pe && JSON.stringify(T.pe.d) !== T.pe.orig;
  if (dirty) confirmDlg('تسيب التعديلات؟', 'فيه تغييرات مش محفوظة هتضيع.', 'سيبها', go, true); else go();
}
async function onClick(ev, where) {
  const b = ev.target.closest('[data-tm]'); if (!b) return;
  const a = b.dataset.tm, ds = b.dataset;
  if (where === 'dlg') { if (a === 'dlg-close') { closeDlg(); return; } if (D.onAction && D.onAction(a, b)) return; }
  switch (a) {
    case 'tab': T.tab = ds.tmK; clearTimeout(T.timer); draw(); loadTab(); return;
    case 'seg': {
      const [r, path] = ds.tmPath.split('|'), obj = bindRoot(r); if (!obj) return;
      setP(obj, path, JSON.parse(ds.tmVal));
      b.parentElement.querySelectorAll('button').forEach((x) => { const on = x === b; x.classList.toggle('on', on); x.setAttribute('aria-pressed', String(on)); });
      after(r, path, b, true); return;
    }
    case 'chip-add': return chipAdd(ds.tmPath, b.parentElement.querySelector('input'));
    case 'chip-del': { const [r, path] = ds.tmPath.split('|'), obj = bindRoot(r); arr(getP(obj, path)).splice(Number(ds.tmI), 1); rerender(r === 'pe' ? 'pe' : ds.tmRe); return; }
    case 'list-add': case 'list-del': {
      const [r, path] = ds.tmPath.split('|'), obj = bindRoot(r); if (!obj) return;
      if (a === 'list-del' && r === 'te' && path === 'data.members') removeMember(Number(ds.tmI));
      else { const list = arr(getP(obj, path)); setP(obj, path, list); if (a === 'list-add') list.push(TPL[ds.tmTpl] ? TPL[ds.tmTpl]() : {}); else list.splice(Number(ds.tmI), 1); }
      if (r === 'te') teChanged();
      rerender(ds.tmRe); return;
    }
    // profiles
    case 'pe-new': return openProfileEditor(null);
    case 'pe-edit': return openProfileEditor(profileOf(ds.tmId));
    case 'pe-dup': return dupProfile(ds.tmId);
    case 'pe-arch': return archProfile(ds.tmId);
    case 'pe-save': return saveProfile();
    case 'pe-cancel': return leaveEditor('pe', () => { T.pe = null; draw(); });
    // teams
    case 'te-new': return newTeam();
    case 'te-open': return openTeam(ds.tmId);
    case 'te-back': return leaveEditor('te', () => { T.te = null; draw(); if (!T.teams) loadTab(); });
    case 'te-sub': T.te.sub = ds.tmK; rerender('teamtab'); T.root.querySelectorAll('.tm-subtabs button').forEach((x) => { const on = x.dataset.tmK === ds.tmK; x.classList.toggle('on', on); x.setAttribute('aria-selected', String(on)); }); return;
    case 'te-validate': b.disabled = true; await validateTeam(); return;
    case 'te-save': return saveTeam();
    case 'run-open': return openRun(ds.tmId || T.te.id);
    case 'imp-open': return importDlg();
    case 'tpl-open': return templatesDlg();
    case 'tpl-make': return makeFromTemplate(ds.tmId, b);
    case 'ovr-reset': { const m = T.te.d.data.members[Number(ds.tmI)]; if (m) { delete m.overrides[ds.tmK]; if (ds.tmK === 'model') delete m.overrides.effort; } T.te.ovrOpen = m && m.id; teChanged(); rerender('members'); return; }
    // workflow designer
    case 'step-add': return addStep();
    case 'step-del': { const s = T.te.d.data.workflow.steps.find((x) => x.id === ds.tmId); return confirmDlg('تمسح الخطوة؟', `هتتشال «${s ? s.name : ''}» وكل الأسهم اللي داخلة عليها أو خارجة منها.`, 'امسحها', () => delStep(ds.tmId), true); }
    case 'flow-tpl': return applyTemplate();
    case 'dec-opt-add': { const s = T.te.d.data.workflow.steps[stepIdx(T.te.sel)]; if (!s) return; let n = 1; while (`اختيار ${n}` in s.on) n += 1; s.on[`اختيار ${n}`] = ''; teChanged(); rerender('step'); return; }
    case 'dec-opt-del': { const s = T.te.d.data.workflow.steps[stepIdx(T.te.sel)]; if (s) { delete s.on[ds.tmK]; teChanged(); rerender('step'); } return; }
    case 'flow-arrange': return arrange();
    case 'flow-validate': return validateFlow();
    case 'wf-saveas': return saveAsWorkflow();
    case 'wf-use': return useSavedWorkflow();
    case 'wf-apply': return applyWorkflowDlg((T.wfs || []).find((w) => String(w.id) === ds.tmId));
    case 'wf-pick': return applyWorkflowDlg((T.wfs || []).find((w) => String(w.id) === ds.tmId), '__cur');
    // versions, export
    case 'ver-compare': return compareVersions();
    case 'ver-restore': return restoreVersion(ds.tmV);
    case 'exp-go': return exportTeam();
    case 'file-pick': { const i = (b.closest('.tm-dlg') || T.root).querySelector(`input[data-tm-file="${ds.tmK}"]`); if (i) i.click(); return; }
    case 'run-att-del': D.state.atts.splice(Number(ds.tmI), 1); document.getElementById('tmRunAtts').innerHTML = runAttsHtml(); return;
    // projects of several teams
    case 'pg-new': return newProgram();
    case 'pg-back': T.pg = null; T.pgView = null; clearTimeout(T.timer); draw(); if (!T.pgList) loadTab(); return;
    case 'pg-open': return openProgram(ds.tmId);
    case 'pg-refresh': return refreshProgram();
    case 'pg-team-add': T.pg.teams.push({ team_id: '', assignment: '', needs: [], required: [] }); return draw();
    case 'pg-team-del': { const i = Number(ds.tmI); T.pg.teams.splice(i, 1); T.pg.teams.forEach((t) => { t.needs = t.needs.filter((j) => j !== i).map((j) => (j > i ? j - 1 : j)); }); return draw(); }
    case 'pg-start': return startProgram();
    // arena
    case 'ar-new': return newArena();
    case 'ar-back': T.ar = null; T.arView = null; clearTimeout(T.timer); draw(); if (!T.arList) loadTab(); return;
    case 'ar-open': return openArena(ds.tmId);
    case 'ar-refresh': return refreshArena();
    case 'ar-start': return startArena();
    case 'ar-score': {
      const r = T.arView.rate[ds.tmK]; r.scores[ds.tmC] = Number(ds.tmN);
      b.parentElement.querySelectorAll('button').forEach((x) => { const on = x === b; x.classList.toggle('on', on); x.setAttribute('aria-checked', String(on)); });
      return;
    }
    case 'ar-rate': return rateEntry(ds.tmK);
    case 'ar-prefer': return preferEntry(ds.tmK);
    case 'open-sess': if (T.ctx && T.ctx.openSession) T.ctx.openSession(ds.tmId); return;
    default:
  }
}
// remember which collapsible parts are open, so a redraw keeps them open
document.addEventListener('toggle', (ev) => {
  const d = ev.target; if (!d || !d.dataset) return;
  if (d.dataset.tmOpen === 'pe' && T.pe) T.pe.advOpen = d.open;
  if (d.dataset.tmOpen === 'te' && T.te) T.te.advOpen = d.open;
  if (d.classList && d.classList.contains('tm-ovr') && T.te && d.isConnected) { if (d.open) T.te.ovrOpen = d.dataset.tmMid; else if (T.te.ovrOpen === d.dataset.tmMid) T.te.ovrOpen = null; }
}, true);
