"""Team proposals (08-Nov-2026): persisted, tied to the source message and one exact file snapshot, resolved only by
Tarek's own request. Contract: codex/proposal-integration-contract.json. Run: python -m pytest tests/test_proposals.py -q"""
import hashlib
import threading

from test_studio import DATA, H, c, server  # noqa: F401  (same app, same temp data, same token)

S = server.store
REAL_DECISION_ORIGIN = server.decision_origin


def setup_module():
    # TestClient has no real browser socket; the decider rules get their own tests below.
    server.decision_origin = lambda request: (True, "msedge.exe", "")


def teardown_module():
    server.decision_origin = REAL_DECISION_ORIGIN


def make_session(retention="persist", body=b"<h1>v2</h1>"):
    sid = S.create_session("proposals test", "auto", "claude", retention, False, {})
    msg = S.add_event(sid, "message.agent", kind="agent", sender="codex", body={"text": "add a proposals table"})
    d = DATA / "deliverables" / sid
    d.mkdir(parents=True, exist_ok=True)
    f = d / "agent-studio-v2.html"
    f.write_bytes(body)
    aid = S.add_artifact(sid, None, "claude", f.name, 2, f, hashlib.sha256(body).hexdigest(), len(body), "ok", False, "html")
    return sid, msg["id"], aid, f


def propose(sid, src, aid=None, title="Store proposals in the service"):
    return c.post(f"/api/sessions/{sid}/proposals", json={"source_event_id": src, "title": title, "artifact_id": aid}, headers=H)


def resolve(sid, pid, status, sha):
    return c.post(f"/api/sessions/{sid}/proposals/{pid}", json={"status": status, "expected_sha256": sha}, headers=H)


def test_create_snapshots_file_and_appears_in_session():
    sid, src, aid, f = make_session()
    r = propose(sid, src, aid)
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["status"] == "proposed" and p["author"] == "codex" and p["version"] == 2
    assert p["sha256"] == hashlib.sha256(f.read_bytes()).hexdigest() and p["artifact_id"] == aid
    s = c.get(f"/api/sessions/{sid}", headers=H).json()
    assert [x["id"] for x in s["proposals"]] == [p["id"]] and s["proposals"][0]["title"] == "Store proposals in the service"
    assert any(e["type"] == "proposal.created" and e["meta"]["proposal_id"] == p["id"]
               for e in c.get(f"/api/sessions/{sid}/events", headers=H).json())


def test_proposal_without_file_is_allowed_and_rejectable():
    sid, src, _, _ = make_session()
    p = propose(sid, src).json()
    assert p["artifact_id"] is None and p["sha256"] is None
    r = resolve(sid, p["id"], "rejected", None)
    assert r.status_code == 200 and r.json()["status"] == "rejected" and r.json()["decision_actor"] == "tarek"


def test_approve_persists_with_timeline_event_and_survives_restart():
    sid, src, aid, _ = make_session()
    p = propose(sid, src, aid).json()
    r = resolve(sid, p["id"], "approved", p["sha256"])
    assert r.status_code == 200, r.text
    q = r.json()
    ev = [e for e in c.get(f"/api/sessions/{sid}/events", headers=H).json() if e["type"] == "proposal.resolved"]
    assert len(ev) == 1 and ev[0]["id"] == q["decision_event_id"] and ev[0]["sender"] == "tarek" and ev[0]["kind"] == "user"
    assert ev[0]["meta"] == {"proposal_id": p["id"], "status": "approved", "artifact_id": aid, "version": 2, "sha256": p["sha256"],
                           "via": "msedge.exe"}
    fresh = type(S)(DATA)     # a new store on the same files = the app after a restart
    again = fresh.proposal(sid, p["id"])
    assert again["status"] == "approved" and again["decided_at"] and again["title"] == p["title"]


def test_resolved_proposal_cannot_change():
    sid, src, aid, _ = make_session()
    p = propose(sid, src, aid).json()
    assert resolve(sid, p["id"], "approved", p["sha256"]).status_code == 200
    r = resolve(sid, p["id"], "rejected", p["sha256"])
    assert r.status_code == 409 and r.json()["error"] == "already_resolved"
    assert S.proposal(sid, p["id"])["status"] == "approved"


def test_changed_file_blocks_approval_and_needs_new_proposal():
    sid, src, aid, f = make_session()
    p = propose(sid, src, aid).json()
    f.write_bytes(b"<h1>edited after the proposal</h1>")
    r = resolve(sid, p["id"], "approved", p["sha256"])
    assert r.status_code == 409 and r.json()["error"] == "hash_mismatch"
    assert S.proposal(sid, p["id"])["status"] == "proposed"
    assert not [e for e in S.events(sid) if e["type"] == "proposal.resolved"], "a refused approval left a timeline event"
    f.unlink()
    assert resolve(sid, p["id"], "approved", p["sha256"]).json()["detail"] == "the file is missing"


def test_stale_screen_hash_is_refused():
    sid, src, aid, _ = make_session()
    p = propose(sid, src, aid).json()
    r = resolve(sid, p["id"], "approved", "0" * 64)
    assert r.status_code == 409 and r.json()["error"] == "stale_view"
    assert resolve(sid, p["id"], "approved", None).status_code == 409


def test_cross_session_source_or_file_is_refused():
    a_sid, a_src, a_aid, _ = make_session()
    b_sid, b_src, b_aid, _ = make_session()
    assert propose(a_sid, b_src).json()["error"] == "bad_source"
    assert propose(a_sid, a_src, b_aid).json()["error"] == "bad_artifact"
    p = propose(a_sid, a_src).json()
    assert resolve(b_sid, p["id"], "approved", None).status_code == 404


def test_bad_input_and_auth():
    sid, src, _, _ = make_session()
    assert propose(sid, src, title="  ").status_code == 400
    p = propose(sid, src).json()
    assert resolve(sid, p["id"], "maybe", None).status_code == 400
    assert c.post(f"/api/sessions/{sid}/proposals/{p['id']}", json={"status": "approved"}).status_code == 401
    r = c.post(f"/api/sessions/{sid}/proposals/{p['id']}", json={"status": "approved"},
               headers=H | {"Origin": "http://evil.example"})
    assert r.status_code == 403 and S.proposal(sid, p["id"])["status"] == "proposed"


def test_two_concurrent_clicks_resolve_once():
    sid, src, aid, _ = make_session()
    p = propose(sid, src, aid).json()
    codes = []
    ts = [threading.Thread(target=lambda st=st: codes.append(resolve(sid, p["id"], st, p["sha256"]).status_code))
          for st in ("approved", "rejected") * 4]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(codes).count(200) == 1 and codes.count(409) == 7
    assert len([e for e in S.events(sid) if e["type"] == "proposal.resolved"]) == 1


def test_ephemeral_titles_stay_in_memory_only():
    sid, src, aid, _ = make_session(retention="ephemeral")
    p = propose(sid, src, aid, title="secret-title-xyz").json()
    assert S.proposal(sid, p["id"])["title"] == "secret-title-xyz"
    assert S.content.execute("SELECT COUNT(*) FROM proposal_body WHERE session_id=?", (sid,)).fetchone()[0] == 0
    for f in DATA.glob("*.sqlite*"):            # main files and their WAL journals
        assert b"secret-title-xyz" not in f.read_bytes(), f.name


def test_clear_and_delete_cover_proposals():
    sid, src, _, _ = make_session()
    p = propose(sid, src).json()
    S.clear_content(sid)
    q = S.proposal(sid, p["id"])
    assert q["title"] is None and q["content_retained"] is False and q["status"] == "proposed"
    S.delete_session(sid)
    assert S.proposals(sid) == []


# ---------------------------------------------------------------- who clicked (08-Nov-2026)
class Proc:
    def __init__(self, name, pid, parent=None, boom=False, cmd=None):
        self._n, self.pid, self._p, self._boom, self._cmd = name, pid, parent, boom, cmd or [name]

    def cmdline(self):
        return self._cmd

    def name(self):
        if self._boom:
            raise PermissionError("access denied")
        return self._n

    def parent(self):
        return self._p


def test_decider_rules():
    studio = Proc("python.exe", 100, Proc("explorer.exe", 1))
    tarek_edge = Proc("msedge.exe", 7, Proc("msedge.exe", 6, Proc("explorer.exe", 1)))
    assert server.check_decider(tarek_edge, 100) == (True, "msedge.exe", "")
    assert server.check_decider(Proc("msedge.exe", 8, studio), 100)[0], "the service opening Tarek's browser is fine"
    agent_edge = Proc("msedge.exe", 9, Proc("node.exe", 20, Proc("claude.exe", 30, studio)))
    ok, via, why = server.check_decider(agent_edge, 100)
    assert not ok and via == "msedge.exe" and "node.exe" in why
    ok, via, why = server.check_decider(Proc("curl.exe", 5, Proc("bash.exe", 4)), 100)
    assert not ok and via == "curl.exe" and "not from curl.exe" in why
    assert server.check_decider(Proc("python.exe", 3), 100)[0] is False
    assert server.check_decider(None, 100)[0] is False
    assert server.check_decider(Proc("msedge.exe", 2, boom=True), 100)[0] is False, "unverifiable must fail closed"


def test_decider_closes_detached_and_steerable_browsers():
    """08-Nov-2026 review: each of these was ACCEPTED by the first version of check_decider."""
    studio = Proc("python.exe", 100, Proc("explorer.exe", 1))
    # `cmd /c start msedge ...` from an agent: cmd exits, the browser is orphaned (parent None). Measured live.
    ok, _, why = server.check_decider(Proc("msedge.exe", 9, Proc("msedge.exe", 8)), 100)
    assert not ok and "launcher has exited" in why
    # launched through WMI / the task scheduler: no desktop shell above it
    wmi = Proc("msedge.exe", 9, Proc("WmiPrvSE.exe", 50, Proc("svchost.exe", 40, Proc("services.exe", 4))))
    ok, _, why = server.check_decider(wmi, 100)
    assert not ok and "wmiprvse.exe" in why
    # a browser hanging from explorer but started with a remote-control switch (e.g. explorer.exe shortcut.lnk trick)
    steer = Proc("msedge.exe", 9, Proc("msedge.exe", 8, Proc("explorer.exe", 1),
                                       cmd=["msedge.exe", "--remote-debugging-port=9222"]), cmd=["msedge.exe", "--type=utility"])
    ok, _, why = server.check_decider(steer, 100)
    assert not ok and "--remote-debugging-port" in why
    for f in ("--headless=new", "--remote-debugging-pipe", "--enable-automation", "--load-extension=x"):
        assert not server.check_decider(Proc("chrome.exe", 9, Proc("explorer.exe", 1), cmd=["chrome.exe", f]), 100)[0], f
    # a second explorer.exe spawned by an agent under this service
    rogue_shell = Proc("msedge.exe", 9, Proc("explorer.exe", 70, Proc("claude.exe", 30, studio)))
    ok, _, why = server.check_decider(rogue_shell, 100)
    assert not ok and "agents" in why


def test_decider_accepts_the_desktop_app_that_started_the_service():
    """Tarek's clicks in the Agent Studio desktop app come from its network-service process (measured live: child of
    the main Agent Studio.exe, which is also the service's parent). The first version refused them."""
    shell = Proc("Agent Studio.exe", 14940, Proc("explorer.exe", 1))
    net = Proc("Agent Studio.exe", 43228, shell, cmd=["Agent Studio.exe", "--type=utility"])
    assert server.check_decider(net, 60288, shell_pid=14940) == (True, "agent studio.exe", "")
    assert not server.check_decider(net, 60288, shell_pid=None)[0], "the app is trusted only as the service's own parent"
    other = Proc("Agent Studio.exe", 5, Proc("Agent Studio.exe", 4, Proc("explorer.exe", 1)))
    assert not server.check_decider(other, 60288, shell_pid=14940)[0], "another copy of the app is not the trusted one"
    studio = Proc("python.exe", 60288, shell)
    spawned = Proc("Agent Studio.exe", 6, Proc("claude.exe", 30, studio))
    assert not server.check_decider(spawned, 60288, shell_pid=14940)[0]
    under_svc = Proc("Agent Studio.exe", 6, studio)
    assert not server.check_decider(under_svc, 60288, shell_pid=14940)[0]
    dbg_shell = Proc("Agent Studio.exe", 14940, Proc("explorer.exe", 1), cmd=["Agent Studio.exe", "--remote-debugging-port=9229"])
    ok, _, why = server.check_decider(Proc("Agent Studio.exe", 43228, dbg_shell), 60288, shell_pid=14940)
    assert not ok and "--remote-debugging-port" in why


def test_decision_without_browser_proof_is_refused():
    sid, src, aid, _ = make_session()
    p = propose(sid, src, aid).json()
    server.decision_origin = REAL_DECISION_ORIGIN
    try:
        r = resolve(sid, p["id"], "approved", p["sha256"])     # token is valid, but no browser stands behind it
        assert r.status_code == 403 and r.json()["error"] == "not_from_tarek"
        origin = f"http://127.0.0.1:{server.config.PORT}"
        real_peer = server._peer_process
        server._peer_process = lambda request: Proc("curl.exe", 5, Proc("bash.exe", 4))
        try:
            r = c.post(f"/api/sessions/{sid}/proposals/{p['id']}", json={"status": "approved", "expected_sha256": p["sha256"]},
                       headers=H | {"Origin": origin, "Sec-Fetch-Site": "same-origin"})   # forged browser headers
            assert r.status_code == 403 and "curl.exe" in r.json()["detail"]
            server._peer_process = lambda request: Proc("msedge.exe", 7, Proc("explorer.exe", 1))
            r = c.post(f"/api/sessions/{sid}/proposals/{p['id']}", json={"status": "approved", "expected_sha256": p["sha256"]},
                       headers=H | {"Origin": origin})                                   # browser, but header missing
            assert r.status_code == 403
            r = c.post(f"/api/sessions/{sid}/proposals/{p['id']}", json={"status": "approved", "expected_sha256": p["sha256"]},
                       headers=H | {"Origin": origin, "Sec-Fetch-Site": "same-origin"})
            assert r.status_code == 200 and r.json()["status"] == "approved"
        finally:
            server._peer_process = real_peer
    finally:
        server.decision_origin = lambda request: (True, "msedge.exe", "")
    ev = [e for e in S.events(sid) if e["type"] == "proposal.resolved"]
    assert len(ev) == 1 and ev[0]["meta"]["via"] == "msedge.exe", "refused attempts must leave no decision event"
