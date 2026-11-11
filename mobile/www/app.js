/* Agent Studio on Tarek's phone (10-Nov-2026). Talks to the laptop's phone link (tools/studio_link.py) through two free
   MQTT relays at once; every message is AES-256-GCM encrypted with the key built into this app (link.js), so the relays
   see only ciphertext on a random topic. No fingerprint or PIN (Tarek: "محدش بيمسك الموبايل غيري"). */
'use strict';
const L = window.LINK || {};
const AG = { claude: 'Claude', codex: 'Codex', agy: 'agy', hermes: 'Hermes', kimi: 'Kimi', deepseek: 'DeepSeek', you: 'إنت', router: 'Studio' };
const TARGETS = ['all', 'claude', 'codex', 'agy', 'hermes', 'kimi', 'deepseek'];
const STATUS = { running: ['شغالة', 'busy pulse'], planning: ['بتتخطط', 'busy pulse'], queued: ['مستنية', 'busy pulse'],
  completed: ['خلصت', 'done'], completed_unverified: ['خلصت', 'done'], verified: ['خلصت واتأكدت', 'done'],
  failed: ['وقعت', 'bad'], cancelled: ['اتوقفت', ''], interrupted: ['اتقطعت', ''], paused: ['متوقفة مؤقتًا', ''], partial: ['ناقصة', 'bad'] };
const $ = (s, r = document) => r.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const S = { state: null, stateAt: 0, view: 'home', sid: null, convo: null, target: 'all', newTarget: 'all', sensitive: false,
  pending: new Map(), seenEv: new Set(), clients: [], settings: null, health: null, q: '', draft: '' };

/* ---------------------------------------------------------------- crypto */
let KEY = null;
const b64dec = s => Uint8Array.from(atob(s), c => c.charCodeAt(0));
function b64enc(u) { let s = ''; for (let i = 0; i < u.length; i += 8192) s += String.fromCharCode(...u.subarray(i, i + 8192)); return btoa(s); }
async function key() { return KEY || (KEY = await crypto.subtle.importKey('raw', b64dec(L.key), 'AES-GCM', false, ['encrypt', 'decrypt'])); }
async function seal(ch, obj) {
  const n = crypto.getRandomValues(new Uint8Array(12));
  const ct = new Uint8Array(await crypto.subtle.encrypt({ name: 'AES-GCM', iv: n, additionalData: new TextEncoder().encode(L.topic + '/' + ch) },
    await key(), new TextEncoder().encode(JSON.stringify(obj))));
  const out = new Uint8Array(12 + ct.length); out.set(n); out.set(ct, 12);
  return b64enc(out);
}
async function unseal(ch, payload) {
  const raw = b64dec(new TextDecoder().decode(payload));
  const pt = await crypto.subtle.decrypt({ name: 'AES-GCM', iv: raw.slice(0, 12), additionalData: new TextEncoder().encode(L.topic + '/' + ch) },
    await key(), raw.slice(12));
  return JSON.parse(new TextDecoder().decode(pt));
}

/* ---------------------------------------------------------------- relays */
function connect() {
  if (!L.topic || !L.key) { $('#sub').textContent = 'التطبيق ده مش مربوط بلاب (مفيش مفتاح)'; return; }
  for (const url of L.brokers || []) {
    const c = mqtt.connect(url, { clientId: 'as-phone-' + Math.random().toString(16).slice(2, 10), reconnectPeriod: 3000,
      connectTimeout: 12000, keepalive: 40, clean: true, protocolVersion: 4 });
    c.on('connect', () => { c.subscribe([L.topic + '/s', L.topic + '/e', L.topic + '/r', L.topic + '/n'], { qos: 1 }); paintTop(); });
    c.on('close', paintTop);
    c.on('message', (topic, payload) => onMsg(topic.slice(L.topic.length + 1), payload));
    S.clients.push(c);
  }
}
async function onMsg(ch, payload) {
  let m; try { m = await unseal(ch, payload); } catch { return; }
  if (ch === 'n') {   // 11-Nov: the app is open and saw this alert, so the background check will not notify for it
    try { if (window.ASNative && m.n && document.visibilityState === 'visible') window.ASNative.seen(String(m.n)); } catch (_) {}   // only when he is really looking at the app
    return;
  }
  if (ch === 's') {
    if (S.state && m.t && S.state.t && m.t < S.state.t) return;
    S.state = m; S.stateAt = Date.now(); paintTop();
    if (['home', 'list'].includes(S.view) && !(S.view === 'list' && document.activeElement && document.activeElement.id === 'q')) render();
  } else if (ch === 'r') {
    const p = S.pending.get(m.id); if (!p) return;
    S.pending.delete(m.id); clearTimeout(p.timer); m.ok ? p.ok(m.data) : p.no(new Error(m.error || 'حصلت مشكلة'));
  } else if (ch === 'e' && S.convo && m.sid === S.convo.sid) {
    const fresh = (m.items || []).filter(it => !S.seenEv.has(it.seq));
    fresh.forEach(it => S.seenEv.add(it.seq));
    S.convo.items.push(...fresh); S.convo.status = m.status; S.convo.busy = m.busy; S.convo.live = m.live || [];
    if (S.view === 'convo') paintConvo(false);
  }
}
function cmd(op, args = {}, wait = 30000) {
  const id = Array.from(crypto.getRandomValues(new Uint32Array(2))).join('-');
  return new Promise(async (ok, no) => {
    const live = S.clients.filter(c => c.connected);
    if (!live.length) return no(new Error('الموبايل مش متصل بالنت دلوقتي'));
    const timer = setTimeout(() => { S.pending.delete(id); no(new Error('اللاب مردّش (مقفول أو النت فاصل)')); }, wait);
    S.pending.set(id, { ok, no, timer });
    const p = await seal('c', { k: 'cmd', id, t: Date.now(), op, args });
    live.forEach(c => c.publish(L.topic + '/c', p, { qos: 1 }));
  });
}

/* ---------------------------------------------------------------- top bar */
function ago(ms) {
  const s = Math.round((Date.now() - ms) / 1000);
  if (s < 60) return 'دلوقتي'; if (s < 3600) return `من ${Math.round(s / 60)} دقيقة`;
  return 'آخر مرة ' + new Date(ms).toLocaleTimeString('ar-EG', { hour: 'numeric', minute: '2-digit', hour12: true, timeZone: 'Africa/Cairo' });
}
function laptopOn() { return !!(S.state && S.state.online && Date.now() - (S.state.t || 0) < 120000); }
function paintTop() {
  const dot = $('#dot'), sub = $('#sub');
  if (!S.clients.some(c => c.connected)) { dot.className = 'dot off'; sub.textContent = 'مفيش اتصال بالنت'; return; }
  if (laptopOn()) { dot.className = 'dot on'; const b = S.state.busy.length; sub.textContent = 'اللاب متصل · ' + (b ? `${b} شغالين دلوقتي` : 'مفيش حاجة شغالة'); }
  else if (S.state) { dot.className = 'dot off'; sub.textContent = 'اللاب مش متصل · ' + ago(S.state.t || S.stateAt); }
  else { dot.className = 'dot'; sub.textContent = 'مستني اللاب…'; }
}
setInterval(paintTop, 10000);

/* ---------------------------------------------------------------- helpers */
function pill(st) { const [t, c] = STATUS[st] || [st || '', '']; return `<span class="pill ${c}">${esc(t)}</span>`; }
function when(ts) {
  const d = new Date(Number(ts) * 1000); if (isNaN(d)) return '';
  return new Date().toDateString() === d.toDateString() ? d.toLocaleTimeString('ar-EG', { hour: 'numeric', minute: '2-digit', hour12: true, timeZone: 'Africa/Cairo' })
    : d.toLocaleDateString('ar-EG', { day: 'numeric', month: 'short' });
}
function agentTag(a) { return `<span class="agent" style="--c:var(--${esc(a)})">${esc(AG[a] || a)}</span>`; }
function toast(t) { const el = $('#toast'); el.textContent = t; el.classList.add('show'); clearTimeout(toast.t); toast.t = setTimeout(() => el.classList.remove('show'), 3200); }
function rich(t) { return esc(t).replace(/`([^`\n]+)`/g, '<code>$1</code>').replace(/\*\*([^*\n]+)\*\*/g, '<b>$1</b>'); }
function convoCard(s) {
  return `<button class="card tap" data-open="${esc(s.id)}"><div class="row"><div class="grow title">${esc(s.title || 'محادثة')}</div>${pill(s.status)}</div>
    <div class="muted">${when(s.updated)}${s.sensitive ? ' · حساسة' : ''}</div></button>`;
}

/* ---------------------------------------------------------------- views */
function go(v, sid) {
  S.view = v; if (sid !== undefined) S.sid = sid;
  document.body.classList.toggle('convo', v === 'convo');
  $('#back').hidden = v !== 'convo';
  document.querySelectorAll('.tabs button').forEach(b => b.classList.toggle('on', b.dataset.go === v));
  if (v === 'convo') openConvo(S.sid); else render();
  if (v === 'settings') loadSettings();
}
window.__androidBack = () => { if (S.view === 'convo') { go('list'); return true; } if (S.view !== 'home') { go('home'); return true; } return false; };

function render() {
  const el = $('#view'), st = S.state;
  if (S.view === 'home') {
    if (!st) { el.innerHTML = `<div class="empty">مستني أول تحديث من اللاب…<br><span class="muted">لازم Agent Studio يكون مفتوح على اللاب</span></div>`; return; }
    const busy = (st.list || []).filter(s => (st.busy || []).includes(s.id));
    el.innerHTML = `<div class="big"><div class="stat"><b>${(st.busy || []).length}</b><span>شغالين دلوقتي</span></div>
      <div class="stat"><b>${st.count || 0}</b><span>كل المحادثات</span></div></div>
      <h2>شغالين دلوقتي</h2>${busy.length ? busy.map(convoCard).join('') : '<div class="card muted">مفيش ولا محادثة شغالة.</div>'}
      <h2>آخر المحادثات</h2>${(st.list || []).filter(s => !(st.busy || []).includes(s.id)).slice(0, 6).map(convoCard).join('')}`;
  } else if (S.view === 'list') {
    const q = S.q.trim().toLowerCase(), list = ((st && st.list) || []).filter(s => !q || (s.title || '').toLowerCase().includes(q));
    el.innerHTML = `<input class="search" id="q" placeholder="دوّر في المحادثات" value="${esc(S.q)}"><div id="ql">` +
      (list.length ? list.map(convoCard).join('') : '<div class="empty">مفيش محادثات</div>') + '</div>';
    $('#q').oninput = e => { S.q = e.target.value; const q3 = S.q.trim().toLowerCase();
      $('#ql').innerHTML = ((st && st.list) || []).filter(s => !q3 || (s.title || '').toLowerCase().includes(q3)).map(convoCard).join('') || '<div class="empty">مفيش محادثات</div>';
      bindOpen(); };
  } else if (S.view === 'new') {
    el.innerHTML = `<h2>محادثة جديدة</h2>
      <div class="card"><textarea id="ntext" rows="6" placeholder="اكتب طلبك للفريق…">${esc(S.newDraft || '')}</textarea>
      <h2>توجّه لمين؟</h2><div class="chips">${TARGETS.map(t => `<button class="chip ${t === S.newTarget ? 'on' : ''}" data-nt="${t}">${t === 'all' ? 'الفريق كله' : AG[t]}</button>`).join('')}</div>
      <label class="switch" style="margin:10px 0 14px"><span>محادثة حساسة<br><span class="muted">لو فيها بيانات سرية</span></span><input type="checkbox" id="nsens" ${S.sensitive ? 'checked' : ''}></label>
      <button class="btn" id="nsend" style="width:100%">ابدأ</button></div>`;
    $('#ntext').oninput = e => { S.newDraft = e.target.value; };
    el.querySelectorAll('[data-nt]').forEach(b => b.onclick = () => { S.newTarget = b.dataset.nt; render(); });
    $('#nsens').onchange = e => { S.sensitive = e.target.checked; };
    $('#nsend').onclick = async () => {
      const text = $('#ntext').value.trim(); if (!text) return toast('اكتب الطلب الأول');
      $('#nsend').disabled = true;
      try { const r = await cmd('ask', { text, to: S.newTarget, sensitive: S.sensitive }); S.newDraft = ''; toast('اتبعتت للفريق'); go('convo', r.sid); }
      catch (e) { toast(e.message); $('#nsend').disabled = false; }
    };
  } else if (S.view === 'settings') {
    const h = S.health, s = S.settings;
    el.innerHTML = `<h2>الوكلاء</h2>${h ? Object.entries(h).map(([k, v]) => `<div class="card row"><div class="grow">${agentTag(k)}<div class="muted ltr" style="text-align:start">${esc(v.version || '')}</div></div>
        ${v.ready === false ? '<span class="pill bad">مش جاهز</span>' : v.installed === false ? '<span class="pill bad">مش متثبت</span>' : '<span class="pill done">جاهز</span>'}</div>`).join('') : '<div class="card muted">بيحمّل…</div>'}
      <h2>الإعدادات</h2>${s ? `<div class="card"><label class="switch"><span>DeepSeek شغال<br><span class="muted">بيدخل المحادثات مع الباقيين</span></span><input type="checkbox" id="ds" ${s.deepseek_enabled ? 'checked' : ''}></label></div>
      <div class="card row"><div class="grow">عدد الوكلاء اللي يشتغلوا في نفس اللحظة</div>
        <button class="btn soft" data-mp="-1">−</button><b style="min-width:28px;text-align:center">${esc(s.max_parallel)}</b><button class="btn soft" data-mp="1">+</button></div>` : '<div class="card muted">بيحمّل…</div>'}
      <h2>الربط</h2><div class="card muted">مربوط باللاب برابط مشفر من الطرفين؛ السيرفرات اللي في النص مبتشوفش غير كلام مشفر.<br>
        <span class="ltr">#${esc((L.topic || '').slice(-6))}</span> · ${S.clients.filter(c => c.connected).length}/${S.clients.length} سيرفر متصل</div>`;
    const ds = $('#ds'); if (ds) ds.onchange = () => setSetting('deepseek_enabled', ds.checked);
    el.querySelectorAll('[data-mp]').forEach(b => b.onclick = () => setSetting('max_parallel', Math.max(1, Math.min(8, Number(s.max_parallel || 4) + Number(b.dataset.mp)))));
  }
  bindOpen();
}
function bindOpen() { $('#view').querySelectorAll('[data-open]').forEach(b => b.onclick = () => go('convo', b.dataset.open)); }
async function loadSettings() {
  try { const [s, h] = await Promise.all([cmd('settings_get'), cmd('health')]); S.settings = s; S.health = h; if (S.view === 'settings') render(); }
  catch (e) { toast(e.message); }
}
async function setSetting(k, v) {
  try { S.settings = { ...S.settings, ...(await cmd('settings_set', { key: k, value: v })) }; toast('اتحفظ'); }
  catch (e) { toast(e.message); }
  render();
}

/* ---------------------------------------------------------------- one conversation */
let watchTimer = null;
async function openConvo(sid) {
  S.convo = null; S.seenEv = new Set();
  $('#view').innerHTML = '<div class="empty">بيفتح المحادثة…</div>';
  try {
    const d = await cmd('show', { sid, n: 120 });
    if (S.view !== 'convo' || S.sid !== sid) return;
    d.items.forEach(it => S.seenEv.add(it.seq)); S.convo = d; paintConvo(true);
  } catch (e) { $('#view').innerHTML = `<div class="empty">${esc(e.message)}</div>`; }
  clearInterval(watchTimer);
  watchTimer = setInterval(() => { if (S.view === 'convo' && S.sid) cmd('watch', { sid: S.sid }).catch(() => {}); else clearInterval(watchTimer); }, 60000);
}
function itemHtml(it) {
  if (it.type === 'user.message') return `<div class="msg me"><div class="row"><span class="agent" style="--c:var(--you)">إنت</span>${it.to && it.to !== 'all' && AG[it.to] ? `<span class="muted">← ${esc(AG[it.to])}</span>` : ''}<span class="grow"></span><span class="when">${when(it.ts)}</span></div><div class="body">${rich(it.text)}</div></div>`;
  if (it.type === 'agent.message') {
    const long = (it.text || '').length > 900;
    return `<div class="msg" style="--c:var(--${esc(it.sender)})"><div class="row">${agentTag(it.sender)}${it.to && it.to !== 'you' && AG[it.to] ? `<span class="muted">← ${esc(AG[it.to])}</span>` : ''}<span class="grow"></span><span class="when">${when(it.ts)}</span></div>
      <div class="body">${rich(long ? it.text.slice(0, 900) + '…' : it.text)}</div>${long ? `<button class="more" data-full="${esc(it.seq)}">اقرا الباقي</button>` : ''}</div>`;
  }
  if (it.type === 'tool.started' || it.type === 'final.result') return '';   // the status pill already says it
  const label = { 'run.halted': 'وقفت', 'agent.unavailable': 'مش متاح', 'task.failed': 'مشكلة', 'task.timeout': 'خلص الوقت', 'final.result': 'النتيجة', 'decision.needed': 'محتاج قرارك' }[it.type] || it.type;
  return `<div class="msg note">${esc(label)}${it.sender && AG[it.sender] ? ' · ' + esc(AG[it.sender]) : ''}: ${esc(it.text || '')}</div>`;
}
function paintConvo(scroll) {
  const d = S.convo; if (!d) return;
  const el = $('#view');
  const nearBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 200;
  const focused = document.activeElement && document.activeElement.id === 'rtext';
  const tool = d.items.filter(i => i.type === 'tool.started').slice(-1)[0];
  const live = (d.live || []).map(l => `${AG[l.agent] || l.agent} ${l.status === 'queued' ? 'مستني دوره' : 'شغال'}`).join(' · ');
  el.innerHTML = `<div class="card"><div class="title">${esc(d.title || 'محادثة')}</div><div class="row" style="margin-top:6px">${pill(d.status)}${d.sensitive ? '<span class="pill">حساسة</span>' : ''}</div>
      <div class="actions">${d.busy ? '<button class="btn bad" data-c="stop">وقّف</button><button class="btn soft" data-c="pause">إيقاف مؤقت</button>' : ''}${d.status === 'paused' ? '<button class="btn soft" data-c="resume">كمّل</button>' : ''}</div></div>
    <div class="msgs">${d.items.map(itemHtml).join('') || '<div class="empty">مفيش رسايل لسه</div>'}</div>
    ${d.busy ? `<div class="live"><span class="pill busy pulse">شغالين</span> ${esc(live)}${tool && tool.text ? `<div class="muted">آخر خطوة: ${esc(tool.text)}</div>` : ''}</div>` : ''}
    <div class="composer"><div class="chips">${TARGETS.map(t => `<button class="chip ${t === S.target ? 'on' : ''}" data-t="${t}">${t === 'all' ? 'الكل' : AG[t]}</button>`).join('')}</div>
      <div class="send"><textarea id="rtext" rows="1" placeholder="اكتب رسالة…">${esc(S.draft)}</textarea><button class="btn" id="rsend">ابعت</button></div></div>`;
  el.querySelectorAll('[data-t]').forEach(b => b.onclick = () => { S.target = b.dataset.t; paintConvo(false); });
  el.querySelectorAll('[data-full]').forEach(b => b.onclick = () => { const it = d.items.find(x => String(x.seq) === b.dataset.full); b.previousElementSibling.innerHTML = rich(it.text); b.remove(); });
  el.querySelectorAll('[data-c]').forEach(b => b.onclick = async () => { b.disabled = true; try { await cmd(b.dataset.c, { sid: d.sid }); toast('تمام'); } catch (e) { toast(e.message); } b.disabled = false; });
  const ta = $('#rtext');
  const grow = () => { ta.style.height = 'auto'; ta.style.height = Math.min(ta.scrollHeight, innerHeight * 0.4) + 'px'; };
  ta.oninput = () => { S.draft = ta.value; grow(); }; grow();
  if (focused) { ta.focus(); ta.setSelectionRange(ta.value.length, ta.value.length); }
  $('#rsend').onclick = async () => {
    const text = ta.value.trim(); if (!text) return;
    $('#rsend').disabled = true;
    try { await cmd('reply', { sid: d.sid, text, to: S.target }); S.draft = ''; ta.value = ''; grow(); toast('اتبعتت'); }
    catch (e) { toast(e.message); }
    $('#rsend').disabled = false;
  };
  if (scroll || nearBottom) el.scrollTop = el.scrollHeight;
}

/* ---------------------------------------------------------------- start */
document.querySelectorAll('.tabs button').forEach(b => b.onclick = () => go(b.dataset.go));
$('#back').onclick = () => go('list');
document.addEventListener('visibilitychange', () => { if (!document.hidden && S.view === 'convo' && S.sid) openConvo(S.sid); });
connect(); render(); paintTop();
