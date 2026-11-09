"""Executable workflow: one JSON spec drives both the visual designer and the run.

Pure module (no FastAPI, no store, no agents). The orchestrator wires Engine to real agent calls through callbacks:
dispatch(step, member_id, context) runs one step on one agent, decide(step, options) asks Tarek, capacity(member_id)
limits concurrency per provider, on_event(type, meta) feeds the UI.

Spec (version 1):
  {version: 1,
   steps: [{id, name, kind: task|review|decision|deliver, assignee: "<member id>" | "role:<role>",
            inputs: [step ids whose OUTPUT this step receives], after: [prerequisite step ids, no output passed],
            outputs: [names], acceptance, share: bool, handoff: bool,
            on: {pass|fail|insufficient|default|exhausted|<decision option>: step id | "end"},
            max_iterations (default 3), timeout_s, on_failure: stop|skip|ask}],
   complete_when: "all_deliver" | "step:<id>", limits: {max_total_steps (default 40), max_minutes},
   layout: {step id: {x, y}}  (kept verbatim, never read by the engine)}

Execution model (documented because the designer must draw the same thing that runs):
- Dependencies of a step = its `after` + `inputs` (explicit) + every step that routes to it FORWARD through `on`
  (implicit). A route S -> T is a back edge (a loop) when T == S or T is already upstream of S; every other route
  is forward. Back edges are never dependencies, so loops never deadlock.
- When a step finishes with outcome o: if `on` has o (or "default"), only that target is released ("end" releases
  nothing and ends the path). Otherwise all its dependents are released.
- A step is READY when it is pending and every dependency has finished and released it; ready steps start in
  parallel (bounded pool), in spec order. Steps with no dependencies start the run.
- A back-edge route re-enters the target: the target and everything downstream of it are reset to pending (their
  in-flight results become stale), the target starts again with the router's text as `feedback`, and the rest
  re-runs as its dependencies finish again (Draft -> Review(fail) -> Draft -> Review -> Deliver).
- Every execution increments the step's iteration. A step about to run beyond max_iterations is exhausted:
  emit workflow.loop_exhausted, then follow `on.exhausted` of that step, else of the step that routed to it, else
  stop that path.
- A failed/blocked/timeout dispatch follows on_failure: stop (default) stops the run; skip marks it skipped and
  goes to on.default (or releases its dependents); ask calls decide(step, ["retry", "skip", "stop"]).
- Decision steps are not dispatched: decide(step, options) picks an option (options = keys of `on` other than
  default and exhausted) and the run follows it.
- The run ends when nothing is ready or running, at complete_when "step:<id>", at limits, on cancel or on stop.
"""
from __future__ import annotations

import copy
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

from . import commpolicy

VERSION = 1
END = "end"
TAREK = commpolicy.TAREK
KINDS = ("task", "review", "decision", "deliver")
ON_FAILURE = ("stop", "skip", "ask")
FAIL_STATUSES = ("failed", "blocked", "timeout")
RESULT_STATUSES = ("completed",) + FAIL_STATUSES + ("cancelled",)
RESERVED_ON_KEYS = ("default", "exhausted")
DEFAULT_MAX_ITERATIONS = 3
DEFAULT_MAX_TOTAL_STEPS = 40
DEFAULT_MAX_WORKERS = 6

EVENT_TYPES = (
    "workflow.started", "step.ready", "step.waiting", "workflow.queued", "step.dispatched", "step.completed",
    "step.failed", "step.routed", "step.skipped", "step.inputs_withheld", "decision.waiting", "decision.taken",
    "workflow.loop_exhausted", "workflow.completed", "message.delivered", "message.blocked",
    "scope_change.requested",
)


# ---------------------------------------------------------------- spec helpers
def normalize_spec(spec):
    """Deep copy with defaults filled in. Unknown keys (including layout) are kept verbatim."""
    out = copy.deepcopy(spec or {})
    out.setdefault("version", VERSION)
    out.setdefault("complete_when", "all_deliver")
    limits = out.setdefault("limits", {}) or {}
    out["limits"] = limits
    limits.setdefault("max_total_steps", DEFAULT_MAX_TOTAL_STEPS)
    steps = out.get("steps")
    if not isinstance(steps, list):
        out["steps"] = steps = []
    for s in steps:
        if not isinstance(s, dict):
            continue
        s.setdefault("kind", "task")
        for k in ("inputs", "after", "outputs"):
            if s.get(k) is None:
                s[k] = []
        if s.get("on") is None:
            s["on"] = {}
        s.setdefault("max_iterations", DEFAULT_MAX_ITERATIONS)
        s.setdefault("on_failure", "stop")
        s.setdefault("share", False)
        s.setdefault("name", s.get("id"))
    return out


def step_options(step):
    """Decision options: keys of `on` other than default and exhausted."""
    return [k for k in (step.get("on") or {}) if k not in RESERVED_ON_KEYS]


def resolve_assignee(step, team, overrides=None):
    """Member id for a step. "role:<name>" -> first member holding that role (case-insensitive).
    overrides = {old member id: new member id}, applied after resolution (chains followed, loops ignored)."""
    a = (step or {}).get("assignee")
    if (step or {}).get("kind") == "decision" and not a:
        return TAREK
    if not a:
        return None
    mem = commpolicy.members(team)
    if isinstance(a, str) and a.startswith("role:"):
        role = a[5:].strip().casefold()
        found = next((m["id"] for m in (team or {}).get("members") or []
                      if isinstance(m, dict) and (m.get("role") or "").casefold() == role and m.get("id")), None)
    elif a == TAREK or a in mem:
        found = a
    else:
        found = None
    if found is None:
        return None
    seen = {found}
    for _ in range(len(overrides or {}) + 1):
        nxt = (overrides or {}).get(found)
        if not nxt or nxt in seen:
            break
        seen.add(nxt)
        found = nxt
    return found


class _Graph:
    """Dependency graph of a spec: explicit deps, implicit (forward route) deps, back edges."""

    def __init__(self, spec):
        steps = [s for s in spec.get("steps") or [] if isinstance(s, dict) and s.get("id")]
        self.order = []
        self.by_id = {}
        for s in steps:
            if s["id"] not in self.by_id:
                self.order.append(s["id"])
                self.by_id[s["id"]] = s
        self.index = {sid: i for i, sid in enumerate(self.order)}
        self.explicit = {}
        for sid in self.order:
            s = self.by_id[sid]
            deps = []
            for d in list(s.get("after") or []) + list(s.get("inputs") or []):
                if d in self.by_id and d not in deps:
                    deps.append(d)
            self.explicit[sid] = deps
        self.deps = {sid: list(self.explicit[sid]) for sid in self.order}
        self.implicit = {sid: [] for sid in self.order}
        self.back_edges = set()
        for sid in self.order:
            for target in (self.by_id[sid].get("on") or {}).values():
                if target not in self.by_id:
                    continue
                if target == sid or target in self.ancestors(sid):
                    self.back_edges.add((sid, target))
                elif sid not in self.deps[target]:
                    self.deps[target].append(sid)
                    self.implicit[target].append(sid)
        self.dependents = {sid: [] for sid in self.order}
        for sid in self.order:
            for d in self.deps[sid]:
                self.dependents[d].append(sid)

    def ancestors(self, sid):
        seen, stack = set(), list(self.deps.get(sid, []))
        while stack:
            d = stack.pop()
            if d in seen:
                continue
            seen.add(d)
            stack.extend(self.deps.get(d, []))
        return seen

    def downstream(self, sid):
        """sid plus everything that (transitively) depends on it, in spec order."""
        seen, stack = {sid}, [sid]
        while stack:
            for n in self.dependents.get(stack.pop(), []):
                if n not in seen:
                    seen.add(n)
                    stack.append(n)
        return sorted(seen, key=self.index.get)

    def releases(self, sid):
        """Every dependent this step can possibly release (static view used by validation)."""
        s = self.by_id[sid]
        on = s.get("on") or {}
        out = {t for t in on.values() if t in self.by_id and (sid, t) not in self.back_edges}
        if _falls_through(s):
            out |= set(self.dependents[sid])
        return out


# ---------------------------------------------------------------- validation
def _err(code, step, message):
    return {"code": code, "step": step, "message": message}


def _static_cycles(graph):
    """Cycles in explicit after/inputs edges, as lists of step ids."""
    color, cycles, stack = {}, [], []

    def visit(n):
        color[n] = 1
        stack.append(n)
        for d in graph.explicit.get(n, []):
            if color.get(d) == 1:
                cycles.append(stack[stack.index(d):] + [d])
            elif not color.get(d):
                visit(d)
        stack.pop()
        color[n] = 2

    for n in graph.order:
        if not color.get(n):
            visit(n)
    return cycles


def validate(spec, team):
    """{ok, errors: [{code, step, message}], warnings: [...]} for a spec against a team."""
    errors, warnings = [], []
    if not isinstance(spec, dict):
        return {"ok": False, "errors": [_err("bad_spec", None, "the workflow must be an object")], "warnings": []}
    if spec.get("version", VERSION) != VERSION:
        errors.append(_err("bad_version", None, f"unsupported workflow version {spec.get('version')!r}"))
    raw = spec.get("steps")
    if not isinstance(raw, list) or not raw:
        errors.append(_err("no_steps", None, "the workflow has no steps"))
        return {"ok": False, "errors": errors, "warnings": warnings}
    seen = set()
    for i, s in enumerate(raw):
        if not isinstance(s, dict) or not s.get("id"):
            errors.append(_err("missing_id", None, f"step {i + 1} has no id"))
            continue
        if s["id"] in seen:
            errors.append(_err("duplicate_step", s["id"], f"step id {s['id']!r} is used more than once"))
        seen.add(s["id"])
    spec_n = normalize_spec(spec)
    g = _Graph(spec_n)
    mem = commpolicy.members(team)
    ids = set(g.order)
    for sid in g.order:
        s = g.by_id[sid]
        name = s.get("name") or sid
        kind = s.get("kind")
        if kind not in KINDS:
            errors.append(_err("bad_kind", sid, f"{name}: kind must be one of {', '.join(KINDS)}"))
        a = s.get("assignee")
        if not a and kind != "decision":
            errors.append(_err("missing_assignee", sid, f"{name} has no assignee"))
        elif isinstance(a, str) and a.startswith("role:"):
            if resolve_assignee(s, team) is None:
                errors.append(_err("unmapped_role", sid, f"{name}: no team member holds the role {a[5:]!r}"))
        elif a and not (a in mem or (a == TAREK and kind == "decision")):
            errors.append(_err("unknown_assignee", sid, f"{name}: {a!r} is not a member of this team"))
        for field in ("inputs", "after"):
            for ref in s.get(field) or []:
                if ref not in ids:
                    errors.append(_err("unknown_reference", sid, f"{name}: {field} names unknown step {ref!r}"))
        for key, target in (s.get("on") or {}).items():
            if target != END and target not in ids:
                errors.append(_err("unknown_route", sid, f"{name}: route {key!r} goes to unknown step {target!r}"))
        mi = s.get("max_iterations")
        if not isinstance(mi, int) or isinstance(mi, bool) or mi < 1:
            errors.append(_err("bad_max_iterations", sid, f"{name}: max_iterations must be a whole number of 1 or more"))
        if s.get("on_failure") not in ON_FAILURE:
            errors.append(_err("bad_on_failure", sid, f"{name}: on_failure must be one of {', '.join(ON_FAILURE)}"))
        if kind == "decision" and not step_options(s):
            errors.append(_err("decision_without_options", sid, f"{name} is a decision with no options to choose"))
        if kind == "review" and "fail" not in (s.get("on") or {}):
            errors.append(_err("review_without_fail_route", sid, f"{name} is a review with no route for a failed review"))
    for cyc in _static_cycles(g):
        errors.append(_err("static_cycle", cyc[0], "dependency cycle: " + " -> ".join(cyc)
                           + "; use an on route to loop back instead"))
    cw = spec_n.get("complete_when") or "all_deliver"
    if cw == "all_deliver":
        if not any(g.by_id[s].get("kind") == "deliver" for s in g.order):
            errors.append(_err("no_deliver_step", None, "complete_when is all_deliver but no step delivers"))
    elif isinstance(cw, str) and cw.startswith("step:"):
        if cw[5:] not in ids:
            errors.append(_err("unknown_complete_step", None, f"complete_when names unknown step {cw[5:]!r}"))
    else:
        errors.append(_err("bad_complete_when", None, "complete_when must be all_deliver or step:<id>"))
    limits = spec_n.get("limits") or {}
    mts = limits.get("max_total_steps")
    if not isinstance(mts, int) or mts < 1:
        errors.append(_err("bad_limits", None, "limits.max_total_steps must be 1 or more"))

    # reachability: start steps have no dependencies; a step is reached when all its dependencies are reached and
    # each of them can release it.
    if not any(e["code"] == "static_cycle" for e in errors):
        reached = {sid for sid in g.order if not g.deps[sid]}
        changed = True
        while changed:
            changed = False
            for sid in g.order:
                if sid in reached:
                    continue
                if all(d in reached and sid in g.releases(d) for d in g.deps[sid]):
                    reached.add(sid)
                    changed = True
        if not reached:
            errors.append(_err("no_start_step", None, "every step waits on another step, so nothing can start"))
        for sid in g.order:
            if sid not in reached:
                errors.append(_err("unreachable_step", sid,
                                   f"{g.by_id[sid].get('name') or sid} can never start from the start steps"))

    # loops: each back edge S -> T must have a way out to "end", a deliver step or a natural path end.
    for (src, tgt) in sorted(g.back_edges, key=lambda e: (g.index[e[0]], g.index[e[1]])):
        body = {n for n in g.downstream(tgt) if n == src or src in g.downstream(n)} | {src, tgt}
        if not _loop_has_exit(g, body):
            errors.append(_err("unbounded_loop", src,
                               f"the loop {tgt} ... {src} has no route out to end or a deliver step"))

    if commpolicy.mode(team) == "independent_then_share" and not any(g.by_id[s].get("share") for s in g.order):
        warnings.append(_err("no_share_step", None,
                             "independent_then_share with no share step: no step will see another member's output"))
    if commpolicy.mode(team) not in commpolicy.MODES:
        errors.append(_err("bad_mode", None, f"unknown communication mode {commpolicy.mode(team)!r}"))
    return {"ok": not errors, "errors": errors, "warnings": warnings}


REVIEW_OUTCOMES = ("pass", "fail", "insufficient")


def _falls_through(step):
    """True when some outcome of this step matches no `on` key, so it releases its dependents."""
    on = step.get("on") or {}
    if step.get("kind") == "decision" or "default" in on:
        return False
    if step.get("kind") == "review" and all(k in on for k in REVIEW_OUTCOMES):
        return False
    return True


def _loop_has_exit(g, body):
    for n in body:
        s = g.by_id[n]
        if s.get("kind") == "deliver":
            return True
        on = s.get("on") or {}
        for t in on.values():
            if t == END or t not in body:
                return True
        if not _falls_through(s):
            continue
        deps_out = [d for d in g.dependents[n] if d not in body]
        if deps_out or not g.dependents[n]:
            return True
    return False


# ---------------------------------------------------------------- engine
class Engine:
    """Runs a workflow spec. Thread-safe: scheduling state lives on the run() thread; workers only call the
    callbacks; on_event calls are serialised. See the module docstring for the execution model."""

    def __init__(self, spec, team, dispatch, decide=None, on_event=None, capacity=None, replacements=None,
                 cancelled=None, max_workers=DEFAULT_MAX_WORKERS, clock=time.monotonic):
        self.spec = normalize_spec(spec)
        self.team = team or {}
        self.dispatch = dispatch
        self.decide = decide
        self.on_event = on_event
        self.capacity = capacity
        self.replacements = replacements if replacements is not None else {}
        self.cancelled = cancelled or (lambda: False)
        self.max_workers = max(1, int(max_workers or 1))
        self.clock = clock
        self.graph = _Graph(self.spec)
        self._lock = threading.RLock()
        self._ev_lock = threading.Lock()
        self._inbox = {}
        self._shared = False
        self.event_errors = []
        self.delivered, self.blocked, self.scope_changes, self.to_tarek = [], [], [], []

    # ---- public helpers
    def replace(self, old, new):
        """Reassign every later step of member `old` to member `new` (takes effect at the next dispatch)."""
        with self._lock:
            self.replacements[old] = new

    def send(self, sender, to, msg_type, text):
        """Inject a message (for example from Tarek); it goes through the same policy as member messages."""
        with self._lock:
            self._route_message(sender, {"to": to, "type": msg_type, "text": text}, step=None, iteration=None)

    def emit(self, etype, **meta):
        if not self.on_event:
            return
        with self._ev_lock:
            try:
                self.on_event(etype, meta)
            except Exception as e:  # a broken UI listener must not break the run; kept for the caller
                self.event_errors.append(f"{etype}: {e}")

    # ---- run
    def run(self):
        check = validate(self.spec, self.team)
        if not check["ok"]:
            reason = "invalid workflow: " + "; ".join(e["message"] for e in check["errors"])
            self.emit("workflow.completed", status="failed", reason=reason, errors=check["errors"])
            return {"status": "failed", "reason": reason, "errors": check["errors"], "steps": {}, "path": [],
                    "deliverables": []}
        g = self.graph
        self.st = {sid: {"status": "pending", "outcome": None, "iterations": 0, "member": None, "gen": 0,
                         "released": set()} for sid in g.order}
        self.latest = {}
        self.feedback = {}
        self.routed_from = {}
        self.forced = set()
        self.path = []
        self.deliverables = []
        self._waiting_seen = set()
        self._stop = None
        self._exhausted_reason = None
        self._total = 0
        self._started = self.clock()
        limits = self.spec.get("limits") or {}
        max_total = limits.get("max_total_steps") or DEFAULT_MAX_TOTAL_STEPS
        max_minutes = limits.get("max_minutes")
        cw = self.spec.get("complete_when") or "all_deliver"
        target_step = cw[5:] if cw.startswith("step:") else None
        self.emit("workflow.started", steps=len(g.order), complete_when=cw, mode=commpolicy.mode(self.team),
                  warnings=check["warnings"])
        running = {}
        with ThreadPoolExecutor(max_workers=self.max_workers, thread_name_prefix="workflow") as pool:
            while True:
                if self._stop is None and self.cancelled():
                    self._stop = ("stopped", "cancelled")
                if self._stop is None and max_minutes and (self.clock() - self._started) / 60.0 >= max_minutes:
                    self._stop = ("stopped", f"time limit of {max_minutes} minutes reached")
                if self._stop is None and target_step and self.st[target_step]["status"] == "done":
                    self._stop = ("completed", f"{target_step} completed")
                # start everything ready; an exhausted step may route to another step, so repeat until stable
                while self._stop is None:
                    ready = self._ready()
                    if not ready:
                        break
                    for sid in ready:
                        if self._total >= max_total:
                            self._stop = ("stopped", f"step limit of {max_total} reached")
                            break
                        if self.cancelled():
                            self._stop = ("stopped", "cancelled")
                            break
                        if self.st[sid]["status"] != "pending":
                            continue
                        fut = self._start(pool, sid)
                        if fut is not None:
                            running[fut] = sid
                if not running:
                    break
                done, _ = wait(list(running), return_when=FIRST_COMPLETED, timeout=0.5)
                for fut in sorted(done, key=lambda f: g.index[running[f]]):
                    running.pop(fut)
                    sid, gen, member, kind, res = fut.result()
                    self._finish(pool, running, sid, gen, member, kind, res)
        return self._summary(cw, target_step)

    # ---- scheduling (run() thread only)
    def _deps_ok(self, sid):
        return all(self.st[d]["status"] in ("done", "skipped") and sid in self.st[d]["released"]
                   for d in self.graph.deps[sid])

    def _ready(self):
        return [sid for sid in self.graph.order
                if self.st[sid]["status"] == "pending" and (sid in self.forced or self._deps_ok(sid))]

    def _start(self, pool, sid):
        st = self.st[sid]
        step = self.graph.by_id[sid]
        self.forced.discard(sid)
        if st["iterations"] >= int(step.get("max_iterations") or DEFAULT_MAX_ITERATIONS):
            self._exhaust(sid)
            return None
        with self._lock:
            member = resolve_assignee(step, self.team, self.replacements)
        st["iterations"] += 1
        st["status"] = "running"
        st["member"] = member
        self._total += 1
        it = st["iterations"]
        self.emit("step.ready", step=sid, name=step.get("name"), member=member, iteration=it)
        if step.get("share"):
            self._shared = True
        if step.get("kind") == "decision":
            return pool.submit(self._run_decision, sid, st["gen"], step, it)
        completed = {k: v for k, v in self.latest.items()}
        visible, withheld = commpolicy.input_visibility(self.team, self.spec, step, completed, member)
        fb = self.feedback.pop(sid, None)
        src = self.routed_from.get(sid)
        producer = (self.latest.get(src) or {}).get("member") if src else None
        if fb and producer and producer not in (member, TAREK):     # review feedback is a message: same rules (09-Nov)
            ok, why = commpolicy.allowed(self.team, producer, member, "evidence", shared=self._shared)
            if not ok:
                withheld = list(withheld) + [{"step": src, "member": producer, "reason": "feedback: " + why}]
                fb = (f"Step {src} sent this work back (outcome: {(self.latest.get(src) or {}).get('outcome')}); "
                      "its text is withheld by the team's communication rules.")
        if withheld:
            self.emit("step.inputs_withheld", step=sid, member=member, withheld=withheld)
        with self._lock:
            msgs = self._inbox.pop(member, [])
        ctx = {"inputs": visible, "iteration": it, "feedback": fb, "messages": msgs,
               "withheld": withheld, "acceptance": step.get("acceptance"), "outputs": list(step.get("outputs") or []),
               "timeout_s": step.get("timeout_s")}
        return pool.submit(self._run_step, sid, st["gen"], step, member, ctx)

    def _exhaust(self, sid):
        st = self.st[sid]
        step = self.graph.by_id[sid]
        mi = int(step.get("max_iterations") or DEFAULT_MAX_ITERATIONS)
        router = self.routed_from.get(sid)
        target = (step.get("on") or {}).get("exhausted")
        if not target and router:
            target = (self.graph.by_id[router].get("on") or {}).get("exhausted")
        reason = f"{step.get('name') or sid} reached its limit of {mi} iterations"
        st["status"] = "exhausted"
        self._exhausted_reason = reason
        self.emit("workflow.loop_exhausted", step=sid, iterations=st["iterations"], max_iterations=mi,
                  routed_from=router, next=target or END, reason=reason)
        self.path.append({"step": sid, "member": st["member"], "iteration": st["iterations"], "status": "exhausted",
                          "outcome": None, "routed_to": target or END})
        if target and target != END and target != sid and self.st[target]["iterations"] < int(
                self.graph.by_id[target].get("max_iterations") or DEFAULT_MAX_ITERATIONS):
            self.emit("step.routed", **{"from": sid, "to": target, "outcome": "exhausted"})
            self._reenter(target, sid, reason + ". " + (self.latest.get(router or sid, {}).get("text") or ""))

    def _reenter(self, target, router, text):
        for n in self.graph.downstream(target):
            s = self.st[n]
            s["status"] = "pending"
            s["released"] = set()
            s["gen"] += 1
        self.forced.add(target)
        self.feedback[target] = text
        self.routed_from[target] = router

    def _finish(self, pool, running, sid, gen, member, kind, res):
        st = self.st[sid]
        step = self.graph.by_id[sid]
        if gen != st["gen"]:
            self.path.append({"step": sid, "member": member, "iteration": None, "status": "stale",
                              "outcome": (res or {}).get("outcome")})
            self.emit("step.skipped", step=sid, member=member, reason="result superseded by a revision loop")
            return
        if kind == "ask":
            self._after_ask(sid, res)
            return
        res = res if isinstance(res, dict) else {"status": "failed", "text": f"dispatch returned {res!r}"}
        status = res.get("status") or "completed"
        if status not in RESULT_STATUSES:
            status = "failed"
        it = st["iterations"]
        text = res.get("text") or ""
        entry = {"step": sid, "member": member, "iteration": it, "status": status, "outcome": res.get("outcome")}
        self.path.append(entry)
        if res.get("messages"):
            with self._lock:
                for m in res["messages"]:
                    self._route_message(member, m, step=sid, iteration=it)
        if status == "cancelled":
            st["status"] = "failed"
            st["outcome"] = None
            self.emit("step.failed", step=sid, member=member, iteration=it, status=status, text=text)
            if self._stop is None:
                self._stop = ("stopped", "cancelled")
            return
        if status in FAIL_STATUSES:
            st["outcome"] = None
            self.emit("step.failed", step=sid, member=member, iteration=it, status=status, text=text)
            policy = step.get("on_failure") or "stop"
            if self._stop is not None:
                st["status"] = "failed"
                return
            if policy == "skip":
                self._skip(sid, entry, f"{status}: {text}".strip(": "))
            elif policy == "ask" and self.decide:
                st["status"] = "running"
                running[pool.submit(self._run_ask, sid, gen, step, member, status, text)] = sid
            else:
                st["status"] = "failed"
                self._stop = ("failed", f"{step.get('name') or sid} {status}: {text}".strip())
            return
        outcome = res.get("outcome") or ("done" if kind != "decision" else None)
        st["status"] = "done"
        st["outcome"] = outcome
        entry["outcome"] = outcome
        self.latest[sid] = {"member": member, "text": text, "outputs": res.get("outputs") or {}, "outcome": outcome,
                            "iteration": it}
        self.emit("step.completed", step=sid, member=member, iteration=it, outcome=outcome, status=status,
                  text=text, outputs=res.get("outputs") or {})
        if step.get("kind") == "deliver" and sid not in self.deliverables:
            self.deliverables.append(sid)
        if self._stop is None:
            self._route(sid, outcome, text, entry)

    def _skip(self, sid, entry, reason):
        st = self.st[sid]
        st["status"] = "skipped"
        st["outcome"] = "skipped"
        entry["status"] = "skipped"
        self.emit("step.skipped", step=sid, member=st["member"], reason=reason)
        on = self.graph.by_id[sid].get("on") or {}
        self._route(sid, "default" if "default" in on else "skipped", "", entry)

    def _after_ask(self, sid, res):
        choice = (res or {}).get("choice")
        st = self.st[sid]
        entry = next((e for e in reversed(self.path) if e["step"] == sid), {})
        entry["decision"] = choice
        if choice == "retry":
            st["status"] = "pending"
            self.forced.add(sid)
        elif choice == "skip":
            self._skip(sid, entry, "skipped by Tarek after a failure")
        else:
            st["status"] = "failed"
            if self._stop is None:
                self._stop = ("failed", f"{self.graph.by_id[sid].get('name') or sid} failed; Tarek chose to stop")

    def _route(self, sid, outcome, text, entry):
        g = self.graph
        st = self.st[sid]
        on = g.by_id[sid].get("on") or {}
        key = outcome if outcome in on and outcome not in RESERVED_ON_KEYS else (
            "default" if "default" in on else None)
        if key is None:
            st["released"] = set(g.dependents[sid])
            self._note_waiting(st["released"])
            return
        target = on[key]
        entry["routed_to"] = target
        self.emit("step.routed", **{"from": sid, "to": target, "outcome": outcome})
        if target == END:
            st["released"] = set()
            return
        if (sid, target) in g.back_edges:
            st["released"] = set()
            self._reenter(target, sid, text)
            return
        st["released"] = {target}
        self.feedback[target] = text
        self.routed_from[target] = sid
        self._note_waiting({target})

    def _note_waiting(self, sids):
        for n in sorted(sids, key=self.graph.index.get):
            if self.st[n]["status"] != "pending" or n in self.forced:
                continue
            missing = [d for d in self.graph.deps[n]
                       if not (self.st[d]["status"] in ("done", "skipped") and n in self.st[d]["released"])]
            key = (n, self.st[n]["gen"], tuple(missing))
            if missing and key not in self._waiting_seen:
                self._waiting_seen.add(key)
                self.emit("step.waiting", step=n, on=missing)

    # ---- messages (caller holds self._lock)
    def _route_message(self, sender, m, step, iteration):
        typ = (m or {}).get("type") or "note"
        to = (m or {}).get("to")
        prov = {"from": sender, "to": to, "type": typ, "text": (m or {}).get("text") or "", "step": step,
                "iteration": iteration}
        if typ in commpolicy.TAREK_ONLY_TYPES:
            prov = dict(prov, to=TAREK, requested_to=to)
            self.scope_changes.append(prov)
            self.emit("scope_change.requested", **prov)
            return
        recipient = to
        if isinstance(to, str) and to.startswith("role:"):
            recipient = resolve_assignee({"assignee": to}, self.team, self.replacements)
        elif to and to != TAREK:
            recipient = resolve_assignee({"assignee": to}, self.team, self.replacements) or to
        prov["to"] = recipient
        ok, reason = commpolicy.allowed(self.team, sender, recipient, typ, shared=self._shared)
        if not ok:
            prov["reason"] = reason
            self.blocked.append(prov)
            self.emit("message.blocked", **prov)
            return
        if recipient == TAREK:
            self.to_tarek.append(prov)
        else:
            self._inbox.setdefault(recipient, []).append(prov)
        self.delivered.append(prov)
        self.emit("message.delivered", **prov)

    # ---- workers (pool threads)
    def _hold(self, member, sid):
        if not self.capacity:
            return None
        cap = self.capacity(member)
        if cap is None:
            return None
        if hasattr(cap, "acquire"):
            try:
                got = cap.acquire(blocking=False)
            except TypeError:
                got = False
            if not got:
                self.emit("workflow.queued", step=sid, member=member,
                          reason=getattr(cap, "reason", None) or f"{member} is at its concurrency limit; waiting for a free slot")
                while True:
                    try:
                        if cap.acquire(timeout=0.25):
                            break
                    except TypeError:
                        cap.acquire()
                        break
                    if self.cancelled():
                        return "cancelled"
            return ("release", cap)
        cap.__enter__()
        return ("exit", cap)

    @staticmethod
    def _let_go(token):
        if not token or token == "cancelled":
            return
        how, cap = token
        if how == "release":
            cap.release()
        else:
            cap.__exit__(None, None, None)

    def _run_step(self, sid, gen, step, member, ctx):
        token = self._hold(member, sid)
        if token == "cancelled":
            return sid, gen, member, "task", {"status": "cancelled", "text": "cancelled while queued"}
        try:
            self.emit("step.dispatched", step=sid, member=member, iteration=ctx["iteration"],
                      inputs=[i["step"] for i in ctx["inputs"]], messages=len(ctx["messages"]),
                      feedback=bool(ctx["feedback"]))
            try:
                res = self.dispatch(step, member, ctx)
            except Exception as e:
                res = {"status": "failed", "outcome": None, "text": f"{type(e).__name__}: {e}"}
        finally:
            self._let_go(token)
        return sid, gen, member, "task", res

    def _run_decision(self, sid, gen, step, iteration):
        options = step_options(step)
        if not self.decide:
            return sid, gen, TAREK, "decision", {"status": "failed", "text": "no decision handler is connected"}
        self.emit("decision.waiting", step=sid, name=step.get("name"), options=options, iteration=iteration)
        try:
            choice = self.decide(step, options)
        except Exception as e:
            return sid, gen, TAREK, "decision", {"status": "failed", "text": f"{type(e).__name__}: {e}"}
        if choice not in options:
            return sid, gen, TAREK, "decision", {"status": "failed", "text": f"no valid option chosen ({choice!r})"}
        self.emit("decision.taken", step=sid, choice=choice, iteration=iteration)
        return sid, gen, TAREK, "decision", {"status": "completed", "outcome": choice, "text": f"Tarek chose {choice}"}

    def _run_ask(self, sid, gen, step, member, status, text):
        options = ["retry", "skip", "stop"]
        self.emit("decision.waiting", step=sid, name=step.get("name"), options=options, failure=status, text=text)
        try:
            choice = self.decide(dict(step, failure={"status": status, "text": text}), options)
        except Exception:
            choice = "stop"
        choice = choice if choice in options else "stop"
        self.emit("decision.taken", step=sid, choice=choice)
        return sid, gen, member, "ask", {"choice": choice}

    # ---- summary
    def _summary(self, cw, target_step):
        g = self.graph
        for sid in g.order:
            if self.st[sid]["status"] == "pending":
                self.emit("step.skipped", step=sid, member=None, reason="not on the taken path")
        if self._stop is not None:
            status, reason = self._stop
        elif target_step:
            if self.st[target_step]["status"] == "done":
                status, reason = "completed", f"{target_step} completed"
            else:
                status, reason = "stopped", self._exhausted_reason or f"{target_step} was not reached"
        elif self.deliverables:
            status, reason = "completed", "delivered: " + ", ".join(self.deliverables)
        else:
            status, reason = "stopped", self._exhausted_reason or "no deliver step was reached"
        steps = {}
        for sid in g.order:
            s = self.st[sid]
            steps[sid] = {"status": "not_run" if s["status"] == "pending" else s["status"], "outcome": s["outcome"],
                          "iterations": s["iterations"], "member": s["member"]}
        self.emit("workflow.completed", status=status, reason=reason, deliverables=list(self.deliverables),
                  total_steps=self._total)
        return {"status": status, "reason": reason, "steps": steps, "path": self.path,
                "deliverables": list(self.deliverables), "results": dict(self.latest),
                "messages": {"delivered": list(self.delivered), "blocked": list(self.blocked),
                             "to_tarek": list(self.to_tarek), "scope_changes": list(self.scope_changes)},
                "total_steps": self._total}
