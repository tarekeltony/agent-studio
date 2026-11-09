"""Project references, execution scopes, branches and the split waiting list (09-Nov-2026)."""
import time

from test_studio import H, c, calls_for, create, events, server, wait  # noqa: F401
from studio import scopes


def idle(sid, timeout=40):
    t0 = time.time()
    while time.time() - t0 < timeout:
        s = c.get(f"/api/sessions/{sid}", headers=H).json()
        if not s["live"]["busy"] and s["status"] not in ("running", "created"):
            return s
        time.sleep(0.1)
    raise AssertionError("still busy")


def objective_of(sid):
    return calls_for(sid)[0][2]["objective"]


def test_a_superseded_reference_is_not_used_in_new_work():
    pj = "Brand Refresh"
    old = c.post(f"/api/projects/{pj}/references", json={"kind": "guideline", "title": "Brand identity",
                                                          "version": "2025", "content": "OLD-PALETTE copper"}, headers=H).json()
    new = c.post(f"/api/projects/{pj}/references", json={"kind": "guideline", "title": "Brand identity", "version": "2026",
                                                          "content": "NEW-PALETTE teal", "supersedes": old["id"]},
                 headers=H).json()
    lst = c.get(f"/api/projects/{pj}/references", headers=H).json()
    st = {r["id"]: r["status"] for r in lst["references"]}
    assert st[old["id"]] == "superseded" and st[new["id"]] == "current" and not lst["conflicts"]
    r = c.post("/api/sessions", json={"request": "Draft the launch banner text", "mode": "direct", "coordinator": "claude",
                                      "project": pj, "settings": {"confirm_calls": 99}}, headers=H)
    sid = r.json()["id"]
    wait(sid)
    obj = objective_of(sid)
    assert "NEW-PALETTE" in obj and "OLD-PALETTE" not in obj


def test_conflicting_current_references_are_shown_not_chosen():
    pj = "Policy Pack"
    for v in ("A", "B"):
        c.post(f"/api/projects/{pj}/references", json={"kind": "decision", "title": "Travel per diem",
                                                       "content": f"rate {v}"}, headers=H)
    lst = c.get(f"/api/projects/{pj}/references", headers=H).json()
    assert len(lst["conflicts"]) == 1
    r = c.post("/api/sessions", json={"request": "Summarise the travel rules", "mode": "direct", "coordinator": "claude",
                                      "project": pj, "settings": {"confirm_calls": 99}}, headers=H)
    wait(r.json()["id"])
    assert "CONFLICT" in objective_of(r.json()["id"])


def test_a_project_scope_reaches_the_tools_it_controls():
    st = c.get("/api/settings", headers=H).json()
    projects = (st.get("projects") or []) + [{"name": "Scoped", "criteria": "",
                                               "scope": {"folders": ["D:\\Work\\Scoped"], "web": False,
                                                         "mcp": {"claude": ["fs"]}, "decide": "anything that sends email"}}]
    assert c.put("/api/settings", json={"projects": projects}, headers=H).status_code == 200
    info = c.get("/api/projects/Scoped/scope", headers=H).json()
    hows = {e["part"]: e["how"] for e in info["enforcement"]}
    assert hows["web search"].startswith("enforced") and hows["working folders"].startswith("NOT enforced")
    r = c.post("/api/sessions", json={"request": "Tidy the notes", "mode": "direct", "coordinator": "claude",
                                      "project": "Scoped", "settings": {"confirm_calls": 99, "web": True}}, headers=H)
    sid = r.json()["id"]
    wait(sid)
    spec = next(x for x in server.adapter.specs if x["task_id"].startswith(sid[-6:]))
    assert spec["web"] is False                    # the project said no web, whatever the conversation asked
    assert "Execution scope for project" in objective_of(sid) and "anything that sends email" in objective_of(sid)
    out = scopes.outside_paths(info["scope"], r"Get-Content C:\Users\x\secret.txt and D:\Work\Scoped\a.md")
    assert out == [r"C:\Users\x\secret.txt"]


def test_a_branch_starts_from_its_point_and_never_overwrites_the_main_path():
    sid = create(request="Propose an organisation structure", mode="direct", coordinator="claude")
    wait(sid)
    c.post(f"/api/sessions/{sid}/messages", json={"text": "Keep the total headcount at 40.", "target": "all"}, headers=H)
    idle(sid)
    main_before = c.get(f"/api/sessions/{sid}", headers=H).json()
    r = c.post(f"/api/sessions/{sid}/branch", json={"label": "country-based", "request": "Explore a country-based structure"},
               headers=H)
    assert r.status_code == 200, r.text
    bid = r.json()["id"]
    wait(bid)
    obj = objective_of(bid)
    assert "ALTERNATIVE" in obj and "Keep the total headcount at 40." in obj
    main_after = c.get(f"/api/sessions/{sid}", headers=H).json()
    assert len(main_after["tasks"]) == len(main_before["tasks"])           # the main path did not run anything
    br = c.get(f"/api/sessions/{sid}/branches", headers=H).json()
    assert br["main"] == sid and any(b["id"] == bid and not b["main"] for b in br["branches"])
    cmp = c.post(f"/api/sessions/{sid}/branches/compare", json={"ids": [sid, bid], "criteria": ["cost", "decision speed"]},
                 headers=H)
    assert cmp.status_code == 200, cmp.text
    wait(cmp.json()["id"])
    ad = c.post(f"/api/sessions/{sid}/adopt", json={"from": bid, "parts": "the country lead role"}, headers=H)
    assert ad.status_code == 200, ad.text
    p = ad.json()["proposal"]
    assert p["status"] == "proposed" and ad.json()["provenance"]["from"] == bid   # adopted only when Tarek approves


def test_the_waiting_list_separates_decisions_from_operational_issues():
    sid = create(request="Assess it [fixture:fail-codex]", mode="review")
    wait(sid)
    inbox = c.get("/api/inbox", headers=H).json()
    ops = [o for o in inbox["operational"] if o["session_id"] == sid]
    assert ops and ops[0]["kind"] == "failed_call" and ops[0]["why"] and ops[0]["next"] and ops[0]["title"]
    assert not any(d["session_id"] == sid and d["kind"] == "failed_call" for d in inbox["decisions"])


def test_privacy_guarantees_distinguish_not_retained_from_local():
    g = c.get("/api/privacy", headers=H).json()
    levels = {a["level"] for a in g["areas"]}
    assert {"not retained", "processed locally", "kept by the agent", "sent out"} <= levels
