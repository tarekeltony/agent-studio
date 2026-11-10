"""DeepSeek as an optional agent (10-Nov-2026): off until turned on; while on it has the same permissions as the
others (Tarek: "اعطي ديبسيك نفس الصلاحيات"): full access, sensitive and memory-only conversations included.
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


def test_sensitive_and_memory_only_conversations_take_deepseek_like_the_others(monkeypatch):
    ready(monkeypatch)
    r = c.post("/api/sessions", json={"request": "x", "mode": "direct", "coordinator": "deepseek", "sensitive": True}, headers=H)
    assert r.status_code == 200, r.text
    r = c.post("/api/sessions", json={"request": "x", "mode": "direct", "coordinator": "deepseek", "retention": "ephemeral"},
               headers=H)
    assert r.status_code == 200, r.text
    sid = c.post("/api/sessions", json={"request": "x", "mode": "direct", "coordinator": "claude", "sensitive": True},
                 headers=H).json()["id"]
    wait(sid)
    r = c.post(f"/api/sessions/{sid}/messages", json={"text": "@DeepSeek what do you think", "target": "all"}, headers=H)
    assert r.status_code == 200, r.text
    auth = config.native_auth({}, "deepseek")
    assert auth and "deepseek" in router.members({"members": ["claude", "codex", "agy", "deepseek"]}, sensitive=True,
                                                   native_auth=auth)
    assert "deepseek" not in router.members({"members": ["claude", "codex", "agy", "deepseek"]}, sensitive=True)


def test_when_ready_it_has_full_access_like_the_others(monkeypatch):
    ready(monkeypatch)
    sid = c.post("/api/sessions", json={"request": "Summarise the public notes", "mode": "direct",
                                        "coordinator": "deepseek"}, headers=H).json()["id"]
    wait(sid)
    tasks = c.get(f"/api/sessions/{sid}", headers=H).json()["tasks"]
    assert tasks and {t["agent"] for t in tasks} == {"deepseek"} and {t["perm_mode"] for t in tasks} == {"full"}


def test_the_status_endpoint_never_returns_the_key():
    st = c.get("/api/deepseek", headers=H).json()
    assert set(st) == {"installed", "key", "enabled", "ready"} and all(isinstance(v, bool) for v in st.values())


def test_when_on_deepseek_joins_every_conversation_private_ones_included(monkeypatch):
    """Tarek 10-Nov: DeepSeek works with the others and gives its view, with the same permissions."""
    ready(monkeypatch)
    r = router.decide("ايه رأيكم في الفكرة دي")
    assert "deepseek" in r["members"]
    assert "deepseek" in router.decide("ايه رأيكم", private=True)["members"]
    old = {"members": ["claude", "codex", "agy"]}
    assert "deepseek" in router.members(old)
    assert "deepseek" in router.members(old, sensitive=True, native_auth="standing") and "deepseek" in router.members(old, ephemeral=True)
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


def test_a_question_to_an_agent_by_name_hands_it_the_turn_even_without_next():
    """Tarek 10-Nov: DeepSeek asked Codex a question but left "next" empty, so nobody answered and the chat stopped."""
    from studio.orchestrator import asked_agent
    m = ["claude", "codex", "agy", "deepseek"]
    t = ("شكرا يا جماعة على الترحيب. سؤال لـ Codex: لما بتطلع نتيجة حسابية حساسة، إيه اللي بتعمله قبل ما تسلمها؟ "
         "وطارق، ابعتلي أطول ملف عندك.")
    assert asked_agent(t, m, "deepseek") == "codex"
    assert asked_agent("Claude, what do you think?", m, "codex") == "claude"
    assert asked_agent("يا Claude ويا Codex، رأيكم ايه؟", m, "agy") == "claude"
    assert asked_agent("أهلا يا Claude ويا Codex، نورتوا.", m, "agy") is None      # a greeting is not a question
    assert asked_agent("Codex, what do you think?", m, "codex") is None             # never itself


def test_every_brief_starts_with_the_agents_own_name(monkeypatch):
    """Tarek 10-Nov: Codex answered as DeepSeek after Tarek greeted DeepSeek; each agent is now told who it is."""
    ready(monkeypatch)
    sid = c.post("/api/sessions", json={"request": "hello everyone", "mode": "group"}, headers=H).json()["id"]
    wait(sid)
    texts = {t["agent"]: (server.store.task_io(sid, t["id"]) or {}).get("brief") for t in
             c.get(f"/api/sessions/{sid}", headers=H).json()["tasks"]}
    for agent, brief in texts.items():
        obj = str((brief or {}).get("objective") or "")
        assert obj.startswith(f"You are {config.AGENT_LABEL[agent]}. Speak only as {config.AGENT_LABEL[agent]}"), (agent, obj[:80])


def test_room_to_talk_setting_and_a_call_ceiling_per_message():
    """Tarek 10-Nov "نفذ": 2 / 8 / 20 turns among the agents; the call ceiling counts from his latest message."""
    assert config.DEFAULT_SETTINGS["group_handoff_turns"] == 8
    assert c.put("/api/settings", json={"group_handoff_turns": 50}, headers=H).json()["group_handoff_turns"] == 20
    assert c.put("/api/settings", json={"group_handoff_turns": 8}, headers=H).json()["group_handoff_turns"] == 8
    sid = c.post("/api/sessions", json={"request": "hello everyone", "mode": "group"}, headers=H).json()["id"]
    wait(sid)
    r = server.mgr.runner(sid)
    r.call_count, r.msg_base = 57, 50
    assert r.calls_used() == 7
