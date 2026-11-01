"""Session orchestration: modes, bounded rounds, independence, human intervention, pause/cancel/resume, verification.

Honesty rules enforced here:
- every agent message comes from a real adapter call (task_id links the message to the process that produced it);
- observed facts (process exit, duration, enforcement, tripwire) are kept apart from the agent's self-report;
- a session is 'verified' only when an agent other than the producer verified the final result against the
  acceptance criteria and the system checks pass; process exit 0 alone never means 'completed';
- blind rounds are built before any blind output exists, so other agents' answers cannot be in a blind brief;
- user messages are applied at the next dispatch boundary (no runtime supports mid-generation input).
"""
import copy
import hashlib
import json
import re
import shutil
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import config, router
from .adapters import CallSpec

PII = re.compile(r"(\b[\w.+-]+@[\w-]+\.[\w.]+\b|\+?\d[\d \-]{8,}\d|\b(salar(y|ies)|iban|passport|national[ _-]?id|iqama|"
                 r"date of birth|dob)\b)", re.I)
CONSULT_NOTE = ("If you genuinely need another agent's input, add to your peer-result block: \"consult\": {\"agent\": "
                "\"claude|codex|agy\", \"question\": \"...\"}. The router decides whether to ask; you cannot call agents yourself.")
TERMINAL = ("completed", "partial", "blocked", "failed", "timeout", "cancelled", "interrupted")


class Cancelled(Exception):
    pass


class Result:
    def __init__(self, task_id, agent, status, text, peer_result, env, reused=False):
        self.task_id, self.agent, self.status, self.text, self.pr, self.env, self.reused = (
            task_id, agent, status, text or "", peer_result or {}, env or {}, reused)

    @property
    def ok(self):
        return self.status in ("completed", "partial")


def classify(env, text):
    tr, ts = env.get("transport") or "", (env.get("task_status") or "")
    if tr == "cancelled":
        return "cancelled"
    if tr == "refused" or ts.startswith("blocked") or tr == "cli_missing":
        return "blocked"
    if tr == "timeout":
        return "timeout"
    if tr == "no_envelope":
        return "failed"
    if tr.startswith("exit_"):
        return "partial" if text.strip() else "failed"
    if "VIOLATION" in (env.get("tripwire") or ""):
        return "failed"
    if ts == "done":
        return "completed"
    if ts == "failed":
        return "failed"
    return "partial"   # partial, timeout_partial, unreported (answered without the contract), missing artifacts


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


class SessionRunner:
    def __init__(self, mgr, sid):
        self.mgr, self.sid, self.store = mgr, sid, mgr.store
        self.paused = False
        self.cancelled = False
        self.synth_now = False
        self.busy = False
        self.handles = {}
        self.inbox = []           # queued user messages (dicts)
        self.lock = threading.RLock()
        self.call_count = 0
        self.resume_ids = {}      # agent -> runtime session id (continuity where safe)

    # ------------------------------------------------------------------ small helpers
    @property
    def s(self):
        return self.store.session(self.sid)

    def ev(self, type, **kw):
        return self.store.add_event(self.sid, type, **kw)

    def settings(self):
        return copy.deepcopy({**config.DEFAULT_SETTINGS, **(self.s["settings"] or {})})

    def wait_boundary(self):
        """Dispatch boundary: honour cancel, pause (no new dispatches) and the call budget."""
        announced = False
        while self.paused and not self.cancelled:
            if not announced:
                self.ev("dispatch.held", meta={"reason": "paused: no new dispatches until you resume"})
                announced = True
            time.sleep(0.4)
        if self.cancelled:
            raise Cancelled()

    def brief(self):
        return self.store.brief(self.sid) or {}

    # ------------------------------------------------------------------ the one way an agent is invoked
    def call(self, agent, role, msg_type, task, round, step_key, context=None, expected=None, recipient=None,
             extra_contract="", allow_consult=False, follow_up=False):
        reuse = self.store.find_step(self.sid, step_key)
        if reuse and not follow_up:
            io = self.store.task_io(self.sid, reuse["id"])
            if io and io.get("result") is not None:
                self.ev("checkpoint.reused", task_id=reuse["id"], round=round, meta={
                    "agent": agent, "step": step_key, "status": reuse["status"],
                    "note": "completed before an interruption; reused, not dispatched again"})
                r = io["result"]
                return Result(reuse["id"], agent, reuse["status"], r.get("text"), r.get("peer_result"), reuse["outcome"], True)
            self.ev("checkpoint.unavailable", round=round, meta={
                "step": step_key, "note": "this step finished before an interruption but its content was not retained "
                                          "(ephemeral session); it is dispatched again"})
        self.wait_boundary()
        st = self.settings()
        s = self.s
        b = self.brief()
        prior = [t for t in self.store.tasks(self.sid) if t["step_key"] == step_key and t["status"] == "interrupted"]
        if prior and (s["settings"].get("external_authorization") or ""):
            # never auto-repeat a possibly completed external action: a person checks first
            self.ev("dispatch.refused", round=round, meta={"step": step_key, "interrupted_task": prior[-1]["id"],
                    "note": "this step was interrupted in a session with external-action authorization; it may already "
                            "have acted. Check the target system, then re-run it explicitly."})
            return Result(prior[-1]["id"], agent, "blocked", "", {}, {"error": "manual check required before re-run"})
        if self.call_count >= int(st.get("max_calls_hard", 40)):
            self.ev("limit.reached", meta={"limit": "max_calls_hard", "value": st.get("max_calls_hard", 40),
                                           "note": "call limit reached; no further dispatches"})
            raise Cancelled()
        self.call_count += 1
        task_id = re.sub(r"[^A-Za-z0-9-]", "-", f"{self.sid[-6:]}-{step_key}-{agent}-{uuid.uuid4().hex[:4]}")[:120]
        updates = self.take_inbox(agent)
        lines = [f"Role in this session: {role}.", "", "## Your task", task]
        if context:
            lines += ["", "## Context provided by the router (only what this task needs)", context]
        if updates:
            lines += ["", "## Updates from Tarek since the session started (apply them)"]
            for u in updates:
                lines.append(f"- [{u['kind']}] {u['text']}")
        lines += ["", f"## Session request (brief v{b.get('version', 1)})", b.get("request", "")]
        if allow_consult:
            lines += ["", CONSULT_NOTE]
        if extra_contract:
            lines += ["", extra_contract]
        brief_json = {"objective": "\n".join(lines),
                      "acceptance": b.get("acceptance") or None,
                      "constraints": "; ".join(x for x in [b.get("constraints") or "",
                                                            "You do not delegate: only the studio router contacts other agents"] if x),
                      "expected_output": expected or None,
                      "inputs": [a["path"] for a in b.get("attachments") or []]}
        brief_json = {k: v for k, v in brief_json.items() if v}
        perm = st["modes"].get(agent, "read")
        self.store.create_task(self.sid, task_id, agent, role, round, step_key, perm, b.get("version", 1))
        self.store.put_task_io(self.sid, task_id, brief=brief_json)
        self.ev("assignment.dispatched", kind="system", sender=recipient or "router", recipient=agent, round=round,
                task_id=task_id, msg_type="assignment", meta={"role": role, "step": step_key, "perm_mode": perm,
                "brief_version": b.get("version", 1), "applied_updates": [u["event_seq"] for u in updates],
                "context_chars": len(context or ""), "has_body": True},
                body={"text": task, "context": context or "", "brief": brief_json})
        for u in updates:
            self.ev("user.applied", task_id=task_id, meta={"message_seq": u["event_seq"], "agent": agent})
        resume = ""
        if follow_up and st.get("resume_sessions") and agent in ("claude", "agy"):
            resume = self.resume_ids.get(agent, "")
        spec = CallSpec(agent=agent, brief=brief_json, task_id=task_id, caller=f"studio-{s['coordinator']}",
                        perm_mode=perm, timeout_s=int(st["timeout_s"]), web=bool(st.get("web")),
                        allow_mcp=list(st["allow_mcp"].get(agent) or []),
                        sensitive_ok=(s["settings"].get("sensitive_authorization") or ""),
                        external_ok=(s["settings"].get("external_authorization") or ""),
                        resume_session=resume, budget_usd=st.get("claude_budget_usd") if agent == "claude" else None)
        t0 = time.time()
        self.store.update_task(task_id, status="running", started=t0)
        usage = {}

        def on_event(e):
            t = e.get("type")
            if t == "runtime.started":
                self.store.update_task(task_id, outcome={"pid": e.get("pid")})
                self.ev("agent.started", kind="runtime", sender=agent, round=round, task_id=task_id,
                        meta={"pid": e.get("pid"), "granularity": e.get("granularity"), "streaming": e.get("streaming")})
            elif t == "runtime.session":
                self.store.update_task(task_id, model=e.get("model"), model_source=e.get("model_source"),
                                       runtime_session=e.get("session_id"))
                if e.get("session_id") and agent in ("claude", "agy"):
                    self.resume_ids[agent] = e["session_id"]
                self.ev("runtime.session", kind="runtime", sender=agent, round=round, task_id=task_id,
                        meta={k: e.get(k) for k in ("model", "model_source", "permission_mode")})
            elif t == "output.chunk":
                self.ev("output.chunk", kind="runtime", sender=agent, round=round, task_id=task_id,
                        meta={"withheld": e.get("withheld"), "count": e.get("count"), "has_body": not e.get("withheld")},
                        body=None if e.get("withheld") else {"text": e.get("text", "")})
            elif t in ("tool.started", "tool.completed", "runtime.denial", "runtime.error", "runtime.reasoning_step"):
                self.ev(t, kind="runtime", sender=agent, round=round, task_id=task_id,
                        meta={k: e.get(k) for k in ("tool", "tool_id", "status", "exit_code", "note")} | {"has_body": True},
                        body={"summary": e.get("summary", ""), "output": e.get("output", "")})
            elif t == "usage":
                usage.update(e.get("usage") or {})
                usage["cost_source"] = e.get("cost_source")
                self.store.update_task(task_id, usage=usage)

        # Codex's Windows sandbox fails when two sandboxed Codex runs start at once (verified 01-Nov: 3 parallel runs all
        # had their shell denied; 3 sequential runs all worked). One Codex slot for the whole service, never a weaker sandbox.
        slot = self.mgr.slots.get(agent)
        if slot and not slot.acquire(blocking=False):
            self.store.update_task(task_id, status="queued")
            self.ev("dispatch.waiting", round=round, task_id=task_id, meta={"agent": agent,
                    "note": "waiting for the Codex sandbox: on this machine only one sandboxed Codex run can start at a time"})
            while not slot.acquire(timeout=0.5):
                if self.cancelled:
                    self.store.update_task(task_id, status="cancelled", ended=time.time())
                    raise Cancelled()
            self.store.update_task(task_id, status="running", started=time.time())
        try:
            try:
                h = self.mgr.adapter.start(spec, on_event)
            except Exception as ex:  # CLI missing, invalid option, startup error
                env = {"transport": "startup_error", "task_status": "failed", "error": f"{type(ex).__name__}: {ex}"}
                h = None
            if h:
                with self.lock:
                    self.handles[task_id] = h
                env = h.wait()
                with self.lock:
                    self.handles.pop(task_id, None)
        finally:
            if slot:
                slot.release()
        text = env.get("result_text") or ""
        pr = env.get("peer_result") or {}
        status = classify(env, text)
        u = {**usage, **{k: v for k, v in (env.get("usage") or {}).items() if k not in ("token_detail",)}}
        self.store.update_task(task_id, status=status, ended=time.time(), enforcement=env.get("enforcement"), usage=u,
                               outcome={k: env.get(k) for k in ("transport", "task_status", "tripwire", "error", "duration_s",
                                                                "workspace", "attempts")})
        self.store.put_task_io(self.sid, task_id, result={"text": text, "peer_result": pr})
        observed = {"transport": env.get("transport"), "duration_s": env.get("duration_s") or int(time.time() - t0),
                    "enforcement": env.get("enforcement"), "tripwire": env.get("tripwire"), "error": env.get("error"),
                    "stderr_tail": (env.get("stderr_tail") or "")[-300:]}
        if text or pr:
            self.ev("agent.message", kind="agent", sender=agent, recipient=recipient or s["coordinator"], round=round,
                    task_id=task_id, msg_type=msg_type, observed=False,
                    meta={"status": status, "self_reported_status": pr.get("status"), "observed": observed, "role": role,
                          "has_body": True},
                    body={"text": text, "peer_result": pr})
        self.ev(f"task.{status}", task_id=task_id, round=round, sender="router", meta={
            "agent": agent, "observed": observed, "self_reported_status": pr.get("status"),
            "note": {"completed": "process ended and the agent reported done (self-report; not yet verified)",
                     "partial": "answer incomplete or without the result contract",
                     "blocked": "refused before or during execution (permission, boundary or missing tool)",
                     "timeout": "time limit reached; the process tree was terminated",
                     "cancelled": "terminated by you", "failed": "the call failed"}.get(status, "")})
        self.register_artifacts(task_id, agent, env)
        res = Result(task_id, agent, status, text, pr, env)
        if allow_consult and isinstance(pr.get("consult"), dict) and status in ("completed", "partial"):
            res = self.consult(res, role, msg_type, task, round, step_key, recipient)
        return res

    def consult(self, res, role, msg_type, task, round, step_key, recipient):
        c = res.pr.get("consult") or {}
        target = (c.get("agent") or "").lower()
        q = (c.get("question") or "").strip()
        if target not in config.AGENTS or target == res.agent or not q:
            self.ev("consult.refused", task_id=res.task_id, meta={"reason": "invalid consult request", "requested": c})
            return res
        if self.call_count + 2 > self.settings().get("max_calls_hard", 40):
            self.ev("consult.refused", task_id=res.task_id, meta={"reason": "call budget reached"})
            return res
        self.ev("consult.routed", task_id=res.task_id, sender="router", recipient=target, meta={
            "from": res.agent, "note": "routed by the studio; the requesting agent did not call anyone itself"})
        ans = self.call(target, f"consulted by {config.AGENT_LABEL[res.agent]}", "question", q, round, step_key + "-consult",
                        recipient=res.agent)
        follow = self.call(res.agent, role, "response", task + "\n\nYou asked another agent a question. Use the answer below "
                           "and give your complete, final answer to the task.", round, step_key + "-after-consult",
                           context=f"### Your question to {config.AGENT_LABEL[target]}\n{q}\n\n### Answer\n{ans.text}",
                           recipient=recipient)
        return follow if follow.ok else res

    def register_artifacts(self, task_id, owner, env):
        for a in env.get("artifacts") or []:
            p = Path(a.get("path") or "")
            ws_root = Path(env.get("workspace") or "")
            try:  # only files inside this task's own ask_peer workspace; never a path the agent merely names
                inside = (bool(env.get("workspace")) and not p.is_symlink()
                          and p.resolve().is_relative_to(ws_root.resolve()))
            except (OSError, ValueError):
                inside = False
            if a.get("exists") and p.is_file() and not inside:
                self.ev("artifact.rejected", task_id=task_id, meta={"path": str(p), "owner": owner,
                        "note": "file outside the task workspace: not imported"})
                continue
            if not a.get("exists") or not p.is_file():
                self.ev("artifact.missing", task_id=task_id, meta={"path": str(p), "owner": owner,
                        "note": "the agent reported this file but it does not exist"})
                continue
            self.save_deliverable(task_id, owner, p.name, p.read_bytes(), kind="agent file", src=str(p))

    def save_deliverable(self, task_id, owner, name, data: bytes, kind="file", src=""):
        name = re.sub(r"[^\w.\- ]", "_", name)[:120] or "file"
        v = self.store.next_version(self.sid, name)
        d = config.DATA / "deliverables" / self.sid
        d.mkdir(parents=True, exist_ok=True)
        path = d / f"v{v}-{name}"
        path.write_bytes(data)
        try:
            pii = bool(PII.search(data[:200000].decode("utf-8", errors="ignore")))
        except Exception:
            pii = False
        aid = self.store.add_artifact(self.sid, task_id, owner, name, v, path, sha256(path), path.stat().st_size,
                                      "not verified", pii, kind)
        self.ev("artifact.created", task_id=task_id, meta={"artifact_id": aid, "name": name, "version": v, "owner": owner,
                "pii": pii, "kind": kind, "source_path": src, "bytes": path.stat().st_size})
        return aid

    # ------------------------------------------------------------------ user participation
    def take_inbox(self, agent):
        with self.lock:
            coord = self.s["coordinator"]
            mine = [m for m in self.inbox if m["target"] in (agent, "all") or (m["target"] == "coordinator" and agent == coord)]
            self.inbox = [m for m in self.inbox if m not in mine]
        return mine

    def post_user(self, target, kind, text, reply_to=None):
        e = self.ev("user.message", kind="user", sender="you", recipient=target, msg_type=kind,
                    meta={"reply_to": reply_to, "kind": kind, "has_body": True}, body={"text": text})
        item = {"target": target, "kind": kind, "text": text, "reply_to": reply_to, "event_seq": e["seq"]}
        running = [t["id"] for t in self.store.tasks(self.sid) if t["status"] == "running"]
        with self.lock:
            self.inbox.append(item)
        self.ev("user.queued", meta={"message_seq": e["seq"], "target": target, "in_flight": running,
                "note": "queued for the next dispatch boundary; calls already running cannot receive it (no runtime "
                        "supports mid-generation input)" if running else "queued; it will be sent with the next dispatch"})
        if not self.busy:
            self.start(follow_up=True)
        return e

    def update_brief(self, constraints=None, acceptance=None):
        b = self.brief()
        nb = dict(b)
        if constraints is not None:
            nb["constraints"] = constraints
        if acceptance is not None:
            nb["acceptance"] = acceptance
        v = (b.get("version") or 1) + 1
        nb.pop("version", None)
        self.store.put_brief(self.sid, v, nb)
        inflight = [t for t in self.store.tasks(self.sid) if t["status"] == "running"]
        done = [t for t in self.store.tasks(self.sid) if t["status"] in TERMINAL]
        changed = (["constraints"] if constraints is not None else []) + (["acceptance"] if acceptance is not None else [])
        self.ev("brief.updated", meta={"version": v, "changed": changed,
                "in_flight_affected": [{"task": t["id"], "agent": t["agent"], "brief_version": t["brief_version"]} for t in inflight],
                "completed_kept": len(done),
                "note": "calls already running finish with their original brief and are labelled with it; completed work "
                        "is kept, not discarded; new dispatches and the final verification use the new version",
                "has_body": True}, body={"constraints": nb.get("constraints"), "acceptance": nb.get("acceptance")})
        return v

    # ------------------------------------------------------------------ control
    def pause(self):
        self.paused = True
        running = [t["id"] for t in self.store.tasks(self.sid) if t["status"] == "running"]
        self.store.update_session(self.sid, status="paused")
        self.ev("control.paused", sender="you", meta={"running_continue": running,
                "note": "no new dispatches; calls already running continue to completion"})

    def resume(self):
        tasks = self.store.tasks(self.sid)
        running = [t["id"] for t in tasks if t["status"] == "running" and t["id"] in self.handles]
        lost = [t["id"] for t in tasks if t["status"] == "running" and t["id"] not in self.handles]
        for t in lost:
            self.store.update_task(t, status="interrupted")
        self.paused = False
        self.ev("control.resumed", sender="you", meta={
            "checkpoint": {"completed_steps": sorted({t["step_key"] for t in tasks if t["status"] in ("completed", "partial")}),
                           "still_running": running, "marked_interrupted": lost}})
        if self.s["status"] in ("interrupted", "paused") and not self.busy:
            self.start()
        elif self.busy:
            self.store.update_session(self.sid, status="running")

    def cancel(self):
        self.cancelled = True
        self.paused = False
        with self.lock:
            hs = dict(self.handles)
        for tid, h in hs.items():
            h.cancel()
        self.ev("control.cancelled", sender="you", meta={"terminated": list(hs),
                "note": "owned processes terminated (process tree); completed work is kept and reported as partial"})
        if not self.busy:
            self.finalize(cancelled=True)

    def request_synthesis(self):
        self.synth_now = True
        self.ev("control.synthesis_requested", sender="you", meta={"note": "remaining rounds are skipped at the next boundary"})
        if not self.busy:
            self.start(follow_up=True, synth_only=True)

    # ------------------------------------------------------------------ lifecycle
    def start(self, follow_up=False, synth_only=False):
        if self.busy:
            return
        self.busy = True
        self.cancelled = False
        threading.Thread(target=self._run, args=(follow_up, synth_only), daemon=True).start()

    def _run(self, follow_up, synth_only):
        self.store.update_session(self.sid, status="running")
        try:
            if synth_only:
                self.synthesize_existing()
            elif follow_up:
                self.run_followups()
            else:
                self.run_pattern()
            self.finalize()
        except Cancelled:
            self.finalize(cancelled=True)
        except Exception as ex:
            self.ev("session.error", meta={"error": f"{type(ex).__name__}: {ex}"})
            self.store.diag("session error", s=self.sid, err=str(ex))
            self.finalize(error=str(ex))
        finally:
            self.busy = False
            if self.inbox and not self.cancelled:
                self.start(follow_up=True)

    def run_pattern(self):
        route = self.s["routing"]
        p = route["pattern"]
        getattr(self, "run_" + p)(route)

    # ------------------------------------------------------------------ patterns
    def results_block(self, results, label):
        out = []
        for r in results:
            out.append(f"### {label} from {config.AGENT_LABEL[r.agent]} (status: {r.status})\n{r.text.strip() or '(no answer: ' + r.status + ')'}")
        return "\n\n".join(out)

    def set_final(self, res, label):
        self.final = res
        self.final_label = label

    def run_direct(self, route):
        a = route["coordinator"]
        r = self.call(a, "executor (direct)", "response", "Complete the session request below.", 1, "direct", allow_consult=False)
        self.set_final(r, "direct answer")

    def run_handoff(self, route):
        coord = route["coordinator"]
        ex = next(a for a in route["participants"] if a != coord)
        r = self.call(ex, "executor (handoff)", "proposal", "Complete the session request below.", 1, "handoff-exec")
        self.set_final(r, f"answer by {config.AGENT_LABEL[ex]}")
        if r.ok:
            self.verify(coord, r, 2)

    def run_review(self, route):
        parts = route["participants"]
        coord = route["coordinator"]
        st = self.settings()
        # Round 1: blind. Briefs are built here, before any round-1 output exists.
        task = ("Solve the session request independently. You are one of several independent assessors; you will not "
                "see the others' work until this round is complete. Show your evidence and calculations.")
        r1 = self.parallel([(a, "independent assessor", "proposal", task, 1, f"r1-{a}") for a in parts], st)
        self.ev("round.completed", round=1, meta={"label": "independent assessments complete",
                "statuses": {r.agent: r.status for r in r1}})
        usable = [r for r in r1 if r.ok]
        r2 = []
        if len(usable) >= 2 and not self.synth_now:
            jobs = []
            for a in [r.agent for r in usable]:
                others = [r for r in usable if r.agent != a]
                mine = next(r for r in usable if r.agent == a)
                ctx = (self.results_block([mine], "Your round-1 answer") + "\n\n" + self.results_block(others, "Independent answer"))
                jobs.append((a, "comparison reviewer", "critique",
                             "Compare your round-1 answer with the other independent answers. Identify errors in either, "
                             "resolve disagreements by checking the sources, and give your corrected answer. Add to your "
                             "peer-result block: \"position\": \"agree\" or \"object\", and \"objections\": [...].",
                             2, f"r2-{a}", ctx))
            r2 = self.parallel(jobs, st)
            self.ev("round.completed", round=2, meta={"label": "comparison complete", "positions": {
                r.agent: r.pr.get("position") for r in r2}})
        self.synthesize(coord, r1, r2, 3)

    def run_discussion(self, route):
        coord = route["coordinator"]
        resp = [a for a in route["participants"] if a != coord]
        st = self.settings()
        prop = self.call(coord, "proposer", "proposal", "Make a concrete proposal that answers the session request.", 1, "d1-proposal",
                         allow_consult=True)
        history = [prop]
        unresolved = []
        rnd = 1
        while rnd < int(st["max_rounds"]) and prop.ok and not self.synth_now:
            rnd += 1
            ctx = self.results_block([prop], "Current proposal")
            crit = self.parallel([(a, "respondent", "critique",
                                   "Critique the current proposal. Check its facts against the sources. Add to your peer-result "
                                   "block: \"position\": \"agree\" or \"object\", and \"objections\": [specific, checkable points].",
                                   rnd, f"d{rnd}-critique-{a}", ctx) for a in resp], st)
            history += crit
            objecting = [c for c in crit if c.ok and str(c.pr.get("position", "")).lower() != "agree"]
            unresolved = [f"{config.AGENT_LABEL[c.agent]}: {o}" for c in objecting for o in (c.pr.get("objections") or ["objects (no detail)"])]
            self.ev("round.completed", round=rnd, meta={"label": "critique round complete", "positions": {
                c.agent: c.pr.get("position") or c.status for c in crit}})
            if not objecting:
                self.ev("discussion.converged", round=rnd, meta={"note": "every respondent agreed"})
                break
            if rnd >= int(st["max_rounds"]) or self.synth_now:
                break
            prop = self.call(coord, "proposer", "response", "Respond to the objections below: accept, reject with evidence, "
                             "and give your revised proposal.", rnd, f"d{rnd}-response",
                             context=self.results_block(objecting, "Objection"), allow_consult=True)
            history.append(prop)
        if unresolved:
            self.ev("discussion.limit", meta={"note": "stopped with unresolved objections (round limit or synthesis requested)",
                                              "unresolved": unresolved})
        self.unresolved_extra = unresolved
        dec = self.call(coord, "decision owner", "decision",
                        "Write the final decision. State which objections you accepted, which remain unresolved and why.",
                        rnd + 1, "decision", context=self.results_block(history, "Discussion message"))
        self.set_final(dec, "decision")
        if dec.ok:
            self.verify(route.get("verifier") or resp[0], dec, rnd + 2)

    def run_team(self, route):
        coord = route["coordinator"]
        st = self.settings()
        avail = ", ".join(route["participants"])
        plan = self.call(coord, "coordinator (planning)", "assignment",
                         "Split the session request into 2 to 4 bounded workstreams. Add to your peer-result block: "
                         "\"workstreams\": [{\"id\": \"w1\", \"owner\": \"claude|codex|agy\", \"objective\": \"...\", "
                         f"\"acceptance\": \"...\"}}]. Available owners: {avail}. Choose owners by capability "
                         "(codex: calculations, code, data; claude: writing, judgement, Microsoft 365; agy: images, review). "
                         "Do not do the workstreams yourself.", 1, "team-plan")
        ws = plan.pr.get("workstreams") if isinstance(plan.pr.get("workstreams"), list) else []
        ws = [w for w in ws if isinstance(w, dict) and w.get("owner") in config.AGENTS and w.get("objective")][:4]
        for i, w in enumerate(ws):  # the id is agent-controlled: never let it reach a task id or file name
            w["id"] = f"w{i + 1}"
        if not ws:
            self.ev("plan.unusable", task_id=plan.task_id, meta={"note": "the coordinator's plan had no valid workstreams; "
                                                                         "the coordinator executes the request as one workstream"})
            ws = [{"id": "w1", "owner": coord, "objective": "Complete the session request.", "acceptance": ""}]
        self.ev("plan.accepted", task_id=plan.task_id, meta={"workstreams": ws, "note": "assignments below come from this plan"})
        outs = self.parallel([(w["owner"], f"workstream owner ({w['id']})", "response",
                               f"Workstream {w['id']}: {w['objective']}" + (f"\nAcceptance for this workstream: {w['acceptance']}" if w.get("acceptance") else ""),
                               2, f"team-{w['id']}") for w in ws], st, recipient=coord)
        self.ev("round.completed", round=2, meta={"label": "workstreams complete", "statuses": {
            f"{w['id']}:{r.agent}": r.status for w, r in zip(ws, outs)}})
        integ = self.call(coord, "coordinator (integration)", "decision",
                          "Integrate the workstream results into one deliverable that meets the acceptance criteria. Name any "
                          "workstream that failed or is incomplete.", 3, "team-integrate",
                          context=self.results_block(outs, "Workstream result"))
        self.set_final(integ, "integrated deliverable")
        if integ.ok:
            self.verify(route.get("verifier") or next(a for a in route["participants"] if a != coord), integ, 4)

    def parallel(self, jobs, st, recipient=None):
        """jobs: (agent, role, msg_type, task, round, step_key[, context]). Bounded by max_parallel."""
        def run(j):
            a, role, mt, task, rnd, key = j[:6]
            ctx = j[6] if len(j) > 6 else None
            return self.call(a, role, mt, task, rnd, key, context=ctx, recipient=recipient)
        with ThreadPoolExecutor(max_workers=max(1, int(st["max_parallel"]))) as ex:
            futs = [ex.submit(run, j) for j in jobs]
            out = []
            for f in futs:
                try:
                    out.append(f.result())
                except Cancelled:
                    raise
        return out

    def synthesize(self, coord, r1, r2, rnd):
        ctx = self.results_block(r1, "Independent round-1 answer")
        if r2:
            ctx += "\n\n" + self.results_block(r2, "Round-2 comparison")
        syn = self.call(coord, "coordinator (synthesis)", "decision",
                        "Write the one consolidated final deliverable for the session request from the material below. "
                        "Where agents disagree, settle it by the sources and say how; list anything unresolved.",
                        rnd, "synthesis", context=ctx)
        self.set_final(syn, "consolidated deliverable")
        route = self.s["routing"]
        if syn.ok:
            self.verify(route.get("verifier") or next(a for a in config.AGENTS if a != coord), syn, rnd + 1)

    def synthesize_existing(self):
        """User-requested synthesis on an idle session: uses existing results, never re-runs completed work."""
        route = self.s["routing"]
        coord = route["coordinator"]
        msgs = [e for e in self.store.events(self.sid) if e["type"] == "agent.message" and e.get("body")]
        ctx = "\n\n".join(f"### {config.AGENT_LABEL.get(e['sender'], e['sender'])} ({e['msg_type']}, round {e['round']})\n"
                          f"{e['body'].get('text', '')}" for e in msgs[-12:])
        syn = self.call(coord, "coordinator (synthesis)", "decision", "Write the consolidated final deliverable from the "
                        "session so far, applying every update from Tarek.", 90, f"synthesis-{int(time.time())}", context=ctx,
                        follow_up=True)
        self.set_final(syn, "consolidated deliverable")
        if syn.ok and route["pattern"] != "direct":
            self.verify(route.get("verifier") or next(a for a in config.AGENTS if a != coord), syn, 91)

    def run_followups(self):
        """Idle session + new user message: the addressed agent answers (with continuity where safe)."""
        with self.lock:
            items = list(self.inbox)
        if not items:
            return
        coord = self.s["coordinator"]
        for it in items:
            target = coord if it["target"] in ("coordinator", "all") else it["target"]
            if it not in self.inbox:
                continue
            ctx = ""
            if it.get("reply_to"):
                ref = next((e for e in self.store.events(self.sid, after=int(it["reply_to"]) - 1, limit=1)), None)
                if ref and ref.get("body"):
                    ctx = f"### The message Tarek refers to ({config.AGENT_LABEL.get(ref['sender'], ref['sender'])})\n{ref['body'].get('text', '')}"
            final = getattr(self, "final", None)
            if final and final.text and not ctx:
                ctx = f"### Current final result\n{final.text[:6000]}"
            r = self.call(target, "follow-up", "response", "Respond to Tarek's message in the updates section. If it changes "
                          "the deliverable, give the revised deliverable in full.", 50, f"follow-{it['event_seq']}",
                          context=ctx, follow_up=True)
            if r.ok and it["kind"] in ("correction", "constraint", "message", "source") and target == coord:
                self.set_final(r, "revised by follow-up")

    # ------------------------------------------------------------------ verification and final result
    def verify(self, verifier, res, rnd):
        if verifier == res.agent:
            verifier = next(a for a in config.AGENTS if a != res.agent)
        b = self.brief()
        v = self.call(verifier, "independent verifier", "verification",
                      "Verify the deliverable below against the acceptance criteria and the sources. Recompute any number "
                      "you can. Add to your peer-result block: \"verdict\": \"PASS\" or \"FAIL\", and \"criteria\": "
                      "[{\"criterion\": \"...\", \"met\": true, \"evidence\": \"...\"}].", rnd, f"verify-{res.task_id[-4:]}",
                      context=f"### Deliverable by {config.AGENT_LABEL[res.agent]}\n{res.text}\n\n### Acceptance criteria\n"
                              f"{b.get('acceptance') or '(none given: check correctness against the request and sources)'}")
        self.verification = v

    def finalize(self, cancelled=False, error=None):
        cancelled = cancelled or self.cancelled     # a run that returned after a user cancel is still a cancelled session
        s = self.s
        tasks = self.store.tasks(self.sid)
        final = getattr(self, "final", None)
        ver = getattr(self, "verification", None)
        verdict = str((ver.pr.get("verdict") if ver else "") or "").upper()
        tripwire_bad = [t["id"] for t in tasks if "VIOLATION" in str((t["outcome"] or {}).get("tripwire") or "")]
        issues = []
        for t in tasks:
            if t["status"] in ("blocked", "failed", "timeout", "cancelled", "interrupted"):
                issues.append(f"{config.AGENT_LABEL[t['agent']]} {t['role']}: {t['status']}"
                              + (f" ({(t['outcome'] or {}).get('error')})" if (t['outcome'] or {}).get("error") else ""))
        if final:
            issues += [f"{config.AGENT_LABEL[final.agent]} reports unresolved: {u}" for u in (final.pr.get("unresolved") or [])]
        if ver:
            issues += [f"verifier: criterion not met: {c.get('criterion')} ({c.get('evidence', '')})"
                       for c in ver.pr.get("criteria") or [] if isinstance(c, dict) and not c.get("met")]
        issues += getattr(self, "unresolved_extra", []) or []
        issues += [f"input files changed during task {t}" for t in tripwire_bad]
        if cancelled:
            status = "cancelled"
        elif error:
            status = "failed"
        elif not final:
            status = "blocked" if any(t["status"] == "blocked" for t in tasks) else "failed"
        elif final.status in ("blocked", "failed", "timeout"):
            status = final.status if final.status != "timeout" else "partial"
        elif s["routing"].get("pattern") == "direct" or not ver:
            status = "completed_unverified" if final.status == "completed" else "partial"
        elif verdict == "PASS" and final.status == "completed" and not tripwire_bad and ver.ok:
            status = "verified"
        else:
            status = "partial"
        usage = {}
        for t in tasks:
            u = t["usage"] or {}
            agg = usage.setdefault(t["agent"], {"calls": 0, "cost_usd": 0.0, "tokens": 0, "cost_reported": False})
            agg["calls"] += 1
            if u.get("total_cost_usd") is not None:
                agg["cost_usd"] = round(agg["cost_usd"] + float(u["total_cost_usd"]), 4)
                agg["cost_reported"] = True
            tok = u.get("tokens")
            if isinstance(tok, dict):
                tok = (tok.get("input_tokens") or 0) + (tok.get("output_tokens") or 0) + (tok.get("cache_read_input_tokens") or 0) + (tok.get("cache_creation_input_tokens") or 0)
            if isinstance(u.get("usage"), dict):
                tok = u["usage"].get("total_tokens") or tok
            if isinstance(tok, (int, float)):
                agg["tokens"] += int(tok)
        final_aid = None
        if final and final.text:
            final_aid = self.save_deliverable(final.task_id, final.agent, "final_result.md", final.text.encode("utf-8"),
                                              kind="final result")
            # only the verified deliverable carries the verdict; other files keep their own status
            self.store.set_artifact_verification(self.sid, "verified" if status == "verified" else (
                "verification failed" if verdict == "FAIL" else "not verified"), task_id=final.task_id)
        outcome = {"status": status, "final_task": final.task_id if final else None, "final_agent": final.agent if final else None,
                   "final_label": getattr(self, "final_label", None), "final_artifact": final_aid,
                   "verification": {"by": ver.agent, "task": ver.task_id, "verdict": verdict or "none",
                                    "criteria": ver.pr.get("criteria") or [], "status": ver.status} if ver else None,
                   "system_checks": {"tripwire_violations": tripwire_bad, "tasks": len(tasks),
                                     "task_statuses": {t["id"]: t["status"] for t in tasks}},
                   "unresolved": issues, "usage": usage, "error": error}
        self.store.update_session(self.sid, status=status, outcome=outcome)
        self.ev("final.result", meta={"status": status, "has_body": True, "verdict": verdict or "none",
                "final_task": outcome["final_task"]},
                body={"text": final.text if final else "", "outcome": outcome})


class Manager:
    def __init__(self, store, adapter):
        self.store, self.adapter = store, adapter
        self.runners = {}
        self.slots = {"codex": threading.Semaphore(1)}   # service-wide: see the Codex sandbox note in SessionRunner.call

    def runner(self, sid):
        if sid not in self.runners:
            self.runners[sid] = SessionRunner(self, sid)
        return self.runners[sid]

    def create(self, request, mode="auto", coordinator="auto", constraints="", acceptance="", attachments=(),
               settings=None, sensitive=False, retention=None, title=None, confirmed=False):
        st = copy.deepcopy({**config.DEFAULT_SETTINGS, **(settings or {})})
        route = router.decide(request, attachments, mode, coordinator, constraints, acceptance)
        if mode == "direct" and coordinator in config.AGENTS:
            route.update(pattern="direct", coordinator=coordinator, participants=[coordinator],
                         roles={coordinator: "executor"}, verifier=None)
        retention = retention or ("ephemeral" if sensitive else "persist")
        title = title or ("Sensitive session" if sensitive and retention == "ephemeral" else (request.strip().splitlines() or ["Session"])[0][:80])
        sid = self.store.create_session(title, route["pattern"], route["coordinator"], retention, sensitive, st,
                                        fixture=getattr(self.adapter, "is_fixture", False))
        self.store.put_brief(sid, 1, {"request": request, "constraints": constraints, "acceptance": acceptance,
                                      "attachments": list(attachments)})
        planned = router.planned_calls(route, st)
        route["planned_calls"] = planned
        self.store.update_session(sid, routing=route)
        self.store.add_event(sid, "session.created", meta={"mode_requested": mode, "coordinator_requested": coordinator,
                             "retention": retention, "sensitive": sensitive,
                             "fixture": getattr(self.adapter, "is_fixture", False),
                             "content_note": "conversation content is kept in memory only and lost on restart"
                                             if retention == "ephemeral" else "conversation content is stored locally"})
        self.store.add_event(sid, "session.routed", meta={**route, "has_body": False})
        if planned > int(st["confirm_calls"]) and not confirmed:
            self.store.update_session(sid, status="awaiting_confirmation")
            self.store.add_event(sid, "confirmation.required", meta={
                "planned_calls": planned, "threshold": st["confirm_calls"],
                "note": "planned agent calls exceed your confirmation threshold; this is a call count, not a cost estimate"})
        else:
            self.runner(sid).start()
        return sid

    def confirm(self, sid):
        s = self.store.session(sid)
        if s and s["status"] == "awaiting_confirmation":
            self.store.add_event(sid, "confirmation.given", sender="you")
            self.runner(sid).start()

    def recover(self):
        """After a restart: running sessions become 'interrupted'; nothing is re-dispatched automatically."""
        import subprocess
        for s in self.store.sessions(limit=1000):
            if s["status"] not in ("running", "paused", "created"):
                continue
            notes = []
            for t in self.store.tasks(s["id"]):
                if t["status"] not in ("running", "queued"):
                    continue
                pid = (t["outcome"] or {}).get("pid")
                found = self.find_log(t["id"])
                if found:
                    notes.append(f"{t['id']}: ask_peer logged '{found.get('task_status')}' after the studio stopped; "
                                 "its answer was not captured")
                else:
                    notes.append(f"{t['id']}: process state unknown when the studio stopped")
                if pid:
                    out = subprocess.run(["powershell", "-NoProfile", "-Command",
                                          f"(Get-CimInstance Win32_Process -Filter 'ProcessId={int(pid)}').CommandLine"],
                                         capture_output=True, text=True, creationflags=0x08000000).stdout
                    if t["id"] in (out or ""):
                        subprocess.run(["taskkill", "/T", "/F", "/PID", str(int(pid))], capture_output=True, creationflags=0x08000000)
                        notes.append(f"{t['id']}: orphaned process tree {pid} terminated (owned by this session)")
                self.store.update_task(t["id"], status="interrupted")
            self.store.update_session(s["id"], status="interrupted")
            self.store.add_event(s["id"], "session.interrupted", meta={
                "notes": notes, "content_available": s["content_available"],
                "note": "the studio restarted; resume continues from the last checkpoint (completed steps are reused, not re-run)"
                        + ("" if s["content_available"] else "; this ephemeral session lost its content, so recovery is limited")})

    def find_log(self, task_id):
        for p in sorted(config.TEAM_LOGS.glob("*.jsonl"))[-2:]:
            for line in open(p, encoding="utf-8", errors="ignore"):
                if task_id in line:
                    try:
                        return json.loads(line)
                    except ValueError:
                        pass
        return None
