"""07-Nov: per-agent git worktrees, the explicit merge into main (backup first, conflicts reported) and the group chat
order where Claude and agy answer at the same time and Codex follows hearing both (fixtures only)."""
import json
import subprocess
import tempfile
from pathlib import Path

from test_studio import H, DATA, c, calls_for, create, events, server, wait  # noqa: F401
from test_hybrid_group import wait_any


def g(repo, *args):
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def make_repo():
    repo = Path(tempfile.mkdtemp(prefix="studio-repo-"))
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    g(repo, "config", "user.email", "t@example.com")
    g(repo, "config", "user.name", "Test")
    (repo / "app.txt").write_text("line one\n", encoding="utf-8")
    g(repo, "add", "-A")
    g(repo, "commit", "-q", "-m", "init")
    return repo


def work_session(repo, agents=("claude", "codex", "agy")):
    modes = {a: ("work" if a in agents else "read") for a in ("claude", "codex", "agy")}
    sid = create(mode="review", coordinator="claude", unenforced_ack=True,
                 settings={"confirm_calls": 99, "modes": modes, "repo": str(repo)})
    wait_any(sid)
    return sid


def test_each_agent_gets_its_own_worktree_and_is_pointed_to_it():
    repo = make_repo()
    sid = work_session(repo)
    created = {e["meta"]["agent"]: e["meta"] for e in events(sid) if e["type"] == "workspace.created"}
    assert set(created) == {"claude", "codex", "agy"}
    for a, m in created.items():
        path = DATA / "native" / sid / a / "repo"
        assert Path(m["path"]) == path and path.is_dir()
        assert m["branch"] == f"studio/{sid}/{a}" and g(path, "branch", "--show-current") == m["branch"]
        assert g(path, "rev-parse", "HEAD") == g(repo, "rev-parse", "main")      # branched from main
    for a, tid, brief in calls_for(sid):            # every work call names the agent's own worktree
        assert "## Your git workspace" in brief["objective"] and str(DATA / "native" / sid / a / "repo") in brief["objective"]
    assert len([e for e in events(sid) if e["type"] == "workspace.created"]) == 3, "created once, reused afterwards"
    ws = c.get(f"/api/sessions/{sid}/workspaces", headers=H).json()
    assert Path(ws["repo"]).resolve() == repo.resolve() and {w["agent"] for w in ws["agents"]} == {"claude", "codex", "agy"}


def test_no_repository_keeps_the_plain_folders():
    sid = create(mode="review", coordinator="claude", unenforced_ack=True,
                 settings={"confirm_calls": 99, "modes": {"claude": "work", "codex": "work", "agy": "work"}})
    wait_any(sid)
    assert not any(e["type"].startswith("workspace.") for e in events(sid))
    assert all("## Your git workspace" not in b["objective"] for _, _, b in calls_for(sid))
    assert c.get(f"/api/sessions/{sid}/workspaces", headers=H).json() == {"repo": None, "agents": []}


def test_merge_makes_a_backup_then_merges_and_a_conflict_changes_nothing():
    repo = make_repo()
    sid = work_session(repo, agents=("claude", "agy"))
    old_main = g(repo, "rev-parse", "main")
    cw = DATA / "native" / sid / "claude" / "repo"
    (cw / "new.txt").write_text("from claude\n", encoding="utf-8")
    g(cw, "add", "-A")
    g(cw, "commit", "-q", "-m", "claude change")
    st = {w["agent"]: w for w in c.get(f"/api/sessions/{sid}/workspaces", headers=H).json()["agents"]}
    assert st["claude"]["ahead"] == 1 and "new.txt" in st["claude"]["stat"]
    r = c.post(f"/api/sessions/{sid}/workspaces/claude/merge", headers=H).json()
    assert r["merged"] is True and r["conflicts"] == []
    assert g(repo, "rev-parse", r["backup"]) == old_main                 # backup of main BEFORE the merge
    assert (repo / "new.txt").read_text(encoding="utf-8") == "from claude\n"
    assert any(e["type"] == "workspace.merged" for e in events(sid))

    # conflict: agy edits the same line main has since changed
    aw = DATA / "native" / sid / "agy" / "repo"
    (aw / "app.txt").write_text("agy version\n", encoding="utf-8")       # left UNCOMMITTED: kept on agy's branch at merge
    (repo / "app.txt").write_text("main version\n", encoding="utf-8")
    g(repo, "commit", "-q", "-am", "main change")
    before = g(repo, "rev-parse", "main")
    r = c.post(f"/api/sessions/{sid}/workspaces/agy/merge", headers=H).json()
    assert r["merged"] is False and r["conflicts"] == ["app.txt"]
    assert g(repo, "rev-parse", "main") == before and g(repo, "status", "--porcelain") == ""   # main untouched, no half merge
    assert not (repo / ".git" / "MERGE_HEAD").exists()
    assert g(repo, "rev-parse", r["backup"]) == before
    assert any(e["type"] == "workspace.conflict" and e["meta"]["conflicts"] == ["app.txt"] for e in events(sid))
    branches = g(repo, "branch", "--format=%(refname:short)").splitlines()
    assert f"studio/{sid}/claude" in branches and f"studio/{sid}/agy" in branches     # nothing deleted
    assert g(repo, "remote") == ""                                                       # nothing to push to, nothing pushed


def test_group_chat_claude_and_agy_together_then_codex_hearing_both():
    sid = create(mode="group", coordinator="claude", request="Good morning team, give me a quick status. [fixture:slow-agy]")
    s = wait_any(sid)
    first = {t["agent"]: t for t in s["tasks"] if t["step_key"] in (f"group-{a}" for a in ("claude", "codex", "agy"))}
    assert set(first) == {"claude", "codex", "agy"}
    cl, ag, cx = first["claude"], first["agy"], first["codex"]
    assert ag["started"] < cl["ended"] and cl["started"] < ag["ended"], "Claude and agy answer at the same time"
    assert cx["started"] >= max(cl["ended"], ag["ended"]), "Codex answers after both"
    briefs = {tid: json.dumps(b, ensure_ascii=False) for _, tid, b in calls_for(sid)}
    for t in (cl, ag):
        assert f"FIXTURE-ANSWER-{t['agent'].upper()}-{t['id'][-4:]}" in briefs[cx["id"]], "Codex hears both replies"
    assert any(e["type"] == "group.pair" for e in events(sid))


def test_open_question_claude_and_agy_together_then_codex_hearing_both():
    sid = create(mode="group", coordinator="claude", request="صباح الخير يا شباب، من رأيكم ايه نطور؟ [fixture:slow-agy]")
    s = wait_any(sid)
    assert any(e["type"] == "group.parallel" for e in events(sid)), "this is the open question round"
    first = {t["agent"]: t for t in s["tasks"] if t["step_key"] in (f"group-{a}" for a in ("claude", "codex", "agy"))}
    assert set(first) == {"claude", "codex", "agy"}
    cl, ag, cx = first["claude"], first["agy"], first["codex"]
    assert ag["started"] < cl["ended"] and cl["started"] < ag["ended"], "Claude and agy answer at the same time"
    assert cx["started"] >= max(cl["ended"], ag["ended"]), "Codex answers after both"
    briefs = {tid: json.dumps(b, ensure_ascii=False) for _, tid, b in calls_for(sid)}
    for t in (cl, ag):
        assert f"FIXTURE-ANSWER-{t['agent'].upper()}-{t['id'][-4:]}" in briefs[cx["id"]], "Codex hears both replies"


def test_failed_merge_abort_is_reported_and_stops_later_merges(monkeypatch):
    from studio import orchestrator
    repo = make_repo()
    sid = work_session(repo, agents=("claude", "agy"))
    for a, text in (("claude", "claude version\n"), ("agy", "agy version\n")):
        w = DATA / "native" / sid / a / "repo"
        (w / "app.txt").write_text(text, encoding="utf-8")
        g(w, "commit", "-q", "-am", f"{a} change")
    (repo / "app.txt").write_text("main version\n", encoding="utf-8")
    g(repo, "commit", "-q", "-am", "main change")
    real = orchestrator.git

    def broken_abort(r, *args, **kw):
        if args[:2] == ("merge", "--abort"):
            return subprocess.CompletedProcess(args, 128, "", "fatal: simulated abort failure")
        return real(r, *args, **kw)
    monkeypatch.setattr(orchestrator, "git", broken_abort)
    r = c.post(f"/api/sessions/{sid}/workspaces/claude/merge", headers=H).json()
    assert r["merged"] is False and r["blocked"] is True and r["aborted"] is False
    assert "simulated abort failure" in r["abort_error"]
    evs = events(sid)
    assert any(e["type"] == "workspace.abort_failed" for e in evs)
    assert not any(e["type"] == "workspace.conflict" for e in evs), "never claims main was left unchanged"
    ws = c.get(f"/api/sessions/{sid}/workspaces", headers=H).json()
    assert "simulated abort failure" in ws["merge_blocked"]
    r2 = c.post(f"/api/sessions/{sid}/workspaces/agy/merge", headers=H)
    assert r2.status_code == 400 and "stopped" in r2.json()["detail"], "no later merge until Tarek clears it"
    monkeypatch.setattr(orchestrator, "git", real)
    g(repo, "merge", "--abort")                              # Tarek cleans the repository himself
    assert c.post(f"/api/sessions/{sid}/workspaces/unblock", headers=H).json() == {"cleared": True}
    assert "merge_blocked" not in c.get(f"/api/sessions/{sid}/workspaces", headers=H).json()
    r3 = c.post(f"/api/sessions/{sid}/workspaces/agy/merge", headers=H).json()
    assert r3["merged"] is False and r3["conflicts"] == ["app.txt"] and "blocked" not in r3
