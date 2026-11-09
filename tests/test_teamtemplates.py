"""Ready-made teams (09-Nov-2026): each template becomes a valid, runnable team; profiles stay untouched.
Run: cd tests && python -m pytest -q -p no:cacheprovider test_teamtemplates.py"""
from test_studio import H, c, server  # noqa: F401
from test_teamrun import ok, run, wait_done, objectives
from studio import config, workflow
from studio import teamtemplates as TT

assert "AgentStudio" not in str(config.DATA), "tests must run on a temp data folder"


def test_the_four_templates_are_listed():
    keys = [t["key"] for t in ok(c.get("/api/teams/templates", headers=H))]
    assert keys == ["policy", "structure", "deck", "sap"]


def test_every_template_creates_a_valid_team_with_a_valid_workflow():
    for key in TT.TEMPLATES:
        t = ok(c.post(f"/api/teams/templates/{key}", headers=H))
        v = ok(c.post("/api/teams/validate", json={"data": t["data"]}, headers=H))
        assert v["ok"], (key, v)
        wf = workflow.validate(t["data"]["workflow"], t["data"])
        assert wf["ok"], (key, wf["errors"])
        assert all(m["overrides"].get("instructions") for m in t["data"]["members"])


def test_a_second_copy_gets_a_free_name_and_shared_profiles_stay_untouched():
    before = {p["id"]: p["instructions"] for p in ok(c.get("/api/profiles", headers=H))}
    a = ok(c.post("/api/teams/templates/structure", headers=H))
    b = ok(c.post("/api/teams/templates/structure", headers=H))
    assert a["name"] != b["name"] and b["name"].startswith(TT.TEMPLATES["structure"]["name"])
    after = {p["id"]: p["instructions"] for p in ok(c.get("/api/profiles", headers=H))}
    assert all(after[k] == v for k, v in before.items())


def test_unknown_template_is_refused():
    r = c.post("/api/teams/templates/nope", headers=H)
    assert r.status_code == 404 and r.json()["detail"]["code"] == "unknown_template"


def test_an_archived_seed_profile_is_restored_not_reused():
    pid = next(p["id"] for p in ok(c.get("/api/profiles", headers=H)) if p["name"] == "Designer")
    ok(c.post(f"/api/profiles/{pid}/archive", json={"archived": True}, headers=H))
    try:
        t = ok(c.post("/api/teams/templates/deck", headers=H))
        used = next(m["profile_id"] for m in t["data"]["members"] if m["id"] == "design")
        assert used != pid
    finally:
        ok(c.post(f"/api/profiles/{pid}/archive", json={"archived": False}, headers=H))


def test_the_structure_team_runs_on_real_calls_with_its_house_rules():
    t = ok(c.post("/api/teams/templates/structure", headers=H))
    sid = run(t["id"], "Review the Finance structure file")
    s = wait_done(sid, timeout=60)
    assert s["status"] in ("verified", "completed_unverified", "checked_with_gaps", "partial"), s["status"]
    objs = objectives(sid)
    assert len(objs) >= 3 and any("legacy code" in o for o in objs)
