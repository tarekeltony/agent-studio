"""Recovery after interruptions and failures (09-Nov-2026): resume remaining work without repeating completed steps,
reconcile an interrupted step from the agent's own history before repeating it, keep other agents' work when one fails,
retry a temporary failure once, and tell the system's waiting apart from Tarek's decisions."""
import time

from test_studio import H, c, calls_for, create, events, server, wait  # noqa: F401
from studio import recovery


def idle(sid, timeout=40):
    t0 = time.time()
    while time.time() - t0 < timeout:
        s = c.get(f"/api/sessions/{sid}", headers=H).json()
        if not s["live"]["busy"] and s["status"] not in ("running", "created"):
            return s
        time.sleep(0.1)
    raise AssertionError("still busy")


def crash(sid, step_prefix):
    """Simulate the studio stopping while one step ran: that step is 'running' again, the runner is gone, recover()."""
    s = c.get(f"/api/sessions/{sid}", headers=H).json()
    victim = next(t for t in s["tasks"] if t["step_key"].startswith(step_prefix))
    server.store.update_task(victim["id"], status="running", runtime_session=None)
    server.store.update_session(sid, status="running")
    server.mgr.runners.pop(sid, None)
    server.mgr.recover()
    return victim


def test_resume_reruns_only_the_interrupted_step():
    sid = create(request="Assess the plan", mode="review")
    s = wait(sid)
    before = len(calls_for(sid))
    done_steps = {t["step_key"] for t in s["tasks"] if t["status"] == "completed"}
    victim = crash(sid, "r1-codex")
    assert c.get(f"/api/sessions/{sid}", headers=H).json()["status"] == "interrupted"
    assert any(e["type"] == "checkpoint.uncertain" and e["task_id"] == victim["id"] for e in events(sid))
    r = c.post(f"/api/sessions/{sid}/control", json={"action": "resume"}, headers=H)
    assert r.status_code == 200, r.text
    s2 = idle(sid)
    new_calls = calls_for(sid)[before:]
    assert [a for a, _, _ in new_calls] == ["codex"], "only the interrupted step runs again"
    assert "An earlier attempt of this step was interrupted" in new_calls[0][2]["objective"]
    reused = {e["meta"]["step"] for e in events(sid) if e["type"] == "checkpoint.reused"}
    assert done_steps - {victim["step_key"]} <= reused, "completed steps are reused, not run again"
    assert s2["status"] in ("verified", "checked_with_gaps", "partial", "completed_unverified")


def test_an_interrupted_step_found_finished_in_the_agents_history_is_not_repeated(monkeypatch):
    sid = create(request="Assess the plan", mode="review")
    wait(sid)
    before = len(calls_for(sid))
    monkeypatch.setattr(recovery, "recovered_answer",
                        lambda agent, nid, since: "Recovered answer.\n```peer-result\n{\"status\": \"done\"}\n```")
    victim = crash(sid, "r1-codex")
    t = next(x for x in c.get(f"/api/sessions/{sid}", headers=H).json()["tasks"] if x["id"] == victim["id"])
    assert t["status"] == "completed" and t["outcome"]["recovered"]
    assert any(e["type"] == "checkpoint.recovered" for e in events(sid))
    c.post(f"/api/sessions/{sid}/control", json={"action": "resume"}, headers=H)
    idle(sid)
    assert len(calls_for(sid)) == before, "a step reconciled as finished is never run again"


def test_a_message_queued_before_the_restart_is_not_lost():
    sid = create(request="Write the memo", mode="direct", coordinator="claude")
    wait(sid)
    e = server.store.add_event(sid, "user.message", kind="user", sender="you", recipient="all", msg_type="message",
                               meta={"kind": "message", "has_body": True}, body={"text": "Add a closing line."})
    server.store.update_session(sid, status="running")
    server.mgr.runners.pop(sid, None)
    server.mgr.recover()
    before = len(calls_for(sid))
    c.post(f"/api/sessions/{sid}/control", json={"action": "resume"}, headers=H)
    idle(sid)
    resumed = next(x for x in events(sid) if x["type"] == "control.resumed")
    assert e["seq"] in resumed["meta"]["checkpoint"]["messages_requeued"]
    assert any("Add a closing line." in b["objective"] for _, _, b in calls_for(sid)[before:])


def test_one_agents_failure_keeps_the_others_work():
    sid = create(request="Assess the plan [fixture:fail-codex]", mode="review")
    s = wait(sid)
    claude = [t for t in s["tasks"] if t["agent"] == "claude" and t["status"] == "completed"]
    assert claude, "Claude's completed work is kept"
    failed = [e for e in events(sid) if e["type"] == "task.failed"]
    assert failed and failed[0]["meta"]["needs"] == "you" and failed[0]["meta"]["next_action"]


def test_a_temporary_failure_is_retried_once_automatically(monkeypatch):
    monkeypatch.setattr(recovery, "AUTO_RETRY_WAIT_S", 0)
    sid = create(request="Write it [fixture:transient-claude]", mode="direct", coordinator="claude")
    s = wait(sid)
    auto = [e for e in events(sid) if e["type"] == "retry.auto"]
    assert len(auto) == 1
    first_fail = next(e for e in events(sid) if e["type"] == "task.failed")
    assert first_fail["meta"]["needs"] == "system"
    assert any(t["step_key"].endswith("-auto1") and t["status"] == "completed" for t in s["tasks"])


def test_failure_kinds_tell_the_system_from_tarek():
    assert recovery.failure_kind("failed", {"stderr_tail": "ECONNRESET"})["needs"] == "system"
    assert recovery.failure_kind("timeout", {})["needs"] == "you"
    assert recovery.failure_kind("blocked", {"transport": "refused"})["needs"] == "you"
    assert recovery.failure_kind("failed", {}, quota=True)["needs"] == "system"
    assert recovery.failure_kind("completed", {})["needs"] == "none"
