"""Scheduled tasks: recurring jobs that start a normal conversation or a saved team run by themselves (09-Nov-2026).

They spend real agent usage while Tarek may be away, so the guards come first:
  - a new schedule starts DISABLED; Tarek turns it on
  - every run carries a hard call cap (max_calls, 1..40) as max_calls_hard and confirm_calls, and is never sensitive
  - a global pause (DATA/schedules.json {"paused": bool}) stops every scheduled start (run-now is Tarek's own click)
  - never two runs of one schedule at once: while the last one still works, the new start is skipped and recorded
  - missed runs (the app was closed, the computer slept) are NOT caught up: one "missed" entry, then the next normal time
  - at most MAX_PER_TICK scheduled starts per check and MAX_PER_DAY starts per local calendar day in total
  - an agent the job needs that is at a recorded usage limit (mgr.limited) skips the run, recorded with the reason
Times are the computer's local time zone. The background thread checks every TICK_S seconds; tests drive tick() with a
fake clock and never start the thread (start() refuses under the test fixture adapter unless forced).
"""
import datetime as dt
import json
import threading
import time
import uuid
from pathlib import Path

from . import config, programs, teamrun

TICK_S = 30
GRACE_S = 120             # a run found more than this late was missed (app closed, computer asleep): not caught up.
                          # 09-Nov (Codex review): 4 checks of slack, so reopening the app minutes later does not run it
MAX_PER_TICK = 3
MAX_PER_DAY = 24
HISTORY_KEEP = 20
MAX_CALLS_RANGE = (1, 40)
INTERVAL_HOURS = (1, 168)
MODES = ("auto", "direct", "group", "review", "discussion", "team")
KINDS = ("conversation", "team")
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
DONE = ("verified", "completed_unverified", "checked_with_gaps", "partial", "blocked", "failed", "cancelled", "interrupted")

SCHEMA = """
CREATE TABLE IF NOT EXISTS schedules(id TEXT PRIMARY KEY, name TEXT, request TEXT, kind TEXT, mode TEXT,
  coordinator TEXT, team_id TEXT, version INTEGER, project TEXT, when_spec TEXT, max_calls INTEGER,
  enabled INTEGER DEFAULT 0, created REAL, updated REAL, last_run REAL, next_run REAL, last_session TEXT,
  last_status TEXT, history TEXT);
CREATE TABLE IF NOT EXISTS schedule_starts(at REAL, schedule_id TEXT, session_id TEXT);
"""
FIELDS = ("id", "name", "request", "kind", "mode", "coordinator", "team_id", "version", "project", "when_spec",
          "max_calls", "enabled", "created", "updated", "last_run", "next_run", "last_session", "last_status", "history")


class ScheduleError(Exception):
    def __init__(self, http, code, message):
        super().__init__(message)
        self.http, self.code, self.message = http, code, message

    def detail(self):
        return {"code": self.code, "message": self.message}


def bad(message):
    return ScheduleError(400, "invalid_schedule", message)


# ---------------------------------------------------------------- time
def _hhmm(v):
    s = str(v or "").strip()
    try:
        h, m = s.split(":")
        if len(h) in (1, 2) and len(m) == 2 and h.isdigit() and m.isdigit() and 0 <= int(h) <= 23 and 0 <= int(m) <= 59:
            return f"{int(h):02d}:{int(m):02d}"
    except ValueError:
        pass
    raise bad(f"time must be HH:MM on a 24-hour clock (got {s!r})")


def _int(v, field, lo, hi):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or int(v) != v:
        raise bad(f"{field} must be a whole number from {lo} to {hi}")
    v = int(v)
    if not lo <= v <= hi:
        raise bad(f"{field} must be from {lo} to {hi} (got {v})")
    return v


def normalize_when(w):
    if not isinstance(w, dict):
        raise bad('when must be {"kind": "daily", "time": "HH:MM"}, {"kind": "weekly", "weekday": 0-6, "time": "HH:MM"} '
                  'or {"kind": "interval", "hours": 1-168}')
    k = w.get("kind")
    if k == "daily":
        return {"kind": "daily", "time": _hhmm(w.get("time"))}
    if k == "weekly":
        return {"kind": "weekly", "weekday": _int(w.get("weekday"), "weekday (Monday=0 .. Sunday=6)", 0, 6),
                "time": _hhmm(w.get("time"))}
    if k == "interval":
        return {"kind": "interval", "hours": _int(w.get("hours"), "hours", *INTERVAL_HOURS)}
    raise bad("when.kind must be daily, weekly or interval")


def next_run(when, after, anchor=None):
    """The first scheduled time strictly after `after` (epoch seconds, local time zone).
    interval: counted from `anchor` (the previous due time) when given, so the cadence holds; else from `after`."""
    k = when["kind"]
    if k == "interval":
        step = when["hours"] * 3600
        if anchor is None:
            return after + step
        n = anchor + step
        if n <= after:
            n += ((after - n) // step + 1) * step
        return n
    hh, mm = (int(x) for x in when["time"].split(":"))
    base = dt.datetime.fromtimestamp(after)
    day = base.date()
    if k == "weekly":
        day += dt.timedelta(days=(when["weekday"] - day.weekday()) % 7)
    step = 7 if k == "weekly" else 1
    for _ in range(3):
        cand = dt.datetime.combine(day, dt.time(hh, mm)).timestamp()
        if cand > after:
            return cand
        day += dt.timedelta(days=step)
    return cand


def local_text(ts):
    return dt.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %I:%M %p") if ts else None   # 11-Nov: 12-hour (Tarek)


def describe(when):
    if when["kind"] == "daily":
        return f"every day at {when['time']}"
    if when["kind"] == "weekly":
        return f"every {WEEKDAYS[when['weekday']]} at {when['time']}"
    return f"every {when['hours']} hour" + ("s" if when["hours"] != 1 else "")


def _day_start(ts):
    return dt.datetime.combine(dt.datetime.fromtimestamp(ts).date(), dt.time()).timestamp()


# ---------------------------------------------------------------- validation
def normalize(d, current=None, team_registry=None):
    """Validate a create (current=None) or a partial update merged over `current`. Returns the stored fields."""
    if not isinstance(d, dict):
        raise bad("body must be a JSON object")
    s = dict(current or {})
    if current is None or "name" in d:
        name = " ".join(str(d.get("name") or "").split())
        if not name or len(name) > 120:
            raise bad("give the schedule a name (1 to 120 characters)")
        s["name"] = name
    if current is None or "request" in d:
        req = str(d.get("request") or "").strip()
        if not req:
            raise bad("write the request the job should send")
        if len(req) > 20000:
            raise bad("the request is longer than 20000 characters")
        s["request"] = req
    if current is None or "kind" in d:
        k = d.get("kind") or "conversation"
        if k not in KINDS:
            raise bad("kind must be conversation or team")
        s["kind"] = k
    if s["kind"] == "conversation":
        if current is None or "mode" in d or (current or {}).get("kind") != "conversation":
            s["mode"] = d.get("mode") or s.get("mode") or "auto"
        if "coordinator" in d or not s.get("coordinator"):
            s["coordinator"] = d.get("coordinator") or "auto"
        if s["mode"] not in MODES:
            raise bad("mode must be one of " + ", ".join(MODES))
        if s["coordinator"] not in ("auto", *config.AGENTS):
            raise bad("coordinator must be auto or one of " + ", ".join(config.AGENTS))
        s["team_id"], s["version"] = None, None
    else:
        if "team_id" in d or current is None or (current or {}).get("kind") != "team":
            s["team_id"] = str(d.get("team_id") or "").strip() or None
        if "version" in d or current is None or (current or {}).get("kind") != "team":
            v = d.get("version")
            s["version"] = None if v in (None, "") else _int(v, "version", 1, 10 ** 6)
        if not s.get("team_id"):
            raise bad("a team schedule needs team_id")
        if team_registry is not None:
            try:
                t = team_registry.get_team(s["team_id"])
            except Exception:
                raise bad(f"no team {s['team_id']}") from None
            if s["version"] is not None and s["version"] not in {x["version"] for x in t.get("versions") or []}:
                raise bad(f"team {s['team_id']} has no version {s['version']}")
        s["mode"], s["coordinator"] = None, None
    if current is None or "project" in d:
        s["project"] = " ".join(str(d.get("project") or "").split())[:60]
    if current is None or "when" in d:
        s["when_spec"] = normalize_when(d.get("when"))
    if current is None or "max_calls" in d:
        if d.get("max_calls") is None:
            raise bad(f"max_calls is required: the most agent calls one run may make ({MAX_CALLS_RANGE[0]} to "
                      f"{MAX_CALLS_RANGE[1]})")
        s["max_calls"] = _int(d.get("max_calls"), "max_calls", *MAX_CALLS_RANGE)
    if current is None:
        s["enabled"] = False                      # new schedules always start disabled, whatever the body says
    elif "enabled" in d:
        if not isinstance(d["enabled"], bool):
            raise bad("enabled must be true or false")
        s["enabled"] = d["enabled"]
    return s


# ---------------------------------------------------------------- storage
class Schedules:
    def __init__(self, store):
        self.store = store
        with store.lock:
            store.meta.executescript(SCHEMA)
            store.meta.commit()
        self.dir = Path(store._paths["meta"]).parent if getattr(store, "_paths", None) else config.DATA
        self.state_file = self.dir / "schedules.json"

    @property
    def db(self):
        return self.store.meta

    def _row(self, r):
        s = dict(zip(FIELDS, r))
        s["when"] = json.loads(s.pop("when_spec") or "{}")
        s["history"] = json.loads(s["history"] or "[]")
        s["enabled"] = bool(s["enabled"])
        return s

    def all(self):
        return [self._row(r) for r in self.db.execute(f"SELECT {', '.join(FIELDS)} FROM schedules ORDER BY created")]

    def get(self, sid):
        r = self.db.execute(f"SELECT {', '.join(FIELDS)} FROM schedules WHERE id=?", (sid,)).fetchone()
        if not r:
            raise ScheduleError(404, "unknown_schedule", f"no schedule {sid}")
        return self._row(r)

    def insert(self, s, now):
        sid = "sch_" + uuid.uuid4().hex[:10]
        with self.store.lock:
            self.db.execute(f"INSERT INTO schedules({', '.join(FIELDS)}) VALUES({', '.join('?' * len(FIELDS))})",
                            (sid, s["name"], s["request"], s["kind"], s.get("mode"), s.get("coordinator"), s.get("team_id"),
                             s.get("version"), s.get("project") or "", json.dumps(s["when_spec"]), s["max_calls"],
                             int(bool(s.get("enabled"))), now, now, None, s.get("next_run"), None, None, "[]"))
            self.db.commit()
        return sid

    def update(self, sid, **kw):
        if "when" in kw:
            kw["when_spec"] = kw.pop("when")
        for k in ("when_spec", "history"):
            if k in kw:
                kw[k] = json.dumps(kw[k])
        if "enabled" in kw:
            kw["enabled"] = int(bool(kw["enabled"]))
        bad_keys = set(kw) - set(FIELDS)
        assert not bad_keys, bad_keys
        with self.store.lock:
            self.db.execute(f"UPDATE schedules SET {', '.join(k + '=?' for k in kw)} WHERE id=?", (*kw.values(), sid))
            self.db.commit()

    def delete(self, sid):
        self.get(sid)
        with self.store.lock:
            self.db.execute("DELETE FROM schedules WHERE id=?", (sid,))
            self.db.commit()

    def record(self, sid, entry, **kw):
        s = self.get(sid)
        hist = (s["history"] + [entry])[-HISTORY_KEEP:]
        self.update(sid, history=hist, last_status=entry["outcome"], **kw)

    # starts across all schedules (the daily total survives the 20-entry history window)
    def count_starts(self, since):
        return self.db.execute("SELECT COUNT(*) FROM schedule_starts WHERE at>=?", (since,)).fetchone()[0]

    def add_start(self, at, schedule_id, session_id):
        with self.store.lock:
            self.db.execute("INSERT INTO schedule_starts VALUES(?,?,?)", (at, schedule_id, session_id))
            self.db.execute("DELETE FROM schedule_starts WHERE at<?", (at - 8 * 86400,))
            self.db.commit()

    # global pause
    def paused(self):
        try:
            return bool(json.loads(self.state_file.read_text(encoding="utf-8")).get("paused"))
        except (OSError, ValueError, AttributeError):
            return False

    def set_paused(self, paused):
        try:
            st = json.loads(self.state_file.read_text(encoding="utf-8"))
            st = st if isinstance(st, dict) else {}
        except (OSError, ValueError):
            st = {}
        st["paused"] = bool(paused)
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(st, indent=1), encoding="utf-8")
        tmp.replace(self.state_file)


# ---------------------------------------------------------------- starting a run
def default_starter(mgr, team_registry=None, settings_fn=None):
    """start_fn(schedule, settings, title) -> session id. Conversations go through Manager.create, team schedules
    through programs.start_team_run. settings_fn() (optional) gives the app's saved settings to start from."""
    def start(s, settings, title):
        st = {**((settings_fn() if settings_fn else None) or {}), **settings}
        if s["kind"] == "team":
            reg = team_registry or getattr(mgr, "teams_registry", None)
            if reg is None:
                raise RuntimeError("teams are not available")
            sid, _ = programs.start_team_run(mgr, reg, s["team_id"], s.get("version"), s["request"], settings=st,
                                             sensitive=False, project=s.get("project") or None, title=title,
                                             confirmed=True)
            return sid
        sid = mgr.create(s["request"], mode=s.get("mode") or "auto", coordinator=s.get("coordinator") or "auto",
                         settings=st, sensitive=False, retention="persist", title=title, confirmed=True, start=False)
        if s.get("project"):
            mgr.store.set_session_meta(sid, project=s["project"])
        mgr.begin(sid)
        return sid
    return start


# ---------------------------------------------------------------- the scheduler
class Scheduler:
    def __init__(self, store, mgr, start_fn=None, clock=time.time, team_registry=None):
        self.store, self.mgr = store, mgr
        self.team_registry = team_registry
        self.db = Schedules(store)
        self.start_fn = start_fn or default_starter(mgr, team_registry)
        self.clock = clock
        self.lock = threading.RLock()
        self._stop = threading.Event()
        self._thread = None

    # -------------------------------------------------------- lifecycle
    def start(self, force=False):
        """Start the background check. Refused under the test fixture adapter unless force=True."""
        if getattr(getattr(self.mgr, "adapter", None), "is_fixture", False) and not force:
            return False
        if self._thread and self._thread.is_alive():
            return True
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="studio-scheduler", daemon=True)
        self._thread.start()
        return True

    def stop(self):
        self._stop.set()
        t = self._thread
        if t and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=5)
        self._thread = None

    def _loop(self):
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception as ex:   # a bad row must never kill the scheduler
                try:
                    self.store.diag("scheduler tick failed", error=type(ex).__name__)
                except Exception:
                    pass
            self._stop.wait(TICK_S)

    # -------------------------------------------------------- views
    def view(self, s):
        out = dict(s)
        out["when_text"] = describe(s["when"])
        out["next_run_local"] = local_text(s["next_run"]) if s["enabled"] else None
        out["last_run_local"] = local_text(s["last_run"])
        ses = self.store.session(s["last_session"]) if s.get("last_session") else None
        out["last_session_status"] = (ses or {}).get("status")
        return out

    def listing(self):
        items = [self.view(s) for s in self.db.all()]
        paused = self.db.paused()
        nxt = sorted(({"id": s["id"], "name": s["name"], "at": s["next_run"], "at_local": local_text(s["next_run"])}
                      for s in items if s["enabled"] and s["next_run"]), key=lambda x: x["at"])
        now = self.clock()
        return {"paused": paused, "schedules": items, "next_runs": nxt,
                "limits": {"per_check": MAX_PER_TICK, "per_day": MAX_PER_DAY,
                           "started_today": self.db.count_starts(_day_start(now)),
                           "max_calls": list(MAX_CALLS_RANGE)}}

    # -------------------------------------------------------- edits
    def create(self, d):
        with self.lock:
            s = normalize(d, None, self.team_registry)
            s["next_run"] = None
            return self.view(self.db.get(self.db.insert(s, self.clock())))

    def edit(self, sid, d):
        with self.lock:
            cur = self.db.get(sid)
            base = {**cur, "when_spec": cur["when"]}
            s = normalize(d, base, self.team_registry)
            now = self.clock()
            changed_time = s["when_spec"] != cur["when"] or (s["enabled"] and not cur["enabled"])
            nr = cur["next_run"]
            if not s["enabled"]:
                nr = None
            elif changed_time or not nr:
                nr = next_run(s["when_spec"], now)
            self.db.update(sid, name=s["name"], request=s["request"], kind=s["kind"], mode=s.get("mode"),
                           coordinator=s.get("coordinator"), team_id=s.get("team_id"), version=s.get("version"),
                           project=s.get("project") or "", when=s["when_spec"], max_calls=s["max_calls"],
                           enabled=s["enabled"], next_run=nr, updated=now)
            return self.view(self.db.get(sid))

    def delete(self, sid):
        with self.lock:
            self.db.delete(sid)

    def set_paused(self, paused):
        with self.lock:
            self.db.set_paused(paused)
            return self.db.paused()

    # -------------------------------------------------------- guards
    def still_working(self, session_id):
        if not session_id:
            return False
        r = self.mgr.runners.get(session_id)
        if r is not None and (getattr(r, "busy", False) or getattr(r, "active", False)):
            return True
        tr = getattr(self.mgr, "team_runs", {}).get(session_id)
        if tr is not None and getattr(tr, "status", None) == "running":
            return True
        ses = self.store.session(session_id)
        return bool(ses) and ses.get("status") not in DONE

    def needed_agents(self, s):
        if s["kind"] == "team":
            reg = self.team_registry or getattr(self.mgr, "teams_registry", None)
            if reg is None:
                return []
            try:
                snap = teamrun.snapshot(reg, s["team_id"], s.get("version"))
            except Exception:
                return []          # the start itself reports a missing team
            return sorted({e.get("provider") for e in snap["members"].values() if e.get("provider")})
        if s.get("coordinator") in config.AGENTS:
            return [s["coordinator"]]
        return []                  # auto: the router leaves agents at a limit out by itself

    def limited_agent(self, s):
        need = self.needed_agents(s)
        for a in need:
            if self.mgr.limited(a):
                return a
        if not need and s["kind"] == "conversation" and all(self.mgr.limited(a) for a in config.AGENTS):
            return config.AGENTS[0]
        return None

    def refusal(self, s, now):
        """Why this schedule may not start now (None = it may). Shared by the scheduled path and run-now."""
        if self.still_working(s.get("last_session")):
            return "skipped: previous run still working"
        if self.db.count_starts(_day_start(now)) >= MAX_PER_DAY:
            return f"skipped: the daily limit of {MAX_PER_DAY} scheduled starts is reached"
        a = self.limited_agent(s)
        if a:
            return f"skipped: {a} at its usage limit"
        return None

    # -------------------------------------------------------- running
    def _launch(self, s, now, due, trigger):
        title = f"{s['name']} (scheduled {local_text(now)})"
        settings = {"max_calls_hard": s["max_calls"], "confirm_calls": s["max_calls"],
                    "scheduled": {"schedule_id": s["id"], "trigger": trigger, "due": due}}
        try:
            session_id = self.start_fn(s, settings, title)
        except Exception as ex:
            msg = getattr(ex, "message", None) or str(ex) or type(ex).__name__
            entry = {"at": now, "due": due, "trigger": trigger, "session_id": None,
                     "outcome": f"failed to start: {msg}"[:300]}
            self.db.record(s["id"], entry, last_run=now)
            return entry
        self.db.add_start(now, s["id"], session_id)
        entry = {"at": now, "due": due, "trigger": trigger, "session_id": session_id, "outcome": "started"}
        self.db.record(s["id"], entry, last_run=now, last_session=session_id)
        return entry

    def tick(self):
        """One check. Returns the history entries it recorded (for tests and logs)."""
        with self.lock:
            now = self.clock()
            paused = self.db.paused()
            out, started = [], 0
            due = sorted((s for s in self.db.all() if s["enabled"]), key=lambda s: s["next_run"] or 0)
            for s in due:
                nr = s["next_run"]
                if not nr:
                    self.db.update(s["id"], next_run=next_run(s["when"], now))
                    continue
                if nr > now:
                    continue
                following = next_run(s["when"], now, anchor=nr)
                if now - nr > GRACE_S:
                    entry = {"at": now, "due": nr, "trigger": "schedule", "session_id": None,
                             "outcome": "missed", "note": "the app was not running (or the computer was asleep) at "
                                                          f"{local_text(nr)}; not caught up"}
                    self.db.record(s["id"], entry, next_run=following)
                    out.append(entry)
                    continue
                if paused:
                    entry = {"at": now, "due": nr, "trigger": "schedule", "session_id": None,
                             "outcome": "skipped: all schedules are paused"}
                    self.db.record(s["id"], entry, next_run=following)
                    out.append(entry)
                    continue
                if started >= MAX_PER_TICK:
                    # waits for the next check (30 s later); recorded once per due time
                    last = s["history"][-1] if s["history"] else {}
                    if not (last.get("due") == nr and str(last.get("outcome", "")).startswith("waiting")):
                        entry = {"at": now, "due": nr, "trigger": "schedule", "session_id": None,
                                 "outcome": f"waiting: more than {MAX_PER_TICK} schedules were due at once; it starts "
                                            "at the next check"}
                        self.db.record(s["id"], entry)
                        out.append(entry)
                    continue
                why = self.refusal(s, now)
                if why:
                    entry = {"at": now, "due": nr, "trigger": "schedule", "session_id": None, "outcome": why}
                    self.db.record(s["id"], entry, next_run=following)
                    out.append(entry)
                    continue
                self.db.update(s["id"], next_run=following)      # moved on first: a failing start never repeats each tick
                out.append(self._launch(s, now, nr, "schedule"))
                started += 1
            return out

    def run_now(self, sid):
        """Tarek's own click: ignores the pause and the enabled switch, keeps no-overlap, the daily total and the
        usage-limit guard. The normal next time is unchanged."""
        with self.lock:
            s = self.db.get(sid)
            now = self.clock()
            why = self.refusal(s, now)
            if why:
                entry = {"at": now, "due": None, "trigger": "run_now", "session_id": None, "outcome": why}
                self.db.record(sid, entry)
                return entry
            return self._launch(s, now, None, "run_now")
