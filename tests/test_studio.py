"""Deterministic tests against TEST FIXTURE adapters (no real agents). Run: python -m pytest tests/test_studio.py -q"""
import hashlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path

DATA = Path(tempfile.mkdtemp(prefix="studio-test-"))
os.environ["STUDIO_DATA"] = str(DATA)
os.environ["STUDIO_TEST_FIXTURES"] = "1"
os.environ["STUDIO_TOKEN_OVERRIDE"] = "test-token"
# These tests check the guarded path (read-only defaults, acknowledgement, boundary rule). Tarek's 02-Nov default
# (full access + web, no acknowledgement) is tested separately in test_v2 with this setting turned on.
(DATA / "settings.json").write_text(json.dumps({"full_access_standing": False, "web": False,
                                                "modes": {"claude": "read", "codex": "read", "agy": "read"}}), encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from studio import config, router, server  # noqa: E402
from studio.orchestrator import Manager  # noqa: E402

H = {"X-Studio-Token": "test-token"}
c = TestClient(server.app)
TERMINAL = {"verified", "completed_unverified", "partial", "blocked", "failed", "cancelled", "interrupted", "checked_with_gaps"}


def create(**kw):
    body = {"request": "Count the unique active units and their capacity.", "settings": {"confirm_calls": 99}}
    body.update(kw)
    r = c.post("/api/sessions", json=body, headers=H)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def wait(sid, until=TERMINAL, timeout=20):
    t0 = time.time()
    while time.time() - t0 < timeout:
        s = c.get(f"/api/sessions/{sid}", headers=H).json()
        if s["status"] in until and not s["live"]["busy"]:
            return s
        time.sleep(0.1)
    raise AssertionError(f"session {sid} did not reach {until}: {s['status']}")


def events(sid, after=0):
    return c.get(f"/api/sessions/{sid}/events?after={after}", headers=H).json()


def calls_for(sid):
    return [x for x in server.adapter.calls if x[1].startswith(sid[-6:])]


# ---------------------------------------------------------------- security
def test_token_host_origin():
    assert c.get("/api/sessions").status_code == 401
    assert c.get("/api/sessions", headers={"X-Studio-Token": "wrong"}).status_code == 401
    assert c.get("/api/sessions", headers={**H, "host": "evil.example:8765"}).status_code == 403
    r = c.post("/api/sessions", json={"request": "x"}, headers={**H, "origin": "http://evil.example"})
    assert r.status_code == 403
    assert c.get("/").status_code == 200 and "test-token" in c.get("/").text
    assert c.get("/static/..%2Fstudio%2Fserver.py").status_code == 404


def test_no_shell_endpoint_and_attachment_limits():
    paths = {r.path for r in server.app.routes}
    assert not any("shell" in p or "exec" in p or "command" in p for p in paths)
    r = c.post("/api/sessions", json={"request": "x", "attachments": [{"path": "C:/Windows/win.ini"}]}, headers=H)
    assert r.status_code == 403


# ---------------------------------------------------------------- coordinators and real calls to the others
@pytest.mark.parametrize("coord", ["claude", "codex", "agy"])
def test_each_agent_can_coordinate_review(coord):
    sid = create(mode="review", coordinator=coord)
    s = wait(sid)
    agents = {a for a, _, _ in calls_for(sid)}
    assert agents == {"claude", "codex", "agy", "hermes", "kimi"}, agents
    assert s["coordinator"] == coord
    syn = [t for t in s["tasks"] if t["step_key"] == "synthesis"]
    assert syn and syn[0]["agent"] == coord
    ver = [t for t in s["tasks"] if t["step_key"].startswith("verify")]
    assert ver and ver[0]["agent"] != coord
    assert s["status"] == "verified"


def test_blind_round_inputs_do_not_leak():
    sid = create(mode="review", coordinator="claude")
    wait(sid)
    calls = calls_for(sid)
    r1 = [(a, b) for a, t, b in calls if "-r1-" in t]
    r2 = [(a, b) for a, t, b in calls if "-r2-" in t]
    assert len(r1) == 5 and len(r2) == 5
    for a, b in r1:
        assert "FIXTURE-ANSWER" not in json.dumps(b), f"round-1 brief for {a} contains another answer"
    for a, b in r2:
        others = [x for x in ("CLAUDE", "CODEX", "AGY") if x != a.upper()]
        txt = json.dumps(b)
        assert all(f"FIXTURE-ANSWER-{o}" in txt for o in others)


@pytest.mark.parametrize("coord", ["claude", "codex", "agy"])
def test_direct_addresses_one_agent_only(coord):
    sid = create(mode="direct", coordinator=coord, request="Rewrite this sentence more formally: thanks a lot.")
    s = wait(sid)
    assert {a for a, _, _ in calls_for(sid)} == {coord}
    assert s["status"] == "completed_unverified"      # nobody else verified it, and the UI says so


# ---------------------------------------------------------------- events and reconnection
def test_event_ids_seq_and_reconnect_no_duplicates():
    sid = create(mode="review", coordinator="codex")
    wait(sid)
    ev = events(sid)
    seqs = [e["seq"] for e in ev]
    assert seqs == list(range(1, len(seqs) + 1))
    assert len({e["id"] for e in ev}) == len(ev)
    n_calls = len(calls_for(sid))
    half = seqs[len(seqs) // 2]
    again = events(sid, half)
    assert [e["seq"] for e in again] == seqs[half:]
    for _ in range(3):                          # reconnecting clients never trigger dispatches
        events(sid, 0)
    assert len(calls_for(sid)) == n_calls
    # unified and lane views are projections of the same events: every agent message names its real sender task
    msgs = [e for e in ev if e["type"] == "agent.message"]
    tasks = {t["id"]: t for t in c.get(f"/api/sessions/{sid}", headers=H).json()["tasks"]}
    assert all(tasks[m["task_id"]]["agent"] == m["sender"] for m in msgs)


def test_sse_stream_resumes_after_last_event_id():
    sid = create(mode="direct", coordinator="claude")
    wait(sid)
    last = events(sid)[-1]["seq"]
    with c.stream("GET", f"/api/sessions/{sid}/stream?token=test-token&limit=2", headers={"last-event-id": str(last - 2)}) as r:
        got = []
        for line in r.iter_lines():
            if line.startswith("id: "):
                got.append(int(line[4:]))
            if len(got) == 2:
                break
    assert got == [last - 1, last]


# ---------------------------------------------------------------- pause, cancel, timeout, recovery
def test_pause_holds_dispatch_then_resume():
    sid = create(mode="review", coordinator="claude", request="[fixture:slowstart] analyse the units")
    c.post(f"/api/sessions/{sid}/control", json={"action": "pause"}, headers=H)
    time.sleep(0.6)
    before = len(calls_for(sid))
    time.sleep(0.6)
    assert len(calls_for(sid)) == before, "dispatches continued while paused"
    c.post(f"/api/sessions/{sid}/control", json={"action": "resume"}, headers=H)
    s = wait(sid)
    assert s["status"] == "verified"
    types = [e["type"] for e in events(sid)]
    assert "control.paused" in types and "control.resumed" in types


def test_cancel_terminates_running_and_reports_partial():
    sid = create(mode="direct", coordinator="codex", request="[fixture:timeout] long job")
    time.sleep(0.5)
    c.post(f"/api/sessions/{sid}/control", json={"action": "cancel"}, headers=H)
    s = wait(sid)
    assert s["status"] == "cancelled"
    assert any(t["status"] == "cancelled" for t in s["tasks"])
    assert "control.cancelled" in [e["type"] for e in events(sid)]


def test_failure_states_are_first_class():
    for marker, expect in (("[fixture:fail]", "failed"), ("[fixture:blocked]", "blocked"), ("[fixture:malformed]", "partial")):
        sid = create(mode="direct", coordinator="agy", request=f"{marker} do it")
        s = wait(sid)
        assert s["tasks"][0]["status"] == expect, (marker, s["tasks"][0]["status"])
        assert s["status"] != "verified"


def test_verification_fail_is_not_verified():
    sid = create(mode="review", coordinator="claude", acceptance="[fixture:verify-fail] exact numbers")
    s = wait(sid)
    assert s["status"] == "partial"
    assert s["outcome"]["verification"]["verdict"] == "FAIL"


def test_recovery_marks_interrupted_and_resume_reuses_checkpoint():
    sid = create(mode="review", coordinator="claude")
    wait(sid)
    n = len(calls_for(sid))
    st = server.store
    st.update_session(sid, status="running")                     # simulate a crash mid-session
    syn = [t for t in st.tasks(sid) if t["step_key"] == "synthesis"][0]
    st.update_task(syn["id"], status="running")
    m2 = Manager(st, server.adapter)
    m2.recover()
    assert st.session(sid)["status"] == "interrupted"
    server.mgr.runners.pop(sid, None)
    c.post(f"/api/sessions/{sid}/control", json={"action": "resume"}, headers=H)
    s = wait(sid)
    new_calls = calls_for(sid)[n:]
    assert all("-r1-" not in t and "-r2-" not in t for _, t, _ in new_calls), "completed steps were re-dispatched"
    assert "checkpoint.reused" in [e["type"] for e in events(sid)]
    assert s["status"] == "verified"


# ---------------------------------------------------------------- human participation
def test_user_message_applied_at_next_boundary():
    sid = create(mode="direct", coordinator="claude")
    wait(sid)
    r = c.post(f"/api/sessions/{sid}/messages", json={"target": "codex", "kind": "correction", "text": "Use 6,500 as capacity."}, headers=H)
    assert r.status_code == 200
    wait(sid)
    ev = events(sid)
    assert "user.message" in [e["type"] for e in ev] and "user.applied" in [e["type"] for e in ev]
    last_codex = [b for a, t, b in calls_for(sid) if a == "codex"][-1]
    assert "Use 6,500 as capacity." in json.dumps(last_codex)


def test_brief_update_reports_affected_work():
    sid = create(mode="direct", coordinator="claude", request="[fixture:timeout] slow")
    time.sleep(0.4)
    c.post(f"/api/sessions/{sid}/brief", json={"acceptance": "Must state 6 units."}, headers=H)
    ev = [e for e in events(sid) if e["type"] == "brief.updated"][0]
    assert ev["meta"]["in_flight_affected"], "in-flight task not reported"
    c.post(f"/api/sessions/{sid}/control", json={"action": "cancel"}, headers=H)
    wait(sid)


def test_team_and_discussion_modes():
    sid = create(mode="team", coordinator="claude", request="Prepare: 1. totals 2. a note 3. a check")
    s = wait(sid)
    owners = {t["agent"] for t in s["tasks"] if t["step_key"].startswith("team-w")}
    assert owners == {"codex", "agy"}
    sid = create(mode="discussion", coordinator="codex", request="[fixture:object] Debate the capacity figure",
                 settings={"max_rounds": 2, "confirm_calls": 99})
    s = wait(sid)
    assert s["outcome"]["objections_raised"]          # v2: raw objections are a record, not "still open" issues


# ---------------------------------------------------------------- artifacts, privacy, inputs
def test_artifacts_download_and_inputs_unchanged():
    up = c.post("/api/uploads", files={"file": ("units.csv", b"Unit,Capacity\nU01,1000\n")}, headers=H).json()
    h0 = hashlib.sha256(Path(up["path"]).read_bytes()).hexdigest()
    sid = create(mode="direct", coordinator="claude", request="[fixture:artifact] produce a file", attachments=[up])
    s = wait(sid)
    arts = s["artifacts"]
    assert any(a["kind"] == "agent file" for a in arts) and any(a["name"] == "final_result.md" for a in arts)
    for a in arts:
        r = c.get(f"/api/artifacts/{a['id']}/download", headers=H)
        assert r.status_code == 200 and hashlib.sha256(r.content).hexdigest() == a["sha256"]
    assert hashlib.sha256(Path(up["path"]).read_bytes()).hexdigest() == h0
    assert c.get("/api/artifacts/doesnotexist/download", headers=H).status_code == 404


def test_sensitive_session_is_ephemeral():
    sid = create(mode="direct", coordinator="claude", sensitive=True, request="Summarise the synthetic roster")
    wait(sid)
    s = c.get(f"/api/sessions/{sid}", headers=H).json()
    assert s["retention"] == "ephemeral"
    n = server.store.content.execute("SELECT COUNT(*) FROM event_body WHERE session_id=?", (sid,)).fetchone()[0]
    assert n == 0, "ephemeral content was written to disk"
    md = c.get(f"/api/sessions/{sid}/export?format=md", headers=H).text
    assert "Summarise the synthetic roster" in md     # still in memory during this run


def test_export_and_delete_keep_deliverables():
    sid = create(mode="direct", coordinator="claude")
    wait(sid)
    assert c.get(f"/api/sessions/{sid}/export?format=json", headers=H).status_code == 200
    d = config.DATA / "deliverables" / sid
    assert d.exists()
    assert c.delete(f"/api/sessions/{sid}", headers=H).status_code == 200
    assert d.exists(), "deliverables must survive session deletion unless explicitly removed"


# ---------------------------------------------------------------- routing
def test_auto_routing():
    simple = router.decide("Rewrite this paragraph to be shorter: Our team met on Monday and agreed the plan.")
    assert simple["pattern"] == "direct" and len(simple["participants"]) == 1
    big = router.decide("Analyse the attached unit list, reconcile duplicates and recommend the capacity figure for the "
                        "budget decision.", attachments=[{"path": "x"}])
    assert big["pattern"] == "review" and len(big["participants"]) >= 2
    assert router.decide("Calculate the total capacity in the CSV")["coordinator"] == "codex"
    assert router.decide("Debate the pros and cons of option A")["pattern"] == "discussion"


def test_confirmation_threshold():
    sid = create(mode="review", coordinator="claude", settings={"confirm_calls": 3})
    time.sleep(0.3)
    s = c.get(f"/api/sessions/{sid}", headers=H).json()
    assert s["status"] == "awaiting_confirmation" and not calls_for(sid)
    c.post(f"/api/sessions/{sid}/control", json={"action": "confirm"}, headers=H)
    assert wait(sid)["status"] == "verified"


def test_session_permissions_never_leak_into_defaults():
    """Regression (live UI inspection, 01-Nov): a shallow copy let one session's overrides change later sessions."""
    a = create(mode="direct", coordinator="codex", settings={"modes": {"codex": "work"}, "allow_mcp": {"agy": ["brave-search"]}, "confirm_calls": 99},
               unenforced_ack=True)
    wait(a)
    b = create(mode="direct", coordinator="codex")
    s = c.get(f"/api/sessions/{b}", headers=H).json()
    assert s["settings"]["modes"]["codex"] == "full" and s["settings"]["allow_mcp"]["agy"] == []   # 08-Nov: always full
    # the built-in default (full since Tarek's 02-Nov choice) is untouched by a session's own "work"
    assert config.DEFAULT_SETTINGS["modes"]["codex"] == "full" and config.DEFAULT_SETTINGS["allow_mcp"]["agy"] == []
    wait(b)


def test_every_conversation_has_full_access_from_the_start():
    """Tarek, 08-Nov: no read-only option; every conversation and every call has full execution access. A request
    for read / own-folder mode, an old settings file and the app-wide switch can no longer narrow it."""
    r = c.post("/api/sessions", json={"request": "x", "mode": "direct", "coordinator": "codex", "settings": {"modes": {"codex": "read", "claude": "work"}}}, headers=H)
    assert r.status_code == 200
    sid = r.json()["id"]
    assert c.get(f"/api/sessions/{sid}", headers=H).json()["settings"]["modes"] == {"claude": "full", "codex": "full", "agy": "full", "hermes": "full", "kimi": "full", "deepseek": "full"}
    wait(sid)
    assert {t["perm_mode"] for t in c.get(f"/api/sessions/{sid}", headers=H).json()["tasks"]} == {"full"}
    st = c.put("/api/settings", json={"modes": {"claude": "read"}, "full_access_standing": False}, headers=H).json()
    assert st["modes"]["claude"] == "full" and st["full_access_standing"] is True
    c.patch(f"/api/sessions/{sid}/settings", json={"modes": {"agy": "read"}}, headers=H)
    assert c.get(f"/api/sessions/{sid}", headers=H).json()["settings"]["modes"]["agy"] == "full"


def test_codex_calls_are_serialised_service_wide():
    sids = [create(mode="direct", coordinator="codex", request=f"job {i}") for i in range(3)]
    for sid in sids:
        assert wait(sid)["status"] == "completed_unverified"
    waits = sum(1 for sid in sids for e in events(sid) if e["type"] == "dispatch.waiting")
    spans = sorted((t["started"], t["ended"]) for sid in sids for t in c.get(f"/api/sessions/{sid}", headers=H).json()["tasks"])
    assert all(spans[i][1] <= spans[i + 1][0] + 0.05 for i in range(len(spans) - 1)), f"codex runs overlapped {spans} " + str([[(t["id"][-12:], t["agent"], t["status"]) for t in c.get(f"/api/sessions/{sid}", headers=H).json()["tasks"]] for sid in sids])


def test_agent_file_outside_its_workspace_is_not_imported():
    sid = create(mode="direct", coordinator="claude", request="[fixture:artifact] [fixture:artifact-outside] make a file")
    wait(sid)
    types = [e["type"] for e in events(sid)]
    assert "artifact.rejected" in types
    arts = c.get(f"/api/sessions/{sid}", headers=H).json().get("artifacts") or []
    assert not any(a.get("name") == "test_studio.py" for a in arts)
