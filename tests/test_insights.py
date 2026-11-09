"""Insights: search, weekly usage, handover pack, out-of-bounds report (09-Nov-2026).
Temp data folder only (shared with test_studio). Run: cd tests && python -m pytest -q -p no:cacheprovider test_insights.py"""
import io
import sys
import time
import uuid
import zipfile

from test_studio import H, c, create, server, wait  # noqa: F401  (same app, same temp data, same token)

from studio import config, insights, insights_api, references  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
assert "AgentStudio" not in str(config.DATA), "tests must run on a temp data folder"

if not any(getattr(rt, "path", "") == "/api/search" for rt in server.app.routes):
    server.app.include_router(insights_api.make_router(server.store, server.mgr))

st = server.store


def ok(r, code=200):
    assert r.status_code == code, (r.status_code, r.text)
    return r.json()


def mk(title, project="", sensitive=False, retention="persist", fixture=False):
    sid = st.create_session(title, "direct", "claude", retention, sensitive, {}, fixture=fixture)
    if project:
        st.set_session_meta(sid, project=project)
    return sid


def put_file(sid, name, data, version=1):
    d = config.DATA / "deliverables" / sid
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"v{version}-{name}"
    p.write_bytes(data)
    return st.add_artifact(sid, None, "claude", name, version, p, "sha-" + uuid.uuid4().hex[:8], len(data), "", False,
                           "agent file")


def docx_bytes(paragraphs):
    body = "".join(f"<w:p><w:r><w:t xml:space=\"preserve\">{t}</w:t></w:r></w:p>" for t in paragraphs)
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("word/document.xml", f'<?xml version="1.0"?><w:document xmlns:w="x"><w:body>{body}</w:body></w:document>')
    return b.getvalue()


def xlsx_bytes(strings, numbers):
    sst = "".join(f"<si><t>{s}</t></si>" for s in strings)
    cells = "".join(f'<c r="A{i + 1}" t="s"><v>{i}</v></c>' for i in range(len(strings)))
    cells += "".join(f'<c r="B{i + 1}"><v>{n}</v></c>' for i, n in enumerate(numbers))
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("xl/sharedStrings.xml", f"<sst>{sst}</sst>")
        z.writestr("xl/worksheets/sheet1.xml", f"<worksheet><sheetData><row>{cells}</row></sheetData></worksheet>")
    return b.getvalue()


# ---------------------------------------------------------------- 1. search
def test_search_titles_messages_files_and_arabic():
    u = uuid.uuid4().hex[:8]
    proj = "Search " + u
    a = mk(f"Budget review Zeta{u}", project=proj)
    st.add_event(a, "user.message", kind="user", sender="you", meta={"has_body": True},
                 body={"text": f"Please look at the Zeta{u} figure and the تقرير المُوازَنة السنويّة لإدارة الأفراد today."})
    st.add_event(a, "agent.message", kind="agent", sender="codex", meta={"has_body": True},
                 body={"text": f"Done.\n```peer-result\n{{\"note\": \"Hidden{u}\"}}\n```", "peer_result": {}})
    put_file(a, "report.md", f"# Report\nThe Kappa{u} total is 6,500.".encode("utf-8"))
    put_file(a, "notes.docx", docx_bytes(["First paragraph.", f"Second has Delta{u} inside."]))
    put_file(a, "units.xlsx", xlsx_bytes(["Unit", f"Omega{u}"], [6500]))
    put_file(a, f"Lambda{u}-plan.csv", b"a,b\n1,2\n")
    sens = mk(f"Payroll Zeta{u}", project=proj, sensitive=True)                     # persisted but sensitive
    st.add_event(sens, "user.message", kind="user", sender="you", meta={"has_body": True}, body={"text": f"Kappa{u}"})
    eph = mk(f"Memory only Zeta{u}", project=proj, retention="ephemeral")
    fix = mk(f"Fixture Zeta{u}", project=proj, fixture=True)

    r = ok(c.get(f"/api/search?q=zeta{u}", headers=H))
    kinds = [(x["kind"], x["session_id"]) for x in r["results"]]
    assert ("title", a) in kinds and ("message", a) in kinds
    assert kinds[0][0] == "title", "title hits rank first"
    assert not any(sid in (sens, eph, fix) for _, sid in kinds), kinds
    msg = [x for x in r["results"] if x["kind"] == "message"][0]
    assert f"\u00abZeta{u}\u00bb" in msg["snippet"] and msg["project"] == proj and msg["seq"] >= 1
    assert r["searched"]["sessions"] >= 1 and r["truncated"] is False

    # Arabic: no diacritics, haa for taa marbuta, bare alef for hamza forms
    r = ok(c.get("/api/search", params={"q": "الموازنه السنويه لاداره", "project": proj}, headers=H))
    hit = [x for x in r["results"] if x["session_id"] == a and x["kind"] == "message"]
    assert hit and "\u00abالمُوازَنة السنويّة لإدارة\u00bb" in hit[0]["snippet"], r

    # file text: md, docx paragraphs, xlsx cells; file names
    for q, name in ((f"kappa{u}", "report.md"), (f"DELTA{u}", "notes.docx"), (f"omega{u}", "units.xlsx")):
        r = ok(c.get(f"/api/search?q={q}", headers=H))
        ft = [x for x in r["results"] if x["kind"] == "file_text"]
        assert ft and ft[0]["artifact_id"] and ft[0]["file_name"] == name, (q, r)
        assert all(x["session_id"] != sens for x in r["results"])
    r = ok(c.get(f"/api/search?q=lambda{u}", headers=H))
    assert [x["kind"] for x in r["results"]] == ["file_name"]

    # peer-result blocks are not message text
    assert ok(c.get(f"/api/search?q=hidden{u}", headers=H))["results"] == []
    # fixture conversations only on request; sensitive and memory-only never
    r = ok(c.get(f"/api/search?q=zeta{u}&include_fixture=1", headers=H))
    ids = {x["session_id"] for x in r["results"]}
    assert fix in ids and sens not in ids and eph not in ids
    assert ok(c.get("/api/search?q=", headers=H))["results"] == []


def test_file_text_cache_follows_mtime():
    sid = mk("cache check")
    aid = put_file(sid, "c.txt", b"alpha one")
    p = st.artifact(aid)["path"]
    assert "alpha" in insights.file_text(p)
    time.sleep(0.02)
    with open(p, "wb") as f:
        f.write(b"beta two, longer")
    assert "beta" in insights.file_text(p)


# ---------------------------------------------------------------- 2. weekly usage
def test_usage_week_numbers_and_labels():
    u = uuid.uuid4().hex[:6]
    ag, ag2 = "ua-" + u, "ub-" + u
    proj = "Usage " + u
    s1 = mk("usage one", project=proj)
    sens = mk("usage sensitive", project=proj, sensitive=True)
    fix = mk("usage fixture", project=proj, fixture=True)
    now = time.time()

    def task(sid, agent, started, ended, usage):
        tid = uuid.uuid4().hex
        st.create_task(sid, tid, agent, "executor", 1, "s", "full", 1)
        st.update_task(tid, started=started, ended=ended, usage=usage)

    task(s1, ag, now - 100, now - 40, {"tokens": 500})                                   # measured
    task(s1, ag, now - 30, now - 20, {"tokens": 1234, "cost_source": "TEST FIXTURE (not a real measurement)"})
    task(s1, ag, now - 10, None, {})                                                    # still running, no tokens
    task(sens, ag, now - 50, now - 45, {"tokens": {"input_tokens": 100, "output_tokens": 20}})
    task(fix, ag, now - 50, now - 45, {"tokens": 9999})                                  # excluded entirely
    task(s1, ag2, now - 5, now - 1, {})

    r = ok(c.get("/api/usage/week?days=7", headers=H))
    assert len(r["by_day"]) == 7 and r["money"]["value"] is None
    t = r["totals"][ag]
    assert t["calls"] == {"value": 4, "label": "measured", "source": "task records"}
    assert t["busy_seconds"]["value"] == 75.0 and t["busy_seconds"]["calls_without_end"] == 1
    assert t["tokens"]["value"] == 620 and t["tokens"]["label"] == "measured"
    assert t["tokens"]["measured_calls"] == 2 and t["tokens"]["no_measurement"] == 2
    t2 = r["totals"][ag2]
    assert t2["tokens"]["value"] is None and t2["tokens"]["label"] == "unavailable" and t2["tokens"]["no_measurement"] == 1
    p = [x for x in r["by_project"] if x["project"] == proj][0]
    # 09-Nov (Codex review): the sensitive call counts in the totals and the private row, never under the project name
    assert p["agents"][ag]["calls"]["value"] == 3 and "title" not in str(p).lower()
    assert any(x["private"] and ag in x["agents"] for x in r["by_project"])
    assert sum(d["agents"][ag]["calls"]["value"] for d in r["by_day"] if ag in d["agents"]) == 4
    assert r["by_day"][-1]["date"] == time.strftime("%Y-%m-%d")
    assert r["sensitive_calls_included"] >= 1
    assert c.get("/api/usage/week?days=0", headers=H).status_code == 400
    assert c.get("/api/usage/week?days=91", headers=H).status_code == 400


# ---------------------------------------------------------------- 3. handover pack
def test_handover_zip_contents_and_sensitive_excluded():
    u = uuid.uuid4().hex[:6]
    proj = "Handover " + u
    s1 = mk(f"Grades conversation {u}", project=proj)
    s2 = mk(f"Second conversation {u}", project=proj)
    sens = mk(f"Salaries {u}", project=proj, sensitive=True)
    put_file(s1, "plan.md", b"plan version one", 1)
    time.sleep(0.01)
    put_file(s2, "plan.md", b"plan version two", 2)
    put_file(s1, "notes.txt", b"notes")
    put_file(sens, "salaries.csv", b"name,salary\nA,1\n")
    gone = put_file(s1, "gone.md", b"x")
    (config.DATA / "deliverables" / s1 / "v1-gone.md").unlink()
    ev = st.add_event(s1, "user.message", kind="user", sender="you", meta={"has_body": True},
                      body={"text": "Use F1 to X2 as the grade ladder."})
    pr = st.add_proposal(s1, ev["id"], "Adopt the 17-grade ladder", "codex")
    st.resolve_proposal(s1, pr["id"], "approved", "Tarek", None, lambda a: None)
    pr2 = st.add_proposal(s1, ev["id"], "Rejected idea", "codex")
    st.resolve_proposal(s1, pr2["id"], "rejected", "Tarek", None, lambda a: None)
    sev = st.add_event(sens, "user.message", kind="user", sender="you", meta={"has_body": True}, body={"text": "secret"})
    sp = st.add_proposal(sens, sev["id"], "Secret decision", "codex")
    st.resolve_proposal(sens, sp["id"], "approved", "Tarek", None, lambda a: None)
    old = references.create(proj, kind="guideline", title="Brand guide", version="1", ref_date="01-Oct-2026")
    references.create(proj, kind="guideline", title="Brand guide", version="2", ref_date="25-Oct-2026",
                      supersedes=old["id"], content="Use the new palette.")

    r = ok(c.post(f"/api/projects/{proj}/handover", headers=H))
    assert r["download"].startswith("/api/handover/handover-") and r["decisions"] == 1 and r["references"] == 1
    assert r["excluded"]["sensitive_sessions"] == 1 and r["excluded"]["missing_files"] == ["gone.md"]
    assert {f["name"] for f in r["files"]} == {"plan.md", "notes.txt"}
    plan = [f for f in r["files"] if f["name"] == "plan.md"][0]
    assert plan["version"] == 2 and plan["session_id"] == s2
    assert gone

    z = c.get(r["download"], headers=H)
    assert z.status_code == 200 and z.headers["content-type"] == "application/zip"
    zf = zipfile.ZipFile(io.BytesIO(z.content))
    names = set(zf.namelist())
    assert {"index.html", "index.md", "decisions.md", "references.md", "deliverables/plan.md", "deliverables/notes.txt"} <= names
    assert not any("salar" in n.lower() for n in names)
    assert zf.read("deliverables/plan.md") == b"plan version two"
    dec = zf.read("decisions.md").decode("utf-8")
    assert "Adopt the 17-grade ladder" in dec and "Use F1 to X2" in dec and "Tarek" in dec and f"Grades conversation {u}" in dec
    assert "Rejected idea" not in dec and "Secret decision" not in dec
    refs = zf.read("references.md").decode("utf-8")
    assert "Use the new palette." in refs and "01-Oct-2026" not in refs
    allt = "".join(zf.read(n).decode("utf-8", "replace") for n in ("index.html", "index.md", "decisions.md", "references.md"))
    assert f"Salaries {u}" not in allt and "secret" not in allt.lower().replace("secret decision", "")
    assert "1 sensitive conversation(s) left out" in allt and f"Second conversation {u}" in zf.read("index.md").decode()
    assert "\u2014" not in allt

    assert c.get("/api/handover/..%2Fmeta.sqlite", headers=H).status_code == 404
    assert c.get("/api/handover/handover-nope.zip", headers=H).status_code == 404
    assert c.get(r["download"]).status_code == 401
    assert c.post("/api/projects/NoSuchProject-zz/handover", headers=H).status_code == 404


# ---------------------------------------------------------------- 4. out-of-bounds report
def test_outside_report_from_scope_events():
    u = uuid.uuid4().hex[:6]
    proj = "Outside " + u
    s1 = mk("outside one", project=proj)
    s2 = mk("outside two", project=proj)
    sens = mk("outside sensitive", project=proj, sensitive=True)
    other = mk("other project", project="Elsewhere " + u)
    for sid in (s1, s1, s2):
        st.add_event(sid, "scope.outside", sender="codex",
                     meta={"agent": "codex", "paths": ["C:\\Other\\data\\x.txt"], "project": proj})
    st.add_event(s2, "scope.outside", sender="claude", meta={"agent": "claude", "paths": ["D:\\Shared"]})
    st.add_event(sens, "scope.outside", sender="codex", meta={"agent": "codex", "paths": ["C:\\Secret\\pay.xlsx"]})
    st.add_event(other, "scope.outside", sender="codex", meta={"agent": "codex", "paths": ["C:\\Nope"]})

    r = ok(c.get(f"/api/projects/{proj}/outside-report", headers=H))
    assert r["events"] == 5 and r["sensitive"] == {"events": 1, "conversations": 1, "note": r["sensitive"]["note"]}
    cx = [a for a in r["agents"] if a["agent"] == "codex"][0]
    assert cx["events"] == 4 and cx["sensitive_events"] == 1
    f = cx["folders"][0]
    assert f["folder"] == "C:\\Other\\data" and f["count"] == 3 and set(f["session_ids"]) == {s1, s2}
    assert f["first"] <= f["last"]
    cl = [a for a in r["agents"] if a["agent"] == "claude"][0]
    assert cl["folders"][0]["folder"] == "D:\\Shared"
    txt = str(r)
    assert "Secret" not in txt and "Nope" not in txt and sens not in txt


def test_private_conversations_never_show_a_project_name_or_paths():
    """09-Nov (Codex review): sensitive AND memory-only conversations count in usage without their project name, and
    their observed paths stay out of the out-of-bounds report."""
    u = uuid.uuid4().hex[:6]
    secret = "Confidential " + u
    sens = mk("private usage", project=secret, sensitive=True)
    mem = mk("memory usage", project=secret, retention="ephemeral")
    for sid in (sens, mem):
        tid = uuid.uuid4().hex
        st.create_task(sid, tid, "pv-" + u, "executor", 1, "s", "full", 1)
        st.update_task(tid, started=time.time() - 50, ended=time.time() - 10, usage={})
    r = ok(c.get("/api/usage/week?days=7", headers=H))
    assert secret not in str(r["by_project"])
    priv = [p for p in r["by_project"] if p["private"]]
    assert priv and priv[0]["project"] == "" and priv[0]["agents"]["pv-" + u]["calls"]["value"] == 2
    st.add_event(mem, "scope.outside", sender="codex", meta={"agent": "codex", "paths": [r"C:\Memory\only.txt"]})
    o = ok(c.get(f"/api/projects/{secret}/outside-report", headers=H))
    assert "Memory" not in str(o) and o["agents"][0]["sensitive_events"] == 1


def test_usual_step_times_are_measured_medians_with_a_minimum():
    """09-Nov: the live card shows the usual time of a kind of step only from at least 5 finished calls."""
    u = uuid.uuid4().hex[:6]
    sid = mk("timing " + u)
    ag = "tm-" + u
    now = time.time()
    for i, secs in enumerate((10, 20, 30, 40, 50)):
        tid = uuid.uuid4().hex
        st.create_task(sid, tid, ag, f"round {i + 1}: independent assessor", 1, "s", "full", 1)
        st.update_task(tid, status="completed", started=now - 500, ended=now - 500 + secs)
    tid = uuid.uuid4().hex
    st.create_task(sid, tid, ag, "comparison reviewer", 1, "s", "full", 1)
    st.update_task(tid, status="completed", started=now - 100, ended=now - 90)
    r = ok(c.get("/api/timing", headers=H))
    k = [x for x in r["by_kind"] if x["agent"] == ag]
    assert k == [{"agent": ag, "kind": "independent assessor", "median_s": 30, "n": 5}]
    assert r["by_agent"][ag]["n"] == 6 and insights.role_kind("workstream owner (w2)") == "workstream owner"
