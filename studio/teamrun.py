"""Running a saved team version with real agent calls (09-Nov-2026).

A team run is an ordinary conversation whose routing pattern is "teamrun". Its settings pin the exact team version:
a snapshot taken at start, so a later edit of the team never changes a running or finished run. Every workflow step
is one real SessionRunner.call() on the member's provider, in the member's own native thread and folder, with the
member's model, effort and tools. The team's communication rules decide what each step receives (commpolicy).
Decision steps wait for Tarek. Nothing here invents a reply: a step without a real call has no result.
"""
import copy
import re
import threading
import time
import uuid

from . import commpolicy, config, workflow
from . import teams as T

PATTERN = "teamrun"
CONTRACT_BLOCK = re.compile(r"```peer-result[\s\S]*?```")
WAIT_SLICE = 0.5

STEP_CONTRACT = (
    "You are one member of a team working through a workflow. Do ONLY this step. In your peer-result block you may "
    "add:\n"
    "- \"messages\": [{\"to\": \"<member id, role:<role> or tarek>\", \"type\": \"question|evidence|assign|"
    "review_request|scope_change\", \"text\": \"...\"}] for members you need to reach. The team's communication rules "
    "decide what is delivered; a refused message is shown to Tarek with the reason. Only a leader can assign work. "
    "A scope change always goes to Tarek.")
REVIEW_CONTRACT = ("This is a REVIEW step. Check the input against the acceptance criteria and add \"outcome\": "
                   "\"pass\" (meets them), \"fail\" (needs changes: say exactly which) or \"insufficient\" (you cannot "
                   "judge from what you were given). Quote the evidence for your verdict.")


def _clip(t, n=6000):
    t = str(t or "")
    return t if len(t) <= n else t[: n - 1] + "…"


def _eff(member):
    """The member's effective profile, carrying whether it is a temporary specialist (effective_member drops it)."""
    return {**T.effective_member(member), "temporary": bool(member.get("temporary"))}


def default_workflow(data):
    """The workflow used when a team has none: every member works on the request in parallel, a member who reviews
    another checks that member's work (a failed review sends it back), and the leader integrates and delivers."""
    members = [m for m in data.get("members") or [] if not m.get("temporary")]
    if not members:
        return {"version": 1, "steps": []}
    lead = data.get("leader") or members[0]["id"]
    workers = [m for m in members if m["id"] != lead]
    steps, after = [], []
    for m in workers:
        steps.append({"id": f"s_{m['id']}", "name": f"{m.get('role') or m['id']}: contribution", "kind": "task",
                      "assignee": m["id"], "acceptance": data.get("acceptance") or ""})
    ids = {m["id"] for m in workers}
    for m in members:
        for t in m.get("reviews") or []:
            if t in ids and t != m["id"]:
                rid = f"r_{m['id']}_{t}"
                steps.append({"id": rid, "name": f"{m.get('role') or m['id']} reviews {t}", "kind": "review",
                              "assignee": m["id"], "inputs": [f"s_{t}"], "on": {"fail": f"s_{t}"},
                              "acceptance": data.get("acceptance") or ""})
                after.append(rid)
    steps.append({"id": "deliver", "name": "Integrate and deliver", "kind": "deliver", "assignee": lead,
                  "inputs": [f"s_{m['id']}" for m in workers], "after": after,
                  "acceptance": data.get("acceptance") or ""})
    return {"version": 1, "steps": steps, "complete_when": "all_deliver"}


def snapshot(reg, tid, version=None):
    """The pinned copy of one team version that a run uses from start to end."""
    t = reg.get_team(tid)
    v = reg.get_version(tid, version or t["current_version"])
    data = copy.deepcopy(v["data"])
    tmp = {m["id"]: bool(m.get("temporary")) for m in data.get("members") or []}
    eff = {e["member_id"]: {**e, "temporary": tmp.get(e["member_id"], False)} for e in v["effective_members"]}
    own = bool((data.get("workflow") or {}).get("steps"))
    spec = data["workflow"] if own else default_workflow(data)
    return {"team_id": tid, "name": data.get("name") or t["name"], "version": v["version"], "data": data,
            "members": eff, "spec": spec, "default_workflow": not own}


def check(snap, limited=()):
    """Errors that stop a run before any call, and warnings shown with it."""
    errors, warnings = [], []
    v = workflow.validate(snap["spec"], snap["data"])
    errors += [e["message"] for e in v["errors"]]
    warnings += [w["message"] if isinstance(w, dict) else str(w) for w in v["warnings"]]
    for mid, e in snap["members"].items():
        if e.get("provider") not in config.AGENTS:
            errors.append(f"member {mid} has no usable provider ({e.get('provider')!r})")
        elif e["provider"] in limited:
            warnings.append(f"member {mid} uses {e['provider']}, which is at a recorded usage limit; its steps may wait or fail")
    by = {}
    for e in snap["members"].values():
        by.setdefault(e.get("provider"), []).append(e["member_id"])
    for p, ids in by.items():
        if len(ids) > 1 and p in T._CONCURRENCY:
            warnings.append(f"{len(ids)} members use {p}: {T._CONCURRENCY[p]}")
    return errors, warnings


class _Slot:
    """Per-provider capacity for the workflow engine (Codex: one at a time, as the service does anyway)."""

    def __init__(self, n, reason):
        self.sem = threading.Semaphore(max(1, n))
        self.reason = reason

    def acquire(self, blocking=True, timeout=None):
        if not blocking:
            return self.sem.acquire(blocking=False)
        return self.sem.acquire(timeout=timeout) if timeout is not None else self.sem.acquire()

    def release(self):
        self.sem.release()


class TeamRun:
    def __init__(self, runner, snap):
        self.r = runner
        self.snap = snap
        self.team = snap["data"]                         # the engine reads THIS dict: added members become visible
        self.members = copy.deepcopy(snap["members"])     # member id -> effective member (profile + overrides)
        self.lock = threading.RLock()
        self.state = {mid: {"state": "idle", "current_step": None, "replaced_by": None, "model_actual": None,
                            "task_ids": []} for mid in self.members}
        self.steps = {}
        self.current = set()
        self.decisions = {}       # decision id -> {id, step, question, options, choice, event}
        self.specialists = {}     # id -> {...}
        self.spec_threads = []
        self.queue = []
        self.handoffs = []
        self.tail = []
        self.results = {}         # step id -> last orchestrator Result
        self.step_member = {}     # step id -> member who produced its latest result
        self.replacements = {}
        self.engine = None
        self.status = "running"
        self.reason = ""
        self.started = time.time()
        sp = self.team.get("specialists") or {}
        self.sp_limits = {"policy": sp.get("policy") or "ask", "max_count": int(sp.get("max_count", 2)),
                          "max_depth": int(sp.get("max_depth", 1)), "max_minutes": int(sp.get("max_minutes", 30)),
                          "max_calls": int(sp.get("max_calls", 10))}
        self.sp_calls = 0
        self.perm = "work" if runner.settings().get("arena") else None      # arena: isolated workspace only
        self.keep_text = (runner.s.get("retention") or "persist") != "ephemeral"   # sensitive: no agent text in metadata
        par = max(1, int(runner.settings().get("max_parallel", 3)))
        self.slots = {p: _Slot(1 if p == "codex" else par, T._CONCURRENCY.get(p, "")) for p in config.AGENTS}

    # ------------------------------------------------------------------ members
    def leader(self):
        return self.team.get("leader") or next(iter(self.members), None)

    def name(self, mid):
        if mid == commpolicy.TAREK:
            return "Tarek"
        e = self.members.get(mid) or {}
        return e.get("name") or e.get("role") or str(mid)

    def call_member(self, mid):
        e = self.members[mid]
        rt = next((m.get("reports_to") for m in self.team["members"] if m["id"] == mid), None)
        return {"id": mid, "name": e.get("name"), "team": self.snap["name"], "role": e.get("role"),
                "provider": e.get("provider"), "model": e.get("model") or "", "effort": e.get("effort") or "",
                "tools": e.get("tools") or {}, "specialization": e.get("specialization"),
                "responsibilities": e.get("responsibilities") or [], "instructions": e.get("instructions"),
                "output_format": e.get("output_format"), "completion_criteria": e.get("completion_criteria"),
                "references": e.get("references") or [], "reports_to_name": self.name(rt) if rt else None,
                "temporary": bool(e.get("temporary"))}

    def configured_model(self, mid):
        e = self.members.get(mid) or {}
        return e.get("model") or self.r.agent_model(e.get("provider") or "claude")["model"] or ""

    # ------------------------------------------------------------------ engine callbacks
    def dispatch(self, step, mid, ctx):
        from .orchestrator import Cancelled
        if mid not in self.members:
            return {"status": "blocked", "text": f"no member {mid} in this team"}
        e = self.members[mid]
        it = ctx.get("iteration") or 1
        task = [f"Workflow step: {step.get('name') or step['id']} ({step.get('kind') or 'task'}), round {it}"]
        if step.get("acceptance"):
            task.append("Acceptance for this step: " + str(step["acceptance"]))
        if step.get("outputs"):
            task.append("Produce: " + ", ".join(map(str, step["outputs"])))
        if step.get("kind") == "deliver":
            task.append("This is the team's DELIVERY step: integrate the inputs into the final deliverable for Tarek and "
                        "name anything missing or failed.")
        extra = STEP_CONTRACT + ("\n" + REVIEW_CONTRACT if step.get("kind") == "review" else "")
        sp_hint = self.specialist_hint(mid)
        if sp_hint:
            extra += "\n" + sp_hint
        ctxt = []
        if ctx.get("feedback"):
            ctxt.append("## Feedback that sent this step back to you\n" + _clip(ctx["feedback"]))
        for i in ctx.get("inputs") or []:
            ctxt.append(f"## Input from step {i['step']} (by {self.name(i.get('member'))})\n" + _clip(i.get("text")))
        if ctx.get("withheld"):
            ctxt.append("## Inputs withheld by the team's communication rules\n" + "\n".join(
                f"- step {w['step']}: {w['reason']}" for w in ctx["withheld"]))
        for m in ctx.get("messages") or []:
            ctxt.append(f"## Message from {self.name(m.get('from'))} ({m.get('type')})\n" + _clip(m.get("text"), 3000))
        hand = self.handoff_note(mid)
        if hand:
            ctxt.append(hand)
        with self.lock:
            self.state[mid].update(state="working", current_step=step["id"])
            self.current.add(step["id"])
        try:
            res = self.r.call(e["provider"], f"team member {self.name(mid)}" + (f" ({e.get('role')})" if e.get("role") else ""),
                              "response", "\n".join(task), it, f"wf-{step['id']}-{it}-{mid}",
                              context="\n\n".join(ctxt) or None, extra_contract=extra, allow_consult=False,
                              member=self.call_member(mid), perm_override=self.perm)
        except Cancelled:
            with self.lock:
                self.state[mid].update(state="idle", current_step=None)
                self.current.discard(step["id"])
            return {"status": "cancelled", "text": "the run was stopped"}
        t = self.r.store.task(res.task_id) or {}
        with self.lock:
            self.results[step["id"]] = res
            self.step_member[step["id"]] = mid
            self.current.discard(step["id"])
            ms = self.state[mid]
            ms["task_ids"].append(res.task_id)
            ms["model_actual"] = t.get("model") or ms["model_actual"]
            ms["current_step"] = None
            ms["state"] = "done" if res.ok else "failed"
            if ms.get("replaced_by"):
                ms["state"] = "replaced"
        status = "completed" if res.ok else (res.status if res.status in workflow.RESULT_STATUSES else "failed")
        # only the answer travels to other members: the result block (with its message list, which the rules may refuse)
        # never does
        out = {"status": status, "text": CONTRACT_BLOCK.sub("", res.text or "").strip()}
        pr = res.pr or {}
        if step.get("kind") == "review" and res.ok:
            oc = str(pr.get("outcome") or "").strip().lower()
            if oc not in workflow.REVIEW_OUTCOMES:
                oc = "insufficient"
                self.note(f"{self.name(mid)} gave no review verdict; counted as insufficient")
            out["outcome"] = oc
        msgs = pr.get("messages") if isinstance(pr.get("messages"), list) else []
        out["messages"] = [{"to": str(m.get("to") or ""), "type": str(m.get("type") or "question"),
                            "text": _clip(m.get("text"), 3000)} for m in msgs[:8] if isinstance(m, dict) and m.get("text")]
        req = pr.get("specialist_request")
        if isinstance(req, dict) and res.ok:
            self.request_specialist(mid, req)
        return out

    def decide(self, step, options):
        from .orchestrator import Cancelled
        it = (getattr(self.engine, "st", {}).get(step["id"]) or {}).get("iterations", 1) if self.engine else 1
        fail = bool(step.get("failure"))
        prev = next((ev for ev in reversed(self.r.store.events(self.r.sid)) if ev["type"] == "team.decision.taken"
                     and (ev.get("meta") or {}).get("step") == step["id"]
                     and (ev.get("meta") or {}).get("iteration") == it
                     and bool((ev.get("meta") or {}).get("failure")) == fail), None)
        if prev and prev["meta"].get("choice") in options:      # resumed run: this decision was already taken
            return prev["meta"]["choice"]
        did = f"d_{step['id']}_{it}" + ("_f" if fail else "")
        q = step.get("name") or step["id"]
        if fail:
            q = f"{q}: {step['failure'].get('status')}. What now?"
        d = {"id": did, "step": step["id"], "question": q, "options": list(options), "choice": None,
             "event": threading.Event(), "iteration": it, "failure": fail}
        with self.lock:
            self.decisions[did] = d
            self.r.ev("decision.needed", meta={"decision_id": did, "step": step["id"], "options": list(options),
                                               "text": f"Team decision: {q} ({', '.join(options)})", "team": True})
        while not d["event"].wait(WAIT_SLICE):
            if self.r.cancelled:
                with self.lock:
                    self.decisions.pop(did, None)
                raise Cancelled()
        with self.lock:
            self.decisions.pop(did, None)
        return d["choice"]

    def choose(self, step_id, choice):
        with self.lock:
            d = next((x for x in self.decisions.values() if step_id in (x["step"], x["id"])), None)
            if not d:
                return None, "no decision is waiting for this step"
            if choice not in d["options"]:
                return None, f"choose one of: {', '.join(d['options'])}"
            if d["choice"] is not None:
                return None, "this decision was already taken"
            d["choice"] = choice
            self.r.ev("team.decision.taken", sender="you", meta={"decision_id": d["id"], "step": d["step"], "choice": choice,
                                                                 "iteration": d["iteration"], "failure": d["failure"]})
        d["event"].set()
        return d, None

    def capacity(self, mid):
        return self.slots.get((self.members.get(mid) or {}).get("provider"))

    def on_event(self, etype, meta):
        meta = dict(meta or {})
        text = meta.pop("text", None)
        meta.pop("outputs", None)
        meta.pop("errors", None)
        with self.lock:
            sid = meta.get("step")
            if etype == "step.ready" and sid:
                self.steps[sid] = {"status": "ready", "iteration": meta.get("iteration"), "member": meta.get("member"),
                                   "outcome": None}
            elif etype == "step.dispatched" and sid:
                self.steps.setdefault(sid, {}).update(status="running", member=meta.get("member"),
                                                      iteration=meta.get("iteration"))
                for i in meta.get("inputs") or []:
                    prod = self.step_member.get(i)
                    if prod and prod != meta.get("member"):
                        self.handoffs.append({"at": time.time(), "from": prod, "to": meta.get("member"), "step": sid,
                                              "note": f"output of {i}"})
                self.queue = [q for q in self.queue if q.get("step") != sid]
            elif etype == "step.completed" and sid:
                self.steps.setdefault(sid, {}).update(status="done", outcome=meta.get("outcome"),
                                                      iteration=meta.get("iteration"))
            elif etype in ("step.failed", "workflow.loop_exhausted") and sid:
                self.steps.setdefault(sid, {}).update(status="failed")
            elif etype == "step.skipped" and sid:
                self.steps.setdefault(sid, {}).update(status="skipped")
            elif etype == "step.waiting" and sid:
                self.steps.setdefault(sid, {}).update(status="waiting")
            elif etype == "workflow.queued":
                self.queue.append({"member": meta.get("member"), "step": sid, "reason": meta.get("reason")})
                if meta.get("member") in self.state:
                    self.state[meta["member"]]["state"] = "queued"
            elif etype == "message.delivered":
                self.handoffs.append({"at": time.time(), "from": meta.get("from"), "to": meta.get("to"), "step": sid,
                                      "note": meta.get("type")})
            self.tail.append({"at": time.time(), "text": self.describe(etype, meta)})
            self.tail = self.tail[-60:]
        body = text if (etype.startswith("message.") or etype == "scope_change.requested") else None
        if "reason" in meta and etype != "message.blocked" and not self.keep_text:
            body = ((body or "") + "\n" + str(meta.pop("reason"))).strip()     # may quote an agent's failure text
        self.r.ev("team." + etype, meta=meta, body=_clip(body, 3000) if body else None)

    def describe(self, etype, m):
        nm = self.name
        if etype == "step.dispatched":
            return f"{nm(m.get('member'))} started {m.get('step')} (round {m.get('iteration')})"
        if etype == "step.completed":
            return f"{nm(m.get('member'))} finished {m.get('step')}" + (f": {m['outcome']}" if m.get("outcome") else "")
        if etype == "step.failed":
            return f"{m.get('step')} {m.get('status') or 'failed'}"
        if etype == "step.routed":
            return f"{m.get('from')} sent the work to {m.get('to')} ({m.get('outcome')})"
        if etype == "message.blocked":
            return f"message from {nm(m.get('from'))} to {nm(m.get('to'))} refused: {m.get('reason')}"
        if etype == "message.delivered":
            return f"{nm(m.get('from'))} sent a {m.get('type')} to {nm(m.get('to'))}"
        if etype == "workflow.queued":
            return f"{nm(m.get('member'))} waits for a free {(self.members.get(m.get('member')) or {}).get('provider')} slot"
        if etype == "workflow.loop_exhausted":
            return m.get("reason") or "a revision loop reached its limit"
        if etype == "workflow.completed":
            return f"the workflow ended: {m.get('status')} ({m.get('reason')})"
        return etype.replace(".", " ")

    def note(self, text):
        with self.lock:
            self.tail.append({"at": time.time(), "text": text})

    # ------------------------------------------------------------------ replacement
    def handoff_note(self, mid):
        prev = next((o for o, n in self.replacements.items() if n == mid), None)
        if not prev:
            return ""
        done = [(s, r) for s, r in self.results.items() if self.step_member.get(s) == prev]
        lines = [f"## Handoff: you replace {self.name(prev)} in this team",
                 f"Reason: {self.state[mid].get('handoff_reason') or 'not given'}",
                 "Work that member already finished (keep what is valid; you now own the remaining steps):"]
        for s, r in done[-4:]:
            lines.append(f"### {s}\n{_clip(CONTRACT_BLOCK.sub('', r.text or ''), 2500)}")
        if len(lines) == 3:
            lines.append("(nothing finished yet)")
        return "\n".join(lines)

    def replace(self, old, profile, reason, profile_id):
        with self.lock:
            if old not in self.members:
                return None, "unknown member"
            if self.state[old]["replaced_by"]:
                return None, "this member was already replaced"
            if self.members[old].get("temporary"):
                return None, "a temporary specialist leaves after its assignment; it is not replaced"
            if profile.get("archived"):
                return None, "the replacement profile is archived"
            if profile.get("provider") not in config.AGENTS:
                return None, "the replacement profile has no usable provider"
            n = 1
            while f"{old}-r{n}" in self.members:
                n += 1
            new = f"{old}-r{n}"
            om = next(m for m in self.team["members"] if m["id"] == old)
            nm = {**copy.deepcopy(om), "id": new, "profile_id": profile_id,
                  "profile": copy.deepcopy({k: profile.get(k) for k in T.PROFILE_FIELDS}), "overrides": {},
                  "temporary": False}
            self.team["members"].append(nm)
            self.members[new] = _eff(nm)
            self.state[new] = {"state": "idle", "current_step": None, "replaced_by": None, "model_actual": None,
                               "task_ids": [], "handoff_reason": reason}
            for m in self.team["members"]:          # who reported to the old member now reports to the new one
                if m.get("reports_to") == old:
                    m["reports_to"] = new
            for s in self.team.get("subteams") or []:
                if s.get("lead") == old:
                    s["lead"] = new
            if self.team.get("leader") == old:
                self.team["leader"] = new
            busy = self.state[old]["current_step"]
            self.state[old]["replaced_by"] = new
            if not busy:
                self.state[old]["state"] = "replaced"
        if self.engine:
            self.engine.replace(old, new)       # outside the team lock; the engine shares this replacements dict
        else:
            self.replacements[old] = new
        with self.lock:
            self.r.ev("team.member.replaced", sender="you", meta={
                "old": old, "new": new, "role": om.get("role"), "provider": profile.get("provider"),
                "profile_id": profile_id, "reason": reason, "in_flight_step": busy,
                "note": ("its current step finishes under the old member; every later step goes to the new one"
                         if busy else "every later step goes to the new member")})
        return new, None

    # ------------------------------------------------------------------ temporary specialists
    def depth(self, mid):
        d, cur, seen = 0, mid, set()
        while cur and cur not in seen and (self.members.get(cur) or {}).get("temporary"):
            seen.add(cur)
            d += 1
            cur = next((m.get("reports_to") for m in self.team["members"] if m["id"] == cur), None)
        return d

    def used_specialists(self):
        return sum(1 for s in self.specialists.values() if s["state"] in ("approved", "running", "done", "failed"))

    def specialist_hint(self, mid):
        lim = self.sp_limits
        reg = getattr(self.r.mgr, "teams_registry", None)
        if not reg or self.depth(mid) >= lim["max_depth"] or self.used_specialists() >= lim["max_count"]:
            return ""
        lst = reg.list_profiles(False)
        profs = [p for p in (lst.get("profiles") if isinstance(lst, dict) else lst) or [] if not p.get("archived")][:12]
        if not profs:
            return ""
        return ("If this step needs expertise no member has, you may add \"specialist_request\": {\"profile_id\": "
                "\"<one of the ids below>\", \"assignment\": \"<one bounded assignment>\", \"reason\": \"...\"}. "
                + ("Tarek approves each request. " if lim["policy"] == "ask" else
                   "The team leader's requests within the team limits start at once; others wait for Tarek. ")
                + "A specialist gets only its own profile's tools; asking never widens anyone's permissions.\n"
                + "\n".join(f"- {p['id']}: {p.get('name')} ({p.get('provider')}; {p.get('specialization') or ''})"
                            for p in profs))

    def request_specialist(self, by, req, from_tarek=False):
        reg = getattr(self.r.mgr, "teams_registry", None)
        pid = str(req.get("profile_id") or "")
        lim = self.sp_limits
        try:
            prof = reg.get_profile(pid) if reg and pid else None
        except T.TeamError:
            prof = None
        spid = "sp" + uuid.uuid4().hex[:6]
        rec = {"id": spid, "profile": {"id": pid, "name": (prof or {}).get("name") or pid},
               "provider": (prof or {}).get("provider"), "requested_by": by,
               "assignment": _clip(req.get("assignment"), 2000), "reason": _clip(req.get("reason"), 500),
               "state": "requested", "at": time.time()}
        refuse = None
        with self.lock:
            if not prof or prof.get("archived"):
                refuse = "unknown or archived profile"
            elif not rec["assignment"]:
                refuse = "no assignment given"
            elif self.depth(by) >= lim["max_depth"]:
                refuse = f"a specialist may not add specialists beyond depth {lim['max_depth']}"
            elif self.used_specialists() + sum(1 for s in self.specialists.values() if s["state"] == "requested") >= lim["max_count"]:
                refuse = f"the team limit of {lim['max_count']} specialists is reached"
            elif self.sp_calls >= lim["max_calls"]:
                refuse = f"the team limit of {lim['max_calls']} specialist calls is reached"
            self.specialists[spid] = rec
            if refuse:
                rec["state"] = "refused"
                rec["why"] = refuse
            else:
                rec["full_profile"] = prof
        if refuse:
            self.r.ev("team.specialist.refused", meta={"id": spid, "requested_by": by, "profile_id": pid, "reason": refuse})
            return rec
        auto = from_tarek or (lim["policy"] == "leader_within_limits" and by == self.leader())
        self.r.ev("team.specialist.requested", meta={"id": spid, "requested_by": by, "profile_id": pid, "auto": auto},
                  body=rec["assignment"] + "\n\nReason: " + rec["reason"])
        if auto:
            self.approve_specialist(spid, True, by="you" if from_tarek else by)
        else:
            self.r.ev("decision.needed", meta={"decision_id": spid, "team": True, "text":
                                               f"Temporary specialist {rec['profile']['name']} requested by "
                                               f"{self.name(by)}: approve?"})
        return rec

    def approve_specialist(self, spid, ok, by="you"):
        with self.lock:
            rec = self.specialists.get(spid)
            if not rec or rec["state"] != "requested":
                return None, "no specialist request waits for this id"
            if self.status != "running":
                return None, "the run has ended"
            expired = ok and (time.time() - rec["at"]) / 60 > self.sp_limits["max_minutes"]
            over = None
            if ok and not expired:            # reserve the slot and the call now, under the lock
                if self.used_specialists() >= self.sp_limits["max_count"]:
                    over = f"the team limit of {self.sp_limits['max_count']} specialists is reached"
                elif self.sp_calls >= self.sp_limits["max_calls"]:
                    over = f"the team limit of {self.sp_limits['max_calls']} specialist calls is reached"
            if over:
                rec["state"], rec["why"] = "refused", over
            else:
                rec["state"] = "expired" if expired else ("approved" if ok else "rejected")
                if rec["state"] == "approved":
                    self.sp_calls += 1
            choice = rec["state"]
        self.r.ev("team.decision.taken" if by == "you" else "team.specialist.auto", sender="you" if by == "you" else "router",
                  meta={"decision_id": spid, "specialist": spid, "choice": choice, "by": by})
        if over:
            return rec, over
        if expired:
            return rec, f"the request is older than the team's {self.sp_limits['max_minutes']} minute limit"
        if ok:
            th = threading.Thread(target=self.run_specialist, args=(spid,), daemon=True, name=f"spec-{spid}")
            with self.lock:
                self.spec_threads.append(th)
            th.start()
        return rec, None

    def run_specialist(self, spid):
        from .orchestrator import Cancelled
        rec = self.specialists[spid]
        prof = rec.pop("full_profile")
        by = rec["requested_by"]
        with self.lock:
            n = 1
            while f"tmp{n}" in self.members:
                n += 1
            mid = f"tmp{n}"
            m = {"id": mid, "profile_id": rec["profile"]["id"],
                 "profile": copy.deepcopy({k: prof.get(k) for k in T.PROFILE_FIELDS}),
                 "overrides": {}, "role": "temporary specialist", "reports_to": by if by in self.members else None,
                 "subteam": next((x.get("subteam") for x in self.team["members"] if x["id"] == by), None),
                 "reviews": [], "temporary": True}
            self.team["members"].append(m)
            self.members[mid] = _eff(m)
            self.state[mid] = {"state": "working", "current_step": None, "replaced_by": None, "model_actual": None,
                               "task_ids": []}
            rec.update(state="running", member=mid)
            last = next((self.results[s] for s in reversed(list(self.results)) if self.step_member.get(s) == by), None)
        ctx = (f"## Latest work of {self.name(by)} (who asked for you)\n" + _clip(CONTRACT_BLOCK.sub("", last.text or ""))
               if last else None)
        try:
            res = self.r.call(prof["provider"], f"temporary specialist {prof.get('name')}", "response",
                              "One bounded assignment from the team (you leave the team after it):\n" + rec["assignment"],
                              1, f"spec-{spid}", context=ctx, allow_consult=False, member=self.call_member(mid),
                              perm_override=self.perm)
        except Cancelled:
            with self.lock:
                rec["state"] = "cancelled"
                self.state[mid]["state"] = "failed"
            return
        t = self.r.store.task(res.task_id) or {}
        with self.lock:
            self.state[mid].update(state="done" if res.ok else "failed", model_actual=t.get("model"))
            self.state[mid]["task_ids"].append(res.task_id)
            rec["state"] = "done" if res.ok else "failed"
            rec["task_id"] = res.task_id
        if res.ok and self.engine and by in self.members:
            self.engine.send(mid, by, "evidence", f"Specialist {prof.get('name')} result:\n"
                             + _clip(CONTRACT_BLOCK.sub("", res.text or "")))
        self.r.ev("team.specialist.finished", meta={"id": spid, "member": mid, "status": res.status, "task_id": res.task_id})

    # ------------------------------------------------------------------ the view the screen draws
    def view(self):
        with self.lock:
            mem = []
            for mid, e in self.members.items():
                s = self.state.get(mid) or {}
                st = s.get("state") or "idle"
                if e.get("temporary") and st == "idle":
                    st = "temporary"
                mem.append({"id": mid, "name": e.get("name"), "role": e.get("role"), "provider": e.get("provider"),
                            "model_configured": self.configured_model(mid), "model_actual": s.get("model_actual"),
                            "state": st, "temporary": bool(e.get("temporary")), "current_step": s.get("current_step"),
                            "replaced_by": s.get("replaced_by"), "task_ids": list(s.get("task_ids") or [])})
            return {"session_id": self.r.sid, "status": self.status, "reason": self.reason,
                    "team": {"id": self.snap["team_id"], "name": self.snap["name"], "version": self.snap["version"]},
                    "members": mem,
                    "hierarchy": {"leader": self.team.get("leader"),
                                  "reports_to": {m["id"]: m.get("reports_to") for m in self.team["members"] if m.get("reports_to")},
                                  "subteams": copy.deepcopy(self.team.get("subteams") or [])},
                    "communication": {"mode": commpolicy.mode(self.team), "describe": commpolicy.describe(self.team)},
                    "workflow": {"spec": self.snap["spec"], "steps": copy.deepcopy(self.steps), "current": sorted(self.current),
                                 "default": self.snap.get("default_workflow", False)},
                    "decisions": [{"id": d["id"], "step": d["step"], "question": d["question"], "options": d["options"]}
                                  for d in self.decisions.values() if d["choice"] is None],
                    "specialists": [{k: v for k, v in s.items() if k != "full_profile"} for s in self.specialists.values()],
                    "specialist_limits": dict(self.sp_limits, used_calls=self.sp_calls),
                    "queue": list(self.queue), "handoffs": list(self.handoffs[-80:]), "events_tail": list(self.tail[-40:])}


def run(runner, route):
    """SessionRunner.run_teamrun: execute the pinned team version's workflow on real agents."""
    from .orchestrator import Cancelled
    snap = runner.settings().get("team_run") or {}
    if not (snap.get("spec") or {}).get("steps"):
        runner.ev("team.run.unusable", meta={"note": "this conversation has no pinned team version with steps"})
        return
    tr = TeamRun(runner, copy.deepcopy(snap))
    runner.mgr.team_runs[runner.sid] = tr
    runner.ev("team.run.started", meta={"team_id": snap["team_id"], "version": snap["version"], "name": snap["name"],
                                        "members": len(snap["members"]), "steps": len(snap["spec"]["steps"]),
                                        "default_workflow": snap.get("default_workflow", False),
                                        "note": "the run uses this exact team version; later edits do not change it"})
    eng = workflow.Engine(tr.snap["spec"], tr.team, tr.dispatch, decide=tr.decide, on_event=tr.on_event,
                          capacity=tr.capacity, replacements=tr.replacements, cancelled=lambda: runner.cancelled,
                          max_workers=max(1, int(runner.settings().get("max_parallel", 3))))
    tr.engine = eng
    out = eng.run()
    for th in list(tr.spec_threads):           # an approved specialist finishes before the run is summarised
        th.join(timeout=1800)
    with tr.lock:
        for s in tr.specialists.values():
            if s["state"] == "requested":
                s["state"] = "expired"
                s["why"] = "the run ended before a decision"
        tr.status, tr.reason = out["status"], out["reason"]
        for s in tr.state.values():
            if s["state"] in ("working", "queued", "waiting"):
                s["state"] = "idle"
    view = tr.view()
    spec_meta = [{k: v for k, v in s.items() if k not in ("assignment", "reason", "why")} for s in view["specialists"]]
    if not tr.keep_text:
        view["reason"] = ""
    runner.ev("team.state", meta={**{k: view[k] for k in ("status", "reason", "team", "members", "hierarchy",
                                                           "specialist_limits", "communication")},
                                  "specialists": spec_meta,     # agent-written text stays in event bodies only
                                  "workflow": {"steps": view["workflow"]["steps"], "current": []},
                                  "handoffs": view["handoffs"][-40:], "events_tail": view["events_tail"][-40:]})
    if runner.cancelled:
        raise Cancelled()
    final = next((tr.results[s] for s in reversed(out["deliverables"]) if s in tr.results), None)
    if final:
        runner.set_final(final, "team deliverable")
    else:
        last = next((r for r in reversed(list(tr.results.values())) if r.ok), None)
        if last:
            runner.set_final(last, "team result (the workflow did not reach its delivery step)")
        runner.ev("team.run.incomplete", meta={"status": out["status"], **({"reason": out["reason"]} if tr.keep_text else {})},
                  body=None if tr.keep_text else out["reason"])


def stored_view(store, sid, snap):
    """The run as it was at its end (after a restart, or for a finished run)."""
    last = next((e for e in reversed(store.events(sid)) if e["type"] == "team.state"), None)
    m = (last or {}).get("meta") or {}
    return {"session_id": sid, "status": m.get("status") or "not running", "reason": m.get("reason") or "",
            "team": m.get("team") or {"id": snap.get("team_id"), "name": snap.get("name"), "version": snap.get("version")},
            "members": m.get("members") or [
                {"id": k, "name": e.get("name"), "role": e.get("role"), "provider": e.get("provider"),
                 "model_configured": e.get("model") or "", "model_actual": None, "state": "idle",
                 "temporary": bool(e.get("temporary"))} for k, e in (snap.get("members") or {}).items()],
            "hierarchy": m.get("hierarchy") or {"leader": (snap.get("data") or {}).get("leader")},
            "communication": m.get("communication") or {},
            "workflow": {"spec": snap.get("spec") or {}, "steps": (m.get("workflow") or {}).get("steps") or {}, "current": []},
            "decisions": [], "specialists": m.get("specialists") or [], "specialist_limits": m.get("specialist_limits") or {},
            "queue": [], "handoffs": m.get("handoffs") or [], "events_tail": m.get("events_tail") or []}
