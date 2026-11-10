"""tools/studio_ctl.py, the Agent Studio remote control Hermes uses from Telegram (Tarek, 10-Nov-2026: "use it also in
controlling all the agent studio activities"). Run: cd tests && python -m pytest -q -p no:cacheprovider test_studio_ctl.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import studio_ctl as S  # noqa: E402


def test_messages_show_tarek_and_the_agents_without_the_result_contract():
    evs = [{"type": "user.message", "recipient": "kimi", "body": {"text": "@Kimi hi"}},
           {"type": "output.chunk", "body": {"text": "noise"}},
           {"type": "agent.message", "sender": "kimi", "body": {"text": "hello\n```peer-result\n{\"status\": \"done\"}\n```"}},
           {"type": "run.halted", "meta": {"note": "Stopped here"}}]
    assert S.messages(evs, 0) == ["[Tarek → kimi] @Kimi hi", "[kimi] hello", "[Studio] Stopped here"]
    assert S.messages(evs, 1) == ["[Studio] Stopped here"]


def test_short_trims_long_text_and_busy_reads_status_and_live():
    assert S.short("x" * 50, 10) == "x" * 9 + "…"
    assert S.is_busy({"status": "running"}) and S.is_busy({"status": "completed", "live": {"busy": True}})
    assert not S.is_busy({"status": "completed", "live": {"busy": False}})


def test_every_member_can_be_addressed():
    assert set(S.AGENTS) == {"claude", "codex", "agy", "hermes", "kimi", "deepseek"}


def test_resolve_picks_last_an_id_part_or_a_title_word():
    st = S.Studio.__new__(S.Studio)
    st.sessions = lambda: [{"id": "20261110-1-aaaaaa", "title": "Redmi server", "updated": "2"},
                           {"id": "20261110-2-bbbbbb", "title": "Grade deck", "updated": "5"}]
    assert st.resolve("last") == "20261110-2-bbbbbb"
    assert st.resolve("aaaa") == "20261110-1-aaaaaa" and st.resolve("redmi") == "20261110-1-aaaaaa"
    try:
        st.resolve("20261110")
    except SystemExit as e:
        assert "matches 2" in str(e)
    else:
        raise AssertionError("an ambiguous id must be refused")
