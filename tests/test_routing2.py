"""Routing and collaboration efficiency (09-Nov-2026): simple requests are not sent to the whole team, pictures are context
not material, roles are separate from providers, an agent out of quota is not chosen, the standing-mandate word is ignored
in quotes, negations and examples, dependent workstreams wait for their inputs, and rounds stop when nothing changes."""
from test_studio import H, c, calls_for, create, events, server, wait  # noqa: F401
from studio import router
from studio.orchestrator import mandate_requested


def test_a_simple_request_does_not_invoke_the_whole_team():
    r = router.decide("اكتب ايميل قصير لأحمد عن ميعاد الاجتماع")
    assert r["pattern"] == "direct" and r["participants"] == ["claude"]
    assert any("one agent is enough" in x for x in r["reasons"])
    assert r["members"] == ["claude", "codex", "agy", "hermes", "kimi"]           # the others stay reachable with Everyone / @name
    assert router.decide("what do you all think about the plan?")["pattern"] == "group"   # asked the team: all answer


def test_a_pasted_picture_is_context_not_material_to_review():
    pic = [{"name": "pasted-20261109-091503-1.png", "path": "x.png"}]
    assert router.decide("عايز dolby يفضل على وضع movie", attachments=pic)["pattern"] == "direct"
    sheet = [{"name": "sales.xlsx", "path": "sales.xlsx"}]
    assert router.decide("check this", attachments=sheet)["pattern"] == "review"


def test_roles_are_settings_not_assumptions_and_quota_is_respected():
    r = router.decide("draft the executive memo", roles={"writer": "codex"})
    assert r["coordinator"] == "codex"
    r = router.decide("draft the executive memo", unavailable=["claude"])
    assert r["coordinator"] != "claude" and any("out of quota" in x for x in r["reasons"])
    r = router.decide("analyse and recommend options for the plan", roles={"reviewer": "agy"})
    assert r["pattern"] == "review" and r["verifier"] == "agy"
    # Tarek's own choice always wins over Auto
    assert router.decide("hello team", mode="direct", coordinator="codex")["participants"] == ["codex"]


def test_the_mandate_word_counts_only_as_a_real_request():
    assert mandate_requested("كملوا لحد ما تخلصوا")
    assert not mandate_requested("مش عايزكم تكملوا دلوقتي")
    assert not mandate_requested('لو كتبت "كملوا" يبقى ابدأوا')
    assert not mandate_requested("مثلا لما اقول كملوا بيشتغلوا")
    assert not mandate_requested("don't keep going after the draft")


def test_dependent_workstreams_wait_for_their_inputs():
    sid = create(request="Build the report [fixture:deps]", mode="team")
    wait(sid)
    disp = [e for e in events(sid) if e["type"] == "assignment.dispatched"]
    w1 = next(e for e in disp if e["meta"]["step"] == "team-w1")
    w2 = next(e for e in disp if e["meta"]["step"] == "team-w2")
    done_w1 = next(e for e in events(sid) if e["type"].startswith("task.") and e.get("task_id") == w1["task_id"]
                   and e["type"] != "task.queued")
    assert w2["seq"] > done_w1["seq"], "the dependent workstream started only after the one it needs had finished"
    obj = next(b["objective"] for _, tid, b in calls_for(sid) if tid == w2["task_id"])
    assert "Result you depend on" in obj and "FIXTURE-ANSWER-CODEX" in obj
    assert any(e["type"] == "plan.wave" for e in events(sid))


def test_rounds_stop_when_they_no_longer_change_anything():
    sid = create(request="Discuss the plan [fixture:object] in 6 rounds", mode="discussion",
                 settings={"confirm_calls": 99, "max_rounds": 0})
    wait(sid, timeout=60)
    stalled = [e for e in events(sid) if e["type"] == "discussion.stalled"]
    assert stalled and stalled[0]["meta"]["open"], "open disagreements are listed, not hidden"
    rounds_run = {e["round"] for e in events(sid) if e["type"] == "round.completed"}
    assert max(rounds_run) < 6
