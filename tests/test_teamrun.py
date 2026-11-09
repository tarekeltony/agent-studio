"""Team runs on real agent calls (fixture adapter): workflow steps, review loops, communication rules, decisions,
pinned versions, temporary specialists, member replacement, programs with contracts, the blind arena (09-Nov-2026).
Run: cd tests && python -m pytest -q -p no:cacheprovider test_teamrun.py"""
import json
import time
from pathlib import Path

from test_studio import H, c, events, server  # noqa: F401
from studio import config

assert "AgentStudio" not in str(config.DATA), "tests must run on a temp data folder"
DONE = {"verified", "completed_unverified", "partial", "blocked", "failed", "cancelled", "interrupted", "checked_with_gaps"}


def ok(r, code=200):
    assert r.status_code == code, (r.status_code, r.text)
    return r.json()


def profile(name, provider, **kw):
    return ok(c.post("/api/profiles", json={"name": name, "provider": provider, "instructions": f"You are {name}.",
                                            **kw}, headers=H))["id"]


def team(name, members, **kw):
    return ok(c.post("/api/teams", json={"data": {"name": name, "members": members, **kw}, "note": "test"}, headers=H))


def wait_done(sid, timeout=40):
    t0 = time.time()
    while time.time() - t0 < timeout:
        s = c.get(f"/api/sessions/{sid}", headers=H).json()
        if s["status"] in DONE and not s["live"]["busy"]:
            return s
        time.sleep(0.1)
    raise AssertionError(f"{sid} still {s['status']}")


def wait_for(fn, timeout=30):
    t0 = time.time()
    while time.time() - t0 < timeout:
        v = fn()
        if v:
            return v
        time.sleep(0.1)
    raise AssertionError("condition not reached")


def run(tid, request, **kw):
    return ok(c.post(f"/api/teams/{tid}/run", json={"request": request, "confirmed": True, **kw}, headers=H))["id"]


def specs_for(sid):
    return [x for x in server.adapter.specs if x["task_id"].startswith(sid[-6:])]


def objectives(sid):
    return [x[2]["objective"] for x in server.adapter.calls if x[1].startswith(sid[-6:])]


def evs(sid, t):
    return [e for e in events(sid) if e["type"] == t]


def view(sid):
    return ok(c.get(f"/api/sessions/{sid}/team", headers=H))


def three_member_team(name="Pricing team", workflow=None, analysts="codex", **kw):
    w = profile("Writer W", "claude" if analysts != "claude" else "agy")
    a1 = profile("Analyst One", analysts)
    a2 = profile("Analyst Two", analysts)
    members = [{"id": "lead", "profile_id": w, "role": "writer"},
               {"id": "an1", "profile_id": a1, "role": "analyst", "reports_to": "lead"},
               {"id": "an2", "profile_id": a2, "role": "analyst", "reports_to": "lead"}]
    wf = workflow or {"version": 1, "steps": [
        {"id": "d1", "name": "Model A", "kind": "task", "assignee": "an1"},
        {"id": "d2", "name": "Model B", "kind": "task", "assignee": "an2"},
        {"id": "deliver", "name": "Write it up", "kind": "deliver", "assignee": "lead", "inputs": ["d1", "d2"]}]}
    return team(name, members, leader="lead", workflow=wf, **kw)


def test_each_step_is_a_real_call_by_its_own_member_and_same_provider_members_stay_isolated():
    t = three_member_team(analysts="claude")
    sid = run(t["id"], "Price the new bouquet range")
    wait_done(sid)
    disp = [e["meta"] for e in evs(sid, "assignment.dispatched")]
    assert sorted(d["member_id"] for d in disp) == ["an1", "an2", "lead"]       # one real call per step, no extras
    same = [s for s in specs_for(sid) if s["agent"] == "claude"]
    assert len(same) == 2 and len({s["new_id"] for s in same}) == 2 and all(s["new_id"] for s in same)  # own sessions
    rec = [e["meta"] for e in evs(sid, "native.recorded") if e["meta"]["agent"] == "claude"]
    assert len({r["native_id"] for r in rec}) == 2                                    # recorded separately, both real
    objs = objectives(sid)
    assert any("You are Analyst One" in o for o in objs) and any("You are Analyst Two" in o for o in objs)
    deliver = next(o for o in objs if "Write it up" in o)
    assert "Input from step d1 (by Analyst One)" in deliver and "Input from step d2 (by Analyst Two)" in deliver
    v = view(sid)
    assert {k: x["status"] for k, x in v["workflow"]["steps"].items()} == {"d1": "done", "d2": "done", "deliver": "done"}
    assert all(m["model_actual"] == f"fixture-{m['provider']}" for m in v["members"])   # what really ran
    fin = evs(sid, "final.result")[-1]["meta"]
    assert any(e["meta"].get("member_id") == "lead" and e["task_id"] == fin["final_task"]
               for e in evs(sid, "assignment.dispatched"))


def test_a_failed_review_sends_the_work_back_and_then_it_is_delivered():
    wf = {"version": 1, "steps": [
        {"id": "draft", "name": "Draft", "kind": "task", "assignee": "an1"},
        {"id": "check", "name": "Check", "kind": "review", "assignee": "an2", "inputs": ["draft"], "on": {"fail": "draft"}},
        {"id": "deliver", "name": "Deliver", "kind": "deliver", "assignee": "lead", "inputs": ["draft"], "after": ["check"]}]}
    t = three_member_team("Review loop team", wf)
    sid = run(t["id"], "Draft the price list [fixture:review-fail-once]")
    wait_done(sid)
    steps = [e["meta"]["step"] for e in evs(sid, "team.step.dispatched")]
    assert steps.count("draft") == 2 and steps.count("check") == 2 and steps.count("deliver") == 1
    redo = [o for o in objectives(sid) if "Workflow step: Draft (task), round 2" in o]
    assert redo and "Feedback that sent this step back to you" in redo[0]
    assert [e["meta"]["outcome"] for e in evs(sid, "team.step.completed") if e["meta"]["step"] == "check"] == ["fail", "pass"]


def test_communication_rules_are_enforced_not_just_described():
    t = three_member_team("Rules team", communication={"mode": "via_leader", "allow": []})
    sid = run(t["id"], "Price it [fixture:assign-codex]")
    wait_done(sid)
    blocked = [e["meta"] for e in evs(sid, "team.message.blocked")]
    assert blocked and all(b["type"] == "assign" for b in blocked) and blocked[0]["reason"]
    delivered = [e["meta"] for e in evs(sid, "team.message.delivered")]
    assert any(d["to"] == "tarek" and d["type"] == "question" for d in delivered)       # members can always ask Tarek
    lead_obj = next(o for o in objectives(sid) if "You are Writer W" in o)
    assert "write the summary for me" not in lead_obj                                    # the refused assignment never arrived


def test_a_decision_step_waits_for_tarek_and_follows_his_choice():
    wf = {"version": 1, "steps": [
        {"id": "draft", "name": "Draft", "kind": "task", "assignee": "an1"},
        {"id": "go", "name": "Publish this draft?", "kind": "decision", "after": ["draft"],
         "on": {"publish": "deliver", "rework": "draft"}},
        {"id": "deliver", "name": "Deliver", "kind": "deliver", "assignee": "lead", "inputs": ["draft"]}]}
    t = three_member_team("Decision team", wf)
    sid = run(t["id"], "Draft the launch note")
    v = wait_for(lambda: (lambda x: x if x["decisions"] else None)(view(sid)))
    assert v["decisions"][0]["options"] == ["publish", "rework"]
    assert any(d["session_id"] == sid for d in ok(c.get("/api/inbox", headers=H))["decisions"])
    assert c.post(f"/api/sessions/{sid}/team/decision", json={"step": "go", "choice": "maybe"}, headers=H).status_code == 400
    ok(c.post(f"/api/sessions/{sid}/team/decision", json={"step": "go", "choice": "publish"}, headers=H))
    wait_done(sid)
    assert [e["meta"]["step"] for e in evs(sid, "team.step.dispatched")] == ["draft", "deliver"]
    assert not any(d["session_id"] == sid for d in ok(c.get("/api/inbox", headers=H))["decisions"])


def test_a_run_is_pinned_to_its_team_version():
    t = three_member_team("Pinned team")
    sid = run(t["id"], "Price it")
    data = t["data"]
    data["members"][0]["role"] = "editor in chief"
    assert ok(c.put(f"/api/teams/{t['id']}", json={"data": data, "note": "renamed role"}, headers=H))["version"] == 2
    wait_done(sid)
    s = ok(c.get(f"/api/sessions/{sid}", headers=H))
    assert s["settings"]["team_run"]["version"] == 1 and s["routing"]["team"]["version"] == 1
    assert view(sid)["team"]["version"] == 1
    assert all("editor in chief" not in o for o in objectives(sid))


def test_a_specialist_waits_for_approval_then_runs_one_real_call():
    wf = {"version": 1, "steps": [
        {"id": "draft", "name": "Draft", "kind": "task", "assignee": "an1"},
        {"id": "go", "name": "Continue?", "kind": "decision", "after": ["draft"], "on": {"yes": "deliver"}},
        {"id": "deliver", "name": "Deliver", "kind": "deliver", "assignee": "lead", "inputs": ["draft"]}]}
    t = three_member_team("Specialist team", wf, specialists={"policy": "ask", "max_count": 1})
    sid = run(t["id"], "Price it [fixture:want-specialist-codex]")
    v = wait_for(lambda: (lambda x: x if x["decisions"] else None)(view(sid)))
    req = [s for s in v["specialists"] if s["state"] == "requested"]
    assert len(req) == 1 and req[0]["requested_by"] == "an1"
    assert not any("temporary specialist for one assignment" in o for o in objectives(sid))   # nothing before approval
    ok(c.post(f"/api/sessions/{sid}/team/specialists/{req[0]['id']}", json={"approve": True}, headers=H))
    wait_for(lambda: evs(sid, "team.specialist.finished"))
    ok(c.post(f"/api/sessions/{sid}/team/decision", json={"step": "go", "choice": "yes"}, headers=H))
    wait_done(sid)
    spec_calls = [o for o in objectives(sid) if "temporary specialist for one assignment" in o]
    assert len(spec_calls) == 1 and "check the totals" in spec_calls[0]
    assert "specialist_request" not in spec_calls[0]                                     # depth 1: it cannot add more
    tmp = [m for m in view(sid)["members"] if m["temporary"]]
    assert len(tmp) == 1 and tmp[0]["state"] == "done"


def test_specialist_limits_hold_even_for_the_leader():
    t = three_member_team("No specialists", specialists={"policy": "leader_within_limits", "max_count": 0})
    sid = run(t["id"], "Price it [fixture:want-specialist-codex]")
    wait_done(sid)
    assert not any("temporary specialist for one assignment" in o for o in objectives(sid))
    assert all("specialist_request" not in o for o in objectives(sid))                  # not even offered at limit 0


def test_replacing_a_member_mid_run_hands_over_and_never_doubles_ownership():
    wf = {"version": 1, "steps": [
        {"id": "s1", "name": "First pass", "kind": "task", "assignee": "an1"},
        {"id": "go", "name": "Continue?", "kind": "decision", "after": ["s1"], "on": {"yes": "s2"}},
        {"id": "s2", "name": "Second pass", "kind": "task", "assignee": "an1", "inputs": ["s1"]},
        {"id": "deliver", "name": "Deliver", "kind": "deliver", "assignee": "lead", "inputs": ["s2"]}]}
    t = three_member_team("Replace team", wf)
    other = profile("Analyst Agy", "agy")
    sid = run(t["id"], "Price it")
    wait_for(lambda: view(sid)["decisions"])
    assert c.post(f"/api/sessions/{sid}/team/replace", json={"member_id": "an1", "profile_id": other},
                  headers=H).status_code == 400                                           # a reason is required
    r = ok(c.post(f"/api/sessions/{sid}/team/replace", json={"member_id": "an1", "profile_id": other,
                                                             "reason": "agy is faster on this"}, headers=H))
    assert r["new_member"] == "an1-r1"
    ok(c.post(f"/api/sessions/{sid}/team/decision", json={"step": "go", "choice": "yes"}, headers=H))
    wait_done(sid)
    disp = [(e["meta"]["step"], e["meta"]["member"]) for e in evs(sid, "team.step.dispatched")]
    assert ("s1", "an1") in disp and ("s2", "an1-r1") in disp and ("s2", "an1") not in disp
    assert [x for x in specs_for(sid) if x["agent"] == "agy"]
    s2_obj = next(o for o in objectives(sid) if "Workflow step: Second pass" in o)
    assert "Handoff: you replace Analyst One" in s2_obj and "agy is faster on this" in s2_obj
    old = next(m for m in view(sid)["members"] if m["id"] == "an1")
    assert old["state"] == "replaced" and old["replaced_by"] == "an1-r1"


def test_a_team_that_cannot_run_is_refused_before_any_call():
    w = profile("Lonely", "claude")
    t = team("Broken flow", [{"id": "a", "profile_id": w, "role": "writer"}], leader="a",
             workflow={"version": 1, "steps": [{"id": "x", "name": "X", "kind": "task", "assignee": "nobody"}]})
    before = len(server.adapter.calls)
    r = c.post(f"/api/teams/{t['id']}/run", json={"request": "go"}, headers=H)
    assert r.status_code == 400 and len(server.adapter.calls) == before


def test_workflow_validation_and_saved_workflows():
    t = three_member_team("Validation team")
    bad = {"version": 1, "steps": [{"id": "a", "name": "A", "kind": "task", "assignee": "role:designer"}]}
    v = ok(c.post("/api/workflows/validate", json={"spec": bad, "team": {"id": t["id"]}}, headers=H))
    assert not v["ok"] and v["unmapped"][0]["role"] == "designer"
    good = {"version": 1, "steps": [{"id": "a", "name": "A", "kind": "deliver", "assignee": "role:analyst"}]}
    assert ok(c.post("/api/workflows/validate", json={"spec": good, "team": {"id": t["id"]}}, headers=H))["ok"]
    w = ok(c.post("/api/workflows", json={"name": "One step", "spec": good}, headers=H))
    assert any(x["id"] == w["id"] for x in ok(c.get("/api/workflows", headers=H))["workflows"])


def test_a_program_passes_accepted_deliveries_and_escalates_a_broken_contract():
    a = three_member_team("Research team")
    b = three_member_team("Writing team")
    p = ok(c.post("/api/programs", json={"name": "Launch", "request": "Plan the launch", "teams": [
        {"team_id": a["id"], "assignment": "Research the market", "needs": [], "contract": {"required": ["capacity"]}},
        {"team_id": b["id"], "assignment": "Write the plan", "needs": [0],
         "contract": {"required": ["a section that does not exist"]}}]}, headers=H))
    pid = p["id"]
    got = wait_for(lambda: (lambda x: x if x["status"] == "waiting" else None)(
        c.get(f"/api/programs/{pid}", headers=H).json()), 60)
    t0, t1 = got["teams"]
    assert t0["state"] == "accepted" and t0["deliveries"][0]["accepted"] is True
    assert t1["state"] == "review" and t1["deliveries"][0]["missing"] == ["a section that does not exist"]
    second = [x[2]["objective"] for x in server.adapter.calls if x[1].startswith(t1["session_id"][-6:])]
    assert any("Accepted delivery from team Research team" in o for o in second)
    esc = got["escalations"][0]
    assert esc["open"] and "misses" in esc["message"]
    done = ok(c.post(f"/api/programs/{pid}/escalations/0", json={"choice": "accept"}, headers=H))
    assert done["teams"][1]["state"] == "accepted"
    wait_for(lambda: c.get(f"/api/programs/{pid}", headers=H).json()["status"] == "completed")


def test_a_program_with_teams_waiting_on_each_other_is_refused():
    a = three_member_team("Cycle A")
    r = c.post("/api/programs", json={"name": "Loop", "request": "x", "teams": [
        {"team_id": a["id"], "assignment": "one", "needs": [1]}, {"team_id": a["id"], "assignment": "two", "needs": [0]}]},
        headers=H)
    assert r.status_code == 400 and "circle" in r.text


def test_the_arena_is_blind_isolated_and_records_the_preference():
    t = three_member_team("Arena team")
    data = t["data"]
    data["members"][1]["role"] = "senior analyst"
    ok(c.put(f"/api/teams/{t['id']}", json={"data": data, "note": "v2"}, headers=H))
    a = ok(c.post("/api/arena", json={"request": "Price the range", "criteria": ["accuracy"], "blind": True,
                                      "entries": [{"team_id": t["id"], "version": 1}, {"team_id": t["id"], "version": 2}]},
                  headers=H))
    assert all("team_name" not in e and "session_id" not in e for e in a["entries"])     # names hidden while blind
    aid = a["id"]
    wait_for(lambda: c.get(f"/api/arena/{aid}", headers=H).json()["status"] == "done", 60)
    got = ok(c.get(f"/api/arena/{aid}", headers=H))
    assert all(e["deliverable"]["text"] for e in got["entries"]) and "team_name" not in got["entries"][0]
    rated = ok(c.post(f"/api/arena/{aid}/rate", json={"entry": "A", "scores": {"accuracy": 9}}, headers=H))
    assert next(e for e in rated["entries"] if e["key"] == "A")["scores"] == {}          # 9 is not a 1 to 5 score
    pref = ok(c.post(f"/api/arena/{aid}/prefer", json={"entry": "B", "task_type": "pricing"}, headers=H))
    assert pref["preferred"] == "B" and all(e.get("team_name") for e in pref["entries"])  # revealed after the pick
    for e in pref["entries"]:
        s = ok(c.get(f"/api/sessions/{e['session_id']}", headers=H))
        assert s["settings"]["arena"]["id"] == aid and not s.get("project")


# ---------------------------------------------------------------- fixes from the independent Codex review (09-Nov)
def test_review_feedback_obeys_the_communication_rules():
    wf = {"version": 1, "steps": [
        {"id": "draft", "name": "Draft", "kind": "task", "assignee": "an1"},
        {"id": "check", "name": "Check", "kind": "review", "assignee": "an2", "inputs": ["draft"], "on": {"fail": "draft"}},
        {"id": "deliver", "name": "Deliver", "kind": "deliver", "assignee": "lead", "inputs": ["draft"], "after": ["check"]}]}
    t = three_member_team("Feedback rules team", wf, communication={"mode": "via_leader", "allow": []})
    sid = run(t["id"], "Draft it [fixture:review-fail-once]")
    wait_done(sid)
    redo = next(o for o in objectives(sid) if "Workflow step: Draft (task), round 2" in o)
    assert "its text is withheld by the team" in redo and "FIXTURE-ANSWER" not in redo.split("Feedback that sent")[1]
    assert any("feedback:" in w["reason"] for e in evs(sid, "team.step.inputs_withheld") for w in e["meta"]["withheld"])


def test_arena_runs_in_an_isolated_workspace_and_stays_outside_projects():
    t = three_member_team("Isolated arena team")
    data = t["data"]
    data["members"][0]["role"] = "lead writer"
    ok(c.put(f"/api/teams/{t['id']}", json={"data": data, "note": "v2"}, headers=H))
    a = ok(c.post("/api/arena", json={"request": "Price it", "criteria": ["accuracy"], "blind": False,
                                      "entries": [{"team_id": t["id"], "version": 1}, {"team_id": t["id"], "version": 2}]},
                  headers=H))
    wait_for(lambda: c.get(f"/api/arena/{a['id']}", headers=H).json()["status"] == "done", 60)
    for e in ok(c.get(f"/api/arena/{a['id']}", headers=H))["entries"]:
        assert {x["perm"] for x in specs_for(e["session_id"])} == {"work"}
        r = c.patch(f"/api/sessions/{e['session_id']}", json={"project": "Brand Refresh"}, headers=H)
        assert r.status_code == 409


def test_a_member_at_its_usage_limit_is_never_run_by_another_provider():
    t = three_member_team("Quota team")
    server.mgr.set_limit("codex", {"until": time.time() + 600, "note": "fixture quota"})
    try:
        sid = run(t["id"], "Price it")
        wait_done(sid)
    finally:
        server.mgr.clear_limit("codex")
    disp = [e["meta"] for e in evs(sid, "assignment.dispatched")]
    assert all(d.get("member_id") != "an1" and d.get("member_id") != "an2" for d in disp)
    un = [e["meta"] for e in evs(sid, "agent.unavailable")]
    assert un and all(u["to"] is None for u in un)


def test_a_team_with_markup_in_step_ids_or_route_names_is_refused():
    w = profile("Safe Writer", "claude")
    bad = {"version": 1, "steps": [{"id": "x", "name": "X", "kind": "decision", "on": {'yes" onfocus="alert(1)': "end"}}]}
    r = c.post("/api/teams", json={"data": {"name": "Injected", "members": [{"id": "a", "profile_id": w, "role": "w"}],
                                            "workflow": bad}}, headers=H)
    assert r.status_code == 400 and "route names" in r.text
    bad2 = {"version": 1, "steps": [{"id": "<img>", "name": "X", "kind": "task", "assignee": "a"}]}
    r = c.post("/api/teams", json={"data": {"name": "Injected 2", "members": [{"id": "a", "profile_id": w, "role": "w"}],
                                            "workflow": bad2}}, headers=H)
    assert r.status_code == 400 and "step ids" in r.text


def test_packages_never_read_or_point_at_files_outside_the_allowed_folders(tmp_path):
    import os
    secret = Path(os.path.expanduser("~")) / ".ssh" / "id_rsa_fixture_never_created"
    outside = tmp_path / "notes.md"
    outside.write_text("OUTSIDE-FILE-MARKER", encoding="utf-8")
    pid = profile("Ref Writer", "claude", references=[{"name": "key", "path": str(secret)},
                                                       {"name": "notes", "path": str(outside)}])
    t = team("Ref team", [{"id": "a", "profile_id": pid, "role": "writer"}], leader="a")
    pkg = ok(c.get(f"/api/teams/{t['id']}/export?include_refs=1", headers=H))
    assert "OUTSIDE-FILE-MARKER" not in json.dumps(pkg) and not (pkg.get("references") or {})
    # a package pointing a member at a secret: imported, but the path is removed and reported
    pkg2 = json.loads(json.dumps(pkg))
    rep = ok(c.post("/api/teams/import", json={"package": pkg2, "dry_run": False}, headers=H))
    assert {r["why"] for r in rep["reference_paths_removed"]} >= {"inside a hidden settings folder or a hidden file"}
    prof = ok(c.get(f"/api/profiles/{rep['created']['profiles'][next(iter(rep['created']['profiles']))]}", headers=H))
    assert all(not r.get("path") for r in prof["references"])


def test_dotfiles_in_home_and_home_as_a_root_are_never_allowed(monkeypatch):
    import os
    from studio import teams as T
    home = os.path.expanduser("~")
    assert not T.ref_allowed(os.path.join(home, ".netrc"))[0]
    monkeypatch.setattr(config, "app_settings", lambda: {"approved_roots": [home]})
    ok_, why = T.ref_allowed(os.path.join(home, "Documents", "brand.docx"))
    assert not ok_ and "outside" in why


def test_a_team_run_resumes_after_a_restart_without_repeating_finished_steps_or_decisions():
    """09-Nov: the studio stops while the delivery step runs. After restart the conversation is 'interrupted'; Resume
    reuses the finished step and Tarek's decision, and only the interrupted delivery step runs again."""
    wf = {"version": 1, "steps": [
        {"id": "draft", "name": "Draft", "kind": "task", "assignee": "an1"},
        {"id": "go", "name": "Publish this draft?", "kind": "decision", "after": ["draft"], "on": {"publish": "deliver"}},
        {"id": "deliver", "name": "Deliver", "kind": "deliver", "assignee": "lead", "inputs": ["draft"]}]}
    t = three_member_team("Restart team", wf)
    sid = run(t["id"], "Draft the launch note")
    wait_for(lambda: view(sid)["decisions"])
    ok(c.post(f"/api/sessions/{sid}/team/decision", json={"step": "go", "choice": "publish"}, headers=H))
    wait_done(sid)
    before = len(objectives(sid))
    s = ok(c.get(f"/api/sessions/{sid}", headers=H))
    victim = next(x for x in s["tasks"] if x["step_key"].startswith("wf-deliver-"))
    server.store.update_task(victim["id"], status="running", runtime_session=None)      # the studio stopped here
    server.store.update_session(sid, status="running")
    server.mgr.runners.pop(sid, None)
    server.mgr.team_runs.pop(sid, None)
    server.mgr.recover()
    assert ok(c.get(f"/api/sessions/{sid}", headers=H))["status"] == "interrupted"
    assert c.get(f"/api/sessions/{sid}/team", headers=H).status_code == 200      # the stored view still answers
    ok(c.post(f"/api/sessions/{sid}/control", json={"action": "resume"}, headers=H))
    s2 = wait_done(sid)
    again = objectives(sid)[before:]
    assert len(again) == 1 and "Workflow step: Deliver" in again[0], "only the interrupted delivery step runs again"
    assert not [d for d in view(sid)["decisions"]], "the decision Tarek already took is not asked again"
    reused = {e["meta"]["step"] for e in events(sid) if e["type"] == "checkpoint.reused"}
    assert any(k.startswith("wf-draft-") for k in reused)
    assert s2["status"] in ("verified", "completed_unverified", "checked_with_gaps", "partial")
