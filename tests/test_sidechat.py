"""Private side chat with one agent (11-Nov-2026, Tarek: "ارد على كل موديل بشكل برايفيت بدون ما اغير سياق المحادثة").
Run: cd tests && python -m pytest -q -p no:cacheprovider test_sidechat.py"""
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("STUDIO_DATA", tempfile.mkdtemp(prefix="as_side_"))
os.environ.setdefault("STUDIO_TOKEN_OVERRIDE", "test-token")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fastapi.testclient import TestClient  # noqa: E402

from studio import server, sidechat, taskstate  # noqa: E402

H = {"X-Studio-Token": "test-token"}
store = server.store


class Fake:
    def __init__(self, reply="فهمت: الرقم 135 يخص الموقع المقترح فقط.", transport="ok"):
        self.reply, self.transport, self.specs = reply, transport, []

    def start(self, spec, on_event):
        self.specs.append(spec)
        env = {"transport": self.transport, "result_text": self.reply + "\n```peer-result\n{}\n```"}
        return type("H", (), {"wait": lambda _s: env})()


def convo():
    sid = store.create_session("هيكلة العمليات", "group", "claude", "persist", False, {})
    sid = sid if isinstance(sid, str) else sid["id"]
    store.add_event(sid, "user.message", sender="you", body={"text": "اعرضوا الهيكل الحالي والمقترح"})
    store.add_event(sid, "agent.message", sender="hermes", body={"text": "رقم 135 محتاج تأكيد."})
    return sid


def clean(t):
    return server.PEER_BLOCK_RX.sub("", t).strip()


def test_a_private_note_is_answered_and_stays_out_of_the_conversation():
    sid, fake = convo(), Fake()
    r = server.mgr.runner(sid)
    before = taskstate.render(taskstate.build(store, sid), "full")
    out = sidechat.send(r, fake, "hermes", "الـ 135 ده للموقع المقترح بس، مش الحالي", clean, wait=True)
    assert out == {"ok": True, "queued": False, "at": out["at"]}
    th = sidechat.thread(store, sid, "hermes")
    assert [(w, t) for w, t, _ts, _q in th] == [("you", "الـ 135 ده للموقع المقترح بس، مش الحالي"),
                                                  ("hermes", "فهمت: الرقم 135 يخص الموقع المقترح فقط.")]
    spec = fake.specs[0]
    assert spec.agent == "hermes" and spec.perm_mode == "read" and spec.no_native_history and not spec.resume_session
    assert "PRIVATE side note" in spec.brief["objective"] and "رقم 135 محتاج تأكيد" in spec.brief["objective"]
    # nothing leaked into what everyone shares
    assert taskstate.render(taskstate.build(store, sid), "full") == before
    assert "للموقع المقترح بس" not in r.transcript()
    assert not [e for e in store.events(sid) if e["type"] in ("user.message", "agent.message") and "135 ده" in str(e.get("body"))]


def test_only_that_agent_carries_the_note_into_its_later_work():
    sid = convo()
    sidechat.send(server.mgr.runner(sid), Fake(), "hermes", "ركّز على الرياض بس", clean, wait=True)
    assert "ركّز على الرياض بس" in sidechat.block(store, sid, "hermes") and "Private notes between Tarek and you" in sidechat.block(store, sid, "hermes")
    assert sidechat.block(store, sid, "claude") == "" and sidechat.block(store, sid, "codex") == ""
    src = (Path(__file__).resolve().parents[1] / "studio" / "orchestrator.py").read_text(encoding="utf-8")
    assert "state_block += _side.block(self.store, self.sid, agent)" in src


def test_a_busy_agent_gets_the_note_with_its_next_call_instead_of_a_second_call():
    sid, fake = convo(), Fake()
    store.create_task(sid, "t-busy", "hermes", "member", 1, "s1", "full", 1)
    store.update_task("t-busy", status="running", started=1.0)
    out = sidechat.send(server.mgr.runner(sid), fake, "hermes", "شكراً على المراجعة", clean, wait=True)
    assert out["queued"] is True and not fake.specs
    assert sidechat.thread(store, sid, "hermes")[-1][3] is True and "شكراً على المراجعة" in sidechat.block(store, sid, "hermes")


def test_a_failed_reply_is_recorded_and_the_note_is_kept():
    sid = convo()
    sidechat.send(server.mgr.runner(sid), Fake(reply="", transport="timeout"), "hermes", "note", clean, wait=True)
    assert [e["type"] for e in store.events(sid) if e["type"].startswith("side.")] == ["side.message", "side.failed"]
    assert "note" in sidechat.block(store, sid, "hermes")


def test_the_route_checks_its_input_and_the_page_has_the_buttons():
    c = TestClient(server.app)
    sid = convo()
    assert c.post(f"/api/sessions/{sid}/side", json={"agent": "nobody", "text": "x"}, headers=H).status_code == 400
    assert c.post(f"/api/sessions/{sid}/side", json={"agent": "hermes", "text": "  "}, headers=H).status_code == 400
    assert c.post(f"/api/sessions/{sid}/side", json={"agent": "hermes", "text": "x"}).status_code in (401, 403)
    assert c.post("/api/sessions/none/side", json={"agent": "hermes", "text": "x"}, headers=H).status_code == 404
    for f in ("v3.js", "v3en.js"):
        js = (Path(__file__).resolve().parents[1] / "web" / f).read_text(encoding="utf-8")
        assert 'data-side="${esc(it.agent)}"' in js and 'data-side="${a}"' in js and "function openSide(a)" in js
