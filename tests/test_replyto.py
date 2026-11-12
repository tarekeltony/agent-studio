"""The brief quotes the message Tarek is replying to (12-Nov-2026). Run: python -m pytest -q test_replyto.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from studio import replyto  # noqa: E402


def ev(seq, type_, sender, text, msg_type="response"):
    return {"seq": seq, "type": type_, "sender": sender, "msg_type": msg_type, "ts": 0, "body": {"text": text}}


CONVO = [
    ev(1, "agent.message", "codex", "The 38 are 36 Outsourced and 2 Terminated."),
    ev(2, "agent.message", "claude", "Agreed, I will update the map to 836."),
    ev(3, "user.message", "you", "بخصوص اسم CS Excellence هل تتفق؟"),
    ev(4, "agent.message", "agy", "I agree with Quality & Workforce Management."),
    ev(5, "user.message", "you", "لكن الفريق حابب اسم CS Excellence"),
    ev(6, "agent.message", "hermes", "Keep CS Excellence and define its scope.\n```peer-result\n{\"status\":\"done\"}\n```"),
    ev(7, "user.message", "you", "@Claude انا متفق مع رأي هيرميس - انت شايف ايه يا كلود"),
]


def test_tareks_case_quotes_hermes_not_the_old_codex_point():
    lines = replyto.block(CONVO, "claude", 7, CONVO[-1]["body"]["text"])
    text = "\n".join(lines)
    assert "## The message Tarek is replying to" in text and "**Hermes**" in text and "Keep CS Excellence" in text
    assert "36 Outsourced" not in text and "peer-result" not in text


def test_every_spelling_of_a_name_is_recognised():
    for t, a in (("متفق مع هيرميس", "hermes"), ("زي ما هرمس قال", "hermes"), ("رأي كودكس", "codex"), ("agy said", "agy"),
                 ("@Kimi", "kimi"), ("ديب سيك", "deepseek")):
        assert replyto.named(t) == [a], t
    assert replyto.named("اجي بكرة") == []          # Egyptian "I come" is not agy


def test_without_a_name_the_latest_other_reply_is_quoted_once_it_is_newer():
    msg = "موافق على ده"
    found = replyto.targets(CONVO[:-1] + [ev(7, "user.message", "you", msg)], "claude", 7, msg)
    assert [e["sender"] for e in found] == ["hermes"]
    convo = [ev(1, "agent.message", "hermes", "x"), ev(2, "agent.message", "claude", "my answer"), ev(3, "user.message", "you", "ok")]
    assert replyto.targets(convo, "claude", 3, "ok") == []      # he is replying to this agent itself: nothing to add


def test_naming_only_the_addressee_quotes_nothing_extra():
    convo = CONVO[:-1] + [ev(7, "user.message", "you", "@Claude كمل")]
    assert replyto.block(convo, "claude", 7, "@Claude كمل") == []
