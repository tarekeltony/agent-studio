"""Session store. Metadata and content are separate databases; ephemeral sessions keep content in memory only.

Events carry a unique id and a per-session monotonically increasing seq. Clients resume with ?after=<seq>, so a
reconnect never duplicates a message and never triggers a dispatch (dispatches happen only in the orchestrator).
"""
import json
import re
import sqlite3
import threading
import time
import uuid

from . import config

META_SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY, title TEXT, created REAL, updated REAL, status TEXT,
  mode TEXT, coordinator TEXT, retention TEXT, sensitive INTEGER, fixture INTEGER, settings TEXT, routing TEXT,
  outcome TEXT);
CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY, session_id TEXT, agent TEXT, role TEXT, round INTEGER,
  step_key TEXT, status TEXT, perm_mode TEXT, enforcement TEXT, started REAL, ended REAL, usage TEXT, model TEXT,
  model_source TEXT, runtime_session TEXT, outcome TEXT, brief_version INTEGER, created REAL);
CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY, session_id TEXT, seq INTEGER, ts REAL, type TEXT, kind TEXT,
  sender TEXT, recipient TEXT, round INTEGER, task_id TEXT, msg_type TEXT, observed INTEGER, meta TEXT,
  UNIQUE(session_id, seq));
CREATE TABLE IF NOT EXISTS artifacts(id TEXT PRIMARY KEY, session_id TEXT, task_id TEXT, owner TEXT, name TEXT,
  version INTEGER, path TEXT, sha256 TEXT, bytes INTEGER, verification TEXT, pii INTEGER, kind TEXT, created REAL);
CREATE INDEX IF NOT EXISTS ev_s ON events(session_id, seq);
CREATE TABLE IF NOT EXISTS native_threads(id TEXT PRIMARY KEY, session_id TEXT, agent TEXT, native_id TEXT,
  kind TEXT, label TEXT, folder TEXT, task_ids TEXT, created REAL, last_used REAL, persistence TEXT, continuation TEXT,
  source TEXT, UNIQUE(session_id, agent, native_id));
CREATE TABLE IF NOT EXISTS proposals(id TEXT PRIMARY KEY, session_id TEXT, source_event_id TEXT, author TEXT,
  status TEXT, created REAL, artifact_id TEXT, artifact_version INTEGER, sha256 TEXT, decision_actor TEXT,
  decision_event_id TEXT, decided REAL);
CREATE INDEX IF NOT EXISTS pr_s ON proposals(session_id, created);
"""
CONTENT_SCHEMA = """
CREATE TABLE IF NOT EXISTS event_body(event_id TEXT PRIMARY KEY, session_id TEXT, body TEXT);
CREATE TABLE IF NOT EXISTS briefs(session_id TEXT, version INTEGER, body TEXT, created REAL, PRIMARY KEY(session_id, version));
CREATE TABLE IF NOT EXISTS task_io(task_id TEXT PRIMARY KEY, session_id TEXT, brief TEXT, result TEXT);
CREATE TABLE IF NOT EXISTS proposal_body(proposal_id TEXT PRIMARY KEY, session_id TEXT, body TEXT);
"""

PROPOSAL_STATUSES = ("proposed", "approved", "rejected")


class ProposalError(Exception):
    """A proposal request the store refuses; http is the status the service should answer with."""
    def __init__(self, http, code, message):
        super().__init__(message)
        self.http, self.code = http, code


def redact(s, n=120):
    s = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "<email>", str(s))
    s = re.sub(r"\d{4,}", "<num>", s)
    return re.sub(r"\s+", " ", s)[:n]


class Store:
    def __init__(self, data_dir=None):
        d = data_dir or config.DATA
        self._paths = {"meta": str(d / "meta.sqlite"), "content": str(d / "content.sqlite")}
        self._local = threading.local()      # one connection per thread: sqlite connections are not thread-safe
        self.meta.executescript(META_SCHEMA)
        try:   # 02-Nov: pinned conversations (older databases get the column here)
            self.meta.execute("ALTER TABLE sessions ADD COLUMN pinned INTEGER DEFAULT 0")
            self.meta.commit()
        except sqlite3.OperationalError:
            pass
        try:   # 08-Nov: a conversation can belong to one project (Tarek's own label)
            self.meta.execute("ALTER TABLE sessions ADD COLUMN project TEXT DEFAULT ''")
            self.meta.commit()
        except sqlite3.OperationalError:
            pass
        # 09-Nov (additive, backward compatible; older rows read as NULL/0):
        #   tasks.state_rev   the task-state revision a dispatch was built from (studio/taskstate.py)
        #   sessions.parent_id / branch_seq / branch_label   a branch explores an alternative from a point of another
        #   conversation; the main path is the one with no parent
        for ddl in ("ALTER TABLE tasks ADD COLUMN state_rev INTEGER DEFAULT 0",
                    "ALTER TABLE sessions ADD COLUMN parent_id TEXT DEFAULT ''",
                    "ALTER TABLE sessions ADD COLUMN branch_seq INTEGER DEFAULT 0",
                    "ALTER TABLE sessions ADD COLUMN branch_label TEXT DEFAULT ''"):
            try:
                self.meta.execute(ddl)
                self.meta.commit()
            except sqlite3.OperationalError:
                pass
        self.content.executescript(CONTENT_SCHEMA)
        self.lock = threading.RLock()        # serialises writes (and seq allocation) across threads
        self.mem = {}          # ephemeral content: session_id -> {"event": {}, "brief": {}, "task": {}}
        self.listeners = []    # callables(session_id, seq) for push notification
        self.log_path = d / "logs" / ("studio-" + time.strftime("%Y-%m") + ".log")

    def _conn(self, which):
        c = getattr(self._local, which, None)
        if c is None:
            c = sqlite3.connect(self._paths[which], timeout=15)
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA busy_timeout=15000")
            setattr(self._local, which, c)
        return c

    @property
    def meta(self):
        return self._conn("meta")

    @property
    def content(self):
        return self._conn("content")

    # ---------------------------------------------------------------- diagnostics (redacted, never content)
    def diag(self, msg, **kw):
        line = time.strftime("%Y-%m-%dT%H:%M:%S") + " " + msg + " " + " ".join(f"{k}={redact(v, 80)}" for k, v in kw.items())
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(line + "\n")

    # ---------------------------------------------------------------- sessions
    def ephemeral(self, sid):
        r = self.meta.execute("SELECT retention FROM sessions WHERE id=?", (sid,)).fetchone()
        return bool(r and r[0] == "ephemeral")

    def create_session(self, title, mode, coordinator, retention, sensitive, settings, fixture=False):
        sid = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
        with self.lock:
            self.meta.execute("INSERT INTO sessions(id, title, created, updated, status, mode, coordinator, retention, sensitive, "
                              "fixture, settings, routing, outcome, pinned) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,0)",   # named: later columns (project) default
                              (sid, title, time.time(), time.time(), "created", mode, coordinator, retention,
                               int(sensitive), int(fixture), json.dumps(settings), "{}", "{}"))
            self.meta.commit()
            if retention == "ephemeral":
                self.mem[sid] = {"event": {}, "brief": {}, "task": {}, "proposal": {}}
        return sid

    def update_session(self, sid, **kw):
        with self.lock:
            for k, v in kw.items():
                if isinstance(v, (dict, list)):
                    v = json.dumps(v)
                self.meta.execute(f"UPDATE sessions SET {k}=?, updated=? WHERE id=?", (v, time.time(), sid))
            self.meta.commit()

    def session(self, sid):
        r = self.meta.execute("SELECT * FROM sessions WHERE id=?", (sid,)).fetchone()
        if not r:
            return None
        cols = [c[0] for c in self.meta.execute("SELECT * FROM sessions LIMIT 0").description]
        s = dict(zip(cols, r))
        for k in ("settings", "routing", "outcome"):
            s[k] = json.loads(s[k] or "{}")
        s["content_available"] = (s["retention"] != "ephemeral") or (sid in self.mem)
        return s

    def sessions(self, q=None, status=None, limit=200):
        rows = self.meta.execute("SELECT id FROM sessions ORDER BY created DESC LIMIT ?", (limit,)).fetchall()
        out = []
        for (sid,) in rows:
            s = self.session(sid)
            if status and status != "all":
                groups = {"active": ("running", "paused", "awaiting_confirmation", "created"),
                          "attention": ("blocked", "failed", "interrupted", "partial", "awaiting_confirmation", "completed_unverified"),
                          "verified": ("verified",), "cancelled": ("cancelled",)}
                if s["status"] not in groups.get(status, (status,)):
                    continue
            if q and q.lower() not in (s["title"] or "").lower() and q.lower() not in sid:
                continue
            out.append(s)
        return out

    def set_session_meta(self, sid, title=None, pinned=None, project=None):
        """Rename / pin / file under a project without counting as activity (does not touch 'updated')."""
        with self.lock:
            if project is not None:
                self.meta.execute("UPDATE sessions SET project=? WHERE id=?", (project, sid))
            if title is not None:
                self.meta.execute("UPDATE sessions SET title=? WHERE id=?", (title, sid))
            if pinned is not None:
                self.meta.execute("UPDATE sessions SET pinned=? WHERE id=?", (1 if pinned else 0, sid))
            self.meta.commit()

    def set_branch(self, sid, parent_id, branch_seq, label):
        """09-Nov: this conversation is a branch of `parent_id` from its event `branch_seq` (the main path has none)."""
        with self.lock:
            self.meta.execute("UPDATE sessions SET parent_id=?, branch_seq=?, branch_label=? WHERE id=?",
                              (parent_id, int(branch_seq), label, sid))
            self.meta.commit()

    def branches(self, sid):
        return [r[0] for r in self.meta.execute("SELECT id FROM sessions WHERE parent_id=? ORDER BY created", (sid,))]

    def delete_session(self, sid):
        with self.lock:
            for t in ("events", "tasks", "artifacts", "proposals", "sessions"):
                self.meta.execute(f"DELETE FROM {t} WHERE {'id' if t == 'sessions' else 'session_id'}=?", (sid,))
            for t in ("reviews", "references_use", "native_threads"):   # 09-Nov tables (may not exist in an older database)
                try:
                    self.meta.execute(f"DELETE FROM {t} WHERE session_id=?", (sid,))
                except sqlite3.OperationalError:
                    pass
            for t in ("event_body", "briefs", "task_io", "proposal_body"):
                self.content.execute(f"DELETE FROM {t} WHERE session_id=?", (sid,))
            self.meta.commit()
            self.content.commit()
            self.mem.pop(sid, None)
        self._forget_derived(sid)

    @staticmethod
    def _forget_derived(sid=None):
        """Purge in-memory copies derived from content (the task-state cache) along with the content itself."""
        try:
            from . import taskstate
            taskstate.forget(sid)
        except Exception:
            pass

    def clear_content(self, sid=None):
        """Removes conversation content but keeps metadata (history then shows 'content not retained')."""
        with self.lock:
            if sid:
                for t in ("event_body", "briefs", "task_io", "proposal_body"):
                    self.content.execute(f"DELETE FROM {t} WHERE session_id=?", (sid,))
                self.mem.pop(sid, None)
            else:
                for t in ("event_body", "briefs", "task_io", "proposal_body"):
                    self.content.execute(f"DELETE FROM {t}")
                self.mem.clear()
            self.content.commit()
            try:   # 09-Nov: review rows carry criterion and evidence texts: blank them with the rest of the content
                q = "UPDATE reviews SET criterion='(not retained)', evidence='(not retained)'"
                self.meta.execute(q + (" WHERE session_id=?" if sid else ""), (sid,) if sid else ())
                self.meta.commit()
            except sqlite3.OperationalError:
                pass
        self._forget_derived(sid)

    # ---------------------------------------------------------------- content helpers
    def _put(self, sid, table, key, body):
        if self.ephemeral(sid):
            if sid in self.mem:
                self.mem[sid].setdefault(table, {})[key] = body
            return
        with self.lock:
            if table == "event":
                self.content.execute("INSERT OR REPLACE INTO event_body VALUES(?,?,?)", (key, sid, json.dumps(body)))
            elif table == "brief":
                self.content.execute("INSERT OR REPLACE INTO briefs VALUES(?,?,?,?)", (sid, key, json.dumps(body), time.time()))
            elif table == "task":
                cur = self.content.execute("SELECT brief, result FROM task_io WHERE task_id=?", (key,)).fetchone()
                brief = body.get("brief", json.loads(cur[0]) if cur and cur[0] else None)
                result = body.get("result", json.loads(cur[1]) if cur and cur[1] else None)
                self.content.execute("INSERT OR REPLACE INTO task_io VALUES(?,?,?,?)",
                                     (key, sid, json.dumps(brief), json.dumps(result)))
            elif table == "proposal":
                self.content.execute("INSERT OR REPLACE INTO proposal_body VALUES(?,?,?)", (key, sid, json.dumps(body)))
            self.content.commit()

    def _get(self, sid, table, key):
        if self.ephemeral(sid):
            return (self.mem.get(sid) or {}).get(table, {}).get(key)
        if table == "event":
            r = self.content.execute("SELECT body FROM event_body WHERE event_id=?", (key,)).fetchone()
        elif table == "brief":
            r = self.content.execute("SELECT body FROM briefs WHERE session_id=? AND version=?", (sid, key)).fetchone()
        elif table == "proposal":
            r = self.content.execute("SELECT body FROM proposal_body WHERE proposal_id=?", (key,)).fetchone()
        else:
            r = self.content.execute("SELECT brief, result FROM task_io WHERE task_id=?", (key,)).fetchone()
            return {"brief": json.loads(r[0]) if r and r[0] else None, "result": json.loads(r[1]) if r and r[1] else None} if r else None
        return json.loads(r[0]) if r else None

    def put_brief(self, sid, version, body):
        self._put(sid, "brief", version, body)

    def brief(self, sid, version=None):
        if version is None:
            if self.ephemeral(sid):
                vs = list((self.mem.get(sid) or {}).get("brief", {}).keys())
                version = max(vs) if vs else None
            else:
                r = self.content.execute("SELECT MAX(version) FROM briefs WHERE session_id=?", (sid,)).fetchone()
                version = r[0] if r else None
            if version is None:
                return None
        b = self._get(sid, "brief", version)
        if b is not None:
            b = dict(b, version=version)
        return b

    def brief_versions(self, sid):
        if self.ephemeral(sid):
            return sorted((self.mem.get(sid) or {}).get("brief", {}).keys())
        return [r[0] for r in self.content.execute("SELECT version FROM briefs WHERE session_id=? ORDER BY version", (sid,))]

    def put_task_io(self, sid, task_id, **body):
        self._put(sid, "task", task_id, body)

    def task_io(self, sid, task_id):
        return self._get(sid, "task", task_id)

    # ---------------------------------------------------------------- events
    def add_event(self, sid, type, kind="system", sender="router", recipient=None, round=None, task_id=None,
                  msg_type=None, observed=True, meta=None, body=None):
        with self.lock:
            r = self.meta.execute("SELECT COALESCE(MAX(seq),0) FROM events WHERE session_id=?", (sid,)).fetchone()
            seq = r[0] + 1
            eid = uuid.uuid4().hex
            # body FIRST (08-Nov): the live stream reads events without this lock, so a row committed before its body
            # reached the screen as a reply with no text ("(من غير نص)") that only a reload fixed.
            if body is not None:
                self._put(sid, "event", eid, body)
            self.meta.execute("INSERT INTO events VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                              (eid, sid, seq, time.time(), type, kind, sender, recipient, round, task_id, msg_type,
                               int(bool(observed)), json.dumps(meta or {})))
            self.meta.commit()
            self.diag("event", s=sid, seq=seq, type=type, sender=sender, task=task_id or "")
        for fn in list(self.listeners):
            try:
                fn(sid, seq)
            except Exception:
                pass
        return {"id": eid, "seq": seq}

    def events(self, sid, after=0, limit=None):
        # 12-Nov: no default cap. A 5000-event default silently cut long conversations (7,306 events) to their oldest
        # part, so briefs and task state missed the latest messages. Callers that page (the live stream) pass a limit.
        rows = self.meta.execute("SELECT id, seq, ts, type, kind, sender, recipient, round, task_id, msg_type, observed, meta "
                                 "FROM events WHERE session_id=? AND seq>? ORDER BY seq LIMIT ?",
                                 (sid, after, -1 if limit is None else int(limit))).fetchall()
        out = []
        for r in rows:
            e = dict(id=r[0], seq=r[1], ts=r[2], type=r[3], kind=r[4], sender=r[5], recipient=r[6], round=r[7],
                     task_id=r[8], msg_type=r[9], observed=bool(r[10]), meta=json.loads(r[11] or "{}"))
            body = self._get(sid, "event", e["id"])
            e["body"] = body
            e["content_retained"] = body is not None or not e["meta"].get("has_body")
            out.append(e)
        return out

    def last_seq(self, sid):
        r = self.meta.execute("SELECT COALESCE(MAX(seq),0) FROM events WHERE session_id=?", (sid,)).fetchone()
        return r[0]

    # ---------------------------------------------------------------- tasks
    def create_task(self, sid, task_id, agent, role, round, step_key, perm_mode, brief_version, state_rev=0):
        with self.lock:   # named columns: added columns (state_rev, 09-Nov) never shift the values
            self.meta.execute("INSERT INTO tasks(id, session_id, agent, role, round, step_key, status, perm_mode, enforcement, "
                              "started, ended, usage, model, model_source, runtime_session, outcome, brief_version, created, "
                              "state_rev) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                              (task_id, sid, agent, role, round, step_key, "queued", perm_mode, None, None, None, "{}",
                               None, None, None, "{}", brief_version, time.time(), int(state_rev or 0)))
            self.meta.commit()

    def update_task(self, task_id, **kw):
        with self.lock:
            for k, v in kw.items():
                if isinstance(v, (dict, list)):
                    v = json.dumps(v)
                self.meta.execute(f"UPDATE tasks SET {k}=? WHERE id=?", (v, task_id))
            self.meta.commit()

    def task_message(self, task_id):
        """(session id, the agent's own message text for this task) or (None, None). Used to decide, on the server,
        whether a reply may be sent out for pronunciation: never trust the conversation the page names."""
        r = self.meta.execute("SELECT session_id FROM tasks WHERE id=?", (task_id,)).fetchone()
        if not r:
            return None, None
        for e in self.events(r[0]):
            if e["type"] == "agent.message" and e.get("task_id") == task_id and (e.get("body") or {}).get("text"):
                return r[0], e["body"]["text"]
        return r[0], None

    def time_estimate(self, pattern, min_runs=5):
        """How long a first run of this kind of conversation took before (wall clock, first call start to last call end).
        Only finished, kept, non-sensitive, non-fixture conversations; follow-ups excluded. Fewer than min_runs: no figure."""
        rows = self.meta.execute(
            "SELECT s.routing, MIN(t.started), MAX(t.ended) FROM sessions s JOIN tasks t ON t.session_id = s.id "
            "WHERE COALESCE(s.fixture, 0) = 0 AND COALESCE(s.sensitive, 0) = 0 AND s.retention != 'ephemeral' "
            "AND s.status IN ('verified', 'completed_unverified', 'checked_with_gaps', 'partial') "
            "AND t.started IS NOT NULL AND t.ended IS NOT NULL AND t.step_key NOT LIKE 'follow%' GROUP BY s.id").fetchall()
        d = sorted(b - a for rt, a, b in rows if b > a and (json.loads(rt or "{}") or {}).get("pattern") == pattern)
        n = len(d)
        if n < min_runs:
            return {"pattern": pattern, "runs": n, "min_runs": min_runs}
        median = d[n // 2] if n % 2 else (d[n // 2 - 1] + d[n // 2]) / 2
        p80 = d[max(0, -(-8 * n // 10) - 1)]          # 80th percentile, nearest rank
        return {"pattern": pattern, "runs": n, "median_s": round(median), "p80_s": round(p80)}

    def tasks(self, sid):
        cols = [c[0] for c in self.meta.execute("SELECT * FROM tasks LIMIT 0").description]
        out = []
        for r in self.meta.execute("SELECT * FROM tasks WHERE session_id=? ORDER BY created", (sid,)):
            t = dict(zip(cols, r))
            t["usage"] = json.loads(t["usage"] or "{}")
            t["outcome"] = json.loads(t["outcome"] or "{}")
            out.append(t)
        return out

    def task(self, task_id):
        cols = [c[0] for c in self.meta.execute("SELECT * FROM tasks LIMIT 0").description]
        r = self.meta.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        if not r:
            return None
        t = dict(zip(cols, r))
        t["usage"] = json.loads(t["usage"] or "{}")
        t["outcome"] = json.loads(t["outcome"] or "{}")
        return t

    def find_step(self, sid, step_key):
        r = self.meta.execute("SELECT id FROM tasks WHERE session_id=? AND step_key=? AND status IN "
                              "('completed','partial','blocked','failed') ORDER BY created DESC LIMIT 1", (sid, step_key)).fetchone()
        return self.task(r[0]) if r else None

    # ---------------------------------------------------------------- native agent history (ids only, never content)
    def native_upsert(self, sid, agent, native_id, kind, label, folder, task_id, persistence, continuation, source="live", at=None):
        """Record that a real call of `agent` used native session `native_id`. Ids only: no conversation content."""
        if not native_id:
            return
        with self.lock:
            r = self.meta.execute("SELECT id, task_ids FROM native_threads WHERE session_id=? AND agent=? AND native_id=?",
                                  (sid, agent, native_id)).fetchone()
            now = at or time.time()                 # backfill passes the call's own time, not the time of the backfill
            if r:
                ids = json.loads(r[1] or "[]")
                if task_id and task_id not in ids:
                    ids.append(task_id)
                self.meta.execute("UPDATE native_threads SET task_ids=?, last_used=? WHERE id=?", (json.dumps(ids), now, r[0]))
            else:
                self.meta.execute("INSERT INTO native_threads VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                                  (uuid.uuid4().hex[:12], sid, agent, native_id, kind, label, str(folder or ""),
                                   json.dumps([task_id] if task_id else []), now, now, persistence, continuation, source))
            self.meta.commit()

    def natives(self, sid):
        cols = [c[0] for c in self.meta.execute("SELECT * FROM native_threads LIMIT 0").description]
        out = []
        for r in self.meta.execute("SELECT * FROM native_threads WHERE session_id=? ORDER BY created", (sid,)):
            d = dict(zip(cols, r))
            d["task_ids"] = json.loads(d["task_ids"] or "[]")
            out.append(d)
        return out

    # ---------------------------------------------------------------- artifacts
    def add_artifact(self, sid, task_id, owner, name, version, path, sha, size, verification, pii, kind):
        aid = uuid.uuid4().hex[:12]
        with self.lock:
            self.meta.execute("INSERT INTO artifacts VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                              (aid, sid, task_id, owner, name, version, str(path), sha, size, verification, int(pii), kind, time.time()))
            self.meta.commit()
        return aid

    def artifacts(self, sid):
        cols = [c[0] for c in self.meta.execute("SELECT * FROM artifacts LIMIT 0").description]
        return [dict(zip(cols, r)) for r in self.meta.execute("SELECT * FROM artifacts WHERE session_id=? ORDER BY created", (sid,))]

    def artifact(self, aid):
        cols = [c[0] for c in self.meta.execute("SELECT * FROM artifacts LIMIT 0").description]
        r = self.meta.execute("SELECT * FROM artifacts WHERE id=?", (aid,)).fetchone()
        return dict(zip(cols, r)) if r else None

    def set_artifact_verification(self, sid, verification, task_id=None):
        with self.lock:
            if task_id:
                self.meta.execute("UPDATE artifacts SET verification=? WHERE session_id=? AND task_id=?", (verification, sid, task_id))
            else:
                self.meta.execute("UPDATE artifacts SET verification=? WHERE session_id=?", (verification, sid))
            self.meta.commit()

    def next_version(self, sid, name):
        r = self.meta.execute("SELECT COALESCE(MAX(version),0) FROM artifacts WHERE session_id=? AND name=?", (sid, name)).fetchone()
        return r[0] + 1

    # ---------------------------------------------------------------- team proposals
    # A proposal is what an agent (or a pinned message) suggests; only Tarek's own action resolves it. The file
    # snapshot (artifact id + version + sha256) is frozen at creation: a changed file needs a NEW proposal.
    def _event_row(self, sid, type, kind, sender, meta):
        """Inserts an event row WITHOUT committing, so a caller can make it part of one transaction."""
        r = self.meta.execute("SELECT COALESCE(MAX(seq),0) FROM events WHERE session_id=?", (sid,)).fetchone()
        eid, seq = uuid.uuid4().hex, r[0] + 1
        self.meta.execute("INSERT INTO events VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                          (eid, sid, seq, time.time(), type, kind, sender, None, None, None, None, 1, json.dumps(meta)))
        return eid, seq

    def _notify(self, sid, seq):
        for fn in list(self.listeners):
            try:
                fn(sid, seq)
            except Exception:
                pass

    def add_proposal(self, sid, source_event_id, title, author, artifact_id=None):
        title = str(title or "").strip()
        if not title or len(title) > 500:
            raise ProposalError(400, "bad_title", "a proposal needs a title of 1 to 500 characters")
        if not self.meta.execute("SELECT 1 FROM sessions WHERE id=?", (sid,)).fetchone():
            raise ProposalError(404, "no_session", "unknown session")
        if not self.meta.execute("SELECT 1 FROM events WHERE id=? AND session_id=?", (source_event_id, sid)).fetchone():
            raise ProposalError(400, "bad_source", "the source message does not belong to this session")
        version = sha = None
        if artifact_id:
            a = self.artifact(artifact_id)
            if not a or a["session_id"] != sid:
                raise ProposalError(400, "bad_artifact", "the file does not belong to this session")
            version, sha = a["version"], a["sha256"]
        pid = uuid.uuid4().hex[:12]
        with self.lock:
            self.meta.execute("INSERT INTO proposals VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                              (pid, sid, source_event_id, author, "proposed", time.time(), artifact_id or None,
                               version, sha, None, None, None))
            _, seq = self._event_row(sid, "proposal.created", "system", author or "router",
                                     {"proposal_id": pid, "source_event_id": source_event_id,
                                      "artifact_id": artifact_id or None, "version": version, "sha256": sha})
            self.meta.commit()
            self._put(sid, "proposal", pid, {"title": title})
            self.diag("proposal.created", s=sid, p=pid)
        self._notify(sid, seq)
        return self.proposal(sid, pid)

    def _proposal_dict(self, sid, r):
        cols = ("id", "session_id", "source_event_id", "author", "status", "created", "artifact_id", "artifact_version",
                "sha256", "decision_actor", "decision_event_id", "decided")
        d = dict(zip(cols, r))
        body = self._get(sid, "proposal", d["id"])
        return {"id": d["id"], "session_id": sid, "source_event_id": d["source_event_id"], "author": d["author"],
                "title": body.get("title") if body else None, "content_retained": body is not None,
                "status": d["status"], "created_at": d["created"], "artifact_id": d["artifact_id"],
                "version": d["artifact_version"], "sha256": d["sha256"], "decision_actor": d["decision_actor"],
                "decision_event_id": d["decision_event_id"], "decided_at": d["decided"]}

    def proposal(self, sid, pid):
        r = self.meta.execute("SELECT * FROM proposals WHERE id=? AND session_id=?", (pid, sid)).fetchone()
        return self._proposal_dict(sid, r) if r else None

    def all_pending_proposals(self, limit=50):
        """Open proposals in every conversation (the "waiting for you" box), newest first."""
        rows = self.meta.execute("SELECT session_id, id FROM proposals WHERE status='proposed' ORDER BY created DESC LIMIT ?", (limit,)).fetchall()
        return [p for p in (self.proposal(sid, pid) for sid, pid in rows) if p]

    def recent_failed_tasks(self, since, limit=30):
        """Calls that failed, were blocked or timed out since `since` and were not run again (no later retry/hand-over task)."""
        out = []
        for r in self.meta.execute("SELECT id, session_id, agent, step_key, status, ended FROM tasks WHERE status IN "
                                   "('failed','blocked','timeout') AND COALESCE(ended, created) >= ? ORDER BY ended DESC", (since,)):
            tid, sid, agent, step, status, ended = r
            redone = self.meta.execute("SELECT 1 FROM tasks WHERE session_id=? AND step_key LIKE ? AND status IN ('completed','partial')",
                                       (sid, (step or '') + '-%')).fetchone()
            if not redone:
                out.append({"task_id": tid, "session_id": sid, "agent": agent, "step_key": step, "status": status, "ended": ended})
            if len(out) >= limit:
                break
        return out

    def usage_since(self, since):
        """Calls, busy seconds and reported tokens per agent since `since` (from the tasks table, all conversations)."""
        out = {}
        for agent, started, ended, usage in self.meta.execute("SELECT agent, started, ended, usage FROM tasks WHERE COALESCE(started, created) >= ?", (since,)):
            u = out.setdefault(agent, {"calls": 0, "seconds": 0.0, "tokens": 0})
            u["calls"] += 1
            if started and ended:
                u["seconds"] += max(0.0, ended - started)
            try:
                tok = (json.loads(usage or "{}") or {}).get("tokens")
                u["tokens"] += int(tok or 0)
            except (ValueError, TypeError, AttributeError):
                pass
        return out

    def proposals(self, sid):
        return [self._proposal_dict(sid, r) for r in
                self.meta.execute("SELECT * FROM proposals WHERE session_id=? ORDER BY created", (sid,))]

    def resolve_proposal(self, sid, pid, status, actor, expected_sha256, file_sha, via=None):
        """file_sha(artifact_row) -> current sha256 of the file bytes, or None when the file is gone.
        via = the verified client program (e.g. msedge.exe), kept on the decision event as provenance."""
        if status not in ("approved", "rejected"):
            raise ProposalError(400, "bad_status", "status must be approved or rejected")
        with self.lock:   # check and write under one lock: two clicks can never both resolve it
            p = self.proposal(sid, pid)
            if not p:
                raise ProposalError(404, "no_proposal", "unknown proposal")
            if p["status"] != "proposed":
                raise ProposalError(409, "already_resolved", f"already {p['status']}; a changed file needs a new proposal")
            if p["sha256"]:
                if expected_sha256 != p["sha256"]:
                    raise ProposalError(409, "stale_view", "the screen showed a different file version; reload first")
                if status == "approved":
                    cur = file_sha(self.artifact(p["artifact_id"]) or {})
                    if cur != p["sha256"]:
                        raise ProposalError(409, "hash_mismatch",
                                            "the file is missing" if cur is None else "the file changed after it was proposed")
            eid, seq = self._event_row(sid, "proposal.resolved", "user", actor,
                                       {"proposal_id": pid, "status": status, "artifact_id": p["artifact_id"],
                                        "version": p["version"], "sha256": p["sha256"], "via": via})
            cur = self.meta.execute("UPDATE proposals SET status=?, decision_actor=?, decision_event_id=?, decided=? "
                                    "WHERE id=? AND session_id=? AND status='proposed'",
                                    (status, actor, eid, time.time(), pid, sid))
            if cur.rowcount != 1:
                self.meta.rollback()
                raise ProposalError(409, "already_resolved", "resolved by another request")
            self.meta.commit()    # the decision and its timeline event land together or not at all
            self.diag("proposal.resolved", s=sid, p=pid, status=status)
        self._notify(sid, seq)
        return self.proposal(sid, pid)
