"""Workflow engine and communication policy (09-Nov-2026). Pure modules: a fake dispatch stands in for the agents.
Run: cd tests && python -m pytest -q -p no:cacheprovider test_workflow.py"""
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402

from studio import commpolicy, workflow  # noqa: E402
from studio.workflow import Engine, resolve_assignee, validate  # noqa: E402


# ---------------------------------------------------------------- fixtures
def team(mode="open", **extra):
    t = {
        "leader": "lead",
        "members": [
            {"id": "lead", "profile_id": "claude", "role": "leader"},
            {"id": "res", "profile_id": "claude", "role": "researcher", "reports_to": "lead", "subteam": "s1"},
            {"id": "ana", "profile_id": "claude", "role": "analyst", "reports_to": "lead", "subteam": "s1"},
            {"id": "wri", "profile_id": "claude", "role": "writer", "reports_to": "lead", "subteam": "s2"},
            {"id": "rev", "profile_id": "claude", "role": "reviewer", "reports_to": "lead", "subteam": "s2",
             "reviews": ["wri"]},
            {"id": "cx1", "profile_id": "codex", "role": "engineer", "reports_to": "lead"},
            {"id": "cx2", "profile_id": "codex", "role": "engineer", "reports_to": "lead", "temporary": True},
        ],
        "subteams": [{"id": "s1", "name": "Research", "lead": "res"}, {"id": "s2", "name": "Writing", "lead": "wri"}],
        "communication": {"mode": mode, "allow": []},
    }
    t["communication"].update(extra)
    return t


def pipeline(review_on=None, draft_max=3, extra_steps=None):
    steps = [
        {"id": "research", "name": "Research", "kind": "task", "assignee": "role:researcher"},
        {"id": "analysis", "name": "Analysis", "kind": "task", "assignee": "ana", "inputs": ["research"]},
        {"id": "draft", "name": "Draft", "kind": "task", "assignee": "wri", "inputs": ["analysis"],
         "max_iterations": draft_max},
        {"id": "review", "name": "Review", "kind": "review", "assignee": "rev", "inputs": ["draft"],
         "on": review_on or {"pass": "deliver", "fail": "draft", "insufficient": "research"}},
        {"id": "deliver", "name": "Deliver", "kind": "deliver", "assignee": "lead", "inputs": ["draft"]},
    ]
    return {"version": 1, "steps": steps + (extra_steps or []), "complete_when": "all_deliver",
            "limits": {"max_total_steps": 40}, "layout": {"research": {"x": 10, "y": 20}}}


class Fake:
    """Scripted dispatch. script[step id] = dict | list of dicts (one per call) | callable(ctx, n)."""

    def __init__(self, script=None, delays=None, messages=None):
        self.script = script or {}
        self.delays = delays or {}
        self.messages = messages or {}
        self.calls = []
        self.lock = threading.Lock()
        self.active = set()
        self.max_active = 0
        self.max_by_profile = {}

    def ctx(self, sid, n=1):
        return [c for s, m, c in self.calls if s == sid][n - 1]

    def member(self, sid, n=1):
        return [m for s, m, c in self.calls if s == sid][n - 1]

    def order(self):
        return [s for s, m, c in self.calls]

    def __call__(self, step, member, ctx):
        sid = step["id"]
        with self.lock:
            self.calls.append((sid, member, ctx))
            n = sum(1 for s, _, _ in self.calls if s == sid)
            self.active.add((sid, member))
            self.max_active = max(self.max_active, len(self.active))
            prof = "codex" if member.startswith("cx") else "claude"
            now = sum(1 for _, m in self.active if (m.startswith("cx")) == (prof == "codex"))
            self.max_by_profile[prof] = max(self.max_by_profile.get(prof, 0), now)
        time.sleep(self.delays.get(sid, 0.01))
        r = self.script.get(sid)
        if callable(r):
            r = r(ctx, n)
        elif isinstance(r, list):
            r = r[min(n - 1, len(r) - 1)]
        out = {"status": "completed", "outcome": "done", "text": f"{sid} by {member} #{n}"}
        out.update(r or {})
        if sid in self.messages and n == 1:
            out["messages"] = self.messages[sid]
        with self.lock:
            self.active.discard((sid, member))
        return out


class Events:
    def __init__(self):
        self.items = []
        self.lock = threading.Lock()

    def __call__(self, etype, meta):
        with self.lock:
            self.items.append((etype, dict(meta)))

    def of(self, etype):
        return [m for t, m in self.items if t == etype]

    def types(self):
        return [t for t, _ in self.items]


def run(spec, tm=None, fake=None, **kw):
    fake = fake or Fake()
    ev = Events()
    eng = Engine(spec, tm or team(), fake, on_event=ev, **kw)
    return eng.run(), fake, ev, eng


# ---------------------------------------------------------------- execution
def test_sequential_chain_passes_outputs():
    spec = {"version": 1, "steps": [
        {"id": "a", "kind": "task", "assignee": "res"},
        {"id": "b", "kind": "task", "assignee": "ana", "inputs": ["a"]},
        {"id": "c", "kind": "deliver", "assignee": "lead", "inputs": ["b"], "after": ["a"]},
    ]}
    summary, fake, ev, _ = run(spec)
    assert summary["status"] == "completed", summary
    assert fake.order() == ["a", "b", "c"]
    assert [i["step"] for i in fake.ctx("b")["inputs"]] == ["a"]
    assert [i["step"] for i in fake.ctx("c")["inputs"]] == ["b"]  # `after` passes no output
    assert fake.ctx("b")["inputs"][0]["text"] == "a by res #1"
    assert summary["deliverables"] == ["c"]
    assert [p["step"] for p in summary["path"]] == ["a", "b", "c"]
    assert ev.types()[0] == "workflow.started" and ev.types()[-1] == "workflow.completed"
    for t in ("step.ready", "step.dispatched", "step.completed"):
        assert len(ev.of(t)) == 3


def test_parallel_fan_out_then_join_runs_concurrently():
    spec = {"version": 1, "steps": [
        {"id": "start", "kind": "task", "assignee": "lead"},
        {"id": "x", "kind": "task", "assignee": "res", "inputs": ["start"]},
        {"id": "y", "kind": "task", "assignee": "ana", "inputs": ["start"]},
        {"id": "z", "kind": "task", "assignee": "wri", "inputs": ["start"]},
        {"id": "join", "kind": "deliver", "assignee": "lead", "inputs": ["x", "y", "z"]},
    ]}
    fake = Fake(delays={"x": 0.3, "y": 0.3, "z": 0.3})
    t0 = time.monotonic()
    summary, fake, ev, _ = run(spec, fake=fake)
    elapsed = time.monotonic() - t0
    assert summary["status"] == "completed"
    assert fake.max_active >= 3, fake.max_active
    assert elapsed < 0.8, elapsed
    assert [i["step"] for i in fake.ctx("join")["inputs"]] == ["x", "y", "z"]
    ready = [m["step"] for m in ev.of("step.ready")]
    assert ready[1:4] == ["x", "y", "z"]  # spec order for steps that became ready together


def test_dependency_wait_is_emitted():
    spec = {"version": 1, "steps": [
        {"id": "fast", "kind": "task", "assignee": "res"},
        {"id": "slow", "kind": "task", "assignee": "ana"},
        {"id": "join", "kind": "deliver", "assignee": "lead", "inputs": ["fast", "slow"]},
    ]}
    summary, fake, ev, _ = run(spec, fake=Fake(delays={"slow": 0.3}))
    assert summary["status"] == "completed"
    waits = ev.of("step.waiting")
    assert {"step": "join", "on": ["slow"]} in waits, waits
    i_wait = ev.items.index(("step.waiting", {"step": "join", "on": ["slow"]}))
    i_join = next(i for i, (t, m) in enumerate(ev.items) if t == "step.dispatched" and m["step"] == "join")
    assert i_wait < i_join


def test_review_fail_routes_back_to_draft_with_feedback_then_delivers():
    fake = Fake(script={"review": [{"outcome": "fail", "text": "Fix the revenue numbers"}, {"outcome": "pass"}]})
    summary, fake, ev, _ = run(pipeline(), fake=fake)
    assert summary["status"] == "completed", summary
    assert fake.order() == ["research", "analysis", "draft", "review", "draft", "review", "deliver"]
    assert fake.ctx("draft", 2)["feedback"] == "Fix the revenue numbers"
    assert fake.ctx("draft", 2)["iteration"] == 2
    assert fake.ctx("draft", 1)["feedback"] is None
    assert fake.ctx("review", 2)["inputs"][0]["text"] == "draft by wri #2"
    assert fake.ctx("deliver")["inputs"][0]["text"] == "draft by wri #2"
    assert {"from": "review", "to": "draft", "outcome": "fail"} in ev.of("step.routed")
    assert {"from": "review", "to": "deliver", "outcome": "pass"} in ev.of("step.routed")
    assert summary["steps"]["draft"]["iterations"] == 2
    assert summary["steps"]["research"]["member"] == "res"  # role:researcher resolved
    assert summary["deliverables"] == ["deliver"]


def test_insufficient_sources_route_back_to_research():
    fake = Fake(script={"review": [{"outcome": "insufficient", "text": "Need 2026 sources"}, {"outcome": "pass"}]})
    summary, fake, ev, _ = run(pipeline(), fake=fake)
    assert summary["status"] == "completed"
    assert fake.order() == ["research", "analysis", "draft", "review",
                            "research", "analysis", "draft", "review", "deliver"]
    assert fake.ctx("research", 2)["feedback"] == "Need 2026 sources"
    assert fake.ctx("analysis", 2)["inputs"][0]["text"] == "research by res #2"


def test_revision_loop_stops_at_max_iterations():
    fake = Fake(script={"review": {"outcome": "fail", "text": "still wrong"}})
    summary, fake, ev, _ = run(pipeline(draft_max=2), fake=fake)
    assert fake.order() == ["research", "analysis", "draft", "review", "draft", "review"]
    ex = ev.of("workflow.loop_exhausted")
    assert len(ex) == 1 and ex[0]["step"] == "draft" and ex[0]["max_iterations"] == 2
    assert summary["status"] == "stopped"
    assert "limit of 2 iterations" in summary["reason"]
    assert summary["steps"]["draft"]["status"] == "exhausted"
    assert summary["steps"]["deliver"]["status"] == "not_run"
    assert ev.of("workflow.completed")[0]["status"] == "stopped"


def test_exhausted_loop_can_route_to_escalation():
    on = {"pass": "deliver", "fail": "draft", "insufficient": "research", "exhausted": "escalate"}
    extra = [{"id": "escalate", "name": "Escalate", "kind": "deliver", "assignee": "lead", "inputs": ["review"]}]
    fake = Fake(script={"review": {"outcome": "fail", "text": "still wrong"}})
    summary, fake, ev, _ = run(pipeline(review_on=on, draft_max=2, extra_steps=extra), fake=fake)
    assert summary["status"] == "completed", summary
    assert summary["deliverables"] == ["escalate"]
    assert "reached its limit" in fake.ctx("escalate")["feedback"]
    assert fake.ctx("escalate")["inputs"][0]["step"] == "review"


def test_decision_waits_for_tarek_and_follows_choice():
    spec = {"version": 1, "steps": [
        {"id": "plan", "kind": "task", "assignee": "lead"},
        {"id": "choose", "name": "Go or stop", "kind": "decision", "after": ["plan"],
         "on": {"go": "build", "stop": "end"}},
        {"id": "build", "kind": "deliver", "assignee": "wri", "inputs": ["plan"]},
    ]}
    answer = threading.Event()
    asked = []

    def decide(step, options):
        asked.append((step["id"], options))
        assert answer.wait(2)
        return "go"

    threading.Timer(0.2, answer.set).start()
    t0 = time.monotonic()
    summary, fake, ev, _ = run(spec, decide=decide)
    assert time.monotonic() - t0 >= 0.2
    assert asked == [("choose", ["go", "stop"])]
    assert summary["status"] == "completed" and fake.order() == ["plan", "build"]
    types = ev.types()
    assert types.index("decision.waiting") < types.index("decision.taken")
    assert ev.of("decision.taken")[0]["choice"] == "go"
    assert summary["steps"]["choose"]["outcome"] == "go" and summary["steps"]["choose"]["member"] == "tarek"

    summary2, fake2, ev2, _ = run(spec, decide=lambda s, o: "stop")
    assert fake2.order() == ["plan"]
    assert summary2["status"] == "stopped" and summary2["steps"]["build"]["status"] == "not_run"


def test_capacity_one_serialises_codex_and_shows_queue():
    sem = threading.Semaphore(1)
    spec = {"version": 1, "steps": [
        {"id": "start", "kind": "task", "assignee": "lead"},
        {"id": "c1", "kind": "task", "assignee": "cx1", "inputs": ["start"]},
        {"id": "c2", "kind": "task", "assignee": "cx2", "inputs": ["start"]},
        {"id": "join", "kind": "deliver", "assignee": "lead", "inputs": ["c1", "c2"]},
    ]}
    fake = Fake(delays={"c1": 0.25, "c2": 0.25})
    summary, fake, ev, _ = run(spec, fake=fake, capacity=lambda m: sem if m.startswith("cx") else None)
    assert summary["status"] == "completed"
    assert fake.max_by_profile["codex"] == 1
    q = ev.of("workflow.queued")
    assert len(q) == 1 and q[0]["member"] == "cx2" and q[0]["step"] == "c2" and q[0]["reason"]
    i_q = ev.items.index(("workflow.queued", q[0]))
    i_disp = next(i for i, (t, m) in enumerate(ev.items) if t == "step.dispatched" and m["step"] == "c2")
    assert i_q < i_disp


def test_step_limit_and_cancel_and_failures():
    fake = Fake(script={"review": {"outcome": "fail"}})
    spec = pipeline(draft_max=50)
    spec["limits"]["max_total_steps"] = 5
    summary, fake, ev, _ = run(spec, fake=fake)
    assert summary["status"] == "stopped" and "step limit of 5" in summary["reason"]
    assert len(fake.calls) == 5

    calls = []
    summary, fake, ev, _ = run(pipeline(), fake=Fake(script={"research": lambda c, n: calls.append(1) or {}}),
                               cancelled=lambda: bool(calls))
    assert summary["status"] == "stopped" and summary["reason"] == "cancelled"
    assert fake.order() == ["research"]

    spec = pipeline()
    summary, fake, ev, _ = run(spec, fake=Fake(script={"analysis": {"status": "failed", "text": "quota"}}))
    assert summary["status"] == "failed" and "quota" in summary["reason"]
    assert ev.of("step.failed")[0]["step"] == "analysis"

    spec = pipeline()
    spec["steps"][1]["on_failure"] = "skip"
    summary, fake, ev, _ = run(spec, fake=Fake(script={"analysis": {"status": "timeout"}, "review": {"outcome": "pass"}}))
    assert summary["status"] == "completed"
    assert summary["steps"]["analysis"]["status"] == "skipped"
    assert fake.ctx("draft")["inputs"] == []

    spec = pipeline()
    spec["steps"][1]["on_failure"] = "ask"
    summary, fake, ev, _ = run(spec, fake=Fake(script={"analysis": [{"status": "blocked"}, {}],
                                                       "review": {"outcome": "pass"}}),
                               decide=lambda s, o: "retry")
    assert summary["status"] == "completed"
    assert fake.order()[:3] == ["research", "analysis", "analysis"]


def test_dispatch_exception_is_a_failure_not_a_crash():
    def boom(step, member, ctx):
        raise RuntimeError("adapter died")
    ev = Events()
    summary = Engine(pipeline(), team(), boom, on_event=ev).run()
    assert summary["status"] == "failed" and "adapter died" in summary["reason"]


# ---------------------------------------------------------------- validation
def codes(spec, tm=None):
    return {e["code"] for e in validate(spec, tm or team())["errors"]}


def test_valid_pipeline_passes_and_layout_is_kept():
    r = validate(pipeline(), team())
    assert r["ok"], r
    assert workflow.normalize_spec(pipeline())["layout"] == {"research": {"x": 10, "y": 20}}


def test_validation_missing_assignee_unknown_refs_unmapped_role():
    spec = {"version": 1, "steps": [
        {"id": "a", "kind": "task"},
        {"id": "b", "kind": "task", "assignee": "ghost", "inputs": ["nope"]},
        {"id": "c", "kind": "deliver", "assignee": "role:designer", "after": ["a"], "on": {"default": "phantom"}},
        {"id": "c", "kind": "task", "assignee": "res"},
    ]}
    c = codes(spec)
    assert {"missing_assignee", "unknown_assignee", "unknown_reference", "unknown_route", "unmapped_role",
            "duplicate_step"} <= c, c
    msgs = " ".join(e["message"] for e in validate(spec, team())["errors"])
    assert "designer" in msgs and "nope" in msgs and "phantom" in msgs


def test_validation_unreachable_step():
    spec = {"version": 1, "steps": [
        {"id": "start", "kind": "task", "assignee": "lead"},
        {"id": "choose", "kind": "decision", "after": ["start"], "on": {"go": "build"}},
        {"id": "build", "kind": "deliver", "assignee": "wri", "inputs": ["start"]},
        {"id": "notes", "kind": "task", "assignee": "res", "after": ["choose"]},
    ]}
    errs = validate(spec, team())["errors"]
    assert [e["step"] for e in errs if e["code"] == "unreachable_step"] == ["notes"], errs


def test_validation_unbounded_loop_and_static_cycle():
    loop = {"version": 1, "complete_when": "step:review", "steps": [
        {"id": "draft", "kind": "task", "assignee": "wri"},
        {"id": "review", "kind": "review", "assignee": "rev", "inputs": ["draft"],
         "on": {"pass": "draft", "fail": "draft", "insufficient": "draft"}},
    ]}
    assert "unbounded_loop" in codes(loop)
    loop["steps"][1]["on"]["pass"] = "end"
    assert codes(loop) == set()

    cyc = {"version": 1, "steps": [
        {"id": "a", "kind": "task", "assignee": "res", "after": ["b"]},
        {"id": "b", "kind": "task", "assignee": "ana", "inputs": ["a"]},
        {"id": "d", "kind": "deliver", "assignee": "lead", "inputs": ["b"]},
    ]}
    assert "static_cycle" in codes(cyc)


def test_validation_other_rules():
    spec = {"version": 1, "complete_when": "all_deliver", "steps": [
        {"id": "a", "kind": "task", "assignee": "res", "max_iterations": 0},
        {"id": "r", "kind": "review", "assignee": "rev", "inputs": ["a"], "on": {"pass": "end"}},
        {"id": "d", "kind": "decision", "after": ["r"], "on": {"default": "end"}},
    ]}
    c = codes(spec)
    assert {"bad_max_iterations", "review_without_fail_route", "decision_without_options", "no_deliver_step"} <= c
    spec["complete_when"] = "step:zzz"
    assert "unknown_complete_step" in codes(spec)
    w = validate(pipeline(), team("independent_then_share"))["warnings"]
    assert [x["code"] for x in w] == ["no_share_step"]


def test_invalid_spec_does_not_run():
    fake = Fake()
    ev = Events()
    s = Engine({"version": 1, "steps": [{"id": "a", "kind": "task"}]}, team(), fake, on_event=ev).run()
    assert s["status"] == "failed" and "no assignee" in s["reason"] and fake.calls == []
    assert ev.of("workflow.completed")[0]["status"] == "failed"


def test_resolve_assignee_roles_and_overrides():
    tm = team()
    assert resolve_assignee({"assignee": "role:Engineer"}, tm) == "cx1"
    assert resolve_assignee({"assignee": "role:engineer"}, tm, {"cx1": "cx2"}) == "cx2"
    assert resolve_assignee({"assignee": "ana"}, tm, {"ana": "wri", "wri": "rev"}) == "rev"
    assert resolve_assignee({"assignee": "ana"}, tm, {"ana": "wri", "wri": "ana"}) == "wri"  # loop ignored
    assert resolve_assignee({"assignee": "role:nobody"}, tm) is None
    assert resolve_assignee({"kind": "decision"}, tm) == "tarek"


# ---------------------------------------------------------------- communication
def three_step(msgs_a=None, msgs_b=None, a="res", b="ana", c="lead"):
    spec = {"version": 1, "steps": [
        {"id": "a", "kind": "task", "assignee": a},
        {"id": "b", "kind": "task", "assignee": b, "inputs": ["a"]},
        {"id": "c", "kind": "deliver", "assignee": c, "inputs": ["b"]},
    ]}
    msgs = {}
    if msgs_a:
        msgs["a"] = msgs_a
    if msgs_b:
        msgs["b"] = msgs_b
    return spec, Fake(messages=msgs)


def test_via_leader_blocks_member_to_member():
    spec, fake = three_step([{"to": "ana", "type": "note", "text": "psst"},
                             {"to": "lead", "type": "note", "text": "fyi"}])
    summary, fake, ev, _ = run(spec, tm=team("via_leader"), fake=fake)
    blocked = ev.of("message.blocked")
    assert len(blocked) == 1 and blocked[0]["to"] == "ana" and "via_leader" in blocked[0]["reason"]
    assert fake.ctx("b")["messages"] == []
    got = fake.ctx("c")["messages"]
    assert [m["text"] for m in got] == ["fyi"]
    assert got[0] == {"from": "res", "to": "lead", "type": "note", "text": "fyi", "step": "a", "iteration": 1}
    tm = team("via_leader")
    assert commpolicy.allowed(tm, "lead", "ana", "note")[0]
    assert commpolicy.allowed(tm, "ana", "lead", "question")[0]


def test_independent_then_share_hides_drafts_until_share_step():
    spec = {"version": 1, "steps": [
        {"id": "d1", "kind": "task", "assignee": "res"},
        {"id": "d2", "kind": "task", "assignee": "ana", "inputs": ["d1"]},
        {"id": "merge", "kind": "deliver", "assignee": "lead", "share": True, "inputs": ["d1", "d2"]},
    ]}
    fake = Fake(messages={"d1": [{"to": "ana", "type": "note", "text": "my answer is 42"}]})
    summary, fake, ev, _ = run(spec, tm=team("independent_then_share"), fake=fake)
    assert summary["status"] == "completed"
    assert fake.ctx("d2")["inputs"] == []
    assert fake.ctx("d2")["withheld"][0]["step"] == "d1"
    assert fake.ctx("d2")["messages"] == []
    assert "before the share step" in ev.of("message.blocked")[0]["reason"]
    assert ev.of("step.inputs_withheld")[0]["step"] == "d2"
    assert [i["step"] for i in fake.ctx("merge")["inputs"]] == ["d1", "d2"]
    tm = team("independent_then_share")
    assert not commpolicy.allowed(tm, "res", "ana", "note", shared=False)[0]
    assert commpolicy.allowed(tm, "res", "ana", "note", shared=True)[0]
    completed = {"d1": {"member": "res", "text": "x"}}
    assert commpolicy.visible_inputs(tm, spec, spec["steps"][1], completed) == []
    assert len(commpolicy.visible_inputs(tm, spec, spec["steps"][2], completed)) == 1


def test_assign_only_from_a_leader():
    spec, fake = three_step(msgs_a=[{"to": "wri", "type": "assign", "text": "you do the charts"}],
                            msgs_b=[{"to": "wri", "type": "assign", "text": "lead says charts"}],
                            a="ana", b="lead", c="wri")
    summary, fake, ev, _ = run(spec, tm=team("open"), fake=fake)
    blocked = ev.of("message.blocked")
    assert len(blocked) == 1 and blocked[0]["from"] == "ana" and "only a leader can assign" in blocked[0]["reason"]
    assert [m["text"] for m in fake.ctx("c")["messages"]] == ["lead says charts"]
    tm = team("open")
    assert commpolicy.allowed(tm, "res", "ana", "assign")[0]  # res leads subteam s1
    assert not commpolicy.allowed(tm, "ana", "res", "assign")[0]
    assert commpolicy.allowed(tm, "tarek", "ana", "assign")[0]


def test_scope_change_goes_to_tarek_not_a_member():
    spec, fake = three_step([{"to": "lead", "type": "scope_change", "text": "add Egypt to the scope"}])
    summary, fake, ev, _ = run(spec, tm=team("open"), fake=fake)
    req = ev.of("scope_change.requested")
    assert len(req) == 1 and req[0]["to"] == "tarek" and req[0]["requested_to"] == "lead" and req[0]["from"] == "res"
    assert fake.ctx("c")["messages"] == []
    assert summary["messages"]["scope_changes"][0]["text"] == "add Egypt to the scope"
    assert not commpolicy.allowed(team("open"), "lead", "ana", "scope_change")[0]
    assert commpolicy.allowed(team("open"), "ana", "tarek", "scope_change")[0]


def test_replacements_reassign_later_steps():
    summary, fake, ev, _ = run(pipeline(), fake=Fake(script={"review": {"outcome": "pass"}}),
                               replacements={"ana": "res"})
    assert fake.member("analysis") == "res" and summary["steps"]["analysis"]["member"] == "res"

    fake = Fake(script={"review": {"outcome": "pass"}})
    ev = Events()
    eng = Engine(pipeline(), team(), fake)

    def on_event(t, m):
        ev(t, m)
        if t == "step.completed" and m["step"] == "research":
            eng.replace("wri", "lead")
    eng.on_event = on_event
    summary = eng.run()
    assert fake.member("draft") == "lead" and fake.member("research") == "res"


def test_tarek_can_message_anyone_through_send():
    spec, fake = three_step()
    ev = Events()
    eng = Engine(spec, team("via_leader"), fake, on_event=ev)
    eng.send("tarek", "ana", "note", "use the 2026 numbers")
    eng.run()
    assert [m["text"] for m in fake.ctx("b")["messages"]] == ["use the 2026 numbers"]


def test_commpolicy_subteam_explicit_unknown_and_describe():
    tm = team("subteam")
    assert commpolicy.allowed(tm, "res", "ana", "note")[0]          # same subteam
    assert not commpolicy.allowed(tm, "ana", "rev", "note")[0]      # across subteams
    assert commpolicy.allowed(tm, "wri", "lead", "note")[0]         # subteam lead with team leader
    assert not commpolicy.allowed(tm, "rev", "lead", "note")[0]     # plain member to team leader
    assert commpolicy.allowed(tm, "lead", "cx1", "note")[0]         # member outside any subteam
    assert not commpolicy.allowed(tm, "ghost", "ana", "note")[0]
    assert not commpolicy.allowed(tm, "ana", "ghost", "note")[0]
    assert commpolicy.allowed(tm, "tarek", "rev", "note")[0]

    spec = {"version": 1, "steps": [
        {"id": "r", "kind": "task", "assignee": "res"},
        {"id": "h", "kind": "task", "assignee": "ana", "handoff": True},
        {"id": "w", "kind": "task", "assignee": "wri", "inputs": ["r", "h"]},
        {"id": "l", "kind": "deliver", "assignee": "lead", "inputs": ["r", "w"]},
    ]}
    done = {"r": {"member": "res", "text": "r"}, "h": {"member": "ana", "text": "h"}, "w": {"member": "wri", "text": "w"}}
    vis, held = commpolicy.input_visibility(tm, spec, spec["steps"][2], done)
    assert [v["step"] for v in vis] == ["h"] and [h["step"] for h in held] == ["r"]
    assert [v["step"] for v in commpolicy.visible_inputs(tm, spec, spec["steps"][3], done)] == ["r", "w"]

    ex = team("explicit", allow=[{"from": "res", "to": "role:writer", "types": ["question"]},
                                 {"from": "*", "to": "lead"}])
    assert commpolicy.allowed(ex, "res", "wri", "question")[0]
    assert not commpolicy.allowed(ex, "res", "wri", "note")[0]
    assert commpolicy.allowed(ex, "rev", "lead", "anything")[0]
    assert not commpolicy.allowed(ex, "wri", "res", "question")[0]

    for md in commpolicy.MODES:
        text = commpolicy.describe(team(md))
        assert isinstance(text, str) and len(text) > 20
    assert "lead" in commpolicy.describe(team("subteam")) and "Writing" in commpolicy.describe(team("subteam"))


def test_no_em_dashes_in_modules():
    root = Path(__file__).resolve().parent.parent / "studio"
    for name in ("workflow.py", "commpolicy.py"):
        assert chr(0x2014) not in (root / name).read_text(encoding="utf-8"), name
