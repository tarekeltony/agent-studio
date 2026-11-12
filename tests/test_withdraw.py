"""Take back a queued message (12-Nov-2026, Tarek: "اضف خيار التراجع عن هذا الامر فى ال Queued"): only while no agent
has received it; it then never reaches an agent (queue, transcript, task state, restart recovery).
Run: cd tests && python -m pytest -q -p no:cacheprovider test_withdraw.py"""
from test_studio import H, c, create, wait  # noqa: F401

from studio import recovery, server, taskstate


def queue(sid, text):
    """A message that waits behind a running reply (the queue is what post_user fills while the team is busy)."""
    r = server.mgr.runner(sid)
    e = r.ev("user.message", kind="user", sender="you", recipient="all", msg_type="message",
             meta={"kind": "message", "has_body": True}, body={"text": text})
    with r.lock:
        r.inbox.append({"target": "all", "kind": "message", "text": text, "reply_to": None, "event_seq": e["seq"]})
    return r, e["seq"]


def test_a_queued_message_is_taken_back_and_never_reaches_an_agent():
    sid = create(mode="direct", coordinator="codex", request="count the units")
    wait(sid)
    r, seq = queue(sid, "do not follow the official template")
    assert c.post(f"/api/sessions/{sid}/messages/{seq}/withdraw", headers=H).json() == {"ok": True}
    assert all(m["event_seq"] != seq for m in r.inbox)
    assert "official template" not in r.transcript()
    st = taskstate.build(server.store, sid)
    assert next(i for i in st["instructions"] if i["seq"] == seq)["status"] == "withdrawn"
    assert all(m["event_seq"] != seq for m in recovery.undelivered(server.store, sid))
    assert c.post(f"/api/sessions/{sid}/messages/{seq}/withdraw", headers=H).status_code == 404   # gone already


def test_too_late_once_an_agent_received_it():
    sid = create(mode="direct", coordinator="codex", request="count the units")
    wait(sid)
    r, seq = queue(sid, "one more thing")
    with r.lock:
        r.inbox[-1]["delivered"] = ["codex"]
    assert c.post(f"/api/sessions/{sid}/messages/{seq}/withdraw", headers=H).status_code == 409
    assert any(m["event_seq"] == seq for m in r.inbox)


def test_the_page_offers_it_only_while_queued():
    from pathlib import Path
    js = (Path(__file__).resolve().parents[1] / "web" / "v3.js").read_text(encoding="utf-8")
    assert 'data-withdraw="${u.seq}"' in js and "case 'user.withdrawn'" in js
    assert "/withdraw`" in js
