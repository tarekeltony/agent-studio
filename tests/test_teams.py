"""Team data layer: profiles, versioned teams, structure validation, portable packages (09-Nov-2026).
Temp data folder only (shared with test_studio). Run: cd tests && python -m pytest -q -p no:cacheprovider test_teams.py"""
import json
import re
import sys

from test_studio import DATA, H, c, server  # noqa: F401  (same app, same temp data, same token)

from studio import config, teams, teams_api  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
assert "AgentStudio" not in str(config.DATA), "tests must run on a temp data folder"

if not any(getattr(rt, "path", "") == "/api/providers" for rt in server.app.routes):
    server.app.include_router(teams_api.make_router(server.store, server.mgr))


def ok(r, code=200):
    assert r.status_code == code, (r.status_code, r.text)
    return r.json()


def mkprofile(**kw):
    body = {"name": kw.pop("name", "Analyst X"), "provider": kw.pop("provider", "claude"),
            "instructions": "Do the analysis.", "responsibilities": ["analyse"], **kw}
    return ok(c.post("/api/profiles", json=body, headers=H))


def team_body(members, **kw):
    return {"name": kw.pop("name", "Team A"), "members": members, **kw}


# ---------------------------------------------------------------- providers and seeds
def test_providers_are_real_and_seeds_exist():
    p = ok(c.get("/api/providers", headers=H))
    assert set(p) == {"claude", "codex", "agy", "hermes", "kimi"}
    assert {m["id"] for m in p["claude"]["models"]} >= {"opus", "sonnet"}
    assert p["claude"]["supports"]["skills"] is False and "not supported" in p["claude"]["notes"]["skills"]
    assert p["codex"]["supports"]["mcp_allowlist"] and p["codex"]["supports"]["web"]
    assert "one" in p["codex"]["concurrency"].lower() and "same quota" in p["claude"]["concurrency"]
    assert p["agy"]["permissions"]["modes"] == ["full"]
    names = {x["name"]: x for x in ok(c.get("/api/profiles", headers=H))}
    for n, prov in {"Researcher": "claude", "Data Analyst": "codex", "Writer": "claude", "Developer": "codex",
                    "Designer": "agy", "Quality Reviewer": "codex"}.items():
        assert names[n]["provider"] == prov and names[n]["instructions"] and names[n]["completion_criteria"]
    # ensure() again never seeds twice
    teams.Teams(server.store)
    assert len([x for x in ok(c.get("/api/profiles", headers=H)) if x["name"] == "Researcher"]) == 1


# ---------------------------------------------------------------- profiles
def test_profile_lifecycle_and_reuse_across_two_teams():
    p = mkprofile(name="Market Scout", model="sonnet", effort="low", tools={"mcp": ["brave-search"], "web": True})
    assert p["version"] == 1 and p["permissions"] == {"mode": "full"} and p["tools"]["web"] is True
    bad = c.post("/api/profiles", json={"name": "Bad", "provider": "claude", "model": "gpt-nonexistent"}, headers=H)
    assert bad.status_code == 400 and "is not offered by provider claude" in bad.json()["detail"]["message"]
    assert c.post("/api/profiles", json={"name": "Bad", "provider": "gemini"}, headers=H).status_code == 400
    assert c.post("/api/profiles", json={"name": "Bad", "provider": "claude", "permissions": {"mode": "read"}},
                  headers=H).status_code == 400
    p2 = ok(c.put(f"/api/profiles/{p['id']}", json={"instructions": "Scan the market weekly."}, headers=H))
    assert p2["version"] == 2 and p2["instructions"] == "Scan the market weekly." and p2["model"] == "sonnet"
    d = ok(c.post(f"/api/profiles/{p['id']}/duplicate", json={}, headers=H))
    assert d["id"] != p["id"] and d["name"] == "Market Scout (copy)" and d["version"] == 1
    t1 = ok(c.post("/api/teams", json=team_body([{"id": "m1", "profile_id": p["id"], "role": "scout"}], name="T1"), headers=H))
    t2 = ok(c.post("/api/teams", json=team_body([{"id": "m1", "profile_id": p["id"], "role": "lead scout"}], name="T2"), headers=H))
    for t in (t1, t2):
        assert t["data"]["members"][0]["profile"]["id"] == p["id"] and t["data"]["members"][0]["profile"]["version"] == 2
    a = ok(c.post(f"/api/profiles/{p['id']}/archive", json={"archived": True}, headers=H))
    assert a["archived"] is True
    assert p["id"] not in {x["id"] for x in ok(c.get("/api/profiles", headers=H))}
    assert p["id"] in {x["id"] for x in ok(c.get("/api/profiles?include_archived=true", headers=H))}
    v = ok(c.post(f"/api/teams/{t1['id']}/validate", headers=H))
    assert v["ok"] and any(w["code"] == "archived_profile" for w in v["warnings"])
    ok(c.post(f"/api/profiles/{p['id']}/archive", json={"archived": False}, headers=H))
    assert c.get("/api/profiles/p_nope", headers=H).status_code == 404


def test_override_is_shown_distinct_from_profile():
    p = mkprofile(name="Override Base", model="opus")
    t = ok(c.post("/api/teams", json=team_body([
        {"id": "m1", "profile_id": p["id"], "role": "writer", "overrides": {"model": "sonnet", "effort": "high"}},
        {"id": "m2", "profile_id": p["id"], "role": "editor"}], name="Overrides"), headers=H))
    e1, e2 = t["effective_members"]
    assert e1["model"] == "sonnet" and e1["overridden_fields"] == ["effort", "model"]
    assert e1["profile_values"]["model"] == "opus"
    assert e2["model"] == "opus" and e2["overridden_fields"] == []
    # the reusable profile itself is untouched
    assert ok(c.get(f"/api/profiles/{p['id']}", headers=H))["model"] == "opus"
    bad = c.post("/api/teams", json=team_body([{"id": "m1", "profile_id": p["id"], "overrides": {"name": "X"}}]), headers=H)
    assert bad.status_code == 400
    bad = c.post("/api/teams", json=team_body([{"id": "m1", "profile_id": p["id"], "overrides": {"model": "nope-9"}}]), headers=H)
    assert bad.status_code == 400 and any(e["code"] == "model_unavailable" for e in bad.json()["detail"]["errors"])


def test_three_members_same_provider_keep_distinct_ids():
    p = mkprofile(name="Same Provider")
    t = ok(c.post("/api/teams", json=team_body([{"profile_id": p["id"], "role": "a"}, {"profile_id": p["id"], "role": "b"},
                                                 {"profile_id": p["id"], "role": "c"}], name="Triplet"), headers=H))
    ids = [m["id"] for m in t["data"]["members"]]
    assert len(set(ids)) == 3 and ids == ["m1", "m2", "m3"]
    assert {e["provider"] for e in t["effective_members"]} == {"claude"}
    dup = c.post("/api/teams", json=team_body([{"id": "m1", "profile_id": p["id"]}, {"id": "m1", "profile_id": p["id"]}]),
                 headers=H)
    assert dup.status_code == 400 and any(e["code"] == "duplicate_member_id" for e in dup.json()["detail"]["errors"])


# ---------------------------------------------------------------- versions
def test_versioning_compare_restore():
    p = mkprofile(name="Versioned")
    q = mkprofile(name="Versioned Reviewer", provider="codex")
    v1 = {"name": "Versions", "members": [{"id": "m1", "profile_id": p["id"], "role": "writer"}],
          "workflow": {"steps": [{"id": "draft", "member": "m1"}]}, "acceptance": "A clean draft."}
    t = ok(c.post("/api/teams", json=v1, headers=H))
    tid = t["id"]
    assert t["version"] == 1
    v2 = json.loads(json.dumps(t["data"]))
    v2["members"][0]["role"] = "lead writer"
    v2["members"].append({"id": "m2", "profile_id": q["id"], "role": "reviewer", "reviews": ["m1"], "reports_to": "m1"})
    v2["leader"] = "m1"
    v2["workflow"]["steps"].append({"id": "review", "member": "m2"})
    v2["specialists"] = {"policy": "leader_within_limits", "max_count": 1}
    t2 = ok(c.put(f"/api/teams/{tid}", json={"data": v2, "note": "add reviewer"}, headers=H))
    assert t2["version"] == 2 and [x["version"] for x in t2["versions"]] == [1, 2]
    old = ok(c.get(f"/api/teams/{tid}/versions/1", headers=H))
    assert len(old["data"]["members"]) == 1 and old["data"]["members"][0]["role"] == "writer"
    d = ok(c.get(f"/api/teams/{tid}/compare?a=1&b=2", headers=H))
    assert d["changed"] and d["members"]["added"] == ["m2"]
    assert d["roles"] == [{"member": "m1", "from": "writer", "to": "lead writer"}]
    assert d["leader"] == {"from": None, "to": "m1"}
    assert d["workflow"]["steps_added"] == ["review"]
    assert d["policies"]["specialists"]["policy"]["to"] == "leader_within_limits"
    t3 = ok(c.post(f"/api/teams/{tid}/restore/1", headers=H))
    assert t3["version"] == 3 and t3["versions"][-1]["note"] == "restored from v1"
    assert t3["data"] == old["data"]
    assert not ok(c.get(f"/api/teams/{tid}/compare?a=1&b=3", headers=H))["changed"]
    assert ok(c.get(f"/api/teams/{tid}/versions/2", headers=H))["data"]["leader"] == "m1"     # history untouched
    dup = ok(c.post(f"/api/teams/{tid}/duplicate", headers=H))
    assert dup["id"] != tid and dup["version"] == 1 and dup["versions"][0]["note"] == "duplicated from Versions v3"
    ok(c.post(f"/api/teams/{tid}/archive", json={"archived": True}, headers=H))
    assert tid not in {x["id"] for x in ok(c.get("/api/teams", headers=H))}
    assert c.get("/api/teams/t_missing", headers=H).status_code == 404
    assert c.get(f"/api/teams/{tid}/versions/99", headers=H).status_code == 404


# ---------------------------------------------------------------- structure
def test_circular_reporting_and_leaderless_hierarchy_rejected():
    p = mkprofile(name="Structure")
    cyc = team_body([{"id": "a", "profile_id": p["id"], "reports_to": "c"}, {"id": "b", "profile_id": p["id"], "reports_to": "a"},
                     {"id": "c", "profile_id": p["id"], "reports_to": "b"}], leader="a")
    r = c.post("/api/teams", json=cyc, headers=H)
    assert r.status_code == 400
    errs = r.json()["detail"]["errors"]
    assert [e["code"] for e in errs].count("circular_reporting") == 1
    no_lead = team_body([{"id": "a", "profile_id": p["id"]}, {"id": "b", "profile_id": p["id"], "reports_to": "a"}])
    r = c.post("/api/teams", json=no_lead, headers=H)
    assert r.status_code == 400 and any(e["code"] == "leader_required" for e in r.json()["detail"]["errors"])
    v = teams.validate_structure(teams.normalize_team_data(team_body(
        [{"id": "a", "profile_id": "p_x", "reports_to": "a", "reviews": ["a", "zz"], "subteam": "s9"},
         {"id": "b", "profile_id": p["id"], "subteam": "s1"}],
        leader="ghost", subteams=[{"id": "s1", "name": "S", "lead": "a"}, {"id": "s2", "name": "T"}],
        communication={"mode": "explicit", "allow": [{"from": "a", "to": "nobody"}]})), known_profiles={p["id"]})
    codes = {e["code"] for e in v["errors"]}
    assert {"unknown_profile", "self_reports_to", "self_review", "unknown_review_target", "unknown_subteam", "unknown_leader",
            "subteam_lead_not_in_subteam", "subteam_lead_missing", "unknown_comm_member"} <= codes
    flat = teams.validate_structure(teams.normalize_team_data(team_body([{"id": f"m{i}", "profile_id": p["id"]} for i in range(5)])),
                                    known_profiles={p["id"]})
    assert flat["ok"] and any(w["code"] == "flat_team_large" for w in flat["warnings"])
    good = ok(c.post("/api/teams/validate", json={"data": team_body(
        [{"id": "lead", "profile_id": p["id"], "subteam": "s1"}, {"id": "x", "profile_id": p["id"], "reports_to": "lead",
                                                                  "subteam": "s1"}],
        leader="lead", subteams=[{"id": "s1", "name": "Core", "lead": "lead", "deliverables": ["report"]}])}, headers=H))
    assert good["ok"], good


# ---------------------------------------------------------------- packages
def _keys(o):
    if isinstance(o, dict):
        for k, v in o.items():
            yield k
            yield from _keys(v)
    elif isinstance(o, list):
        for v in o:
            yield from _keys(v)


def test_export_scrubs_secrets_and_import_checks(tmp_path):
    tmp_path = config.DATA / "uploads" / tmp_path.name     # 09-Nov: references must sit in an allowed folder
    tmp_path.mkdir(parents=True, exist_ok=True)
    ref = tmp_path / "brand guide.txt"
    ref.write_text("Brand rules v1", encoding="utf-8")
    p = mkprofile(name="Pkg Writer", model="opus", references=[{"name": "Brand", "path": str(ref), "note": "rules"}],
                  tools={"mcp": ["brave-search", "made-up-server-xyz"], "skills": ["floward-brand"]})
    # plant secret-looking keys and a token value directly in the stored profile (as a hand-edited record would)
    S = server.store
    body = json.loads(S.meta.execute("SELECT body FROM agent_profiles WHERE id=?", (p["id"],)).fetchone()[0])
    body["tools"]["api_token"] = "abc123-secret"
    body["instructions"] += " Use key sk-ant-THISISNOTAREALKEY1234567890 for the API."
    body["references"][0]["password"] = "hunter2"
    with S.lock:
        S.meta.execute("UPDATE agent_profiles SET body=? WHERE id=?", (json.dumps(body), p["id"]))
        S.meta.commit()
    t = ok(c.post("/api/teams", json=team_body([{"id": "m1", "profile_id": p["id"], "role": "writer"}], name="Packaged",
                                               workflow={"steps": [], "auth_header": "Bearer zzzzzzzzzzzzzzzzzzzz"}), headers=H))
    pkg = ok(c.get(f"/api/teams/{t['id']}/export?include_refs=1", headers=H))
    assert pkg["format"] == "agent-studio.team-package" and pkg["format_version"] == 1
    dumped = json.dumps(pkg)
    fields_only = {k: v for k, v in pkg.items() if k != "references"}   # "references" is keyed by file path, not by field
    assert not [k for k in _keys(fields_only) if re.search(r"key|secret|token|password|credential|cookie|auth", k, re.I)]
    assert len(pkg["references"]) == 1
    for s in ("abc123-secret", "hunter2", "sk-ant-THISISNOTAREAL", "zzzzzzzzzzzzzzzz"):
        assert s not in dumped
    assert any("api_token" in x for x in pkg["scrubbed"]) and any("auth_header" in x for x in pkg["scrubbed"])
    rf = pkg["requirements"]["reference_files"]
    assert rf and rf[0]["included"] and rf[0]["sha256"]
    assert pkg["requirements"]["models"] == [{"provider": "claude", "model": "opus"}]
    assert "made-up-server-xyz" in pkg["requirements"]["mcp"]

    # a foreign package: unavailable model and a reference file that is neither here nor included
    foreign = json.loads(json.dumps(pkg))
    foreign.pop("references")
    gone = "C:/definitely/not/here/style.pdf"
    for prof in foreign["profiles"]:
        prof["model"] = "opus-legacy-1"
        prof["references"].append({"name": "Style", "path": gone, "note": ""})
    foreign["requirements"]["reference_files"].append({"name": "Style", "path": gone, "included": False, "sha256": None})
    rep = ok(c.post("/api/teams/import", json={"package": foreign, "dry_run": True}, headers=H))
    assert not rep["ok"] and rep["format_version_supported"]
    assert rep["unavailable_models"][0]["model"] == "opus-legacy-1"
    assert gone in rep["missing_reference_files"]
    assert any(m["name"] == "made-up-server-xyz" for m in rep["missing_tools"])
    assert rep["skills_not_supported"] == ["floward-brand"]
    assert rep["conflicts"] and rep["conflicts"][0]["name"] == "Pkg Writer"
    before = len(ok(c.get("/api/profiles?include_archived=true", headers=H)))
    r = c.post("/api/teams/import", json={"package": foreign, "dry_run": False}, headers=H)
    assert r.status_code == 409 and "opus-legacy-1" in r.json()["detail"]["message"]
    assert len(ok(c.get("/api/profiles?include_archived=true", headers=H))) == before      # nothing written
    bad_map = c.post("/api/teams/import", json={"package": foreign, "dry_run": False, "model_map": {"opus-legacy-1": "nope-2"}},
                     headers=H)
    assert bad_map.status_code == 409
    rep = ok(c.post("/api/teams/import", json={"package": foreign, "dry_run": False, "model_map": {"opus-legacy-1": "sonnet"}},
                    headers=H))
    assert rep["ok"] and rep["model_map_applied"] == {"opus-legacy-1": "sonnet"}
    new_t = ok(c.get(f"/api/teams/{rep['created']['team_id']}", headers=H))
    assert new_t["version"] == 1 and new_t["name"] == "Packaged (2)"
    new_pid = new_t["data"]["members"][0]["profile_id"]
    assert new_pid != p["id"] and new_pid == rep["created"]["profiles"][p["id"]]
    np_ = ok(c.get(f"/api/profiles/{new_pid}", headers=H))
    assert np_["model"] == "sonnet" and np_["name"] == "Pkg Writer (imported)" and "api_token" not in np_["tools"]
    # the original profile is untouched by the import
    assert ok(c.get(f"/api/profiles/{p['id']}", headers=H))["model"] == "opus"
    bad = c.post("/api/teams/import", json={"package": {**foreign, "format_version": 7}, "dry_run": True}, headers=H)
    assert bad.status_code == 200 and bad.json()["format_version_supported"] is False and not bad.json()["ok"]


def test_import_restores_included_reference_content(tmp_path):
    tmp_path = config.DATA / "uploads" / tmp_path.name     # 09-Nov: references must sit in an allowed folder
    tmp_path.mkdir(parents=True, exist_ok=True)
    ref = tmp_path / "notes.md"
    ref.write_text("hello", encoding="utf-8")
    p = mkprofile(name="Ref Carrier", references=[{"name": "Notes", "path": str(ref)}])
    t = ok(c.post("/api/teams", json=team_body([{"id": "m1", "profile_id": p["id"]}], name="Carrier"), headers=H))
    pkg = ok(c.get(f"/api/teams/{t['id']}/export?include_refs=1", headers=H))
    ref.unlink()                                       # the other machine does not have the file
    rep = ok(c.post("/api/teams/import", json={"package": pkg, "dry_run": True}, headers=H))
    assert rep["ok"] and not rep["missing_reference_files"]
    rep = ok(c.post("/api/teams/import", json={"package": pkg, "dry_run": False}, headers=H))
    written = list(rep["reference_files_written"].values())
    assert len(written) == 1 and str(config.DATA) in written[0]
    with open(written[0], encoding="utf-8") as f:
        assert f.read() == "hello"
