import sys
"""Conversations name and file themselves (11-Nov-2026).

Tarek: "هل فى طريقة لاعادة تسمية الجلسات بشكل تلقائى وفقا للسياق وكمان تصنيفها تلقائى حسب كل جلسة بالظبط بدون تدخل مني"
-> "نفذ - عايزه تلقائى بالكامل".

A background pass (like catalog.py) looks at recent conversations that have an answer and are not running, and asks the
fastest Claude model for one JSON line: a short title in the request's language and the project (folder) it belongs to,
reusing an existing project when one fits and naming a new one only when none does. The app applies both.

Rules:
  - a name Tarek typed himself, or a project he chose himself, is never changed (settings.autoname.manual_*);
  - the project is set once, when the conversation has none; later passes only refresh the title, and only after the
    conversation has grown by three or more of his messages;
  - sensitive, memory-only, arena and test conversations are never sent for naming;
  - a failure changes nothing and is retried later, at most three times per conversation;
  - Settings > Advanced "auto_organize" turns it off.
The marker lives in the conversation's settings and is written without touching "updated", so naming never reorders
the list.
"""
import json
import re
import threading
import time
import uuid

from .adapters import CallSpec
sys.stdout.reconfigure(encoding='utf-8')

WINDOW_S = 36 * 3600        # normal passes look at conversations active in the last day and a half
MAX_NEW_PROJECTS = 30       # past this many projects, only existing ones are used
_JSON = re.compile(r"\{[^{}]*\}", re.S)
state = {"backfill": False, "done": 0, "last": None}


def _text(b):
    return b if isinstance(b, str) else (b.get("text") or "" if isinstance(b, dict) else "")


def _clip(s, n):
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[:n] + "..."


def marker(s):
    return dict(((s.get("settings") or {}).get("autoname")) or {})


def due(s, evs, busy_ids, now=None, backfill=False):
    st = s.get("settings") or {}
    if s.get("retention") != "persist" or s.get("sensitive") or s.get("fixture") or st.get("arena"):
        return False
    if s["id"] in busy_ids or not any(e["type"] == "agent.message" and _text(e.get("body")) for e in evs):
        return False
    if not backfill and (now or time.time()) - (s.get("updated") or 0) > WINDOW_S:
        return False
    m = marker(s)
    if m.get("fails", 0) >= 3:
        return False
    users = sum(1 for e in evs if e["type"] == "user.message")
    if "at_user_msgs" not in m:
        return not (m.get("manual_title") and (m.get("manual_project") or s.get("project")))
    return not m.get("manual_title") and users - int(m.get("at_user_msgs") or 0) >= 3


def prompt(request, later, final, projects, allow_new=True):
    folders = ", ".join(json.dumps(p, ensure_ascii=False) for p in projects) or "(none yet)"
    new_rule = ("When none matches, give a NEW folder name: 1 to 3 words in English, Title Case, an area of work broad "
                "enough to hold future similar conversations (not this one task)." if allow_new
                else "You must use one of the existing folders, or \"\" when none matches.")
    # 11-Nov, first real run: with one folder ("Operations Design") the model filed a phone question and two chats
    # about the agents into it. "Whenever it reasonably fits" was too loose: the match must be the subject.
    return ("You label one conversation for its owner's list. Do not use tools. Reply with ONE JSON object and nothing "
            'else: {"title": "...", "project": "..."}\n'
            "title: 4 to 8 words in the same language as the request, saying what the work is about (the subject and what "
            "is being produced). No file paths, no agent names, no quotes, no @mentions, no em-dash, no final period.\n"
            f"project: the folder this conversation belongs to, decided by its SUBJECT only. Existing folders: {folders}. "
            "Choose an existing folder, spelled exactly, ONLY when this conversation is about the same subject area as "
            "that folder's name. Being in the same app, with the same agents or for the same owner is NOT a reason, and "
            "a wrong folder is worse than a new one. "
            f"{new_rule} Examples of subject areas: organisation structures -> \"Org Design\"; a phone, watch, TV or home "
            "server -> \"Home Tech\"; questions to or about the AI agents themselves, or building this app -> "
            "\"Agent Studio\"; greetings and quick tests -> \"Quick Chats\".\n\n"
            f"REQUEST:\n{_clip(request, 1500)}\n\n"
            + (f"LATER FROM THE OWNER:\n{_clip(' / '.join(later), 600)}\n\n" if later else "")
            + f"RESULT (excerpt):\n{_clip(final, 900)}\n")


def parse(text, projects, allow_new=True):
    """-> (title, project) or None. The project is an existing one (case-insensitive match keeps its spelling), a new
    short name when allowed, or "" when the reply gave none."""
    for m in reversed(_JSON.findall(str(text or ""))):
        try:
            d = json.loads(m)
        except ValueError:
            continue
        if not isinstance(d, dict):
            continue
        title = " ".join(str(d.get("title") or "").replace("—", "-").split()).strip(" .\"'")[:90]
        if len(title) < 3 or re.search(r"[A-Za-z]:\\|/Users/|^@", title):
            continue
        proj = " ".join(str(d.get("project") or "").replace("—", "-").split()).strip(" .\"'")[:40]
        known = {p.lower(): p for p in projects}
        if proj.lower() in known:
            proj = known[proj.lower()]
        elif not allow_new or len(proj.split()) > 4 or proj == "*":
            proj = ""
        return title, proj
    return None


def _save_marker(store, sid, **kw):
    """Merge into settings.autoname without touching 'updated' (naming must not reorder the list)."""
    with store.lock:
        r = store.meta.execute("SELECT settings FROM sessions WHERE id=?", (sid,)).fetchone()
        st = json.loads(r[0] or "{}") if r else {}
        m = dict(st.get("autoname") or {})
        m.update(kw)
        st["autoname"] = m
        store.meta.execute("UPDATE sessions SET settings=? WHERE id=?", (json.dumps(st), sid))
        store.meta.commit()


def mark_manual(store, sid, title=False, project=False):
    kw = {}
    if title:
        kw["manual_title"] = True
    if project:
        kw["manual_project"] = True
    if kw:
        _save_marker(store, sid, **kw)


def name_one(store, adapter, s, evs, projects, add_project):
    """One conversation: ask, parse, apply. Returns the applied (title, project) or None."""
    sid = s["id"]
    you = [_text(e.get("body")) for e in evs if e["type"] == "user.message" and _text(e.get("body"))]
    agents = [_text(e.get("body")) for e in evs if e["type"] == "agent.message" and _text(e.get("body"))]
    request = ((store.brief(sid) or {}).get("request") or (you[0] if you else "")).split("\n\n### Earlier in this conversation")[0]
    final = ""
    ft = (s.get("outcome") or {}).get("final_task")
    if ft:
        final = ((store.task_io(sid, ft) or {}).get("result") or {}).get("text") or ""
    final = final or (agents[-1] if agents else "")
    allow_new = len(projects) < MAX_NEW_PROJECTS
    spec = CallSpec(agent="claude", brief={"objective": prompt(request, you[1:][-3:], final, projects, allow_new)},
                    task_id=f"autoname-{uuid.uuid4().hex[:8]}", caller="studio-autoname", timeout_s=150,
                    model="haiku", no_native_history=True, title="Agent Studio · naming")
    env = adapter.start(spec, lambda e: None).wait()
    m = marker(store.session(sid) or s)
    got = parse(env.get("result_text"), projects, allow_new) if env.get("transport") == "ok" else None
    if not got:
        _save_marker(store, sid, fails=int(m.get("fails") or 0) + 1)
        return None
    title, proj = got
    cur = store.session(sid) or s
    m = marker(cur)
    new_title = None if m.get("manual_title") else title
    new_proj = None
    if proj and not (cur.get("project") or "").strip() and not m.get("manual_project"):
        if proj not in projects:
            add_project(proj)
        new_proj = proj
    store.set_session_meta(sid, title=new_title, project=new_proj)
    _save_marker(store, sid, at_user_msgs=len(you), at=time.time(), fails=0,
                 title=new_title or "", project=new_proj or "", was=_clip(cur.get("title"), 120))
    return new_title, new_proj


def run_once(store, adapter, get_settings, add_project, busy_ids):
    """Name at most one conversation. Returns its id, or None when nothing is due."""
    st = get_settings()
    if st.get("auto_organize") is False:
        return None
    back = state["backfill"]
    for s in store.sessions(None, "all", limit=400 if back else 60):
        evs = store.events(s["id"])
        if not due(s, evs, busy_ids, backfill=back):
            continue
        projects = [p.get("name") for p in (st.get("projects") or []) if p.get("name")]
        got = name_one(store, adapter, s, evs, projects, add_project)
        state["last"] = {"id": s["id"], "applied": bool(got), "at": time.time()}
        if got:
            state["done"] += 1
        return s["id"]
    state["backfill"] = False
    return None


def start(store, adapter, get_settings, add_project, busy_ids, idle_s=45, busy_s=4):
    def loop():
        time.sleep(20)
        while True:
            did = None
            try:
                did = run_once(store, adapter, get_settings, add_project, set(busy_ids()))
            except Exception as ex:
                try:
                    store.diag("autoname failed", error=f"{type(ex).__name__}: {ex}")
                except Exception:
                    pass
            time.sleep(busy_s if did else idle_s)
    th = threading.Thread(target=loop, name="studio-autoname", daemon=True)
    th.start()
    return th
