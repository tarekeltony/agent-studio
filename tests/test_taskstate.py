"""Shared task state (09-Nov-2026): Tarek's instructions and corrections reach every later call, also Codex (which never
resumes its own session) and agents a step is handed to; blind work stays blind; only Tarek's own marks change an item."""
import time

from test_studio import H, c, calls_for, create, events, server, wait  # noqa: F401  (same app, same fixtures)
from studio import taskstate


def idle(sid, timeout=30):
    t0 = time.time()
    while time.time() - t0 < timeout:
        s = c.get(f"/api/sessions/{sid}", headers=H).json()
        if not s["live"]["busy"] and not s["live"]["queued_messages"] and s["status"] not in ("running", "created"):
            return s
        time.sleep(0.1)
    raise AssertionError("still busy")


def say(sid, text, target="all", kind="message", reply_to=None):
    r = c.post(f"/api/sessions/{sid}/messages", json={"text": text, "target": target, "kind": kind, "reply_to": reply_to},
               headers=H)
    assert r.status_code == 200, r.text
    return idle(sid)


def briefs(sid, agent=None):
    return [(a, tid, b["objective"]) for a, tid, b in calls_for(sid) if agent is None or a == agent]


def test_an_early_correction_reaches_every_later_call_and_handover():
    sid = create(request="Draft the regional ops summary", mode="direct", coordinator="claude")
    wait(sid)
    say(sid, "Use metric units everywhere, never imperial.", kind="correction")
    say(sid, "@Codex check the totals", target="codex")
    say(sid, "@agy suggest a chart", target="agy")
    say(sid, "@Codex and now the averages", target="codex")
    codex = briefs(sid, "codex")
    assert len(codex) >= 2
    for _, _, obj in codex:      # Codex starts a new session every call: the correction must travel every time
        assert "[CORRECTION]" in obj and "Use metric units everywhere" in obj
    _, _, agy = briefs(sid, "agy")[-1]
    assert "Use metric units everywhere" in agy
    # hand a finished step to another agent: the new owner gets the correction too
    s = c.get(f"/api/sessions/{sid}", headers=H).json()
    agy_task = [t for t in s["tasks"] if t["agent"] == "agy"][-1]
    r = c.post(f"/api/sessions/{sid}/tasks/{agy_task['id']}/retry", json={"agent": "claude"}, headers=H)
    if r.status_code == 200:          # retry is offered on failed steps; on a completed one the redo route is used
        idle(sid)
    else:
        assert c.post(f"/api/sessions/{sid}/tasks/{agy_task['id']}/retry-reply", headers=H).status_code == 200
        idle(sid)
    _, _, last = briefs(sid)[-1]
    assert "Use metric units everywhere" in last
    # every dispatch records the state revision it was built from
    disp = [e for e in events(sid) if e["type"] == "assignment.dispatched"]
    assert disp[-1]["meta"]["state_rev"] >= next(e["seq"] for e in events(sid) if e["type"] == "user.message")


def test_tareks_marks_change_an_item_and_keep_its_history():
    sid = create(request="Plan the onboarding week", mode="direct", coordinator="claude")
    wait(sid)
    say(sid, "Include a site visit on day two.")
    seq = next(e["seq"] for e in events(sid) if e["type"] == "user.message")
    r = c.post(f"/api/sessions/{sid}/state/items", json={"seq": seq, "action": "withdraw", "reason": "no budget"}, headers=H)
    assert r.status_code == 200, r.text
    st = c.get(f"/api/sessions/{sid}/state?scope=full", headers=H).json()
    item = next(i for i in st["instructions"] if i["seq"] == seq)
    assert item["status"] == "withdrawn" and item["history"][0]["reason"] == "no budget"
    assert "No longer applies" in st["rendered"] and "WITHDRAWN" in st["rendered"]
    say(sid, "@Codex list the sessions", target="codex")
    _, _, obj = briefs(sid, "codex")[-1]
    assert "#%d WITHDRAWN" % seq in obj and "[instruction] Include a site visit" not in obj
    r = c.post(f"/api/sessions/{sid}/state/items", json={"seq": seq, "action": "edit", "text": "Visit on day three"}, headers=H)
    assert r.status_code == 200
    item = next(i for i in c.get(f"/api/sessions/{sid}/state", headers=H).json()["instructions"] if i["seq"] == seq)
    assert item["text"] == "Visit on day three" and item["history"][-1]["old"] == "Include a site visit on day two."
    # nothing an agent wrote, and nothing that is not one of Tarek's messages, can be marked
    assert c.post(f"/api/sessions/{sid}/state/items", json={"seq": 1, "action": "withdraw"}, headers=H).status_code == 404
    assert c.post(f"/api/sessions/{sid}/state/items", json={"seq": seq, "action": "delete"}, headers=H).status_code == 400


def test_wording_alone_never_supersedes_anything():
    sid = create(request="Write the memo", mode="direct", coordinator="claude")
    wait(sid)
    say(sid, "Use the blue template.")
    say(sid, "Actually, for example, someone might say use red instead.")
    st = c.get(f"/api/sessions/{sid}/state", headers=H).json()
    ins = [i for i in st["instructions"]]
    assert all(i["status"] == "active" for i in ins)
    assert ins[-1]["hint"] is True and ins[-1]["correction"] is False      # a hint for the inspector, not a correction


def test_independent_rounds_stay_blind():
    sid = create(request="Assess the plan", mode="review")
    wait(sid)
    disp = [e for e in events(sid) if e["type"] == "assignment.dispatched"]
    r1 = [e for e in disp if (e["meta"].get("step") or "").startswith("r1-")]
    assert r1 and all(e["meta"]["state_scope"] == "blind" for e in r1)
    r1_ids = {e["task_id"] for e in r1}
    for agent, tid, obj in briefs(sid):
        if tid in r1_ids:
            assert "FIXTURE-ANSWER" not in obj, "an independent assessor saw another participant's answer"
    # the renderer itself never puts agent-authored items in a blind block
    st = {"revision": 9, "content_available": True,
          "objective": {"request": "R", "constraints": "", "acceptance": "A", "brief_version": 1},
          "instructions": [{"seq": 3, "text": "keep it short", "kind": "message", "to": "all", "correction": True,
                            "standing": False, "status": "active"}],
          "decisions": {"approved": [], "rejected": [{"title": "option B", "reason": "too slow"}]},
          "disagreements": [{"agent": "codex", "text": "DRAFT-SECRET objection", "seq": 4}],
          "assumptions": [{"agent": "claude", "text": "DRAFT-SECRET assumption", "seq": 5}], "questions": [],
          "references": [], "deliverables": [{"name": "draft.md", "version": 1, "owner": "claude", "verification": None,
                                              "sha256": "abc", "path": "x"}],
          "progress": {"calls_done": 1, "calls_total": 2, "open_failures": [], "remaining": [], "next_step": None, "final": None}}
    blind = taskstate.render(st, "blind")
    assert "keep it short" in blind and "DRAFT-SECRET" not in blind and "draft.md" not in blind
    full = taskstate.render(st, "full")
    assert "DRAFT-SECRET assumption" in full and "option B" in full and "too slow" in full


def test_instructions_are_never_cut_to_fit():
    long = "Rule %d: " + "keep every figure in thousands " * 40
    st = {"revision": 1, "content_available": True,
          "objective": {"request": "R", "constraints": "", "acceptance": "", "brief_version": 1},
          "instructions": [{"seq": i, "text": long % i, "kind": "message", "to": "all", "correction": False,
                            "standing": False, "status": "active"} for i in range(1, 12)],
          "decisions": {"approved": [], "rejected": []}, "disagreements": [], "assumptions": [], "questions": [],
          "references": [], "deliverables": [],
          "progress": {"calls_done": 0, "calls_total": 0, "open_failures": [], "remaining": [], "next_step": None, "final": None}}
    out = taskstate.render(st, "full", budget=2000)
    assert all(f"Rule {i}:" in out for i in range(1, 12))       # the budget grew instead of dropping an instruction
    assert "Left out to keep this short" in out                  # lower-priority sections were dropped and named
