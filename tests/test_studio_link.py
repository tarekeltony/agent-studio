"""tools/studio_link.py, the laptop side of Tarek's phone app (10-Nov-2026). The browser side was verified end to end
through the real relays (Chrome and an Android 14 emulator); these checks cover the envelope and the guards.
Run: cd tests && python -m pytest -q -p no:cacheprovider test_studio_link.py"""
import base64, secrets, sys, time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import studio_link as L  # noqa: E402

SECRET = {"topic": "as/" + secrets.token_hex(16), "key": base64.b64encode(secrets.token_bytes(32)).decode()}


def test_the_envelope_round_trips_and_binds_the_channel():
    box = L.Box(SECRET)
    sealed = box.seal("c", {"op": "ping", "t": 1})
    assert b"ping" not in base64.b64decode(sealed)                       # the relay never sees plain text
    assert box.open("c", sealed) == {"op": "ping", "t": 1}
    with pytest.raises(Exception):
        box.open("s", sealed)                                              # a command cannot be replayed as state
    other = L.Box({**SECRET, "key": base64.b64encode(secrets.token_bytes(32)).decode()})
    with pytest.raises(Exception):
        other.open("c", sealed)                                            # another key cannot read or forge it


class _Msg:
    def __init__(self, payload):
        self.payload = payload


def test_old_or_repeated_commands_are_refused(monkeypatch):
    link = L.Link("http://127.0.0.1:1", SECRET)
    ran = []
    monkeypatch.setattr(link, "run_cmd", lambda cmd: ran.append(cmd["id"]))
    monkeypatch.setattr(L.threading, "Thread", lambda target, args, daemon: type("T", (), {"start": lambda s: target(*args)})())
    now = time.time() * 1000
    fresh = link.box.seal("c", {"id": "a", "t": now, "op": "ping"})
    link.on_message(None, None, _Msg(fresh))
    link.on_message(None, None, _Msg(fresh))                               # replay
    link.on_message(None, None, _Msg(link.box.seal("c", {"id": "b", "t": now - 300_000, "op": "ping"})))   # 5 min old
    link.on_message(None, None, _Msg(b"not even base64 !!"))               # noise on the topic
    assert ran == ["a"]


def test_the_phone_sees_messages_and_steps_not_internal_noise():
    assert L.slim_event({"type": "output.chunk", "body": {"text": "x"}}) is None
    m = L.slim_event({"type": "agent.message", "seq": 4, "sender": "kimi", "recipient": "you",
                      "body": {"text": "done\n```peer-result\n{}\n```"}})
    assert m["text"] == "done" and m["sender"] == "kimi" and m["seq"] == 4
    assert L.slim_event({"type": "tool.started", "meta": {"summary": "read file"}})["text"] == "read file"


def test_the_app_starts_the_link_only_for_the_real_data_folder():
    src = (Path(__file__).resolve().parents[1] / "run_studio.py").read_text(encoding="utf-8")
    assert "def start_phone_link" in src and 'STUDIO_LINK' in src and "real.resolve()" in src
