"""Agent Studio remote control (Tarek, 10-Nov-2026: "use it [Hermes on Telegram] also in controlling all the agent
studio activities"). A command-line client for the running app's own HTTP API on this computer only (127.0.0.1).
Hermes runs it from Telegram through its terminal tool; it works from any shell too.

  python studio_ctl.py status                      is the app running, what is busy right now
  python studio_ctl.py list [-n 10] [--busy]       recent conversations
  python studio_ctl.py show ID [-n 6]              one conversation: status, members, last messages
  python studio_ctl.py ask "TEXT" [--to AGENT] [--sensitive] [--wait 600]
                                                   start a conversation and (by default) wait for the answer
  python studio_ctl.py reply ID "TEXT" [--to AGENT] [--wait 600]
                                                   send a message in a conversation and wait for the answer
  python studio_ctl.py wait ID [--wait 600]        wait until a conversation is idle, print the new answers
  python studio_ctl.py stop|pause|resume ID        control a running conversation
  python studio_ctl.py settings [KEY [VALUE]]      read the settings, or change one (VALUE is JSON or text)
  python studio_ctl.py health                      which agents are installed and ready

ID is a conversation id, a unique part of one, or "last" (most recently active). AGENT: claude, codex, agy,
hermes, kimi, deepseek, or all. --json prints the raw answer. Exit code 0 = done, 1 = error, 2 = still busy."""
import argparse, glob, json, os, re, sys, time, urllib.error, urllib.request

AGENTS = ("claude", "codex", "agy", "hermes", "kimi", "deepseek")
BUSY = ("running", "planning", "queued", "working")
READY_DIR = os.path.join(os.environ.get("TEMP", ""), "AgentStudio")


class Studio:
    def __init__(self, base=None):
        self.base = base or os.environ.get("STUDIO_URL") or self.find()
        if not self.base:
            raise SystemExit("Agent Studio is not running on this computer (open the app first).")
        page = urllib.request.urlopen(self.base + "/v3", timeout=10).read().decode("utf-8", "replace")
        m = re.search(r'name="studio-token" content="([^"]+)"', page)
        if not m:
            raise SystemExit("Agent Studio answered but gave no session token.")
        self.h = {"X-Studio-Token": m.group(1), "Origin": self.base, "Content-Type": "application/json"}

    @staticmethod
    def find():
        """The newest ready file whose port answers (the app picks a new port on every start)."""
        for f in sorted(glob.glob(os.path.join(READY_DIR, "ready-*.json")), key=os.path.getmtime, reverse=True):
            try:
                port = json.load(open(f, encoding="utf-8"))["port"]
                urllib.request.urlopen(f"http://127.0.0.1:{port}/v3", timeout=3).read(64)
                return f"http://127.0.0.1:{port}"
            except Exception:
                continue
        return None

    def call(self, method, path, body=None):
        req = urllib.request.Request(self.base + path, method=method, headers=self.h,
                                     data=json.dumps(body).encode("utf-8") if body is not None else None)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read().decode("utf-8") or "null")
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")
            try:
                detail = json.loads(detail).get("detail", detail)
            except Exception:
                pass
            raise SystemExit(f"Agent Studio refused ({e.code}): {detail}")

    def sessions(self):
        s = self.call("GET", "/api/sessions")
        return s if isinstance(s, list) else s.get("sessions", [])

    def resolve(self, ref):
        ss = sorted(self.sessions(), key=lambda s: float(s.get("updated") or 0), reverse=True)
        if not ss:
            raise SystemExit("No conversations yet.")
        if ref in ("last", "latest", "آخر"):
            return ss[0]["id"]
        hits = [s["id"] for s in ss if s["id"] == ref] or [s["id"] for s in ss if ref in s["id"]] or \
               [s["id"] for s in ss if ref.lower() in (s.get("title") or "").lower()]
        if len(hits) != 1:
            raise SystemExit(f"'{ref}' matches {len(hits)} conversations; use the id from 'list'.")
        return hits[0]

    def events(self, sid, after=0):
        e = self.call("GET", f"/api/sessions/{sid}/events?after={after}")
        return e if isinstance(e, list) else e.get("events", [])


def when(ts):
    try:
        return time.strftime("%d-%b %H:%M", time.localtime(float(ts)))
    except Exception:
        return "?"


def short(t, n):
    t = re.sub(r"```peer-result.*?```", "", t or "", flags=re.S).strip()
    return t if len(t) <= n else t[:n - 1].rstrip() + "…"


def is_busy(d):
    return d.get("status") in BUSY or bool((d.get("live") or {}).get("busy"))


def messages(evs, n, width=700):
    out = []
    for e in evs:
        body = e.get("body") or {}
        if e.get("type") == "user.message":
            out.append(f"[Tarek → {e.get('recipient') or 'all'}] {short(body.get('text'), width)}")
        elif e.get("type") == "agent.message":
            out.append(f"[{e.get('sender')}] {short(body.get('text'), width)}")
        elif e.get("type") in ("run.halted", "agent.unavailable"):
            out.append(f"[Studio] {short((e.get('meta') or {}).get('note') or e.get('type'), width)}")
    return out[-n:] if n else out


def wait_idle(st, sid, timeout):
    t0 = time.time()
    time.sleep(3)
    while time.time() - t0 < timeout:
        d = st.call("GET", f"/api/sessions/{sid}")
        if not is_busy(d):
            return d, True
        time.sleep(4)
    return st.call("GET", f"/api/sessions/{sid}"), False


def report_after(st, sid, d, done, after, as_json):
    new = messages(st.events(sid, after), 0, 3500)
    if as_json:
        print(json.dumps({"id": sid, "status": d.get("status"), "done": done, "messages": new}, ensure_ascii=False))
    else:
        print(f"{sid} · {d.get('status')}" + ("" if done else " · still working (check again with: wait " + sid + ")"))
        print("\n".join(new) if new else "(no answer yet)")
    return 0 if done else 2


def main(argv=None):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    ap = argparse.ArgumentParser(prog="studio_ctl", description="Agent Studio remote control (local app only)")
    ap.add_argument("--json", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    p = sub.add_parser("list"); p.add_argument("-n", type=int, default=10); p.add_argument("--busy", action="store_true")
    p = sub.add_parser("show"); p.add_argument("id"); p.add_argument("-n", type=int, default=6)
    p = sub.add_parser("ask"); p.add_argument("text"); p.add_argument("--to", choices=AGENTS + ("all",))
    p.add_argument("--sensitive", action="store_true"); p.add_argument("--wait", type=int, default=600)
    p.add_argument("--no-wait", action="store_true")
    p = sub.add_parser("reply"); p.add_argument("id"); p.add_argument("text"); p.add_argument("--to", choices=AGENTS + ("all",))
    p.add_argument("--wait", type=int, default=600); p.add_argument("--no-wait", action="store_true")
    p = sub.add_parser("wait"); p.add_argument("id"); p.add_argument("--wait", type=int, default=600)
    for c in ("stop", "pause", "resume"):
        sub.add_parser(c).add_argument("id")
    p = sub.add_parser("settings"); p.add_argument("key", nargs="?"); p.add_argument("value", nargs="?")
    sub.add_parser("health")
    a = ap.parse_args(argv)
    st = Studio()

    if a.cmd == "status":
        ss = st.sessions()
        busy = [s for s in ss if s.get("status") in BUSY]
        if a.json:
            print(json.dumps({"url": st.base, "conversations": len(ss), "busy": busy}, ensure_ascii=False)); return 0
        print(f"Agent Studio is running ({st.base}), {len(ss)} conversations, {len(busy)} working now.")
        for s in busy:
            d = st.call("GET", f"/api/sessions/{s['id']}")
            runs = [f"{t['agent']} {t['status']}" for t in d.get("tasks", []) if t.get("status") in ("running", "queued")]
            print(f"- {s['id']} · {short(s.get('title'), 70)} · {', '.join(runs) or 'working'}")
        return 0
    if a.cmd == "list":
        ss = sorted(st.sessions(), key=lambda s: float(s.get("updated") or 0), reverse=True)
        if a.busy:
            ss = [s for s in ss if s.get("status") in BUSY]
        ss = ss[:a.n]
        if a.json:
            print(json.dumps(ss, ensure_ascii=False)); return 0
        for s in ss:
            flag = " · sensitive" if s.get("sensitive") else ""
            print(f"{s['id']} · {when(s.get('updated'))} · {s.get('status')}{flag} · {short(s.get('title'), 70)}")
        return 0
    if a.cmd == "show":
        sid = st.resolve(a.id)
        d = st.call("GET", f"/api/sessions/{sid}")
        msgs = messages(st.events(sid), a.n)
        if a.json:
            print(json.dumps({"id": sid, "title": d.get("title"), "status": d.get("status"),
                              "members": (d.get("routing") or {}).get("members"), "messages": msgs}, ensure_ascii=False))
            return 0
        print(f"{sid} · {d.get('status')} · {short(d.get('title'), 90)}")
        print("Members: " + ", ".join((d.get("routing") or {}).get("members") or []))
        print("\n".join(msgs) if msgs else "(no messages yet)")
        return 0
    if a.cmd == "ask":
        body = {"request": a.text}
        if a.to and a.to != "all":
            body.update({"mode": "direct", "coordinator": a.to})
        if a.sensitive:
            body["sensitive"] = True
        sid = st.call("POST", "/api/sessions", body)["id"]
        if a.no_wait:
            print(json.dumps({"id": sid}) if a.json else f"Started {sid}"); return 0
        d, done = wait_idle(st, sid, a.wait)
        return report_after(st, sid, d, done, 0, a.json)
    if a.cmd == "reply":
        sid = st.resolve(a.id)
        after = int(st.call("GET", f"/api/sessions/{sid}").get("last_seq") or 0)
        st.call("POST", f"/api/sessions/{sid}/messages", {"text": a.text, "kind": "message", "target": a.to or "all"})
        if a.no_wait:
            print(f"Sent to {sid}"); return 0
        d, done = wait_idle(st, sid, a.wait)
        return report_after(st, sid, d, done, after, a.json)
    if a.cmd == "wait":
        sid = st.resolve(a.id)
        users = [e.get("seq", 0) for e in st.events(sid) if e.get("type") == "user.message"]
        after = users[-1] if users else 0
        d, done = wait_idle(st, sid, a.wait)
        return report_after(st, sid, d, done, after, a.json)
    if a.cmd in ("stop", "pause", "resume"):
        sid = st.resolve(a.id)
        st.call("POST", f"/api/sessions/{sid}/control", {"action": {"stop": "cancel"}.get(a.cmd, a.cmd)})
        print(f"{a.cmd}: done for {sid}"); return 0
    if a.cmd == "settings":
        cur = st.call("GET", "/api/settings")
        if not a.key:
            keep = ("deepseek_enabled", "modes", "agent_models", "roles", "max_parallel", "group_handoff_turns",
                    "max_calls_hard", "timeout_s", "web", "sensitive_check", "auto_join", "ui_lang")
            print(json.dumps(cur if a.json else {k: cur.get(k) for k in keep if k in cur}, ensure_ascii=False, indent=1))
            return 0
        if a.value is None:
            print(json.dumps(cur.get(a.key), ensure_ascii=False, indent=1)); return 0
        try:
            val = json.loads(a.value)
        except ValueError:
            val = a.value
        new = st.call("PUT", "/api/settings", {a.key: val})
        print(f"{a.key} = {json.dumps(new.get(a.key), ensure_ascii=False)}"); return 0
    if a.cmd == "health":
        h = st.call("GET", "/api/health")
        if a.json:
            print(json.dumps(h, ensure_ascii=False)); return 0
        for name, v in (h.get("agents") or {}).items():
            if isinstance(v, dict) and not name.startswith("_"):
                state = "installed" if v.get("cli_found") else "NOT installed"
                print(f"{v.get('label', name)}: {state}" + (f" · {v['version']}" if v.get("version") else ""))
        for name in ("deepseek", "kimi"):
            try:
                s = st.call("GET", f"/api/{name}")
                print(f"{name}: " + ", ".join(f"{k} {'yes' if v else 'no'}" for k, v in s.items()))
            except SystemExit:
                pass
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
