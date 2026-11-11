"""Agent Studio phone link (Tarek, 10-Nov-2026: build the phone app, "الموبايل يبعت واللاب يبعت كله شغال عادي", no
fingerprint or PIN). The laptop side: a small process the app starts with itself (run_studio.py) that

  * publishes the app's live state (conversations, who is busy, agent health) and the live events of the
    conversations the phone is watching, and
  * runs the phone's commands (ask, reply, stop, pause, resume, settings, ...) through the app's own local API.

Transport: MQTT over TLS on two free public brokers at once (EMQX and HiveMQ), so either one can be down. The
brokers only ever see AES-256-GCM ciphertext on random topic names: the key and topic live in Tarek's DPAPI file
(secrets/phone_link.dpapi) and inside his phone app. Commands older than 2 minutes or seen before are refused.
Nothing listens on the laptop; every connection goes out.

  python studio_link.py --pair            create the link secret once (prints only the topic fingerprint)
  python studio_link.py --url URL         run the link for the app at URL (run_studio.py does this)
"""
import argparse, base64, ctypes, ctypes.wintypes, json, os, secrets, sys, threading, time, urllib.request
from collections import OrderedDict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import studio_ctl as ctl  # noqa: E402

SECRET = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "AgentStudio" / "secrets" / "phone_link.dpapi"
BROKERS = [("broker.emqx.io", 8883), ("broker.hivemq.com", 8883)]   # the phone uses the same two over WebSocket
STATE_EVERY, BEAT_EVERY, POLL = 3.0, 30.0, 2.0
NEEDS_TAREK = ("awaiting_confirmation", "blocked")     # 11-Nov: statuses that alert the phone
WATCH_TTL = 600                     # a conversation stays watched 10 min after the phone last asked
MAX_TEXT = 4000                     # per message sent to the phone
SHOW_KEEP = ("user.message", "agent.message", "run.halted", "agent.unavailable", "tool.started", "task.failed",
             "task.timeout", "final.result", "decision.needed")


# ------------------------------------------------------------------ secret (DPAPI, current Windows user)
class _Blob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi(data: bytes, protect: bool) -> bytes:
    src = _Blob(len(data), ctypes.cast(ctypes.create_string_buffer(data, len(data)), ctypes.POINTER(ctypes.c_char)))
    out = _Blob()
    fn = ctypes.windll.crypt32.CryptProtectData if protect else ctypes.windll.crypt32.CryptUnprotectData
    if not fn(ctypes.byref(src), None, None, None, None, 0, ctypes.byref(out)):
        raise OSError("DPAPI failed")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)


def load_secret():
    """{"topic": "as/<32 hex>", "key": "<base64 32 bytes>"} or None."""
    if not SECRET.is_file():
        return None
    return json.loads(_dpapi(SECRET.read_bytes(), False).decode("utf-8"))


def pair(force=False):
    if SECRET.is_file() and not force:
        return load_secret()
    s = {"topic": "as/" + secrets.token_hex(16), "key": base64.b64encode(secrets.token_bytes(32)).decode()}
    SECRET.parent.mkdir(parents=True, exist_ok=True)
    SECRET.write_bytes(_dpapi(json.dumps(s).encode("utf-8"), True))
    return s


# ------------------------------------------------------------------ envelope: base64(nonce 12 | AES-GCM ciphertext)
class Box:
    def __init__(self, s):
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        self.aes, self.topic = AESGCM(base64.b64decode(s["key"])), s["topic"]

    def seal(self, channel, obj):
        n = secrets.token_bytes(12)
        ad = (self.topic + "/" + channel).encode()
        return base64.b64encode(n + self.aes.encrypt(n, json.dumps(obj, ensure_ascii=False).encode("utf-8"), ad))

    def open(self, channel, payload):
        raw = base64.b64decode(payload)
        ad = (self.topic + "/" + channel).encode()
        return json.loads(self.aes.decrypt(raw[:12], raw[12:], ad).decode("utf-8"))


# ------------------------------------------------------------------ what the phone sees
def clip(t, n=MAX_TEXT):
    return ctl.short(t or "", n)


def slim_event(e):
    """One app event as the phone shows it (None = not shown)."""
    ty, body, meta = e.get("type"), e.get("body") or {}, e.get("meta") or {}
    if ty not in SHOW_KEEP:
        return None
    d = {"seq": e.get("seq"), "type": ty, "ts": e.get("ts"), "sender": e.get("sender"), "to": e.get("recipient")}
    if ty in ("user.message", "agent.message"):
        d["text"] = clip(body.get("text"))
    elif ty == "tool.started":
        d["text"] = clip(meta.get("summary") or meta.get("tool") or body.get("summary") or "", 160)
    elif ty == "final.result":
        d["text"] = clip(((body.get("outcome") or {}).get("status")) or meta.get("status") or "", 80)
    else:
        d["text"] = clip(meta.get("note") or meta.get("error") or (meta.get("observed") or {}).get("error") or ty, 600)
    return d


def live_lines(d):
    """Which agents are working in this conversation right now."""
    return [{"agent": t.get("agent"), "status": t.get("status"), "role": t.get("role")}
            for t in d.get("tasks", []) if t.get("status") in ("running", "queued")]


class Link:
    def __init__(self, url, secret):
        self.url, self.box = url, Box(secret)
        self.topic = secret["topic"]
        self.clients, self.lock = [], threading.Lock()
        self.seen = OrderedDict()            # command ids already run (replay guard)
        self.watch = {}                      # sid -> last time the phone asked
        self.last_seq = {}                   # sid -> last event seq sent
        self.last_state, self.last_state_t, self.last_beat = None, 0.0, 0.0
        self.prev_status, self.alerts = None, []     # 11-Nov: phone alerts (channel n, retained)
        self.st = None

    # ---- MQTT
    def connect(self):
        import paho.mqtt.client as mqtt
        for host, port in BROKERS:
            c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="as-laptop-" + secrets.token_hex(4),
                            protocol=mqtt.MQTTv311)
            c.tls_set()
            c.reconnect_delay_set(2, 60)
            c.on_connect = lambda cl, u, f, rc, p=None: cl.subscribe(self.topic + "/c", qos=1)
            c.on_message = self.on_message
            try:
                c.connect_async(host, port, keepalive=45)
                c.loop_start()
                self.clients.append(c)
            except Exception as ex:
                print("link: broker", host, "not reachable:", ex, flush=True)

    def pub(self, channel, obj, retain=False):
        payload = self.box.seal(channel, obj)
        for c in self.clients:
            try:
                c.publish(self.topic + "/" + channel, payload, qos=1, retain=retain)
            except Exception:
                pass

    # ---- the app
    def studio(self):
        if self.st is None:
            self.st = ctl.Studio(self.url)
        return self.st

    def call(self, method, path, body=None):
        try:
            return self.studio().call(method, path, body)
        except SystemExit:
            raise
        except Exception:
            self.st = None              # the app restarted or is gone: find the token again next time
            raise

    # ---- commands from the phone
    def on_message(self, client, userdata, msg):
        try:
            cmd = self.box.open("c", msg.payload)
        except Exception:
            return                      # not ours, or tampered: ignore silently
        cid, t = str(cmd.get("id") or ""), float(cmd.get("t") or 0)
        with self.lock:
            if not cid or cid in self.seen or abs(time.time() * 1000 - t) > 120_000:
                return
            self.seen[cid] = 1
            while len(self.seen) > 500:
                self.seen.popitem(last=False)
        threading.Thread(target=self.run_cmd, args=(cmd,), daemon=True).start()

    def run_cmd(self, cmd):
        op, a, cid = cmd.get("op"), cmd.get("args") or {}, cmd.get("id")
        try:
            data = self.do(op, a)
            self.pub("r", {"k": "res", "id": cid, "ok": True, "data": data, "t": time.time() * 1000})
        except SystemExit as ex:
            self.pub("r", {"k": "res", "id": cid, "ok": False, "error": str(ex), "t": time.time() * 1000})
        except Exception as ex:
            self.pub("r", {"k": "res", "id": cid, "ok": False, "error": f"{type(ex).__name__}: {ex}"[:400],
                           "t": time.time() * 1000})
        self.last_state = None          # push a fresh state right after any command

    def do(self, op, a):
        sid = a.get("sid")
        if op == "ping":
            return {"pong": True}
        if op == "watch":
            self.watch[sid] = time.time()
            return {"watching": sid}
        if op == "show":
            self.watch[sid] = time.time()
            d = self.call("GET", f"/api/sessions/{sid}")
            evs = self.studio().events(sid)
            items = [x for x in (slim_event(e) for e in evs) if x][-int(a.get("n") or 80):]
            self.last_seq[sid] = max([e.get("seq", 0) for e in evs] or [0])
            return {"sid": sid, "title": d.get("title"), "status": d.get("status"), "busy": ctl.is_busy(d),
                    "members": (d.get("routing") or {}).get("members") or [], "sensitive": bool(d.get("sensitive")),
                    "items": items, "live": live_lines(d)}
        if op == "ask":
            body = {"request": a.get("text") or ""}
            if a.get("to") and a.get("to") != "all":
                body.update({"mode": "direct", "coordinator": a["to"]})
            if a.get("sensitive"):
                body["sensitive"] = True
            new = self.call("POST", "/api/sessions", body)["id"]
            self.watch[new] = time.time()
            return {"sid": new}
        if op == "reply":
            self.watch[sid] = time.time()
            self.call("POST", f"/api/sessions/{sid}/messages",
                      {"text": a.get("text") or "", "kind": "message", "target": a.get("to") or "all"})
            return {"sid": sid}
        if op in ("stop", "pause", "resume"):
            self.call("POST", f"/api/sessions/{sid}/control", {"action": {"stop": "cancel"}.get(op, op)})
            return {"sid": sid, "done": op}
        if op == "settings_get":
            return self.call("GET", "/api/settings")
        if op == "settings_set":
            return self.call("PUT", "/api/settings", {a["key"]: a.get("value")})
        if op == "health":
            return self.health()
        raise SystemExit(f"unknown command {op!r}")

    def health(self):
        h = self.call("GET", "/api/health")
        agents = {k: {"label": v.get("label", k), "installed": bool(v.get("cli_found")), "version": v.get("version")}
                  for k, v in (h.get("agents") or {}).items() if isinstance(v, dict) and not k.startswith("_")}
        for name in ("deepseek", "kimi"):
            try:
                s = self.call("GET", f"/api/{name}")
                agents.setdefault(name, {"label": name.capitalize()}).update({"ready": bool(s.get("ready"))})
            except Exception:
                pass
        return agents

    # ---- what the laptop pushes
    def state(self):
        ss = sorted(self.call("GET", "/api/sessions"), key=lambda s: float(s.get("updated") or 0), reverse=True)
        busy = [s["id"] for s in ss if s.get("status") in ctl.BUSY]
        return {"k": "state", "online": True, "count": len(ss), "busy": busy,
                "list": [{"id": s["id"], "title": clip(s.get("title"), 120), "status": s.get("status"),
                          "updated": s.get("updated"), "sensitive": bool(s.get("sensitive")), "mode": s.get("mode")}
                         for s in ss[:40]]}

    def alerts_from(self, s, now=None):
        """11-Nov (Tarek: phone alerts): compare each conversation's status with the last pass and publish what he
        should know about: it now waits for him, it finished, or it stopped with a problem. The first pass only
        records where things are. A sensitive conversation's title is never sent."""
        cur = {x["id"]: x for x in s.get("list", [])}
        was_all, self.prev_status = self.prev_status, {k: v.get("status") for k, v in cur.items()}
        if was_all is None:
            return []
        at, new = int((now or time.time()) * 1000), []
        for sid, x in cur.items():
            was, st = was_all.get(sid), x.get("status")
            if was == st:
                continue
            kind = ("needs" if st in NEEDS_TAREK else
                    None if was not in ctl.BUSY or st in ctl.BUSY or st in ("cancelled", "paused") else
                    "problem" if st in ("failed", "interrupted") else "done")
            if kind:
                new.append({"sid": sid, "kind": kind, "n": at + len(new),
                            "title": "محادثة حساسة" if x.get("sensitive") else clip(x.get("title"), 90)})
        if new:
            self.alerts = (new[::-1] + self.alerts)[:6]
            self.pub("n", {"k": "notify", "n": self.alerts[0]["n"], "items": self.alerts, "t": at}, retain=True)
        return new

    def push_watched(self):
        now = time.time()
        for sid in [s for s, t in self.watch.items() if now - t > WATCH_TTL]:
            self.watch.pop(sid, None)
            self.last_seq.pop(sid, None)
        for sid in list(self.watch):
            after = self.last_seq.get(sid)
            if after is None:
                continue                # the phone has not loaded it yet ("show" sets the start)
            evs = self.studio().events(sid, after)
            if not evs:
                continue
            self.last_seq[sid] = max(e.get("seq", 0) for e in evs)
            d = self.call("GET", f"/api/sessions/{sid}")
            items = [x for x in (slim_event(e) for e in evs) if x]
            self.pub("e", {"k": "ev", "sid": sid, "status": d.get("status"), "busy": ctl.is_busy(d), "items": items,
                           "live": live_lines(d), "t": now * 1000})

    def run(self):
        self.connect()
        print("link: running for", self.url, "on", len(self.clients), "relays", flush=True)
        while True:
            try:
                now = time.time()
                if now - self.last_state_t >= STATE_EVERY:
                    s = self.state()
                    self.alerts_from(s)
                    if s != self.last_state or now - self.last_beat >= BEAT_EVERY:
                        self.pub("s", {**s, "t": now * 1000}, retain=True)
                        self.last_state, self.last_beat = s, now
                    self.last_state_t = now
                self.push_watched()
            except SystemExit as ex:
                print("link:", ex, flush=True)
                self.st = None
                time.sleep(10)
            except Exception as ex:
                print("link: app not reachable:", type(ex).__name__, flush=True)
                self.st = None
                if not app_alive(self.url):
                    self.pub("s", {"k": "state", "online": False, "t": time.time() * 1000}, retain=True)
                    time.sleep(1)
                    return 0
                time.sleep(5)
            time.sleep(POLL)


def app_alive(url):
    try:
        urllib.request.urlopen(url + "/v3", timeout=5).read(32)
        return True
    except Exception:
        return False


def main(argv=None):
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--pair", action="store_true")
    ap.add_argument("--repair", action="store_true", help="new key and topic (the phone app must be rebuilt)")
    ap.add_argument("--url")
    ap.add_argument("--secret-file", help="tests: a JSON file with topic and key instead of the DPAPI secret")
    a = ap.parse_args(argv)
    if a.pair or a.repair:
        s = pair(force=a.repair)
        print("phone link secret ready; topic fingerprint", s["topic"][-6:])
        return 0
    s = json.load(open(a.secret_file, encoding="utf-8")) if a.secret_file else load_secret()
    if not s:
        print("link: not paired (run studio_link.py --pair); nothing to do", flush=True)
        return 0
    return Link((a.url or "").rstrip("/") or ctl.Studio.find(), s).run()


if __name__ == "__main__":
    sys.exit(main())
