"""07-Nov: an open question to the group is answered in parallel, then a short reaction round (fixtures only)."""
import json

from test_studio import H, c, calls_for, create, events, server, wait  # noqa: F401

from studio.orchestrator import OPEN_QUESTION


def wait_any(sid, timeout=40):
    return wait(sid, until={"verified", "completed_unverified", "partial", "blocked", "failed", "cancelled",
                            "interrupted", "checked_with_gaps"}, timeout=timeout)


def test_open_question_regex():
    assert OPEN_QUESTION.search("من رأيكم كيف نطور agent studio وايه هي الميزات")
    assert OPEN_QUESTION.search("what do you all think?")
    assert not OPEN_QUESTION.search("صباح الخير يا رجالة")


def test_open_question_runs_in_parallel_then_reacts():
    sid = create(request="صباح الخير يا شباب، من رأيكم ايه التحسينات اللي لازم تتعمل؟")
    s = wait_any(sid)
    first = [t for t in s["tasks"] if t["step_key"].startswith("group-") and "-react-" not in t["step_key"]
             and "-reply" not in t["step_key"]]
    react = sorted([t for t in s["tasks"] if "-react-" in t["step_key"]], key=lambda t: t["created"])
    assert len(first) == 3 and {t["agent"] for t in first} == {"claude", "codex", "agy"}
    assert any(e["type"] == "group.parallel" for e in events(sid))
    briefs = {tid: json.dumps(b, ensure_ascii=False) for _, tid, b in calls_for(sid)}
    toks = {t["agent"]: f"FIXTURE-ANSWER-{t['agent'].upper()}-{t['id'][-4:]}" for t in first}
    for a, b in (("claude", "agy"), ("agy", "claude")):   # 07-Nov: Claude and agy answer at once, blind to each other
        t = next(t for t in first if t["agent"] == a)
        assert toks[b] not in briefs[t["id"]]
    cx = next(t for t in first if t["agent"] == "codex")      # Codex follows them and hears both
    assert toks["claude"] in briefs[cx["id"]] and toks["agy"] in briefs[cx["id"]]
    assert 1 <= len(react) <= 2
    assert all(tok in briefs[react[0]["id"]] for tok in toks.values()), "the reaction round hears everyone"
    assert all(r["started"] >= max(t["ended"] for t in first) for r in react)
