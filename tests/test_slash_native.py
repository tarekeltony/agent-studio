"""The "/" menu: real skills, commands, plugins and MCP servers per agent, run natively (12-Nov-2026).
No live model calls: discovery runs on a temp home, execution on the TEST FIXTURE adapter.
Run: python -m pytest -q -p no:cacheprovider tests/test_slash_native.py"""
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import test_studio as ts  # noqa: E402  (temp data folder, fixture adapter, token)
import pytest  # noqa: E402

from studio import capabilities, server  # noqa: E402

c, H = ts.c, ts.H
ROOT = Path(__file__).resolve().parent.parent
SECRET = "sk-THIS-MUST-NEVER-LEAK-123"


def w(p, text):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def skill(folder, name, desc, extra=""):
    w(Path(folder) / name / "SKILL.md", f"---\nname: {name}\ndescription: {desc}\n{extra}---\n# {name}\nbody\n")


@pytest.fixture(scope="module")
def home():
    h = Path(tempfile.mkdtemp(prefix="cap-home-"))
    loc = h / "AppData" / "Local"
    skill(h / ".claude/skills", "deck-maker", "Build a PowerPoint presentation deck from notes")
    skill(h / ".claude/skills", "secret-helper", "Internal helper", "user-invocable: false\n")
    w(h / ".claude/commands/weekly-report.md", "---\ndescription: Weekly OKR report\n---\nDo the report\n")
    w(h / ".claude/commands/plain.md", "# Plain command first line\nbody\n")
    on, off = h / "plugins/on-plug/1.0", h / "plugins/off-plug/1.0"
    skill(on / "skills", "spec", "Write a product spec")
    w(on / "commands/ship.md", "---\ndescription: Ship it\n---\nx\n")
    skill(off / "skills", "dormant", "A skill of a disabled plugin")
    w(h / ".claude/plugins/installed_plugins.json", json.dumps({"version": 2, "plugins": {
        "on-plug@mkt": [{"scope": "user", "installPath": str(on), "version": "1.0"}],
        "off-plug@mkt": [{"scope": "user", "installPath": str(off), "version": "1.0"}]}}))
    w(h / ".claude/settings.json", json.dumps({"enabledPlugins": {"on-plug@mkt": True, "off-plug@mkt": False}}))
    w(h / ".claude.json", json.dumps({"mcpServers": {"lgtv": {"command": "x", "args": ["--key", SECRET],
                                                                "env": {"TOKEN": SECRET}}}}))
    skill(h / ".codex/skills", "csv-clean", "Clean a CSV data file")
    skill(h / ".codex/skills/.system", "sys-skill", "A codex system skill")
    skill(h / ".agents/skills", "shared-research", "Deep web research with sources")
    w(h / ".codex/config.toml", f'model = "x"\n[mcp_servers.playwright]\ncommand = "npx"\nenv = {{ K = "{SECRET}" }}\n'
                                '[mcp_servers.dead]\ncommand = "y"\nenabled = false\n[plugins."documents@openai"]\nenabled = true\n')
    skill(h / ".gemini/config/skills", "agy-art", "Generate an image")
    skill(h / ".gemini/antigravity-cli/builtin/skills", "agy-guide", "agy built-in guide")
    skill(h / ".gemini/config/plugins/atl/skills", "triage", "Triage a Jira issue")
    w(h / ".gemini/config/mcp_config.json", json.dumps({"mcpServers": {"brave": {"env": {"KEY": SECRET}}}}))
    skill(loc / "hermes/skills/apple", "notes-sync", "Sync Apple notes")
    w(loc / "hermes/config.yaml", f"model:\n  default: x\nmcp_servers:\n  rea:\n    command: cmd\n    args:\n      - {SECRET}\n"
                                  "    enabled: true\n  off1:\n    command: y\n    enabled: false\n# comment\nother: 1\n")
    skill(loc / "AgentStudio/kimi-home/skills", "studio-ping", "Reply with a ping")
    w(h / ".kimi-code/mcp.json", json.dumps({"mcpServers": {"rea": {"args": [SECRET]}}}))
    skill(loc / "AgentStudio/dsh-home/skills", "ds-only", "A DeepSeek skill")
    old = os.environ.get("STUDIO_CAP_HOME")
    os.environ["STUDIO_CAP_HOME"] = str(h)
    status, plug = capabilities.agent_status, capabilities.agy_plugin_list
    capabilities.agent_status = lambda a: ("needs_setup", "agent_off", "turned off") if a == "deepseek" else ("ready", "", "")
    capabilities.agy_plugin_list = lambda: [{"name": "atl", "enabled": True, "version": "1", "path": str(h / ".gemini/config/plugins/atl"),
                                             "skills": ["triage", "listed-only"]}]
    capabilities._state["plugin_cache"] = None
    capabilities.refresh()
    yield h
    capabilities.agent_status, capabilities.agy_plugin_list = status, plug
    if old is None:
        os.environ.pop("STUDIO_CAP_HOME", None)
    else:
        os.environ["STUDIO_CAP_HOME"] = old
    capabilities._state.update(generated=0, items=[], sig=None, plugin_cache=None)


def by_id(cid):
    return capabilities.item(cid)


def test_discovery_per_agent_with_native_tokens(home):
    assert by_id("claude:skill:deck-maker")["token"] == "/deck-maker"
    assert by_id("claude:skill:deck-maker")["category"] == "documents"
    assert by_id("claude:skill:secret-helper") is None                      # user-invocable: false is hidden
    assert capabilities.snapshot()["hidden"] >= 1
    assert by_id("claude:command:weekly-report")["category"] == "commands"
    assert by_id("claude:command:plain")["description"] == "Plain command first line"
    sp = by_id("claude:skill:on-plug:spec")
    assert sp["token"] == "/on-plug:spec" and sp["status"] == "ready" and sp["plugin"] == "on-plug"
    assert by_id("claude:command:on-plug:ship")["token"] == "/on-plug:ship"
    assert by_id("claude:skill:off-plug:dormant")["status"] == "needs_setup"
    assert by_id("claude:plugin:off-plug:off-plug")["invocable"] is False
    assert by_id("codex:skill:csv-clean")["token"] == "$csv-clean"
    assert by_id("codex:skill:sys-skill") and by_id("codex:skill:shared-research")
    assert by_id("codex:mcp:playwright")["status"] == "ready" and by_id("codex:mcp:dead")["status"] == "needs_setup"
    assert by_id("codex:plugin:documents:documents")["status"] == "not_supported"
    assert by_id("agy:skill:agy-art")["token"] == "/agy-art" and by_id("agy:skill:agy-guide")
    tr = by_id("agy:skill:atl:triage")
    assert tr["status"] == "ready"      # agy plugin skills: verified live 12-Nov
    assert by_id("agy:skill:atl:listed-only")
    assert by_id("agy:mcp:brave")["reason_code"] == "agy_mcp_all"
    assert by_id("hermes:skill:notes-sync")["token"] == "/notes-sync"
    assert by_id("hermes:mcp:rea")["status"] == "ready" and by_id("hermes:mcp:off1")["status"] == "needs_setup"
    k = by_id("kimi:skill:studio-ping")
    assert k["token"] == "/skill:studio-ping" and k["status"] == "ready"           # Studio's own Kimi home: verified
    assert by_id("kimi:skill:shared-research")["status"] == "ready"     # ~/.agents/skills under Kimi: verified live 12-Nov
    assert by_id("kimi:mcp:rea")["status"] == "not_supported"
    assert by_id("deepseek:skill:ds-only")["status"] == "needs_setup"                # the agent itself is off


def test_no_secret_from_any_config_reaches_the_menu(home):
    blob = json.dumps(capabilities.snapshot(), default=str) + c.get("/api/capabilities?limit=5000", headers=H).text
    assert SECRET not in blob


def test_sync_picks_up_added_edited_and_removed_skills(home):
    assert capabilities.check() is False
    skill(home / ".claude/skills", "fresh-one", "Brand new skill")
    assert capabilities.check() is True and by_id("claude:skill:fresh-one")
    skill(home / ".claude/skills", "fresh-one", "Edited description of the skill, now longer")
    time.sleep(0.05)
    assert capabilities.check() is True and "Edited" in by_id("claude:skill:fresh-one")["description"]
    (home / ".claude/skills/fresh-one/SKILL.md").unlink()
    (home / ".claude/skills/fresh-one").rmdir()
    assert capabilities.check() is True and by_id("claude:skill:fresh-one") is None


def test_api_filters_facets_favourites_and_suggestions(home):
    assert c.get("/api/capabilities").status_code == 401
    r = c.get("/api/capabilities?agent=codex&kind=skill&limit=500", headers=H).json()
    assert r["items"] and all(i["agent"] == "codex" and i["kind"] == "skill" for i in r["items"])
    assert r["facets"]["agents"]["claude"] >= 4 and "mcp" in r["facets"]["kinds"]
    r = c.get("/api/capabilities?q=deck&agent=claude", headers=H).json()
    assert r["items"][0]["id"] == "claude:skill:deck-maker"
    r = c.get("/api/capabilities?ready=1&agent=claude&limit=500", headers=H).json()
    assert all(i["status"] == "ready" for i in r["items"])
    assert c.post("/api/capabilities/favorite", json={"id": "claude:skill:deck-maker", "on": True}, headers=H).status_code == 200
    r = c.get("/api/capabilities?agent=claude", headers=H).json()
    assert [f["id"] for f in r["favorites"]] == ["claude:skill:deck-maker"]
    c.post("/api/capabilities/favorite", json={"id": "claude:skill:deck-maker", "on": False}, headers=H)
    assert c.get("/api/capabilities?agent=claude", headers=H).json()["favorites"] == []
    assert c.post("/api/capabilities/favorite", json={"id": "nope"}, headers=H).status_code == 404
    r = c.get("/api/capabilities?agent=claude&context=" + "اعمل عرض تقديمي للفريق", headers=H).json()
    assert r["suggested"] and r["suggested"][0]["id"] == "claude:skill:deck-maker"
    assert c.post("/api/capabilities/refresh", headers=H).json()["ok"] is True


def _spec_for(sid, objective=None):
    return [s for s in server.adapter.specs if s["task_id"].startswith(sid[-6:]) and s["native"]]


def test_native_message_runs_one_native_call_and_never_queues(home):
    sid = ts.create(mode="direct", coordinator="claude")
    ts.wait(sid)
    r = c.post(f"/api/sessions/{sid}/messages", json={"text": "/deck-maker the Q3 numbers",
               "native": {"id": "claude:skill:deck-maker", "args": "the Q3 numbers"}}, headers=H)
    assert r.status_code == 200, r.text
    seq = r.json()["seq"]
    ts.wait(sid)
    sp = _spec_for(sid)
    assert len(sp) == 1 and sp[0]["agent"] == "claude" and sp[0]["objective"] == "/deck-maker the Q3 numbers"
    evs = ts.events(sid)
    um = next(e for e in evs if e["seq"] == seq)
    assert um["type"] == "user.message" and um["meta"]["native"]["id"] == "claude:skill:deck-maker"
    am = [e for e in evs if e["type"] == "agent.message" and (e.get("meta") or {}).get("native")]
    assert len(am) == 1 and "FIXTURE-NATIVE-CLAUDE" in am[0]["body"]["text"] and am[0]["meta"]["status"] == "completed"
    assert not any(e["type"] == "user.queued" and e["meta"].get("message_seq") == seq for e in evs)
    assert not server.mgr.runner(sid).inbox
    assert capabilities.usage()["counts"]["claude:skill:deck-maker"] >= 1


def test_native_mcp_item_switches_on_that_server_and_sends_only_the_text(home):
    sid = ts.create(mode="direct", coordinator="codex")
    ts.wait(sid)
    r = c.post(f"/api/sessions/{sid}/messages", json={"text": "open the report page",
               "native": {"id": "codex:mcp:playwright", "args": "open the report page"}}, headers=H)
    assert r.status_code == 200, r.text
    ts.wait(sid)
    sp = _spec_for(sid)
    assert sp[-1]["allow_mcp"] == ["playwright"] and sp[-1]["objective"] == "open the report page"
    r = c.post(f"/api/sessions/{sid}/messages", json={"text": "$csv-clean a.csv",
               "native": {"id": "codex:skill:csv-clean", "args": "a.csv"}}, headers=H)
    ts.wait(sid)
    assert _spec_for(sid)[-1]["objective"] == "$csv-clean a.csv"


def test_items_that_cannot_run_are_refused_with_409(home):
    sid = ts.create(mode="direct", coordinator="claude")
    ts.wait(sid)
    n = len(server.adapter.specs)
    for cid in ("claude:skill:off-plug:dormant", "codex:plugin:documents:documents", "kimi:mcp:rea",
                "deepseek:skill:ds-only", "claude:plugin:on-plug:on-plug"):
        r = c.post(f"/api/sessions/{sid}/messages", json={"text": "x", "native": {"id": cid, "args": "x"}}, headers=H)
        assert r.status_code == 409, (cid, r.text)
    assert c.post(f"/api/sessions/{sid}/messages", json={"text": "x", "native": {"id": "gone:skill:x"}},
                  headers=H).status_code == 404
    assert len(server.adapter.specs) == n


def test_unverified_items_run_and_stay_labelled(home):
    sid = ts.create(mode="direct", coordinator="agy")
    ts.wait(sid)
    r = c.post(f"/api/sessions/{sid}/messages", json={"text": "/triage BUG-1", "native": {"id": "agy:skill:atl:triage",
               "args": "BUG-1"}}, headers=H)
    assert r.status_code == 200 and r.json()["native"]["status"] == "ready"   # agy plugin skills: verified 12-Nov
    ts.wait(sid)
    assert _spec_for(sid)[-1]["objective"] == "/triage BUG-1"


def test_new_conversation_from_the_new_task_box_runs_the_native_call_first(home):
    r = c.post("/api/sessions", json={"request": "/skill:studio-ping hello", "settings": {"confirm_calls": 99},
               "native": {"id": "kimi:skill:studio-ping", "args": "hello"}}, headers=H)
    assert r.status_code == 200, r.text
    sid = r.json()["id"]
    s = ts.wait(sid)
    assert s["routing"]["pattern"] == "direct" and s["coordinator"] == "kimi"
    sp = [x for x in server.adapter.specs if x["task_id"].startswith(sid[-6:])]
    assert len(sp) == 1 and sp[0]["native"] and sp[0]["objective"] == "/skill:studio-ping hello"
    assert s["settings"]["native_start"]["id"] == "kimi:skill:studio-ping"
    assert s["status"] == "completed_unverified"
    r = c.post("/api/sessions", json={"request": "x", "native": {"id": "claude:skill:off-plug:dormant"}}, headers=H)
    assert r.status_code == 409


def test_live_adapter_passes_native_flag():
    src = (ROOT / "studio" / "adapters.py").read_text(encoding="utf-8")
    assert 'cmd.append("--native")' in src and "native: bool = False" in src


def test_screen_has_the_slash_trigger_and_the_native_send_path():
    js = (ROOT / "web" / "v3.js").read_text(encoding="utf-8")
    assert "function slashToken(el)" in js and "function updateSlashPop()" in js and "function pickSlash(" in js
    assert re.search(r"native:\s*nativeFor\(", js)                   # sending passes native {id, args}
    assert "/api/capabilities" in js and "/api/capabilities/favorite" in js
    assert chr(0x2014) not in js[js.index("function slashToken(el)"):]   # no em dash in the new code
    css = (ROOT / "web" / "v3.css").read_text(encoding="utf-8")
    assert ".slash-pop" in css


def test_a_sensitive_conversation_refuses_up_front_what_would_fail_later(home, monkeypatch):
    """12-Nov: agy, Hermes, Kimi and DeepSeek always keep their own history; in a sensitive conversation without a
    history authorization the call would be refused after the message was recorded. Now the 409 comes first."""
    from studio import config
    monkeypatch.setattr(config, "native_auth", lambda settings, agent="agy": "")
    n = len(server.adapter.specs)
    r = c.post("/api/sessions", json={"request": "/skill:studio-ping hi", "sensitive": True, "sensitive_authorization": "ok",
               "native": {"id": "kimi:skill:studio-ping", "args": "hi"}}, headers=H)
    assert r.status_code == 409 and "history" in r.text
    assert len(server.adapter.specs) == n
