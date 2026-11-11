"""v2 behaviour (01-Nov-2026), TEST FIXTURES only (no real agents):
plan-driven discussion, honest open issues, native agent history, per-recipient delivery, lifecycle endpoints.
Run: python -m pytest tests -q"""
import json
import time

import pytest

from test_studio import H, c, calls_for, create, events, server, wait  # noqa: F401  (same app, same fixtures)

from studio import native, plan, router  # noqa: E402

PLAN_REQ = ("A 30-second video idea.\nRound 1, independent views:\n- Claude: propose an idea and a short story.\n"
            "- agy: propose an independent visual direction.\n- Codex: set clarity and feasibility criteria.\n"
            "Round 2: discuss and critique each other.\nStop after two rounds.")


def specs_for(sid):
    return [x for x in server.adapter.specs if x["task_id"].startswith(sid[-6:])]


def wait_any(sid, timeout=25):
    return wait(sid, until={"verified", "completed_unverified", "partial", "blocked", "failed", "cancelled",
                            "interrupted", "checked_with_gaps"}, timeout=timeout)


def wait_idle(sid, timeout=25):
    """Follow-ups run while the session status may already be terminal: wait until nothing is running."""
    t0 = time.time()
    while time.time() - t0 < timeout:
        s = c.get(f"/api/sessions/{sid}", headers=H).json()
        if not s["live"]["busy"] and not s["live"]["queued_messages"]:
            return s
        time.sleep(0.2)
    raise AssertionError("session did not become idle")


# ---------------------------------------------------------------- the user's plan is honoured
def test_discussion_follows_the_users_plan():
    sid = create(request=PLAN_REQ)
    s = wait_any(sid)
    assert s["routing"]["pattern"] == "discussion" and s["routing"]["rounds"] == 2
    assert any(e["type"] == "plan.understood" for e in events(sid))
    tasks = s["tasks"]
    r1 = [t for t in tasks if t["step_key"].startswith("d1-")]
    r2 = [t for t in tasks if t["step_key"].startswith("d2-")]
    assert {t["agent"] for t in r1} == {"claude", "codex", "agy"} and len(r2) == 3
    assert not [t for t in tasks if t["step_key"].startswith("d3-")], "a third round ran although the plan said two"
    assert len(tasks) == 8                                      # 3 + 3 + final answer + check
    briefs = {tid: b["objective"] for _, tid, b in calls_for(sid)}
    r1_briefs = {t["agent"]: briefs[t["id"]] for t in r1}
    assert "short story" in r1_briefs["claude"] and "visual direction" in r1_briefs["agy"] and "criteria" in r1_briefs["codex"]
    tokens = {t["agent"]: f"FIXTURE-ANSWER-{t['agent'].upper()}-{t['id'][-4:]}" for t in r1}
    for t in r1:                                                # blind: no other agent's round-1 answer
        assert not any(tok in briefs[t["id"]] for a, tok in tokens.items() if a != t["agent"])
    for t in r2:                                                # round 2 sees every round-1 contribution
        assert all(tok in briefs[t["id"]] for tok in tokens.values())
    assert s["status"] == "verified"


def test_verifier_gets_process_facts_and_no_contract_blocks():
    """Live run 01-Nov: the checker failed a word limit because it counted the protocol's peer-result blocks, and could
    not check independence because nothing recorded how round 1 was run."""
    sid = create(request=PLAN_REQ)
    s = wait_any(sid)
    ver = next(t for t in s["tasks"] if t["step_key"].startswith("verify-"))
    brief = json.dumps(next(b for _, tid, b in calls_for(sid) if tid == ver["id"]), ensure_ascii=False)
    assert "Process facts recorded by Agent Studio" in brief and "dispatched in parallel" in brief
    assert "Consulting another agent was disabled during round 1" in brief
    assert "```peer-result" not in brief


def test_no_consults_during_the_independent_round():
    sid = create(request=PLAN_REQ + "\n[fixture:consult]")
    wait_any(sid)
    assert not any(e["type"] == "consult.routed" for e in events(sid))


def test_open_issues_come_from_the_decision_not_raw_objections():
    sid = create(mode="discussion", coordinator="codex", request="[fixture:object] Debate the capacity figure",
                 settings={"max_rounds": 2, "confirm_calls": 99})
    s = wait_any(sid)
    assert s["outcome"]["objections_raised"], "objections are kept as a record"
    assert not any("fixture objection" in u for u in s["outcome"]["unresolved"])


def test_failed_participant_is_unknown_not_agreement():
    sid = create(request=PLAN_REQ + "\n[fixture:fail-agy]")
    s = wait_any(sid)
    ev = events(sid)
    assert not any(e["type"] == "discussion.converged" for e in ev)
    assert any("agy" in u and "failed" in u for u in s["outcome"]["unresolved"])


def test_partly_checked_is_not_verified():
    sid = create(mode="review", coordinator="claude", request="Count the units [fixture:unchecked]")
    s = wait_any(sid)
    assert s["status"] == "checked_with_gaps"
    assert s["outcome"]["verification"]["unchecked"]


# ---------------------------------------------------------------- native agent history
def test_one_native_conversation_per_agent_and_a_separate_verifier():
    sid = create(request=PLAN_REQ)
    s = wait_any(sid)
    sp = {x["task_id"]: x for x in specs_for(sid)}
    for agent in ("claude", "codex", "agy"):
        r1 = next(t for t in s["tasks"] if t["step_key"] == f"d1-{agent}")
        r2 = next(t for t in s["tasks"] if t["step_key"] == f"d2-{agent}")
        assert not sp[r1["id"]]["resume"]
        assert sp[r2["id"]]["resume"] == r1["runtime_session"], f"{agent} round 2 did not continue its own conversation"
        assert sp[r1["id"]]["title"].startswith("Agent Studio · ")
        assert sp[r1["id"]]["workspace"].replace("\\", "/").endswith(f"native/{sid}/{agent}")
    ver = next(t for t in s["tasks"] if t["step_key"].startswith("verify-"))
    assert not sp[ver["id"]]["resume"], "the verifier must not continue a conversation that saw the discussion"
    others = {t["runtime_session"] for t in s["tasks"] if t["agent"] == ver["agent"] and t["id"] != ver["id"]}
    assert ver["runtime_session"] not in others
    nat = c.get(f"/api/sessions/{sid}/native", headers=H).json()
    assert set(nat["agents"]) == {"claude", "codex", "agy"}
    assert all(x["saved_natively"] for v in nat["agents"].values() for x in v)
    assert nat["agents"]["codex"][0]["commands"]["list"] == "codex resume --all --include-non-interactive"


def test_user_continuing_a_native_conversation_starts_a_linked_new_one():
    from fake_adapters import FAKE_TRANSCRIPTS
    sid = create(mode="direct", coordinator="claude", request="Write one line.")
    s = wait_any(sid)
    nid = s["tasks"][0]["runtime_session"]
    FAKE_TRANSCRIPTS[nid]["bytes"] += 999                       # the user typed in that conversation elsewhere
    FAKE_TRANSCRIPTS[nid]["mtime"] += 5
    c.post(f"/api/sessions/{sid}/messages", json={"text": "Shorter please.", "target": "claude", "kind": "message"}, headers=H)
    time.sleep(0.5)
    wait_any(sid)
    sp = specs_for(sid)
    assert sp[-1]["resume"] == "" and sp[-1]["new_id"] != nid
    assert any(e["type"] == "native.user_continued" for e in events(sid))


def test_follow_up_continues_the_same_native_conversation():
    sid = create(mode="direct", coordinator="claude", request="Write one line.")
    s = wait_any(sid)
    nid = s["tasks"][0]["runtime_session"]
    c.post(f"/api/sessions/{sid}/messages", json={"text": "Shorter please.", "target": "claude", "kind": "message"}, headers=H)
    time.sleep(0.5)
    wait_any(sid)
    assert specs_for(sid)[-1]["resume"] == nid


def test_sensitive_session_keeps_no_native_history():
    sid = create(mode="direct", coordinator="claude", request="Summarise this note.", sensitive=True)
    wait_any(sid)
    assert all(x["no_native"] for x in specs_for(sid))
    nat = c.get(f"/api/sessions/{sid}/native", headers=H).json()
    assert nat["native_history"].startswith("off") and not nat["agents"]


def test_open_native_endpoint_is_narrow(monkeypatch):
    opened = []
    monkeypatch.setattr(native, "open_in_terminal", lambda a, n, v="open": opened.append((a, n, v)) or ["claude.exe", "--resume", n])
    sid = create(mode="direct", coordinator="claude", request="Write one line.")
    s = wait_any(sid)
    nid = s["tasks"][0]["runtime_session"]
    url = f"/api/sessions/{sid}/native/open"
    assert c.post(url, json={"agent": "claude", "native_id": "x; del *"}, headers=H).status_code == 400
    assert c.post(url, json={"agent": "claude", "native_id": "00000000-0000-0000-0000-000000000000"}, headers=H).status_code == 404
    assert c.post(url, json={"agent": "codex", "native_id": nid}, headers=H).status_code == 404     # wrong agent
    assert c.post(url, json={"agent": "claude", "native_id": nid}, headers={**H, "origin": "http://evil.example"}).status_code == 403
    assert c.post(url, json={"agent": "claude", "native_id": nid}).status_code == 401
    r = c.post(url, json={"agent": "claude", "native_id": nid}, headers=H)
    assert r.status_code == 200 and opened == [("claude", nid, "open")]


def test_backfill_maps_recorded_ids_and_skips_ephemeral():
    sid = create(mode="direct", coordinator="claude", request="Write one line.")
    s = wait_any(sid)
    nid = s["tasks"][0]["runtime_session"]
    server.store.meta.execute("DELETE FROM native_threads WHERE session_id=?", (sid,))
    server.store.meta.commit()
    assert native.backfill(server.store) >= 1
    rec = [x for x in server.store.natives(sid) if x["native_id"] == nid]
    assert rec and rec[0]["source"] == "recovered"


# ---------------------------------------------------------------- user messages
def test_message_to_everyone_reaches_each_agent():
    sid = create(request=PLAN_REQ, settings={"confirm_calls": 1})
    assert c.get(f"/api/sessions/{sid}", headers=H).json()["status"] == "awaiting_confirmation"
    c.post(f"/api/sessions/{sid}/messages", json={"text": "UNIQUE-NOTE-42 keep it warm", "target": "all", "kind": "message"},
           headers=H)
    c.post(f"/api/sessions/{sid}/control", json={"action": "confirm"}, headers=H)
    s = wait_any(sid)
    r1 = [t for t in s["tasks"] if t["step_key"].startswith("d1-")]
    briefs = {tid: b["objective"] for _, tid, b in calls_for(sid)}
    assert all("UNIQUE-NOTE-42" in briefs[t["id"]] for t in r1), "a message to everyone must reach every agent"


# ---------------------------------------------------------------- routing and plan parsing
def test_plan_parser_arabic_english_and_traps():
    p = plan.parse("‏كلود: اقترح فكرة\nكودكس — احسب\nناقشوا في ٣ جولات")
    assert p["rounds"] == 3 and set(p["assignments"]) == {"claude", "codex"}
    assert plan.parse("We had two rounds of interviews; ideas please")["rounds"] is None
    assert plan.parse("In round 2 everyone critiques")["rounds"] is None
    assert plan.parse("> Claude: quoted\nplain")["assignments"] == {}
    assert plan.parse("Round 1:\n- Claude: A\nRound 2:\n- Codex: verify at the end")["assignments"] == {"claude": "A"}
    assert plan.parse("Use 3 rounds. Also 2 rounds.")["notes"]


def test_agent_names_are_not_capabilities():
    r = router.decide("Ask Codex and agy what they think about a short story idea for the team.")
    assert r["capability_hits"]["codex"] == 0
    assert router.planned_calls(router.decide(PLAN_REQ), {"max_rounds": 3}) == 8


# ---------------------------------------------------------------- desktop lifecycle endpoints
def test_live_and_shutdown_endpoints():
    assert c.get("/api/live", headers=H).json()["count"] >= 0
    assert c.post("/api/shutdown", json={}).status_code == 401
    flag = []
    server.on_shutdown_request = lambda: flag.append(1)
    try:
        server.shutdown_all("test")
        assert flag == [1]
    finally:
        server._shutting.clear()
        server.on_shutdown_request = None
    h = c.get("/api/health", headers=H).json()
    assert "lifecycle" in h


def test_api_token_is_not_inherited_by_agent_processes():
    """Security review 01-Nov: the desktop shell passes the token in the environment; agent CLIs are children of the
    service, so the service must consume it before any agent is launched."""
    import os, subprocess, sys
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    code = ("import os, sys; sys.path.insert(0, r'%s'); from studio import server; "
            "print(server.TOKEN == 'tok-123', 'STUDIO_TOKEN_OVERRIDE' in os.environ)" % root)
    env = {**os.environ, "STUDIO_TOKEN_OVERRIDE": "tok-123", "STUDIO_DATA": str(root / "tests" / "fixtures" / "_tokcheck")}
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=120).stdout.strip()
    assert out.splitlines()[-1] == "True False", out


# ---------------------------------------------------------------- all three agents join every conversation (02-Nov)
def test_greeting_is_a_group_chat_with_all_three():
    sid = create(request="صباح الخير يا رجالة")
    s = wait_any(sid)
    assert s["routing"]["pattern"] == "group"
    assert set(s["routing"]["members"]) == {"claude", "codex", "agy", "hermes", "kimi"}
    assert {t["agent"] for t in s["tasks"]} == {"claude", "codex", "agy", "hermes", "kimi"}
    assert not [t for t in s["tasks"] if t["step_key"].startswith("verify")]
    assert s["status"] == "completed_unverified"
    briefs = [b["objective"] for _, _, b in calls_for(sid)]
    assert all("never say you cannot see or reach the others" in b for b in briefs)


def test_message_to_everyone_reaches_all_members_even_in_a_one_agent_conversation():
    sid = create(mode="direct", coordinator="claude", request="Write one line.")
    wait_any(sid)
    c.post(f"/api/sessions/{sid}/messages", json={"text": "Codex and agy, join please", "target": "all", "kind": "message"},
           headers=H)
    time.sleep(0.5)
    s = wait_idle(sid)
    follow = [t for t in s["tasks"] if t["step_key"].startswith("follow-")]
    assert {t["agent"] for t in follow} == {"claude", "codex", "agy", "hermes", "kimi"}
    assert set(c.get(f"/api/sessions/{sid}", headers=H).json()["routing"]["members"]) == {"claude", "codex", "agy", "hermes", "kimi"}


def test_sensitive_group_chat_keeps_agy_under_the_standing_authorization():
    # 08-Nov: full access is always on, so Tarek's 02-Nov standing authorization for agy's history always applies
    sid = create(request="hello team", sensitive=True)
    s = wait_any(sid)
    assert "agy" in s["routing"]["members"]
    assert {t["agent"] for t in s["tasks"]} == {"claude", "codex", "agy", "hermes", "kimi"}


def test_workspace_check_is_lexical_and_still_strict():
    """Live run 02-Nov: Path.resolve() raced a parallel mkdir and rejected agy's own folder."""
    from studio import config
    from studio.adapters import CallSpec
    base = dict(agent="agy", task_id="t1", brief={"objective": "x"}, perm_mode="read", caller="studio-claude")
    CallSpec(**base, workspace=str(config.DATA / "native" / "s-not-created-yet" / "agy")).validate()
    for bad in (str(config.DATA / "native" / "s1" / ".." / ".." / "x"), "C:/Windows", str(config.DATA / "native") + "-evil/a"):
        with pytest.raises(ValueError):
            CallSpec(**base, workspace=bad).validate()


def test_group_turns_are_sequential_and_each_hears_the_previous():
    sid = create(request="صباح الخير يا رجالة")
    s = wait_any(sid)
    turns = sorted([t for t in s["tasks"] if t["step_key"].startswith("group-")], key=lambda t: t["created"])
    assert [t["agent"] for t in turns][0] == s["coordinator"] and len(turns) == 5
    briefs = {tid: json.dumps(b, ensure_ascii=False) for _, tid, b in calls_for(sid)}
    first_tok = f"FIXTURE-ANSWER-{turns[0]['agent'].upper()}-{turns[0]['id'][-4:]}"
    assert first_tok in briefs[turns[1]["id"]], "the second speaker must hear the first one"
    assert all(turns[i]["started"] >= turns[i - 1]["ended"] for i in range(1, 3)), "turns must not overlap"


def test_discussion_flows_turn_by_turn_and_ends_with_a_wrap_up_for_tarek():
    """02-Nov: 'no flow, everyone messages everyone and nobody answers in the end'."""
    sid = create(request="ديروا جلسة نقاش عن مستقبل الوظائف لمدة 3 دقايق", settings={"discussion_max_turns": 4})
    s = wait_any(sid)
    seq = [t for t in sorted(s["tasks"], key=lambda t: t["created"])]
    talk = [t for t in seq if "-talk" in t["step_key"]]
    assert len(talk) == 4
    speakers = [t["agent"] for t in seq if (t["step_key"].startswith("group-") or "-talk" in t["step_key"])
                and "-wrap-" not in t["step_key"]]
    assert all(speakers[i] != speakers[i - 1] for i in range(1, len(speakers))), speakers
    wrap = [t for t in seq if "-wrap-" in t["step_key"]]
    assert len(wrap) == 1 and wrap[0] is seq[-1]
    ev = next(e for e in events(sid) if e["type"] == "discussion.started")
    assert ev["meta"]["minutes"] == 3
    briefs = {tid: json.dumps(b, ensure_ascii=False) for _, tid, b in calls_for(sid)}
    assert "The conversation so far" in briefs[wrap[0]["id"]] and "Close it for Tarek" in briefs[wrap[0]["id"]]


def test_minutes_parsing_and_token_counting():
    from studio.orchestrator import SessionRunner, ctx_tokens
    assert SessionRunner.minutes_in("ناقشوا 5 دقايق") == 5
    assert SessionRunner.minutes_in("جلسة نقاش لمدة تلات دقايق") == 3
    assert SessionRunner.minutes_in("discuss for 2 minutes") == 2
    assert SessionRunner.minutes_in("عندي 3 أفكار") is None
    assert ctx_tokens({"usage": {"input_tokens": 1000, "cached_input_tokens": 900}}) == 1000   # cached is a subset


def test_plain_greeting_does_not_start_a_dialogue():
    sid = create(request="صباح الخير")
    s = wait_any(sid)
    assert not [t for t in s["tasks"] if "-talk" in t["step_key"]]


# ---------------------------------------------------------------- model and effort per agent (02-Nov)
def test_model_and_effort_reach_the_call_and_conversation_choice_wins():
    try:
        r = c.put("/api/settings", json={"agent_models": {"codex": {"model": "gpt-6.1-sol", "effort": "low"},
                                                          "claude": {"model": "sonnet", "effort": "medium"}}}, headers=H)
        assert r.status_code == 200
        sid = create(mode="direct", coordinator="codex", request="Count to three.")
        wait_any(sid)
        sp = specs_for(sid)[-1]
        assert (sp["model"], sp["effort"]) == ("gpt-6.1-sol", "low")
        sid2 = create(mode="direct", coordinator="claude", request="Say hi.",
                      settings={"agent_models": {"claude": {"model": "opus", "effort": ""}}})
        wait_any(sid2)
        sp2 = specs_for(sid2)[-1]
        assert (sp2["model"], sp2["effort"]) == ("opus", "medium")     # own model, effort follows Settings
        ev = [e for e in events(sid2) if e["type"] == "assignment.dispatched"][-1]
        assert ev["meta"]["model"] == "opus"
    finally:
        c.put("/api/settings", json={"agent_models": {a: {"model": "", "effort": ""} for a in ("claude", "codex", "agy")}}, headers=H)


def test_unsafe_effort_and_model_values_are_refused():
    assert c.put("/api/settings", json={"agent_models": {"codex": {"model": "", "effort": "ultra"}}}, headers=H).status_code == 400
    assert c.put("/api/settings", json={"agent_models": {"claude": {"model": "opus; del *", "effort": ""}}}, headers=H).status_code == 400
    cat = c.get("/api/models", headers=H).json()
    assert set(cat) == {"claude", "codex", "agy", "hermes", "kimi", "deepseek"}      # Hermes, Kimi and DeepSeek models in Settings (10-Nov)
    assert all("ultra" not in x["efforts"] for x in cat.values())


# ---------------------------------------------------------------- @mentions (02-Nov)
def test_mention_sends_a_message_to_that_agent_only():
    sid = create(request="صباح الخير")
    wait_any(sid)
    c.post(f"/api/sessions/{sid}/messages", json={"text": "@Codex كام 2+2؟", "target": "all", "kind": "question"}, headers=H)
    time.sleep(0.5)
    s = wait_idle(sid)
    seq = max(e["seq"] for e in events(sid) if e["type"] == "user.message")
    follow = [t for t in s["tasks"] if t["step_key"].startswith(f"follow-{seq}")]
    assert [t["agent"] for t in follow] == ["codex"]
    brief = json.dumps(next(b for _, tid, b in calls_for(sid) if tid == follow[0]["id"]), ensure_ascii=False)
    assert "Tarek mentioned you, @Codex" in brief


def test_two_mentions_reach_both_and_arabic_spelling_works():
    sid = create(request="hello")
    wait_any(sid)
    c.post(f"/api/sessions/{sid}/messages", json={"text": "@كلود و @agy رأيكم؟", "target": "codex", "kind": "question"}, headers=H)
    time.sleep(0.5)
    s = wait_idle(sid)
    seq = max(e["seq"] for e in events(sid) if e["type"] == "user.message")
    assert {t["agent"] for t in s["tasks"] if t["step_key"].startswith(f"follow-{seq}")} == {"claude", "agy"}


def test_mention_in_the_first_message_decides_who_answers():
    sid = create(request="@codex احسب عدد الوحدات في الملف")
    s = wait_any(sid)
    assert s["routing"]["pattern"] == "direct" and {t["agent"] for t in s["tasks"]} == {"codex"}
    assert set(s["routing"]["members"]) == {"claude", "codex", "agy", "hermes", "kimi"}


# ---------------------------------------------------------------- voice layer (02-Nov); the speech worker is faked
def test_spoken_message_makes_replies_conversational():
    sid = create(request="hello")
    wait_any(sid)
    c.post(f"/api/sessions/{sid}/messages", json={"text": "إزيكم يا شباب", "target": "all", "kind": "message", "spoken": True},
           headers=H)
    time.sleep(0.5)
    s = wait_idle(sid)
    seq = max(e["seq"] for e in events(sid) if e["type"] == "user.message")
    ids = {t["id"] for t in s["tasks"] if t["step_key"].startswith(f"follow-{seq}")}
    briefs = {a: json.dumps(b, ensure_ascii=False) for a, tid, b in calls_for(sid) if tid in ids}
    assert set(briefs) == {"claude", "codex", "agy", "hermes", "kimi"}
    assert "VOICE CONVERSATION" in briefs["claude"] and "VOICE CONVERSATION" in briefs["codex"]
    assert "WRITING ONLY" in briefs["agy"]           # by voice agy writes alongside (02-Nov)


def test_first_message_by_voice_is_spoken_style():
    r = c.post("/api/sessions", json={"request": "صباح الخير", "spoken": True}, headers=H)
    sid = r.json()["id"]
    wait_any(sid)
    wait_idle(sid)                                  # agy writes alongside; let it finish
    calls = [(a, json.dumps(b, ensure_ascii=False)) for a, _, b in calls_for(sid)]
    assert {a for a, _ in calls} == {"claude", "codex", "agy", "hermes", "kimi"}
    assert all(("WRITING ONLY" if a == "agy" else "VOICE CONVERSATION") in b for a, b in calls)


def test_voice_endpoints_and_choices(monkeypatch):
    from studio import voice
    monkeypatch.setattr(voice, "speak", lambda a, t, cid, model=None, gemini=None: (b"RIFF-fake-" + a.encode() + cid.encode(), "off"))
    monkeypatch.setattr(voice, "listen", lambda data, name="x": {"text": "أهلا", "reason": "ok"})
    st = c.get("/api/voice/status", headers=H).json()
    assert set(st["candidates"]) == {"claude", "codex", "agy", "hermes", "kimi"}
    try:
        c.put("/api/settings", json={"voices": {"codex": "x2", "agy": "nope"}}, headers=H)
        st = c.get("/api/voice/status", headers=H).json()
        assert st["chosen"]["codex"] == "x2" and st["chosen"]["agy"] == "a1"        # unknown voice ignored
        r = c.post("/api/voice/speak", json={"agent": "codex", "text": "hi"}, headers=H)
        assert r.status_code == 200 and r.headers["content-type"] == "audio/wav" and r.content.endswith(b"codexx2")
        r = c.post("/api/voice/listen", files={"file": ("s.wav", b"RIFFxxxx", "audio/wav")}, headers=H)
        assert r.json()["text"] == "أهلا"
        assert c.post("/api/voice/speak", json={"agent": "evil", "text": "hi"}, headers=H).status_code == 400
    finally:
        c.put("/api/settings", json={"voices": {"claude": "c1", "codex": "x1", "agy": "a1"}}, headers=H)


def test_spoken_text_has_no_markdown():
    from studio import voice
    t = voice.spoken("## عنوان\n- **أول** نقطة\n- تانية [رابط](http://x.y)\n```py\nprint(1)\n```\nخلاص.")
    assert "#" not in t and "*" not in t and "print" not in t and "http" not in t and "رابط" in t


# ---------------------------------------------------------------- conversation list: pin, rename, delete many (02-Nov)
def test_pin_and_rename_do_not_count_as_activity():
    sid = create(mode="direct", coordinator="claude", request="Write one line.")
    wait_any(sid)
    before = next(x for x in c.get("/api/sessions", headers=H).json() if x["id"] == sid)["updated"]
    r = c.patch(f"/api/sessions/{sid}", json={"pinned": True, "title": "  My   renamed chat "}, headers=H)
    assert r.status_code == 200 and r.json() == {"id": sid, "title": "My renamed chat", "pinned": True, "project": ""}
    s = next(x for x in c.get("/api/sessions", headers=H).json() if x["id"] == sid)
    assert s["pinned"] == 1 and s["title"] == "My renamed chat" and s["updated"] == before
    assert c.patch(f"/api/sessions/{sid}", json={"title": "   "}, headers=H).status_code == 400
    assert c.patch("/api/sessions/nope", json={"pinned": True}, headers=H).status_code == 404


def test_delete_many_skips_running_conversations():
    done = create(mode="direct", coordinator="claude", request="Write one line.")
    wait_any(done)
    running = create(mode="direct", coordinator="claude", request="[fixture:timeout] slow")
    time.sleep(0.4)
    r = c.post("/api/sessions/delete", json={"ids": [done, running, "missing"]}, headers=H).json()
    assert r["deleted"] == [done] and r["skipped_running"] == [running]
    assert c.get(f"/api/sessions/{done}", headers=H).status_code == 404
    c.post(f"/api/sessions/{running}/control", json={"action": "cancel"}, headers=H)
    wait_any(running)


# ---------------------------------------------------------------- trust: a verdict covers the exact answer it checked (02-Nov)
def test_correction_after_verification_is_not_shown_as_verified():
    sid = create(mode="review", coordinator="claude", request="Count the units in the plan.")
    s = wait_any(sid)
    assert s["status"] == "verified"
    checked_task = s["outcome"]["final_task"]
    n = len(calls_for(sid))
    c.post(f"/api/sessions/{sid}/messages", json={"text": "Use 6,500 as capacity.", "target": "claude", "kind": "correction"},
           headers=H)
    t0 = time.time()
    while len(calls_for(sid)) == n and time.time() - t0 < 10:   # wait until the follow-up actually ran
        time.sleep(0.1)
    s = wait_idle(sid)
    s = c.get(f"/api/sessions/{sid}", headers=H).json()
    assert s["outcome"]["final_task"] != checked_task            # the coordinator's revision is now the final answer
    assert s["status"] != "verified", "a revised answer kept the verdict given to the previous version"


# ---------------------------------------------------------------- time estimate from past runs (02-Nov)
def test_time_estimate_uses_only_finished_kept_runs():
    st = server.store
    pat = "zz-estimate-test"
    made = []

    def run(i, secs, status="verified", sensitive=0, retention="persist", follow_secs=0):
        sid = f"est-{i}"
        made.append(sid)
        st.meta.execute("INSERT INTO sessions(id, title, created, updated, status, mode, coordinator, retention, sensitive, "
                        "fixture, settings, routing, outcome) VALUES(?,?,?,?,?,?,?,?,?,0,'{}',?,'{}')",
                        (sid, "t", 1, 1, status, pat, "claude", retention, sensitive, json.dumps({"pattern": pat})))
        st.meta.execute("INSERT INTO tasks(id, session_id, agent, step_key, status, started, ended) VALUES(?,?,?,?,?,?,?)",
                        (sid + "-a", sid, "claude", "r1-claude", "completed", 1000.0, 1000.0 + secs))
        if follow_secs:   # a later follow-up must not stretch the first run
            st.meta.execute("INSERT INTO tasks(id, session_id, agent, step_key, status, started, ended) VALUES(?,?,?,?,?,?,?)",
                            (sid + "-f", sid, "claude", "follow-9", "completed", 5000.0, 5000.0 + follow_secs))
    try:
        for i, secs in enumerate([100, 200, 300, 400]):
            run(i, secs, follow_secs=9999 if i == 0 else 0)
        run(10, 5, status="cancelled")
        run(11, 7, sensitive=1)
        run(12, 9, retention="ephemeral")
        st.meta.commit()
        assert st.time_estimate(pat) == {"pattern": pat, "runs": 4, "min_runs": 5}      # too few: no figure
        run(4, 500)
        st.meta.commit()
        assert st.time_estimate(pat) == {"pattern": pat, "runs": 5, "median_s": 300, "p80_s": 400}
    finally:
        for sid in made:
            st.meta.execute("DELETE FROM tasks WHERE session_id=?", (sid,))
            st.meta.execute("DELETE FROM sessions WHERE id=?", (sid,))
        st.meta.commit()
    r = c.post("/api/route-preview", json={"request": "Review this policy draft"}, headers=H).json()
    assert "estimate" in r and r["estimate"]["pattern"] == r["pattern"]


# ---------------------------------------------------------------- hold mode: notes call nobody until Tarek releases (02-Nov)
def test_notes_call_nobody_and_go_out_with_the_next_message():
    sid = create(mode="direct", coordinator="claude", request="Write one line.")
    wait_any(sid)
    n = len(calls_for(sid))
    for t in ("NOTE-ONE first thought", "NOTE-TWO second thought"):
        r = c.post(f"/api/sessions/{sid}/messages", json={"text": t, "kind": "note", "target": "all"}, headers=H)
        assert r.status_code == 200 and r.json()["note"] is True
    time.sleep(1.0)
    s = wait_idle(sid)
    assert len(calls_for(sid)) == n, "a note started an agent call"
    assert not s["live"]["queued_messages"]
    assert c.post(f"/api/sessions/{sid}/messages", json={"text": "", "kind": "note"}, headers=H).status_code == 400
    c.post(f"/api/sessions/{sid}/messages", json={"text": "Go ahead.", "target": "claude", "kind": "message"}, headers=H)
    t0 = time.time()
    while len(calls_for(sid)) == n and time.time() - t0 < 10:
        time.sleep(0.1)
    wait_idle(sid)
    sent = json.dumps([b for a, t, b in calls_for(sid)[n:]], ensure_ascii=False)
    assert "NOTE-ONE first thought" in sent and "NOTE-TWO second thought" in sent and "Go ahead." in sent
    ev = [e for e in events(sid) if e["type"] == "user.message"]
    assert [e["msg_type"] for e in ev[-3:]] == ["note", "note", "message"] and ev[-1]["meta"]["carries_notes"] == 2
    # a later message does not carry the same notes again
    n2 = len(calls_for(sid))
    c.post(f"/api/sessions/{sid}/messages", json={"text": "Thanks.", "target": "claude", "kind": "message"}, headers=H)
    t0 = time.time()
    while len(calls_for(sid)) == n2 and time.time() - t0 < 10:
        time.sleep(0.1)
    wait_idle(sid)
    later = json.dumps([b for a, t, b in calls_for(sid)[n2:]], ensure_ascii=False)
    assert later and "His notes, in order" not in later    # history still shows the notes; they are not re-sent as new


# ---------------------------------------------------------------- voice: agy writes alongside, never blocks the spoken turns (02-Nov)
def test_voice_turns_do_not_wait_for_agy():
    sid = create(request="hello")
    wait_any(sid)
    seq0 = max(e["seq"] for e in events(sid))
    t0 = time.time()
    c.post(f"/api/sessions/{sid}/messages", json={"text": "إزيكم [fixture:slow-agy]", "target": "all", "kind": "message",
                                                   "spoken": True}, headers=H)
    spoken_done = None
    while time.time() - t0 < 15:
        got = {e["sender"] for e in events(sid) if e["type"] == "agent.message" and e["seq"] > seq0}
        if {"claude", "codex"} <= got and spoken_done is None:
            spoken_done = time.time() - t0
            assert "agy" not in got, "agy's slow reply came before the spoken turns: they waited for it"
            assert c.get(f"/api/sessions/{sid}", headers=H).json()["live"]["busy"], "agy still writing must count as busy"
        if "agy" in got:
            break
        time.sleep(0.1)
    assert spoken_done is not None and spoken_done < 2.5, f"spoken turns took {spoken_done}"
    agy = [e for e in events(sid) if e["type"] == "agent.message" and e["seq"] > seq0 and e["sender"] == "agy"]
    assert agy, "agy's written reply never arrived"
    s = wait_idle(sid)
    keys = [t["step_key"] for t in s["tasks"] if t["agent"] == "agy" and t["step_key"].startswith(f"follow-{seq0 + 1}")]
    assert keys and all(k.endswith("-w") for k in keys)


def test_typed_group_message_still_includes_agy_in_turns():
    sid = create(request="hello")
    wait_any(sid)
    c.post(f"/api/sessions/{sid}/messages", json={"text": "how are you all", "target": "all", "kind": "message"}, headers=H)
    time.sleep(0.5)
    s = wait_idle(sid)
    seq = max(e["seq"] for e in events(sid) if e["type"] == "user.message")
    agy = [t["step_key"] for t in s["tasks"] if t["agent"] == "agy" and t["step_key"].startswith(f"follow-{seq}")]
    assert agy and not any(k.endswith("-w") for k in agy)


# ---------------------------------------------------------------- Egyptian pronunciation for spoken replies (02-Nov)
from studio import voice as _voice  # noqa: E402


class _FakeResp:
    def __init__(self, text):
        self.b = json.dumps({"candidates": [{"content": {"parts": [{"text": text}]}}]}).encode()

    def read(self):
        return self.b

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_tashkeel_never_changes_words(monkeypatch):
    monkeypatch.setattr(_voice, "gemini_key", lambda: "test-key")
    _voice._TK_CACHE.clear()
    orig = "محتاجين نراجع الأرقام مع كودكس بكرة"
    # Gemini vocalises but writes one word in Latin and respells another: those two keep their original spelling
    monkeypatch.setattr(_voice.urllib.request, "urlopen",
                        lambda req, timeout=0: _FakeResp("مِحْتَاجِين نِرَاجِع الْأَرْقَام مَع Codex بُكْرَه"))
    out, note = _voice.egyptian_tashkeel(orig, "m")
    assert note == "ok" and _voice._same_words(out, orig) and "نِرَاجِع" in out and "كودكس" in out and "بكرة" in out
    _voice._TK_CACHE.clear()
    monkeypatch.setattr(_voice.urllib.request, "urlopen", lambda req, timeout=0: _FakeResp("كلام مختلف تماما"))
    out, note = _voice.egyptian_tashkeel(orig, "m")
    assert out == orig and note.startswith("rejected")
    _voice._TK_CACHE.clear()

    def boom(req, timeout=0):
        raise OSError("offline")
    monkeypatch.setattr(_voice.urllib.request, "urlopen", boom)
    assert _voice.egyptian_tashkeel(orig, "m") == (orig, "skipped: Gemini OSError")
    assert _voice.egyptian_tashkeel("hello there", "m")[1] == "skipped: no Arabic"


def test_sensitive_conversation_speech_never_goes_to_gemini(monkeypatch):
    """The server decides from the reply's own task (never from a conversation id the page names)."""
    seen, gems = [], []
    monkeypatch.setattr(_voice, "speak", lambda agent, text, cid, model=None, gemini=None: (seen.append(model) or gems.append(gemini) or (b"RIFF", "off")))
    sid = create(mode="direct", coordinator="claude", request="Write one line.")
    wait_any(sid)
    m = next(e for e in events(sid) if e["type"] == "agent.message" and (e.get("body") or {}).get("text"))
    say = lambda **kw: c.post("/api/voice/speak", json={"agent": "claude", **kw}, headers=H).status_code
    assert say(text=m["body"]["text"], task_id=m["task_id"]) == 200            # a real reply of a normal conversation
    assert say(text="something else entirely", task_id=m["task_id"]) == 200   # text that is not that reply
    assert say(text=m["body"]["text"]) == 200                                  # no task id
    assert say(text=m["body"]["text"], task_id="no-such-task") == 200
    server.store.meta.execute("UPDATE sessions SET sensitive=1 WHERE id=?", (sid,))
    server.store.meta.commit()
    try:
        assert say(text=m["body"]["text"], task_id=m["task_id"]) == 200        # the same reply once sensitive
    finally:
        server.store.meta.execute("UPDATE sessions SET sensitive=0 WHERE id=?", (sid,))
        server.store.meta.commit()
    assert seen[0] and seen[1:] == [None, None, None, None]
    assert gems[0] and gems[0]["name"] == "Charon" and gems[1:] == [None, None, None, None]   # Gemini voice: same rule


def test_egyptian_pause_on_final_consonant():
    sukun = chr(0x652)
    assert _voice._pausal("شَايِف") == "شَايِف" + sukun                      # not "shayfi"
    assert _voice._pausal("طَارِق!") == "طَارِق" + sukun + "!"               # punctuation stays after
    assert _voice._pausal("بُكْرَة") == "بُكْرَة" and _voice._pausal("كودكس") == "كودكس"   # final vowel / unvocalised word


# ---------------------------------------------------------------- change a conversation while it runs (02-Nov)
def test_settings_changed_mid_conversation_apply_to_the_next_call():
    sid = create(mode="direct", coordinator="claude", request="Write one line.")
    wait_any(sid)
    assert specs_for(sid)[-1]["perm"] == "full"     # 08-Nov: every call has full access
    url = f"/api/sessions/{sid}/settings"
    r = c.patch(url, json={"modes": {"claude": "work"}, "web": True,                          # 08-Nov: modes ignored
                           "agent_models": {"claude": {"model": "", "effort": "high"}}}, headers=H)
    assert r.status_code == 200 and len(r.json()["changed"]) == 2
    assert c.patch(url, json={"modes": {"claude": "read"}}, headers=H).json()["changed"] == []   # no-op
    assert c.patch(url, json={"agent_models": {"codex": {"model": "", "effort": "ultra"}}}, headers=H).status_code == 400
    n = len(specs_for(sid))
    c.post(f"/api/sessions/{sid}/messages", json={"text": "Now save it.", "target": "claude", "kind": "message"}, headers=H)
    t0 = time.time()
    while len(specs_for(sid)) == n and time.time() - t0 < 10:
        time.sleep(0.1)
    wait_idle(sid)
    nxt = specs_for(sid)[n]
    assert nxt["perm"] == "full" and nxt["web"] is True and nxt["effort"] == "high"
    assert any(e["type"] == "settings.changed" for e in events(sid))
    assert c.patch("/api/sessions/nope/settings", json={"web": True}, headers=H).status_code == 404


# ---------------------------------------------------------------- an agent asked by name answers without waiting for Tarek (02-Nov)
def _group_after(text):
    sid = create(request="hello")
    wait_any(sid)
    seq0 = max(e["seq"] for e in events(sid))
    c.post(f"/api/sessions/{sid}/messages", json={"text": text, "target": "all", "kind": "message"}, headers=H)
    time.sleep(0.5)
    s = wait_idle(sid)
    seq = max(e["seq"] for e in events(sid) if e["type"] == "user.message")
    return [t["step_key"].split(f"follow-{seq}-")[-1] for t in s["tasks"] if t["step_key"].startswith(f"follow-{seq}-")]


def test_agent_asked_by_name_answers_by_itself():
    steps = _group_after("go on [fixture:ask-kimi-claude]")
    assert steps[-1] == "reply1-claude", steps          # Kimi (last) asked Claude: Claude answered without Tarek


def test_named_requests_stop_at_the_room_to_talk_setting():
    """10-Nov (Tarek "نفذ"): agents keep answering each other up to Settings' group_handoff_turns (2 / 8 / 20)."""
    chain = "go [fixture:ask-kimi-claude] [fixture:ask-claude-codex] [fixture:ask-codex-claude]"
    try:
        c.put("/api/settings", json={"group_handoff_turns": 2}, headers=H)
        steps = _group_after(chain)
        assert [s for s in steps if s.startswith("reply")] == ["reply1-claude", "reply2-codex"], steps
        c.put("/api/settings", json={"group_handoff_turns": 8}, headers=H)
        hops = [s for s in _group_after(chain) if s.startswith("reply")]
        assert len(hops) == 8 and hops[:3] == ["reply1-claude", "reply2-codex", "reply3-claude"], hops
    finally:
        c.put("/api/settings", json={"group_handoff_turns": 8}, headers=H)


def test_no_handoff_without_a_named_request():
    steps = _group_after("just say hi")
    assert not any(s.startswith("reply") for s in steps), steps


def test_answer_to_another_agent_is_read_only_whatever_its_access():
    sid = create(request="hello")
    wait_any(sid)
    r = c.patch(f"/api/sessions/{sid}/settings", json={"modes": {"claude": "full"}, "unenforced_ack": True}, headers=H)
    assert r.status_code == 200
    n = len(specs_for(sid))
    c.post(f"/api/sessions/{sid}/messages", json={"text": "go [fixture:ask-kimi-claude]", "target": "all", "kind": "message"},
           headers=H)
    time.sleep(0.5)
    s = wait_idle(sid)
    seq = max(e["seq"] for e in events(sid) if e["type"] == "user.message")
    perm = {t["step_key"].split(f"follow-{seq}-")[-1]: t["perm_mode"] for t in s["tasks"] if t["step_key"].startswith(f"follow-{seq}-")}
    assert perm.get("claude") == "full"            # Claude's own turn for Tarek keeps the access Tarek gave it
    assert perm.get("reply1-claude") == "full"     # 08-Nov: no read-only turns any more



def test_gemini_voice_is_checked_and_falls_back_to_local(monkeypatch):
    calls = []
    monkeypatch.setattr(_voice, "gemini_tts", lambda text, model, name, timeout=40: b"RIFF-GEMINI")
    monkeypatch.setattr(_voice, "preview", lambda agent, cid: None)
    monkeypatch.setattr(_voice, "_ref_paths", lambda agent, cid: (type("P", (), {"read_bytes": lambda s: b"ref"})(),
                                                                   type("P", (), {"read_text": lambda s, encoding=None: "ref"})()))
    monkeypatch.setattr(_voice, "_post", lambda path, payload, timeout=0: (calls.append(payload["text"]) or b"RIFF-LOCAL"))
    line = "طب بص يا طارق، نبدأ بالبند السابع."
    monkeypatch.setattr(_voice, "listen", lambda data, name="x": {"text": "طب بص يا طارق نبدأ بالبند السابع"})
    wav, note = _voice.speak("claude", line, "c1", None, {"model": "m", "name": "Charon"})
    assert wav == b"RIFF-GEMINI" and note.startswith("gemini voice") and not calls
    monkeypatch.setattr(_voice, "listen", lambda data, name="x": {"text": "حسنا يا سيدي لنبدأ بالمادة السابعة"})
    wav, note = _voice.speak("claude", line, "c1", None, {"model": "m", "name": "Charon"})
    assert wav == b"RIFF-LOCAL" and "changed the words" in note and calls       # rewritten: VoiceStudio says it

    def down(*a, **k):
        raise OSError("offline")
    monkeypatch.setattr(_voice, "gemini_tts", down)
    wav, note = _voice.speak("claude", line, "c1", None, {"model": "m", "name": "Charon"})
    assert wav == b"RIFF-LOCAL" and "failed" in note


# ---------------------------------------------------------------- "make this together": blind drafts, anonymous merge, cross-check (02-Nov)
COLLAB_MSG = "اشتركوا مع بعض واعملولي ملف فيه مقارنة بين قبل وبعد"


def _collab(text, setup=None):
    sid = create(request="hello")
    wait_any(sid)
    if setup:
        setup(sid)
    c.post(f"/api/sessions/{sid}/messages", json={"text": text, "target": "all", "kind": "message"}, headers=H)
    time.sleep(0.5)
    wait_idle(sid, timeout=40)
    # read again once idle: a poll can catch the old outcome just before the run's final write, then "not busy"
    s = c.get(f"/api/sessions/{sid}", headers=H).json()
    seq = max(e["seq"] for e in events(sid) if e["type"] == "user.message")
    tasks = [t for t in s["tasks"] if t["step_key"].startswith(f"follow-{seq}-")]
    return sid, s, seq, tasks


def test_together_request_runs_blind_drafts_then_anonymous_merge_then_checks():
    sid, s, seq, tasks = _collab(COLLAB_MSG + " [fixture:slow-agy]")
    step = lambda t: t["step_key"].split(f"follow-{seq}-")[-1]
    drafts = [t for t in tasks if step(t).startswith("draft-")]
    merge = [t for t in tasks if step(t).startswith("merge-")]
    checks = [t for t in tasks if step(t).startswith("check-")]
    assert sorted(t["agent"] for t in drafts) == ["agy", "claude", "codex", "hermes", "kimi"]
    assert len(merge) == 1 and len(checks) == 4 and merge[0]["agent"] not in [t["agent"] for t in checks]
    assert all(t["perm_mode"] == "full" for t in drafts + checks)   # 08-Nov: full access everywhere
    # drafts run side by side and the merge waits for all of them (agy is 3 s late)
    agy = next(t for t in drafts if t["agent"] == "agy")
    assert all(t["ended"] < agy["ended"] for t in drafts if t["agent"] != "agy")
    assert merge[0]["started"] >= agy["ended"]
    briefs = {tid: json.dumps(b, ensure_ascii=False) for _, tid, b in calls_for(sid)}
    tokens = {t["agent"]: f"FIXTURE-ANSWER-{t['agent'].upper()}-{t['id'][-4:]}" for t in drafts}
    for t in drafts:                                      # blind: no draft brief holds another agent's draft
        assert not any(tok in briefs[t["id"]] for a, tok in tokens.items() if a != t["agent"])
    mb = briefs[merge[0]["id"]]
    assert all(f"### Draft {L}" in mb for L in "ABC") and all(tok in mb for tok in tokens.values())
    spec = next(x for x in server.adapter.specs if x["task_id"] == merge[0]["id"])
    assert spec["resume"] == ""                           # fresh thread: the merger does not hold its own draft
    o = s["outcome"]
    assert o["final_task"] == merge[0]["id"] and o["final_label"].startswith("made together")
    assert set(o["changes_by_agent"]) == {"claude", "codex", "agy", "hermes", "kimi"}   # A/B/C/D/E mapped back to names
    types = [e["type"] for e in events(sid) if e["seq"] > seq]
    assert "collab.started" in types
    assert all(step(t).split("-")[0] in ("draft", "merge", "check", "revise") for t in tasks)   # no plain chat turn


def test_together_objection_gets_one_revision():
    sid, s, seq, tasks = _collab(COLLAB_MSG + " [fixture:object]")
    steps = [t["step_key"].split(f"follow-{seq}-")[-1] for t in tasks]
    rev = [t for t in tasks if "revise-" in t["step_key"]]
    assert len(rev) == 1 and s["outcome"]["final_task"] == rev[0]["id"], steps
    assert s["outcome"]["objections_raised"]


def test_together_everyone_can_write_so_any_member_may_merge():
    sid, s, seq, tasks = _collab(COLLAB_MSG)   # 08-Nov: every agent has full access
    merge = next(t for t in tasks if "merge-" in t["step_key"])
    assert merge["agent"] in ("claude", "codex", "agy") and merge["perm_mode"] == "full"
    assert all(t["perm_mode"] == "full" for t in tasks if "draft-" in t["step_key"])


def test_route_preview_flags_together_requests():
    r = c.post("/api/route-preview", json={"request": COLLAB_MSG}, headers=H).json()
    assert r["collab"] is True and r["planned_calls"] == 2 * len(r["participants"])
    assert c.post("/api/route-preview", json={"request": "صباح الخير يا شباب"}, headers=H).json()["collab"] is False



def test_together_request_as_the_first_message():
    sid = create(request=COLLAB_MSG)
    s = wait_any(sid, timeout=40)
    steps = [t["step_key"] for t in s["tasks"]]
    assert sorted(k for k in steps if k.startswith("group-draft-")) == ["group-draft-agy", "group-draft-claude", "group-draft-codex", "group-draft-hermes", "group-draft-kimi"]
    assert any(k.startswith("group-merge-") for k in steps) and s["outcome"]["final_label"].startswith("made together")


# ---------------------------------------------------------------- faster voice: sentence pieces, letter check (02-Nov)
def test_a_piece_of_the_reply_may_use_gemini_but_nothing_else(monkeypatch):
    gems = []
    monkeypatch.setattr(_voice, "speak", lambda agent, text, cid, model=None, gemini=None: (gems.append(gemini) or (b"RIFF", "off")))
    sid = create(mode="direct", coordinator="claude", request="Write one line.")
    wait_any(sid)
    m = next(e for e in events(sid) if e["type"] == "agent.message" and (e.get("body") or {}).get("text"))
    say = lambda t: c.post("/api/voice/speak", json={"agent": "claude", "text": t, "task_id": m["task_id"]}, headers=H)
    assert say("6 unique active units,   capacity 6500").status_code == 200        # a piece, spacing differs
    assert say("6 unique active units, capacity 9999").status_code == 200        # not what the agent wrote
    assert gems[0] and gems[1] is None


def test_letter_match_tolerates_stt_spelling_but_not_rewrites():
    said = "طب بص، أنا شايف إننا نبدأ بالشغل اللي فاضل من امبارح، وبعدين نشوف هنعمل إيه في العرض عشان لسه مخلصناش."
    assert _voice.letter_match("تمام، أنا راجعت الأرقام وفيه حالتين", "تمام، أنا رجعت الأرقام وفي حالتين") >= _voice.GEMINI_MATCH_MIN
    assert _voice.letter_match(said, "حسنا، رأينا أن نبدأ بالشغل الفضل من المبارح. ثم نرى ما في العرض؟ لكي لا تخلصنا.") < _voice.GEMINI_MATCH_MIN


# ---------------------------------------------------------------- faster replies when talking (02-Nov)
def _turn_models(sid, text, spoken):
    n = len(specs_for(sid))
    c.post(f"/api/sessions/{sid}/messages", json={"text": text, "target": "all", "kind": "message", "spoken": spoken}, headers=H)
    t0 = time.time()
    while len(specs_for(sid)) == n and time.time() - t0 < 10:
        time.sleep(0.1)
    wait_idle(sid)
    return {x["agent"]: (x["model"], x["effort"]) for x in specs_for(sid)[n:] if x["agent"] in ("claude", "codex")}


def test_spoken_turns_use_fast_models_typed_turns_do_not():
    sid = create(request="hello")
    wait_any(sid)
    assert _turn_models(sid, "إزيكم", True) == {"claude": ("sonnet", "low"), "codex": ("gpt-6-luna", "low")}
    assert _turn_models(sid, "how are you", False) == {"claude": ("", ""), "codex": ("", "")}
    c.put("/api/settings", json={"voice_fast_replies": False}, headers=H)
    try:
        assert _turn_models(sid, "إزيكم تاني", True) == {"claude": ("", ""), "codex": ("", "")}
    finally:
        c.put("/api/settings", json={"voice_fast_replies": True}, headers=H)
    c.patch(f"/api/sessions/{sid}/settings", json={"agent_models": {"claude": {"model": "opus", "effort": "high"}}}, headers=H)
    assert _turn_models(sid, "إزيكم يا جماعة", True)["claude"] == ("opus", "high")      # the conversation's own choice wins


# ---------------------------------------------------------------- sensitive-data check off by default (Tarek, 02-Nov)
from studio import config as _config  # noqa: E402


def test_sensitive_check_off_sends_the_file_with_the_standing_authorization(monkeypatch):
    monkeypatch.setattr(_config, "app_settings", lambda: {})
    sid = create(mode="direct", coordinator="codex", request="[fixture:sensitive] read the hiring request")
    s = wait(sid)
    assert s["tasks"][0]["status"] == "completed"
    assert [x["sensitive_ok"] for x in specs_for(sid)] == [_config.SENSITIVE_STANDING_AUTH]
    seen = []
    monkeypatch.setattr(_voice, "speak", lambda agent, text, cid, model=None, gemini=None: (seen.append(gemini) or (b"RIFF", "off")))
    m = next(e for e in events(sid) if e["type"] == "agent.message" and (e.get("body") or {}).get("text"))
    assert c.post("/api/voice/speak", json={"agent": "codex", "text": m["body"]["text"], "task_id": m["task_id"]},
                  headers=H).status_code == 200
    assert seen == [None]          # input looked sensitive: spoken locally, never by Gemini


def test_sensitive_check_on_stops_at_the_first_refusal(monkeypatch):
    monkeypatch.setattr(_config, "app_settings", lambda: {"sensitive_check": True})
    sid = create(mode="team", coordinator="codex", request="[fixture:sensitive] plan the hiring request")
    s = wait(sid)
    assert len(calls_for(sid)) == 1                     # no workstream or integration call with the same refused input
    assert s["status"] == "blocked"
    halted = [e for e in events(sid) if e["type"] == "run.halted"]
    assert len(halted) == 1 and "Settings" in halted[0]["meta"]["note"]


def test_office_file_goes_to_full_access_agents_under_the_standing_authorization():
    up = c.post("/api/uploads", files={"file": ("request.xlsx", b"PK fixture")}, headers=H).json()
    n = len(server.adapter.calls)
    full = {"claude": "full", "codex": "full", "agy": "full"}
    r = c.post("/api/sessions", json={"request": "read it", "attachments": [up], "unenforced_ack": True,
                                      "settings": {"modes": full}}, headers=H)
    # 08-Nov: full access is always on with Tarek's standing authorization, so office files go to every agent
    assert r.status_code == 200, r.text
    wait(r.json()["id"])
    assert len(server.adapter.calls) > n
    sid = create(mode="direct", coordinator="claude", request="read it", attachments=[up])   # read only: fine
    assert wait(sid)["tasks"][0]["status"] == "completed"



def test_full_access_by_default_takes_office_files_without_asking(monkeypatch):
    """Tarek 02-Nov: every agent full access + web search by default, office files allowed, no acknowledgement."""
    import copy
    monkeypatch.setattr(server, "load_settings", lambda: copy.deepcopy(_config.DEFAULT_SETTINGS))
    monkeypatch.setattr(_config, "app_settings", lambda: {})
    up = c.post("/api/uploads", files={"file": ("request.xlsx", b"PK fixture")}, headers=H).json()
    r = c.post("/api/sessions", json={"request": "read it", "mode": "direct", "coordinator": "codex", "attachments": [up],
                                      "settings": {"confirm_calls": 99}}, headers=H)
    assert r.status_code == 200, r.text                       # no acknowledgement asked, file accepted
    sid = r.json()["id"]
    wait(sid)
    sp = specs_for(sid)[0]
    assert sp["perm"] == "full" and sp["web"] is True
    assert sp["boundary_ok"] == _config.BOUNDARY_STANDING_AUTH and sp["sensitive_ok"] == _config.SENSITIVE_STANDING_AUTH


def test_turning_full_access_off_brings_back_the_boundary(monkeypatch):
    monkeypatch.setattr(_config, "app_settings", lambda: {"full_access_standing": False})
    sid = create(mode="direct", coordinator="claude", request="Write one line.")
    wait(sid)
    assert specs_for(sid)[0]["boundary_ok"] == ""


def test_agy_joins_sensitive_conversations_with_full_access_on(monkeypatch):
    """Tarek 02-Nov: agy takes part in every conversation like the others; only agy keeps its own copy."""
    monkeypatch.setattr(_config, "app_settings", lambda: {})          # full-access switch on (its default)
    sid = create(request="hello team", sensitive=True)
    s = wait_any(sid)
    assert "agy" in s["routing"]["members"]
    wait_idle(sid)
    sp = {x["agent"]: x for x in specs_for(sid)}
    assert set(sp) == {"claude", "codex", "agy", "hermes", "kimi"}
    assert sp["hermes"]["no_native"] is False   # Hermes keeps its history like agy
    assert sp["kimi"]["no_native"] is False     # so does Kimi (10-Nov)
    assert sp["agy"]["no_native"] is False and sp["claude"]["no_native"] is True and sp["codex"]["no_native"] is True



def test_agy_rejoins_an_older_sensitive_conversation_once_authorized():
    route = {"members": ["claude", "codex"], "reasons": ["agy is left out: it always keeps its own history, and this "
                                                         "sensitive conversation has no authorization for that"]}
    assert router.members(route, True, "") == ["claude", "codex"]
    assert router.members(route, True, "standing") == ["claude", "codex", "agy"]
    assert router.members({"members": ["claude"]}, True, "standing") == ["claude"]   # chosen members stay as chosen


# ---------------------------------------------------------------- quota hand-over and retries (03-Nov)
def test_agent_out_of_quota_hands_its_part_over_and_is_remembered():
    """agy hit its Google quota (429, resets in 120 h): the card says why, Codex does agy's workstream, and agy is not
    called again until the reset."""
    try:
        sid = create(mode="team", coordinator="claude", request="[fixture:quota-agy] plan the policy review")
        s = wait_any(sid)
        agy = [t for t in s["tasks"] if t["agent"] == "agy"]
        assert len(agy) == 1 and agy[0]["status"] == "failed"
        assert "out of quota" in agy[0]["outcome"]["error"] and "Individual quota reached" in agy[0]["outcome"]["error"]
        sub = [t for t in s["tasks"] if t["step_key"] == "team-w2-codex"]
        assert sub and sub[0]["status"] == "completed" and "(for agy)" in sub[0]["role"]
        note = [e for e in events(sid) if e["type"] == "agent.unavailable"]
        assert note and note[0]["meta"]["to"] == "codex"
        lim = c.get("/api/agents/limits", headers=H).json()
        assert "agy" in lim and lim["agy"]["until"] - time.time() > 119 * 3600
        assert not any("agy workstream" in u for u in s["outcome"]["unresolved"])   # handed over: not an open issue
        n = len(server.adapter.calls)
        sid2 = create(mode="team", coordinator="claude", request="plan another review")
        s2 = wait_any(sid2)
        assert not [t for t in s2["tasks"] if t["agent"] == "agy"]           # no call wasted on agy
        assert any(e["type"] == "agent.unavailable" for e in events(sid2))
        assert len(server.adapter.calls) > n
    finally:
        c.delete("/api/agents/limits/agy", headers=H)
    assert c.get("/api/agents/limits", headers=H).json() == {}


def test_retry_runs_one_failed_call_again_without_restarting():
    sid = create(mode="direct", coordinator="codex", request="[fixture:fail-codex] count the units")
    s = wait_any(sid)
    assert s["status"] == "failed"
    first = s["tasks"][0]
    n = len(s["tasks"])
    r = c.post(f"/api/sessions/{sid}/tasks/{first['id']}/retry", json={"agent": "claude"}, headers=H)
    assert r.status_code == 200 and r.json()["agent"] == "claude"
    time.sleep(0.3)
    s = wait_idle(sid)
    s = c.get(f"/api/sessions/{sid}", headers=H).json()
    new = s["tasks"][n:]
    assert [t["agent"] for t in new] == ["claude"] and new[0]["status"] == "completed"
    assert new[0]["step_key"].startswith("direct-retry-")
    brief = next(b for _, tid, b in calls_for(sid) if tid == new[0]["id"])["objective"]
    assert "second attempt" in brief and "Complete the session request" in brief
    assert s["status"] == "completed_unverified" and s["outcome"]["final_task"] == new[0]["id"]
    assert not any("failed" in u for u in s["outcome"]["unresolved"])
    assert any(e["type"] == "retry.requested" for e in events(sid))
    r = c.post(f"/api/sessions/{sid}/tasks/{new[0]['id']}/retry", json={}, headers=H)
    assert r.status_code == 400                                            # a finished call is not re-run


def test_retried_workstream_updates_the_final_answer():
    sid = create(mode="team", coordinator="claude", request="[fixture:fail-agy] plan the policy review")
    s = wait_any(sid)
    failed = next(t for t in s["tasks"] if t["agent"] == "agy" and t["step_key"] == "team-w2")
    assert failed["status"] == "failed" and failed["outcome"]["error"] == "FIXTURE failure"   # the card says why
    r = c.post(f"/api/sessions/{sid}/tasks/{failed['id']}/retry", json={"agent": "codex"}, headers=H)
    assert r.status_code == 200
    time.sleep(0.3)
    wait_idle(sid)
    s = c.get(f"/api/sessions/{sid}", headers=H).json()
    steps = [t["step_key"] for t in s["tasks"]]
    assert any(k.startswith("team-w2-retry-") for k in steps) and any(k.startswith("retry-merge-") for k in steps)
    assert s["outcome"]["final_label"] == "updated after a retry"
    assert not [t for t in s["tasks"] if t["step_key"].startswith("team-plan-")]   # nothing restarted


def test_quota_message_parsing():
    from studio.orchestrator import quota_info, short_error
    env = {"transport": "exit_3", "stderr_tail": 'AGY_ERROR: {"short_error":"RESOURCE_EXHAUSTED (code 429): quota. '
                                                 'Resets in 2h5m0s."}'}
    q = quota_info(env)
    assert q and 2 * 3600 + 290 < q["until"] - time.time() <= 2 * 3600 + 300
    assert short_error(env).startswith("RESOURCE_EXHAUSTED")
    assert quota_info({"transport": "exit_1", "stderr_tail": "Traceback: KeyError"}) is None
    assert 500 < quota_info({"transport": "exit_1", "error": "429 Too Many Requests: rate limit"})["until"] - time.time() <= 600
    assert quota_info({"task_status": "done", "stderr_tail": "rate limit"}) is None


def test_quota_is_not_inferred_from_an_answer_or_a_normal_run():
    from studio.orchestrator import quota_info
    assert quota_info({"transport": "ok", "task_status": "partial", "stderr_tail": "429 rate limit"}) is None
    assert quota_info({"transport": "exit_1", "result_text": "The API has a rate limit of 10/s",
                       "stderr_tail": "rate limit"}) is None
    q = quota_info({"transport": "exit_3", "stderr_tail": "RESOURCE_EXHAUSTED code 429. Resets in 9999h0m0s"})
    assert q["until"] - time.time() <= 7 * 86400 + 1                     # capped at a week


def test_models_report_each_agents_own_default_model_and_effort(tmp_path, monkeypatch):
    """The header shows every agent's model and effort; with nothing chosen, the agent's own configured default."""
    import json as _j
    from studio import config as _c, models as _m
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude" / "settings.json").write_text(_j.dumps({"model": "opus", "effortLevel": "xhigh"}), encoding="utf-8")
    (tmp_path / ".codex").mkdir()
    (tmp_path / ".codex" / "config.toml").write_text('model = "gpt-x"\nmodel_reasoning_effort = "high"\n', encoding="utf-8")
    (tmp_path / ".gemini" / "antigravity-cli").mkdir(parents=True)
    (tmp_path / ".gemini" / "antigravity-cli" / "settings.json").write_text(_j.dumps({"model": "Gemini 4 Argon (High)"}), encoding="utf-8")
    monkeypatch.setattr(_c, "HOME", tmp_path)
    monkeypatch.setenv("STUDIO_TEST_FIXTURES", "1")
    c = _m.catalog()
    assert (c["claude"]["own_model"], c["claude"]["own_effort"]) == ("opus", "xhigh")
    assert (c["codex"]["own_model"], c["codex"]["own_effort"]) == ("gpt-x", "high")
    assert (c["agy"]["own_model"], c["agy"]["own_effort"]) == ("Gemini 4 Argon (High)", "high")
    (tmp_path / ".claude" / "settings.json").write_text(_j.dumps({"effortLevel": "bogus"}), encoding="utf-8")
    assert _m.catalog()["claude"]["own_effort"] is None


# ---------------------------------------------------------------- lighter effort in group chat (05-Nov)
def test_group_chat_turns_use_the_chat_profile_but_work_calls_do_not():
    """05-Nov: agy took 120-161 s per group-chat reply at High effort; chat turns go to low, work keeps its own."""
    try:
        sid = create(request="صباح الخير يا رجالة")
        wait_any(sid)
        turns = {sp["agent"]: sp for sp in specs_for(sid) if sp["task_id"] in
                 {t["id"] for t in c.get(f"/api/sessions/{sid}", headers=H).json()["tasks"] if t["step_key"].startswith("group-")}}
        assert turns["agy"]["effort"] == "low" and turns["agy"]["model"] == ""
        assert turns["claude"]["effort"] == "" and turns["codex"]["effort"] == ""
        ev = [e for e in events(sid) if e["type"] == "assignment.dispatched" and e["recipient"] == "agy"][-1]
        assert ev["meta"]["effort"] == "low"
        # a work call to agy keeps its own effort
        sid2 = create(mode="direct", coordinator="agy", request="Count to three.")
        wait_any(sid2)
        assert specs_for(sid2)[-1]["effort"] == ""
        # the conversation's own choice wins over the chat profile
        sid3 = create(request="صباح الخير يا رجالة", settings={"agent_models": {"agy": {"model": "", "effort": "high"}}})
        wait_any(sid3)
        assert [sp for sp in specs_for(sid3) if sp["agent"] == "agy"][-1]["effort"] == "high"
        # the toggle turns it off
        assert c.put("/api/settings", json={"chat_fast_replies": False}, headers=H).status_code == 200
        sid4 = create(request="صباح الخير يا رجالة")
        wait_any(sid4)
        assert [sp for sp in specs_for(sid4) if sp["agent"] == "agy"][-1]["effort"] == ""
        assert c.put("/api/settings", json={"chat_fast_models": {"agy": {"model": "", "effort": "ultra"}}}, headers=H).status_code == 400
    finally:
        c.put("/api/settings", json={"chat_fast_replies": True}, headers=H)


# ---------------------------------------------------------------- standing mandate (07-Nov: "ليه توقفتوا عن العمل")
def test_standing_mandate_turns_into_work_turns_until_everyone_is_done():
    sid = create(request="كملوا الشغل ومعاكم كل الصلاحيات [fixture:partial]",
                 settings={"confirm_calls": 99, "modes": {"claude": "work", "codex": "work", "agy": "work"}},
                 unenforced_ack=True)
    s = wait_any(sid)
    s = wait_idle(sid)
    work = [t for t in s["tasks"] if "-work" in t["step_key"]]
    assert {t["agent"] for t in work} == {"claude", "codex", "agy", "hermes", "kimi"} and len(work) == 5
    assert all(t["perm_mode"] == "full" for t in work), "08-Nov: work turns run with full access"
    ev = [e for e in events(sid) if e["type"].startswith("mandate.")]
    assert ev[0]["type"] == "mandate.granted" and ev[-1]["type"] == "mandate.ended"
    assert ev[-1]["meta"]["reason"] == "all_finished" and ev[-1]["meta"]["rounds"] == 1
    briefs = {tid: b["objective"] for _, tid, b in calls_for(sid)}
    assert all("STANDING MANDATE" in briefs[t["id"]] for t in work)
    assert s["live"]["mandate"] is None


def test_standing_mandate_stops_at_the_round_limit():
    sid = create(request="لا تتوقفوا [fixture:partial] [fixture:keep-codex]",
                 settings={"confirm_calls": 99, "mandate_max_rounds": 2})
    wait_any(sid)
    s = wait_idle(sid)
    work = sorted([t for t in s["tasks"] if "-work" in t["step_key"]], key=lambda t: t["created"])
    assert len(work) == 6 and [t["agent"] for t in work[5:]] == ["codex"]
    end = [e for e in events(sid) if e["type"] == "mandate.ended"][-1]
    assert end["meta"]["reason"] == "max_rounds" and end["meta"]["status"]["codex"] == "partial"


def test_no_mandate_without_tarek_saying_so():
    sid = create(request="صباح الخير [fixture:partial]")
    wait_any(sid)
    s = wait_idle(sid)
    assert not [t for t in s["tasks"] if "-work" in t["step_key"]]
    assert not [e for e in events(sid) if e["type"].startswith("mandate.")]
    from studio.orchestrator import MANDATE
    assert MANDATE.search("طيب يلا نفذوا") and MANDATE.search("keep going, don't stop")
    assert not MANDATE.search("صباح الخير يا شباب")


def test_mandate_runs_a_work_round_even_when_the_chat_replies_say_done():
    # 08-Nov: "يلا نفذوا" got three chat replies marked done and the mandate ended with 0 work rounds
    sid = create(request="يلا نفذوا بسرعة", settings={"confirm_calls": 99})
    wait_any(sid)
    s = wait_idle(sid)
    work = [t for t in s["tasks"] if "-work" in t["step_key"]]
    assert {t["agent"] for t in work} == {"claude", "codex", "agy", "hermes", "kimi"}
    end = [e for e in events(sid) if e["type"] == "mandate.ended"][-1]
    assert end["meta"]["reason"] == "all_finished" and end["meta"]["rounds"] == 1
    from studio.orchestrator import MANDATE
    assert MANDATE.search("نفسي اعرف ليه بتقفوا برغم عدم اكمال المهمة")


def test_ux_improvements_partial_artifacts_parallel_folders_and_agy_voice(tmp_path):
    # 1. agy speaks when @agy is mentioned or voice_agy_speaks is enabled
    sid = create(request="@agy صباح الخير يا شباب", spoken=True)
    wait_any(sid)
    s = wait_idle(sid)
    agy_tasks = [t for t in s["tasks"] if t["agent"] == "agy"]
    assert agy_tasks and all("written" not in (t["role"] or "") for t in agy_tasks)

    # 2. parallel calls of the same agent get isolated workspace folders
    runner = server.mgr.runner(sid)
    p1 = runner.native_plan("claude", "full", "workstream 1", "main")
    p2 = runner.native_plan("claude", "full", "workstream 2", "main")
    assert p1["folder"] != p2["folder"]
    assert "parallel" in str(p2["folder"])

    # 3. partial artifacts created in workspace before timeout/cancel are recovered
    ws = tmp_path / "ws_partial"
    ws.mkdir()
    t0 = time.time()
    draft = ws / "partial_draft.md"
    draft.write_text("# Draft before timeout", encoding="utf-8")
    runner.register_artifacts(agy_tasks[0]["id"], "agy", {"workspace": str(ws), "artifacts": []},
                              started=t0, status="timeout")
    arts = c.get(f"/api/sessions/{sid}", headers=H).json()["artifacts"]
    assert any(a["name"] == "partial_draft.md" and a["kind"] == "partial file" for a in arts)
