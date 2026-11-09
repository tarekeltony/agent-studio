import sys
"""Starting team runs, saved workflows, projects of several teams (programs) and the comparison arena (09-Nov-2026).

Every team here runs through teamrun (real agent calls). A program starts a team when the deliveries it needs were
accepted against their contracts; a delivery that misses its contract is escalated to Tarek, never passed on silently.
An arena runs the same request on two or more team versions as separate, isolated conversations: no project, no
shared decision memory (remembering a proposal is refused for arena conversations), names hidden until Tarek rates
or picks. One comparison is evidence about this task only.
"""
import json
import random
import re
import threading
import time
import uuid

from . import config, evaluation, teamrun, workflow
from . import teams as T
sys.stdout.reconfigure(encoding='utf-8')

SCHEMA = """
CREATE TABLE IF NOT EXISTS workflows(id TEXT PRIMARY KEY, name TEXT, created REAL, updated REAL, body TEXT);
CREATE TABLE IF NOT EXISTS programs(id TEXT PRIMARY KEY, name TEXT, created REAL, updated REAL, body TEXT);
CREATE TABLE IF NOT EXISTS arenas(id TEXT PRIMARY KEY, created REAL, updated REAL, body TEXT);
"""
# session statuses (orchestrator.finalize): finished with a deliverable, or finished without one
DELIVERED = ("verified", "completed_unverified", "checked_with_gaps", "partial")
DONE = DELIVERED + ("blocked", "failed", "cancelled", "interrupted")
POLL_S = 1.0


def _clip(t, n=8000):
    t = str(t or "")
    return t if len(t) <= n else t[: n - 1] + "…"


def ensure(store):
    with store.lock:
        store.meta.executescript(SCHEMA)
        store.meta.commit()


def start_team_run(mgr, reg, tid, version=None, request="", attachments=(), settings=None, sensitive=False,
                   project=None, title=None, confirmed=False):
    """Create the conversation for one run of a pinned team version and start it. Raises TeamError when the team
    cannot run as it is (nothing is called then)."""
    if not str(request or "").strip():
        raise T.TeamError(400, "invalid_body", "write the request for the team")
    snap = teamrun.snapshot(reg, tid, version)
    errors, warnings = teamrun.check(snap, limited=[a for a in config.AGENTS if mgr.limited(a)])
    if errors:
        raise T.TeamError(400, "team_not_runnable", "this team version cannot run: " + "; ".join(errors),
                          errors=[{"message": e} for e in errors])
    lead = snap["data"].get("leader") or next(iter(snap["members"]))
    coord = snap["members"][lead]["provider"]
    st = dict(settings or {})
    st["team_run"] = snap
    sid = mgr.create(request, mode="direct", coordinator=coord, attachments=attachments, settings=st, sensitive=sensitive,
                     title=title or f"{snap['name']}: {(str(request).strip().splitlines() or [''])[0][:60]}", start=False,
                     confirmed=confirmed)
    route = {"pattern": teamrun.PATTERN, "coordinator": coord,
             "participants": sorted({e["provider"] for e in snap["members"].values()}),
             "roles": {e["member_id"]: e.get("role") or "member" for e in snap["members"].values()},
             "members": sorted({e["provider"] for e in snap["members"].values()}), "verifier": None,
             "reasons": [f"team {snap['name']} version {snap['version']}"
                         + (" (no workflow saved: members work in parallel and the leader delivers)"
                            if snap["default_workflow"] else "")] + warnings,
             "planned_calls": len(snap["spec"]["steps"]),
             "team": {"id": tid, "name": snap["name"], "version": snap["version"]}}
    mgr.store.update_session(sid, routing=route, mode=teamrun.PATTERN)
    if project:
        mgr.store.set_session_meta(sid, project=project)
    mgr.store.add_event(sid, "team.run.pinned", meta={"team_id": tid, "version": snap["version"], "warnings": warnings,
                                                      "note": "this conversation runs exactly this team version"})
    ps = getattr(mgr, "_pending_start", {})
    if sid in ps:
        _, threshold, conf, _ = ps[sid]
        ps[sid] = (len(snap["spec"]["steps"]), threshold, conf, teamrun.PATTERN)
    mgr.begin(sid)
    return sid, warnings


def finished(store, sid):
    return (store.session(sid) or {}).get("status") in DONE


def final_text(store, sid):
    return evaluation._final_text(store, sid, store.session(sid) or {})


# ================================================================ saved workflows
class Workflows:
    def __init__(self, store):
        self.store = store
        ensure(store)

    def list(self):
        rows = self.store.meta.execute("SELECT id, name, created, updated, body FROM workflows ORDER BY updated DESC").fetchall()
        return {"workflows": [{"id": r[0], "name": r[1], "created": r[2], "updated": r[3],
                               "spec": json.loads(r[4]).get("spec") or {},
                               "steps": len((json.loads(r[4]).get("spec") or {}).get("steps") or [])} for r in rows]}

    def get(self, wid):
        r = self.store.meta.execute("SELECT id, name, created, updated, body FROM workflows WHERE id=?", (wid,)).fetchone()
        if not r:
            raise T.TeamError(404, "unknown_workflow", f"no workflow {wid}")
        return {"id": r[0], "name": r[1], "created": r[2], "updated": r[3], **json.loads(r[4])}

    def save(self, d, wid=None):
        name = str(d.get("name") or "").strip()[:120]
        spec = d.get("spec")
        if not name:
            raise T.TeamError(400, "invalid_body", "give the workflow a name")
        if not isinstance(spec, dict) or not isinstance(spec.get("steps"), list) or not spec["steps"]:
            raise T.TeamError(400, "invalid_workflow", "the workflow needs at least one step")
        body = json.dumps({"spec": spec, "note": str(d.get("note") or "")[:500]})
        now = time.time()
        with self.store.lock:
            if wid:
                self.get(wid)
                self.store.meta.execute("UPDATE workflows SET name=?, updated=?, body=? WHERE id=?", (name, now, body, wid))
            else:
                wid = "wf_" + uuid.uuid4().hex[:10]
                self.store.meta.execute("INSERT INTO workflows VALUES(?,?,?,?,?)", (wid, name, now, now, body))
            self.store.meta.commit()
        return self.get(wid)

    def delete(self, wid):
        self.get(wid)
        with self.store.lock:
            self.store.meta.execute("DELETE FROM workflows WHERE id=?", (wid,))
            self.store.meta.commit()
        return {"deleted": wid}


def validate_workflow(spec, team_data):
    """{ok, errors, warnings, unmapped}: unmapped = assignees that match no member or role of the team."""
    team_data = team_data if isinstance(team_data, dict) else {}
    v = workflow.validate(spec, team_data)
    ids = {m.get("id") for m in team_data.get("members") or [] if isinstance(m, dict)}
    roles = {(m.get("role") or "").casefold() for m in team_data.get("members") or [] if isinstance(m, dict)}
    unmapped = []
    for s in (spec.get("steps") or []) if isinstance(spec, dict) else []:
        a = (s or {}).get("assignee") if isinstance(s, dict) else None
        if not a or s.get("kind") == "decision" or a == workflow.TAREK:
            continue
        if (a.startswith("role:") and a[5:].strip().casefold() in roles) or a in ids:
            continue
        unmapped.append({"step": s.get("id"), "assignee": a, "role": a[5:] if a.startswith("role:") else None})
    return {"ok": v["ok"] and not unmapped, "errors": v["errors"], "warnings": v["warnings"], "unmapped": unmapped}


# ================================================================ programs (several teams, with contracts)
class Programs:
    def __init__(self, store, mgr, reg):
        self.store, self.mgr, self.reg = store, mgr, reg
        self.lock = threading.RLock()
        self.threads = {}
        ensure(store)

    def _write(self, pid, p):
        body = {k: v for k, v in p.items() if k not in ("id", "name", "created", "updated")}
        with self.store.lock:
            self.store.meta.execute("UPDATE programs SET updated=?, body=? WHERE id=?", (time.time(), json.dumps(body), pid))
            self.store.meta.commit()

    def _read(self, pid):
        r = self.store.meta.execute("SELECT id, name, created, updated, body FROM programs WHERE id=?", (pid,)).fetchone()
        if not r:
            raise T.TeamError(404, "unknown_program", f"no program {pid}")
        return {"id": r[0], "name": r[1], "created": r[2], "updated": r[3], **json.loads(r[4])}

    def list(self):
        rows = self.store.meta.execute("SELECT id, name, created, body FROM programs ORDER BY created DESC").fetchall()
        return {"programs": [{"id": r[0], "name": r[1], "created": r[2], "status": json.loads(r[3]).get("status")}
                             for r in rows]}

    def get(self, pid):
        return self._read(pid)

    def create(self, d):
        errs = []
        name = str(d.get("name") or "").strip()[:120]
        req = str(d.get("request") or "").strip()
        teams = d.get("teams") if isinstance(d.get("teams"), list) else []
        if not name:
            errs.append({"field": "name", "message": "give the project a name"})
        if not req:
            errs.append({"field": "request", "message": "write what the project must produce"})
        if not teams:
            errs.append({"field": "teams", "message": "add at least one team"})
        rows = []
        for i, t in enumerate(teams[:12]):
            t = t if isinstance(t, dict) else {}
            needs = [int(x) for x in t.get("needs") or [] if isinstance(x, int) or str(x).isdigit()]
            if any(n == i or n < 0 or n >= len(teams) for n in needs):
                errs.append({"field": f"teams.{i}.needs", "message": "a team can only wait for another team of this project"})
            req_items = [str(x).strip()[:200] for x in ((t.get("contract") or {}).get("required") or []) if str(x).strip()]
            row = {"team_id": str(t.get("team_id") or ""), "version": t.get("version"),
                   "assignment": str(t.get("assignment") or "").strip()[:4000], "needs": sorted(set(needs)),
                   "contract": {"required": req_items[:30]}, "state": "pending", "session_id": None, "deliveries": []}
            if not row["assignment"]:
                errs.append({"field": f"teams.{i}.assignment", "message": "write this team's assignment"})
            try:
                snap = teamrun.snapshot(self.reg, row["team_id"], row["version"])
                e, _ = teamrun.check(snap)
                row["version"], row["team_name"] = snap["version"], snap["name"]
                errs += [{"field": f"teams.{i}.team_id", "message": m} for m in e]
            except T.TeamError as ex:
                errs.append({"field": f"teams.{i}.team_id", "message": ex.message})
            rows.append(row)
        state = {}

        def cyclic(n):
            if state.get(n) == 1:
                return True
            if state.get(n) == 2:
                return False
            state[n] = 1
            if any(cyclic(m) for m in rows[n]["needs"] if 0 <= m < len(rows)):
                return True
            state[n] = 2
            return False
        if any(cyclic(n) for n in range(len(rows))):
            errs.append({"field": "teams", "message": "teams wait for each other in a circle; none of them could start"})
        if errs:
            raise T.TeamError(400, "invalid_program", errs[0]["message"], errors=errs)
        pid = "pg_" + uuid.uuid4().hex[:10]
        body = {"request": req, "teams": rows, "status": "running", "escalations": [], "log": []}
        now = time.time()
        with self.store.lock:
            self.store.meta.execute("INSERT INTO programs VALUES(?,?,?,?,?)", (pid, name, now, now, json.dumps(body)))
            self.store.meta.commit()
        self.kick(pid)
        return self.get(pid)

    def kick(self, pid):
        with self.lock:
            th = self.threads.get(pid)
            if th and th.is_alive():
                return
            th = threading.Thread(target=self._drive, args=(pid,), daemon=True, name=f"program-{pid}")
            self.threads[pid] = th
            th.start()

    def resume_all(self):
        """After a restart: programs still running pick up where their teams are."""
        for r in self.store.meta.execute("SELECT id, body FROM programs").fetchall():
            if json.loads(r[1]).get("status") == "running":
                self.kick(r[0])

    @staticmethod
    def contract_check(text, files, required):
        """Automatic contract check: each required item must be named in the delivery text or a delivered file."""
        low = (text or "").casefold()
        names = " ".join(str(f).casefold() for f in files)
        return [r for r in required if r.casefold() not in low and r.casefold() not in names]

    def _compose(self, p, i):
        t = p["teams"][i]
        parts = [p["request"], "", "## Your team's assignment in this project", t["assignment"]]
        if t["contract"]["required"]:
            parts += ["", "## Your delivery must contain (it is checked before other teams use it)"]
            parts += [f"- {r}" for r in t["contract"]["required"]]
        for j in t["needs"]:
            src = p["teams"][j]
            acc = next((d for d in reversed(src["deliveries"]) if d.get("accepted")), None)
            if acc:
                parts += ["", f"## Accepted delivery from team {src.get('team_name') or j + 1}", _clip(acc.get("text"), 6000)]
        return "\n".join(parts)

    def step(self, pid):
        """One pass: start teams whose inputs are accepted, check finished deliveries. Returns the program."""
        with self.lock:
            p = self._read(pid)
            if p["status"] != "running":
                return p
            changed = False
            for i, t in enumerate(p["teams"]):
                if t["state"] == "pending" and all(p["teams"][j]["state"] == "accepted" for j in t["needs"]):
                    try:
                        sid, _ = start_team_run(self.mgr, self.reg, t["team_id"], t["version"], self._compose(p, i),
                                                settings={"program": {"id": pid, "index": i}},
                                                title=f"{p['name']} / {t.get('team_name') or 'team'}", confirmed=True)
                        t.update(state="running", session_id=sid, started=time.time())
                        p["log"].append({"at": time.time(), "text": f"team {t.get('team_name')} started"})
                    except T.TeamError as ex:
                        t["state"] = "blocked"
                        p["escalations"].append({"at": time.time(), "team": i, "team_name": t.get("team_name"),
                                                 "message": ex.message, "options": ["retry", "stop"], "open": True})
                    changed = True
                elif t["state"] == "running" and finished(self.store, t["session_id"]):
                    s = self.store.session(t["session_id"]) or {}
                    text = final_text(self.store, t["session_id"])
                    files = [a.get("name") for a in self.store.artifacts(t["session_id"])]
                    missing = self.contract_check(text, files, t["contract"]["required"])
                    done = s.get("status") in DELIVERED
                    ok = done and bool(text) and not missing
                    why = ("" if ok else "the team did not finish its run" if not done
                           else "the delivery is empty" if not text else "the delivery misses: " + ", ".join(missing))
                    t["deliveries"].append({"at": time.time(), "accepted": ok if ok else None, "reason": why,
                                            "missing": missing, "files": files, "text": _clip(text, 20000),
                                            "session_status": s.get("status")})
                    t["state"] = "accepted" if ok else "review"
                    if not ok:
                        p["escalations"].append({"at": time.time(), "team": i, "team_name": t.get("team_name"),
                                                 "session_id": t["session_id"], "message": why,
                                                 "options": ["accept", "retry", "stop"], "open": True})
                    changed = True
            if all(t["state"] == "accepted" for t in p["teams"]):
                p["status"] = "completed"
                changed = True
            elif any(e.get("open") for e in p["escalations"]) and not any(t["state"] == "running" for t in p["teams"]):
                p["status"] = "waiting"
                changed = True
            if changed:
                self._write(pid, p)
            return p

    def _drive(self, pid):
        while True:
            try:
                p = self.step(pid)
            except Exception as ex:
                self.store.diag("program step failed", err=f"{pid}: {ex}")
                return
            if p["status"] != "running":
                return
            time.sleep(POLL_S)

    def resolve(self, pid, n, choice):
        with self.lock:
            p = self._read(pid)
            if not 0 <= n < len(p["escalations"]) or not p["escalations"][n].get("open"):
                raise T.TeamError(404, "unknown_escalation", "no open escalation with this number")
            e = p["escalations"][n]
            if choice not in e["options"]:
                raise T.TeamError(400, "invalid_choice", "choose one of: " + ", ".join(e["options"]))
            t = p["teams"][e["team"]]
            e.update(open=False, choice=choice, decided=time.time())
            if choice == "accept":
                if t["deliveries"]:
                    t["deliveries"][-1].update(accepted=True, reason="accepted by Tarek despite: " + (e.get("message") or ""))
                t["state"] = "accepted"
            elif choice == "retry":
                if t["deliveries"] and t["deliveries"][-1].get("accepted") is None:
                    t["deliveries"][-1]["accepted"] = False
                t.update(state="pending", session_id=None)
            else:
                if t["deliveries"] and t["deliveries"][-1].get("accepted") is None:
                    t["deliveries"][-1]["accepted"] = False
                p["status"] = "stopped"
            if p["status"] in ("waiting", "running") and not any(x.get("open") for x in p["escalations"]):
                p["status"] = "running"
            self._write(pid, p)
        if p["status"] == "running":
            self.kick(pid)
        return self.get(pid)


# ================================================================ the comparison arena
class Arenas:
    def __init__(self, store, mgr, reg):
        self.store, self.mgr, self.reg = store, mgr, reg
        self.lock = threading.RLock()
        ensure(store)

    def _read(self, aid):
        r = self.store.meta.execute("SELECT id, created, updated, body FROM arenas WHERE id=?", (aid,)).fetchone()
        if not r:
            raise T.TeamError(404, "unknown_arena", f"no comparison {aid}")
        return {"id": r[0], "created": r[1], "updated": r[2], **json.loads(r[3])}

    def _write(self, aid, a):
        body = {k: v for k, v in a.items() if k not in ("id", "created", "updated")}
        with self.store.lock:
            self.store.meta.execute("UPDATE arenas SET updated=?, body=? WHERE id=?", (time.time(), json.dumps(body), aid))
            self.store.meta.commit()

    def list(self):
        rows = self.store.meta.execute("SELECT id, created, body FROM arenas ORDER BY created DESC").fetchall()
        return {"arenas": [{"id": r[0], "created": r[1], "request": json.loads(r[2]).get("request")} for r in rows]}

    def is_arena(self, sid):
        return bool(((self.store.session(sid) or {}).get("settings") or {}).get("arena"))

    def create(self, d):
        req = str(d.get("request") or "").strip()
        crit = [str(c).strip()[:120] for c in d.get("criteria") or [] if str(c).strip()][:12]
        ents = [e for e in d.get("entries") or [] if isinstance(e, dict) and e.get("team_id")][:6]
        errs = []
        if not req:
            errs.append({"field": "request", "message": "write the task to compare on"})
        if not crit:
            errs.append({"field": "criteria", "message": "set at least one criterion before the run"})
        if len(ents) < 2:
            errs.append({"field": "entries", "message": "choose at least two teams or two versions"})
        snaps = []
        for i, e in enumerate(ents):
            try:
                s = teamrun.snapshot(self.reg, str(e["team_id"]), e.get("version"))
                er, _ = teamrun.check(s)
                errs += [{"field": f"entries.{i}", "message": m} for m in er]
                snaps.append(s)
            except T.TeamError as ex:
                errs.append({"field": f"entries.{i}", "message": ex.message})
        keys = [(s["team_id"], s["version"]) for s in snaps]
        if len(set(keys)) != len(keys):
            errs.append({"field": "entries", "message": "the same team version is listed twice"})
        if errs:
            raise T.TeamError(400, "invalid_arena", errs[0]["message"], errors=errs)
        aid = "ar_" + uuid.uuid4().hex[:10]
        random.shuffle(snaps)                     # A, B, C are not the order Tarek listed them in
        entries = [{"key": chr(65 + k), "team_id": s["team_id"], "team_name": s["name"], "version": s["version"],
                    "session_id": None, "status": "pending", "scores": {}, "note": ""} for k, s in enumerate(snaps)]
        a = {"request": req, "criteria": crit, "blind": bool(d.get("blind", True)), "entries": entries,
             "preferred": None, "revealed": False, "task_type": ""}
        now = time.time()
        with self.store.lock:
            self.store.meta.execute("INSERT INTO arenas VALUES(?,?,?,?)", (aid, now, now, json.dumps(a)))
            self.store.meta.commit()
        for e in entries:
            try:
                sid, _ = start_team_run(self.mgr, self.reg, e["team_id"], e["version"], req,
                                        settings={"arena": {"id": aid, "key": e["key"]}},
                                        title=f"Arena {aid[-4:]} {e['key']}", confirmed=True)
                e.update(session_id=sid, status="running", started=time.time())
            except T.TeamError as ex:
                e.update(status="failed", error=ex.message)
        self._write(aid, a)
        return self.get(aid)

    def get(self, aid):
        a = self._read(aid)
        show = (not a["blind"]) or a["revealed"] or a["preferred"] is not None
        out = []
        for e in a["entries"]:
            x = dict(e)
            sid = e.get("session_id")
            if sid:
                s = self.store.session(sid) or {}
                st = s.get("status") or "running"
                x["status"] = "done" if st in DELIVERED else "failed" if st in DONE else "running"
                if st in DONE:
                    x["deliverable"] = {"text": final_text(self.store, sid)}
                    x["time"] = {"seconds": round((s.get("updated") or 0) - (s.get("created") or 0)), "kind": "measured"}
                    u = (s.get("outcome") or {}).get("usage") or {}
                    tok = sum(int(v.get("total_tokens") or v.get("tokens") or 0) for v in u.values()
                              if isinstance(v, dict)) if isinstance(u, dict) else 0
                    x["usage"] = {"value": tok, "unit": "tokens", "kind": "measured"} if tok else {"kind": "unavailable"}
            if not show:                          # blind: nothing that names the team until Tarek rates or picks
                for k in ("team_id", "team_name", "version", "session_id", "error"):
                    x.pop(k, None)
            out.append(x)
        a["entries"] = out
        a["status"] = "done" if all(e["status"] in ("done", "failed") for e in out) else "running"
        a["note"] = "one comparison is evidence about this task only"
        return a

    def rate(self, aid, key, scores, note=""):
        with self.lock:
            a = self._read(aid)
            e = next((x for x in a["entries"] if x["key"] == key), None)
            if not e:
                raise T.TeamError(404, "unknown_entry", "no entry with this letter")
            e["scores"] = {c: v for c, v in (scores or {}).items()
                           if c in a["criteria"] and isinstance(v, int) and not isinstance(v, bool) and 1 <= v <= 5}
            e["note"] = str(note or "")[:2000]
            a["revealed"] = True
            self._write(aid, a)
        return self.get(aid)

    def prefer(self, aid, key, task_type=""):
        with self.lock:
            a = self._read(aid)
            e = next((x for x in a["entries"] if x["key"] == key), None)
            if not e:
                raise T.TeamError(404, "unknown_entry", "no entry with this letter")
            a["preferred"], a["revealed"] = key, True
            a["task_type"] = re.sub(r"\s+", " ", str(task_type or ""))[:80]
            self._write(aid, a)
        try:   # evidence for the evaluation file (its summary ignores this kind); never a project decision
            evaluation.append_result({"kind": "arena_preference", "trial_id": f"{aid}-{key}", "arena": aid,
                                      "task_type": a["task_type"] or "arena", "preferred": key,
                                      "config": {"mode": teamrun.PATTERN, "team_id": e["team_id"], "version": e["version"]},
                                      "entries": [{"key": x["key"], "team_id": x["team_id"], "version": x["version"],
                                                   "scores": x.get("scores") or {}} for x in a["entries"]],
                                      "ts": time.time(), "fixture": bool(getattr(self.mgr.adapter, "is_fixture", False))})
        except Exception as ex:
            self.store.diag("arena preference not recorded", err=str(ex))
        return self.get(aid)
