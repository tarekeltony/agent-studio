"""Hermes as a FULL member of Agent Studio (Tarek, 10-Nov-2026: "عايزه عضو كامل مش اختياري ويتعرف على باقي الاعضاء
عادي وافتح له كل الصلاحيات زيهم ومتقفلش عليه حاجة"). Same terms as Claude, Codex and agy.
Run: cd tests && python -m pytest -q -p no:cacheprovider test_hermes.py"""
from test_studio import H, c, server, wait  # noqa: F401
from studio import config, models, native, plan, router, voice

assert "AgentStudio" not in str(config.DATA), "tests must run on a temp data folder"


def test_hermes_is_a_core_member_of_every_conversation():
    assert "hermes" in config.AGENTS and "hermes" not in config.OPTIONAL_AGENTS
    assert config.AGENT_LABEL["hermes"] == "Hermes"
    route = router.decide("hello there")
    assert "hermes" in route["members"]
    assert any("Hermes" in r for r in route["reasons"])
    assert router.mentions("@Hermes لخص ده") == ["hermes"] and router.mentions("@هيرمس و @codex") == ["hermes", "codex"]
    assert "hermes" in plan.ALIASES


def test_full_access_like_the_others():
    assert config.FULL_MODES["hermes"] == "full" and config.DEFAULT_SETTINGS["modes"]["hermes"] == "full"
    sid = c.post("/api/sessions", json={"request": "Summarise the public notes", "mode": "direct",
                                        "coordinator": "hermes"}, headers=H).json()["id"]
    wait(sid)
    tasks = c.get(f"/api/sessions/{sid}", headers=H).json()["tasks"]
    assert tasks and {t["agent"] for t in tasks} == {"hermes"} and {t["perm_mode"] for t in tasks} == {"full"}


def test_its_own_role_and_capability():
    assert router.DEFAULT_ROLES["assistant"] == "hermes" and config.DEFAULT_SETTINGS["roles"]["assistant"] == "hermes"
    assert router.capability("فكرني كل يوم الصبح بالمتابعة دي على تليجرام")[0] == "hermes"
    assert router.capability("what did we decide last time? remind me")[0] == "hermes"


def test_sensitive_conversations_keep_hermes_with_the_standing_authorization_like_agy():
    auth = config.native_auth({}, "hermes")
    assert auth == config.AGY_HISTORY_STANDING_AUTH
    assert "hermes" in router.members({"members": list(config.AGENTS)}, sensitive=True, native_auth=auth)
    assert "hermes" not in router.members({"members": list(config.AGENTS)}, sensitive=True, native_auth="")
    sid = c.post("/api/sessions", json={"request": "x", "mode": "direct", "coordinator": "claude", "sensitive": True},
                 headers=H).json()["id"]
    wait(sid)
    r = c.post(f"/api/sessions/{sid}/messages", json={"text": "@Hermes what do you think", "target": "all"}, headers=H)
    assert r.status_code == 200


def test_the_team_knows_hermes():
    from studio import orchestrator as O
    assert "personal assistant" in O.SessionRunner.ROSTER["hermes"]     # the group note's "who is who" names it
    sid = c.post("/api/sessions", json={"request": "hello there"}, headers=H).json()["id"]
    wait(sid)
    fake = type("R", (), {"members_now": lambda self: list(config.AGENTS), "ROSTER": O.SessionRunner.ROSTER})()
    note = O.SessionRunner.GROUP_NOTE.fget(fake)
    assert "Hermes (Tarek's personal assistant" in note and '"hermes"' in note   # described, and can be named next
    src = (config.ROOT / "studio" / "orchestrator.py").read_text(encoding="utf-8")
    assert "; hermes: " in src                                    # team plans can give it a workstream
    assert O.AGENT_NAME["hermes"].search("next, Hermes please") and O.AGENT_NAME["hermes"].search("هيرمس يكمل")
    assert O.COLLAB_WORDS.search("اعملوها الأربعة")


def test_per_agent_settings_exist_for_hermes():
    for key in ("modes", "allow_mcp", "agent_models", "voices", "voice_gemini_names", "voice_fast_models", "chat_fast_models"):
        assert "hermes" in config.DEFAULT_SETTINGS[key], key
    assert voice.CANDIDATES["hermes"] and voice.SAMPLE["hermes"]
    assert config.DEFAULT_SETTINGS["voices"]["hermes"] in {x["id"] for x in voice.CANDIDATES["hermes"]}
    assert "hermes" in models.catalog()
    assert native.WHERE["hermes"] and native.CONTINUATION["hermes"]
    # Hermes ids are 64 hex characters, not UUIDs: no terminal command is ever built from one
    assert native.commands("hermes", "a" * 64) == {} and native.locate("hermes", "a" * 64) is None


def test_health_and_outside_handle_hermes():
    from studio import health, outside
    snap = health.snapshot(force=True)
    assert snap["hermes"]["label"] == "Hermes"
    assert outside.items(agent="hermes") is not None


def test_status_endpoint_is_plain():
    st = c.get("/api/hermes", headers=H).json()
    assert set(st) == {"installed", "enabled", "ready"} and all(isinstance(v, bool) for v in st.values())


def test_settings_offer_hermes_models_from_its_own_catalog(tmp_path, monkeypatch):
    """10-Nov: Settings and per-conversation pickers list the models of Hermes' configured provider; its own default
    model and effort come from its config.yaml."""
    home = tmp_path / "hermes"
    (home / "bin").mkdir(parents=True)
    (home / "config.yaml").write_text("model:\n  default: gpt-x-sol\n  provider: openai-codex\nagent:\n  max_turns: 90\n"
                                      "  reasoning_effort: high\n", encoding="utf-8")
    (home / "provider_models_cache.json").write_text(
        '{"openai-codex": {"models": ["gpt-x-sol", "gpt-x-luna", "bad id!"]}, "anthropic": {"models": ["other"]}}',
        encoding="utf-8")
    monkeypatch.setattr(config, "HERMES_BIN", home / "bin" / "hermes.exe")
    e = models._hermes_entry()
    assert e["own_model"] == "gpt-x-sol" and e["own_effort"] == "high" and e["provider"] == "openai-codex"
    assert [m["id"] for m in e["models"]] == ["gpt-x-sol", "gpt-x-luna"]      # only its provider, only valid ids


def test_a_chosen_model_and_effort_reach_the_hermes_call():
    from studio import server as S
    st = S.clean_settings({"agent_models": {"hermes": {"model": "gpt-6-luna", "effort": "low"}}})
    assert st["agent_models"]["hermes"] == {"model": "gpt-6-luna", "effort": "low"}
