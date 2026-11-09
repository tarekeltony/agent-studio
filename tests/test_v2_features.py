"""08-Nov-2026 additions ("ركبهم كلهم"): projects, the waiting-for-you inbox, usage, sandboxed live view of agent files,
a per-conversation call limit, and writing an approved decision to the shared memory (only by Tarek's own click).
Run: python -m pytest tests/test_v2_features.py -q"""
import hashlib
import time
import types

from test_studio import DATA, H, c, server  # noqa: F401  (same app, same temp data, same token)

S = server.store


def make_session(name="features test", body=b"<h1>v1</h1><script>fetch('/api/sessions')</script>", fname="page.html"):
    sid = S.create_session(name, "auto", "claude", "persist", False, {})
    msg = S.add_event(sid, "message.agent", kind="agent", sender="claude", body={"text": "use the new header"})
    d = DATA / "deliverables" / sid
    d.mkdir(parents=True, exist_ok=True)
    f = d / fname
    f.write_bytes(body)
    aid = S.add_artifact(sid, None, "claude", f.name, 1, f, hashlib.sha256(body).hexdigest(), len(body), "ok", False, "html")
    return sid, msg["id"], aid


def test_new_conversation_still_created_after_the_project_column():
    """The sessions table grew a column (project): creating a conversation must not depend on the column count."""
    r = c.post("/api/sessions", json={"request": "hello", "mode": "direct", "coordinator": "claude"}, headers=H)
    assert r.status_code == 200, r.text
    sid = r.json()["id"]
    r = c.patch(f"/api/sessions/{sid}", json={"project": "  Job   Architecture "}, headers=H)
    assert r.status_code == 200 and r.json()["project"] == "Job Architecture"
    row = next(x for x in c.get("/api/sessions", headers=H).json() if x["id"] == sid)
    assert row["project"] == "Job Architecture"


def test_projects_live_in_settings_with_their_criteria():
    r = c.put("/api/settings", json={"projects": [{"name": "Ops Wave 3", "criteria": "SAP 25-10"}, {"name": "ops wave 3"}, {"name": " "}]}, headers=H)
    assert r.status_code == 200
    assert r.json()["projects"] == [{"name": "Ops Wave 3", "criteria": "SAP 25-10"}]   # duplicates and blanks dropped


def test_inbox_lists_open_proposals_and_unretried_failures():
    sid, src, _ = make_session("inbox test")
    p = c.post(f"/api/sessions/{sid}/proposals", json={"source_event_id": src, "title": "Adopt the new header"}, headers=H).json()
    tid = S.add_task(sid, "codex", "worker", 1, "w1", "read") if hasattr(S, "add_task") else None
    ib = c.get("/api/inbox", headers=H).json()
    assert any(x["id"] == p["id"] and x["session_title"] == "inbox test" for x in ib["proposals"])
    assert ib["count"] >= 1
    assert tid is None or isinstance(ib["failed"], list)


def test_usage_counts_calls_per_agent():
    u = c.get("/api/usage", headers=H).json()
    assert set(u) == {"today", "week"}
    for v in u["week"].values():
        assert {"calls", "seconds", "tokens"} <= set(v)


def test_live_view_uses_a_ticket_and_runs_sandboxed_without_network():
    sid, _, aid = make_session("view test")
    r = c.post(f"/api/artifacts/{aid}/view-ticket", headers=H)
    assert r.status_code == 200
    url = r.json()["url"]
    assert url.startswith("/view/") and server.TOKEN not in url          # the page token never goes into the frame
    v = c.get(url)                                                       # no token needed: the ticket is the key
    assert v.status_code == 200 and "text/html" in v.headers["content-type"]
    csp = v.headers["content-security-policy"]
    assert "sandbox allow-scripts" in csp and "default-src 'none'" in csp and "connect-src" not in csp
    assert "allow-same-origin" not in csp
    assert c.get("/view/not-a-ticket/page.html").status_code == 404
    server.VIEW_TICKETS[url.split("/")[2]] = (aid, time.time() - 1)      # expired
    assert c.get(url).status_code == 404


def test_view_ticket_only_for_viewable_types():
    sid, _, aid = make_session("notes", body=b"# notes", fname="notes.md")
    assert c.post(f"/api/artifacts/{aid}/view-ticket", headers=H).status_code == 415


def test_conversation_call_limit_can_change_while_it_runs():
    sid, _, _ = make_session("cap test")
    r = c.patch(f"/api/sessions/{sid}/settings", json={"max_calls_hard": 12}, headers=H)
    assert r.status_code == 200 and any("12" in x for x in r.json()["changed"])
    assert S.session(sid)["settings"]["max_calls_hard"] == 12
    assert c.patch(f"/api/sessions/{sid}/settings", json={"max_calls_hard": 500}, headers=H).json()["changed"]   # capped at 80
    assert S.session(sid)["settings"]["max_calls_hard"] == 80


def test_remember_needs_tarek_an_approved_proposal_and_never_runs_in_tests(monkeypatch):
    sid, src, _ = make_session("memory test")
    p = c.post(f"/api/sessions/{sid}/proposals", json={"source_event_id": src, "title": "Use the new header"}, headers=H).json()
    # not from Tarek's own window: refused before anything else
    assert c.post(f"/api/sessions/{sid}/proposals/{p['id']}/remember", headers=H).status_code == 403
    monkeypatch.setattr(server, "decision_origin", lambda request: (True, "msedge.exe", ""))
    calls = []
    monkeypatch.setattr(server.subprocess, "run", lambda cmd, **k: calls.append(cmd) or types.SimpleNamespace(returncode=0, stdout="OK", stderr=""))
    r = c.post(f"/api/sessions/{sid}/proposals/{p['id']}/remember", headers=H)
    assert r.status_code == 409 and r.json()["error"] == "not_approved" and not calls
    assert c.post(f"/api/sessions/{sid}/proposals/{p['id']}", json={"status": "approved", "expected_sha256": None}, headers=H).status_code == 200
    r = c.post(f"/api/sessions/{sid}/proposals/{p['id']}/remember", headers=H)
    assert r.status_code == 200 and r.json()["ok"] and len(calls) == 1
    cmd = calls[0]
    assert "DECISIONS.md" in cmd and "APPROVED" in cmd and any("Use the new header" in x for x in cmd)
    assert any(e["type"] == "proposal.remembered" for e in c.get(f"/api/sessions/{sid}/events", headers=H).json())


def test_sensitive_conversation_is_never_written_to_memory(monkeypatch):
    sid = S.create_session("secret", "auto", "claude", "persist", True, {})
    src = S.add_event(sid, "message.agent", kind="agent", sender="claude", body={"text": "x"})["id"]
    monkeypatch.setattr(server, "decision_origin", lambda request: (True, "msedge.exe", ""))
    calls = []
    monkeypatch.setattr(server.subprocess, "run", lambda cmd, **k: calls.append(cmd))
    p = c.post(f"/api/sessions/{sid}/proposals", json={"source_event_id": src, "title": "x"}, headers=H).json()
    c.post(f"/api/sessions/{sid}/proposals/{p['id']}", json={"status": "approved", "expected_sha256": None}, headers=H)
    r = c.post(f"/api/sessions/{sid}/proposals/{p['id']}/remember", headers=H)
    assert r.status_code == 409 and r.json()["error"] == "sensitive" and not calls


def test_v2_screen_carries_the_new_features():
    js = c.get("/static/v2.js").text
    for marker in ("function asWork", "function setSpeed", "function estimateText", "STUCK_AFTER", "function summaryCard",
                   "function viewFile", "function diffFiles", "function rememberProposal", "BUILTIN_TPL", "function newProject",
                   "function continueInNew", "function toggleNotify", "function loadInbox", "function renderUsage", "sandbox=\"allow-scripts\""):
        assert marker in js, marker


def test_an_approved_proposal_becomes_a_project_reference_once(monkeypatch):
    """09-Nov: Tarek's own click turns an approved decision into a reference of the conversation's project."""
    from studio import references
    sid = S.create_session("reference test", "auto", "claude", "persist", False, {})
    src = S.add_event(sid, "message.agent", kind="agent", sender="claude",
                      body={"text": "Use F1 to X2 only.\n```peer-result\n{\"status\": \"done\"}\n```"})["id"]
    p = c.post(f"/api/sessions/{sid}/proposals", json={"source_event_id": src, "title": "Grades: new codes only"}, headers=H).json()
    url = f"/api/sessions/{sid}/proposals/{p['id']}/reference"
    assert c.post(url, headers=H).status_code == 403                    # not from Tarek's own window
    monkeypatch.setattr(server, "decision_origin", lambda request: (True, "msedge.exe", ""))
    assert c.post(url, headers=H).json()["error"] == "not_approved"
    c.post(f"/api/sessions/{sid}/proposals/{p['id']}", json={"status": "approved", "expected_sha256": None}, headers=H)
    assert c.post(url, headers=H).json()["error"] == "no_project"
    S.set_session_meta(sid, project="Grades Test")
    r = c.post(url, headers=H).json()
    assert r["ok"] and not r["duplicate"] and r["project"] == "Grades Test"
    ref = references.get(r["reference_id"])
    assert ref["kind"] == "decision" and ref["title"] == "Grades: new codes only"
    assert "F1 to X2" in ref["content"] and "peer-result" not in ref["content"]
    again = c.post(url, headers=H).json()
    assert again["duplicate"] and again["reference_id"] == r["reference_id"]
    assert len([x for x in references.list_project("Grades Test") if x["title"] == "Grades: new codes only"]) == 1


def test_a_memory_only_conversation_never_becomes_a_reference(monkeypatch):
    sid = S.create_session("memory reference", "auto", "claude", "ephemeral", False, {})
    src = S.add_event(sid, "message.agent", kind="agent", sender="claude", body={"text": "x"})["id"]
    monkeypatch.setattr(server, "decision_origin", lambda request: (True, "msedge.exe", ""))
    p = c.post(f"/api/sessions/{sid}/proposals", json={"source_event_id": src, "title": "x"}, headers=H).json()
    c.post(f"/api/sessions/{sid}/proposals/{p['id']}", json={"status": "approved", "expected_sha256": None}, headers=H)
    S.set_session_meta(sid, project="Mem Test")
    r = c.post(f"/api/sessions/{sid}/proposals/{p['id']}/reference", headers=H)
    assert r.status_code == 409 and r.json()["error"] == "sensitive"
