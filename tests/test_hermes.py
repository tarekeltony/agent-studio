"""Hermes as an optional agent (10-Nov-2026): off until turned on, never in a sensitive or memory-only conversation
(it keeps what it learns in its own long-term memory), never a default member, never brought in by another agent.
Run: cd tests && python -m pytest -q -p no:cacheprovider test_hermes.py"""
from test_studio import H, c, server, wait  # noqa: F401
from studio import config, native, plan, router

assert "AgentStudio" not in str(config.DATA), "tests must run on a temp data folder"


def ready(monkeypatch, on=True, installed=True):
    monkeypatch.setattr(config, "hermes_status",
                        lambda: {"installed": installed, "enabled": on, "ready": on and installed})


def test_mentions_and_names_reach_hermes_but_it_is_not_a_default_member():
    assert router.mentions("@Hermes لخص ده") == ["hermes"]
    assert router.mentions("@هيرمس و @codex") == ["hermes", "codex"]
    assert router.mentions("@هرمس") == ["hermes"]
    assert "hermes" not in config.AGENTS and "hermes" in config.ALL_AGENTS and "hermes" in config.OPTIONAL_AGENTS
    assert config.AGENT_LABEL["hermes"] == "Hermes"
    assert "hermes" not in router.decide("hello there")["members"]
    assert "hermes" in plan.ALIASES


def test_turned_off_or_missing_it_is_refused_with_a_reason(monkeypatch):
    ready(monkeypatch, on=False)
    r = c.post("/api/sessions", json={"request": "x", "mode": "direct", "coordinator": "hermes"}, headers=H)
    assert r.status_code == 409 and r.json()["detail"] == "hermes_off"
    ready(monkeypatch, on=True, installed=False)
    r = c.post("/api/sessions", json={"request": "@Hermes x"}, headers=H)
    assert r.status_code == 409 and r.json()["detail"] == "hermes_missing"


def test_never_in_a_sensitive_or_memory_only_conversation(monkeypatch):
    ready(monkeypatch)
    r = c.post("/api/sessions", json={"request": "x", "mode": "direct", "coordinator": "hermes", "sensitive": True}, headers=H)
    assert r.status_code == 409 and r.json()["detail"] == "hermes_private"
    r = c.post("/api/sessions", json={"request": "x", "mode": "direct", "coordinator": "hermes", "retention": "ephemeral"},
               headers=H)
    assert r.status_code == 409 and r.json()["detail"] == "hermes_private"
    sid = c.post("/api/sessions", json={"request": "x", "mode": "direct", "coordinator": "claude", "sensitive": True},
                 headers=H).json()["id"]
    wait(sid)
    r = c.post(f"/api/sessions/{sid}/messages", json={"text": "@Hermes what do you think", "target": "all"}, headers=H)
    assert r.status_code == 409 and r.json()["detail"] == "hermes_private"
    r = c.post(f"/api/sessions/{sid}/messages", json={"text": "your view?", "target": "hermes"}, headers=H)
    assert r.status_code == 409 and r.json()["detail"] == "hermes_private"
    assert "hermes" not in router.members({"members": ["claude", "codex", "agy", "hermes"]}, sensitive=True)


def test_one_refusal_per_optional_agent_even_when_both_are_named(monkeypatch):
    ready(monkeypatch)
    monkeypatch.setattr(config, "deepseek_status", lambda: {"installed": True, "key": True, "enabled": False, "ready": False})
    r = c.post("/api/sessions", json={"request": "@Hermes and @DeepSeek compare"}, headers=H)
    assert r.status_code == 409 and r.json()["detail"] == "deepseek_off"


def test_when_ready_it_runs_in_its_own_folder(monkeypatch):
    ready(monkeypatch)
    sid = c.post("/api/sessions", json={"request": "Summarise the public notes", "mode": "direct",
                                        "coordinator": "hermes"}, headers=H).json()["id"]
    wait(sid)
    tasks = c.get(f"/api/sessions/{sid}", headers=H).json()["tasks"]
    assert tasks and {t["agent"] for t in tasks} == {"hermes"} and {t["perm_mode"] for t in tasks} == {"work"}


def test_switch_is_saved_and_status_endpoint_is_plain(monkeypatch):
    st = c.get("/api/hermes", headers=H).json()
    assert set(st) == {"installed", "enabled", "ready"} and all(isinstance(v, bool) for v in st.values())
    from studio import server as S
    assert S.clean_settings({"hermes_enabled": 1})["hermes_enabled"] is True
    assert config.DEFAULT_SETTINGS["hermes_enabled"] is False


def test_unavailable_note_and_native_text_exist_for_every_refusal_code():
    for code in ("hermes_private", "hermes_off", "hermes_missing", "deepseek_private", "deepseek_off", "deepseek_nokey",
                 "deepseek_missing"):
        assert config.OPTIONAL_NOTE[code]
    assert native.WHERE["hermes"] and native.CONTINUATION["hermes"]
    # Hermes ids are 64 hex characters, not UUIDs: no terminal command is ever built from one
    assert native.commands("hermes", "a" * 64) == {} and native.locate("hermes", "a" * 64) is None


def test_other_agents_cannot_bring_hermes_in_and_its_name_is_known():
    from studio import orchestrator as O
    assert O.AGENT_NAME["hermes"].search("next, Hermes please") and O.AGENT_NAME["hermes"].search("هيرمس يكمل")
    assert O.SessionRunner.SUBSTITUTES["hermes"] == ["claude", "codex"]
    assert all("hermes" not in v for k, v in O.SessionRunner.SUBSTITUTES.items() if k != "hermes")
