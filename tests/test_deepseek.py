"""DeepSeek as an optional fourth agent (10-Nov-2026): off until turned on, never in a sensitive or memory-only
conversation, never with full access, never a default member.
Run: cd tests && python -m pytest -q -p no:cacheprovider test_deepseek.py"""
from test_studio import H, c, server, wait  # noqa: F401
from studio import config, router

assert "AgentStudio" not in str(config.DATA), "tests must run on a temp data folder"


def ready(monkeypatch, on=True):
    monkeypatch.setattr(config, "deepseek_status", lambda: {"installed": True, "key": True, "enabled": on, "ready": on})


def test_mentions_and_names_reach_deepseek_but_it_is_not_a_default_member():
    assert router.mentions("@DeepSeek راجع ده") == ["deepseek"]
    assert router.mentions("@ديب سيك و @codex") == ["deepseek", "codex"]
    assert "deepseek" not in config.AGENTS and "deepseek" in config.ALL_AGENTS
    route = router.decide("hello there")
    assert "deepseek" not in route["members"]


def test_turned_off_or_without_key_it_is_refused_with_a_reason(monkeypatch):
    ready(monkeypatch, False)
    r = c.post("/api/sessions", json={"request": "x", "mode": "direct", "coordinator": "deepseek"}, headers=H)
    assert r.status_code == 409 and r.json()["detail"] == "deepseek_off"
    monkeypatch.setattr(config, "deepseek_status", lambda: {"installed": True, "key": False, "enabled": True, "ready": False})
    r = c.post("/api/sessions", json={"request": "@DeepSeek x"}, headers=H)
    assert r.status_code == 409 and r.json()["detail"] == "deepseek_nokey"


def test_never_in_a_sensitive_or_memory_only_conversation(monkeypatch):
    ready(monkeypatch)
    r = c.post("/api/sessions", json={"request": "x", "mode": "direct", "coordinator": "deepseek", "sensitive": True}, headers=H)
    assert r.status_code == 409 and r.json()["detail"] == "deepseek_private"
    r = c.post("/api/sessions", json={"request": "x", "mode": "direct", "coordinator": "deepseek", "retention": "ephemeral"},
               headers=H)
    assert r.status_code == 409 and r.json()["detail"] == "deepseek_private"
    sid = c.post("/api/sessions", json={"request": "x", "mode": "direct", "coordinator": "claude", "sensitive": True},
                 headers=H).json()["id"]
    wait(sid)
    r = c.post(f"/api/sessions/{sid}/messages", json={"text": "@DeepSeek what do you think", "target": "all"}, headers=H)
    assert r.status_code == 409 and r.json()["detail"] == "deepseek_private"
    assert "deepseek" not in router.members({"members": ["claude", "codex", "agy", "deepseek"]}, sensitive=True)


def test_when_ready_it_runs_in_its_own_folder_never_full_access(monkeypatch):
    ready(monkeypatch)
    sid = c.post("/api/sessions", json={"request": "Summarise the public notes", "mode": "direct",
                                        "coordinator": "deepseek"}, headers=H).json()["id"]
    wait(sid)
    tasks = c.get(f"/api/sessions/{sid}", headers=H).json()["tasks"]
    assert tasks and {t["agent"] for t in tasks} == {"deepseek"} and {t["perm_mode"] for t in tasks} == {"work"}


def test_the_status_endpoint_never_returns_the_key():
    st = c.get("/api/deepseek", headers=H).json()
    assert set(st) == {"installed", "key", "enabled", "ready"} and all(isinstance(v, bool) for v in st.values())


def test_when_on_deepseek_joins_everyone_conversations_but_never_private_ones(monkeypatch):
    """Tarek 10-Nov: DeepSeek works with the others and gives its view; sensitive and memory-only stay closed."""
    ready(monkeypatch)
    r = router.decide("ايه رأيكم في الفكرة دي")
    assert "deepseek" in r["members"]
    assert "deepseek" not in router.decide("ايه رأيكم", private=True)["members"]
    old = {"members": ["claude", "codex", "agy"]}
    assert "deepseek" in router.members(old)
    assert "deepseek" not in router.members(old, sensitive=True) and "deepseek" not in router.members(old, ephemeral=True)
    ready(monkeypatch, False)
    assert "deepseek" not in router.members({"members": ["claude", "codex", "agy", "deepseek"]})


def test_the_agents_know_who_is_who_and_consults_follow_membership(monkeypatch):
    from studio import orchestrator as O
    assert O.AGENT_NAME["deepseek"].search("next, DeepSeek please") and O.AGENT_NAME["deepseek"].search("ديب سيك يكمل")
    assert "DeepSeek V4" in O.SessionRunner.ROSTER["deepseek"]
    src = (config.ROOT / "studio" / "orchestrator.py").read_text(encoding="utf-8")
    assert "if target not in self.members_now() or target == res.agent" in src
    ready(monkeypatch)
    sid = c.post("/api/sessions", json={"request": "hello everyone", "mode": "group"}, headers=H).json()["id"]
    wait(sid)
    s = c.get(f"/api/sessions/{sid}", headers=H).json()
    assert "deepseek" in s["routing"]["members"]
    note = server.mgr.runner(sid).GROUP_NOTE
    assert "DeepSeek (DeepSeek V4" in note and '"deepseek"' in note and "Claude (Anthropic)" in note


def test_deepseek_models_are_offered_and_saved_in_settings():
    from studio import models
    cat = models.catalog()
    assert "deepseek" in cat and set(cat["deepseek"]["efforts"]) <= {"low", "medium", "high", "xhigh", "max"}
    st = c.put("/api/settings", json={"agent_models": {"deepseek": {"model": "deepseek-v4-pro", "effort": "max"}}},
               headers=H).json()
    assert st["agent_models"]["deepseek"] == {"model": "deepseek-v4-pro", "effort": "max"}
    c.put("/api/settings", json={"agent_models": {"deepseek": {"model": "", "effort": ""}}}, headers=H)
