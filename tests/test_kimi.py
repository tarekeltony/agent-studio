"""Kimi as a FULL member of Agent Studio (Tarek, 10-Nov-2026: "add KIMI as the six member ... do the same thing what you
did with Hermes"; confidential data: "Same as Hermes, no exceptions"). Same terms as Claude, Codex, agy and Hermes.
Run: cd tests && python -m pytest -q -p no:cacheprovider test_kimi.py"""
from test_studio import H, c, server, wait  # noqa: F401
from studio import config, models, native, plan, router, voice

assert "AgentStudio" not in str(config.DATA), "tests must run on a temp data folder"


def test_kimi_is_a_core_member_of_every_conversation():
    assert "kimi" in config.AGENTS and "kimi" not in config.OPTIONAL_AGENTS and config.AGENT_LABEL["kimi"] == "Kimi"
    assert "kimi" in router.decide("hello there")["members"]
    assert router.mentions("@Kimi اقرا الملف ده") == ["kimi"] and router.mentions("@كيمي و @Hermes") == ["kimi", "hermes"]
    assert "kimi" in plan.ALIASES
    # a conversation stored before Kimi (and Hermes) joined gets them too
    assert {"hermes", "kimi"} <= set(router.members({"members": ["claude", "codex", "agy"]}))


def test_full_access_like_the_others():
    assert config.FULL_MODES["kimi"] == "full" and config.DEFAULT_SETTINGS["modes"]["kimi"] == "full"
    sid = c.post("/api/sessions", json={"request": "Summarise the public notes", "mode": "direct",
                                        "coordinator": "kimi"}, headers=H).json()["id"]
    wait(sid)
    tasks = c.get(f"/api/sessions/{sid}", headers=H).json()["tasks"]
    assert tasks and {t["agent"] for t in tasks} == {"kimi"} and {t["perm_mode"] for t in tasks} == {"full"}


def test_its_own_role_and_capability():
    assert router.DEFAULT_ROLES["researcher"] == "kimi" and config.DEFAULT_SETTINGS["roles"]["researcher"] == "kimi"
    assert router.capability("read this whole document, a long report of 200 pages, and cite the sources")[0] == "kimi"
    assert router.capability("اقرا الملف كله واعملي بحث معمق")[0] == "kimi"


def test_sensitive_conversations_keep_kimi_like_hermes():
    auth = config.native_auth({}, "kimi")
    assert auth == config.AGY_HISTORY_STANDING_AUTH
    assert "kimi" in router.members({"members": list(config.AGENTS)}, sensitive=True, native_auth=auth)
    assert "kimi" not in router.members({"members": list(config.AGENTS)}, sensitive=True, native_auth="")


def test_the_team_knows_kimi():
    from studio import orchestrator as O
    assert "very long documents" in O.SessionRunner.ROSTER["kimi"]
    fake = type("R", (), {"members_now": lambda self: list(config.AGENTS), "ROSTER": O.SessionRunner.ROSTER})()
    note = O.SessionRunner.GROUP_NOTE.fget(fake)
    assert "Kimi (Moonshot AI)" in note and '"kimi"' in note
    assert O.AGENT_NAME["kimi"].search("next, Kimi please") and O.AGENT_NAME["kimi"].search("كيمي يكمل")
    assert O.SessionRunner.SUBSTITUTES["kimi"] == ["claude", "codex"]
    src = (config.ROOT / "studio" / "orchestrator.py").read_text(encoding="utf-8")
    assert "kimi: very long documents" in src                       # team plans can give it a workstream


def test_per_agent_settings_exist_for_kimi():
    for key in ("modes", "allow_mcp", "agent_models", "voices", "voice_gemini_names", "voice_fast_models", "chat_fast_models"):
        assert "kimi" in config.DEFAULT_SETTINGS[key], key
    assert voice.CANDIDATES["kimi"] and voice.SAMPLE["kimi"]
    assert config.DEFAULT_SETTINGS["voices"]["kimi"] in {x["id"] for x in voice.CANDIDATES["kimi"]}
    assert "kimi" in models.catalog() and native.WHERE["kimi"] and native.CONTINUATION["kimi"]


def test_status_endpoint_never_returns_the_key():
    st = c.get("/api/kimi", headers=H).json()
    assert set(st) == {"installed", "key", "ready"} and all(isinstance(v, bool) for v in st.values())


def test_health_lists_kimi():
    from studio import health
    assert health.snapshot(force=True)["kimi"]["label"] == "Kimi"
