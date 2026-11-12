"""A long conversation (more than 5000 events) still gives agents its latest messages (12-Nov-2026, Tarek: "كلود رد
على حاجة تانية خالص ... انا قولت ل كلود اني متفق مع رأي هيرميس"). Store.events() used to return only the oldest 5000.
Run: python -m pytest -q test_long_conversation.py"""
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("STUDIO_DATA", tempfile.mkdtemp(prefix="as_long_"))
os.environ.setdefault("STUDIO_TOKEN_OVERRIDE", "test-token")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from studio import server  # noqa: E402

store = server.store


def test_the_latest_messages_reach_the_transcript_after_5000_events():
    sid = store.create_session("long one", "group", "claude", "persist", False, {})
    sid = sid if isinstance(sid, str) else sid["id"]
    with store.lock:   # 5200 progress events, fast
        for i in range(5200):
            store.meta.execute("INSERT INTO events(id, session_id, seq, ts, type, kind, sender, meta) VALUES(?,?,?,?,?,?,?,?)",
                               (f"{sid}-x{i}", sid, i + 1, 0, "output.chunk", "agent", "claude", "{}"))
        store.meta.commit()
    store.add_event(sid, "user.message", sender="you", body={"text": "but the team likes the name CS Excellence"})
    store.add_event(sid, "agent.message", kind="agent", sender="hermes", body={"text": "Keep CS Excellence and define its scope."})
    store.add_event(sid, "user.message", sender="you", body={"text": "@Claude I agree with Hermes"})
    evs = store.events(sid)
    assert len(evs) == 5203 and evs[-1]["body"]["text"] == "@Claude I agree with Hermes"
    assert len(store.events(sid, limit=10)) == 10                     # an explicit limit still pages
    t = server.mgr.runner(sid).transcript()
    assert "Keep CS Excellence" in t and t.rstrip().endswith("@Claude I agree with Hermes")
