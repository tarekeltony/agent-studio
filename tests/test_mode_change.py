"""Changing the way of working INSIDE a conversation (10-Nov-2026, Tarek: "هل بالامكان اضافة امكانية التعديل حتي اثناء
الجلسات مش بس عند بداية الجلسة"). The change applies to his next message; nothing already done changes.
Run: cd tests && python -m pytest -q -p no:cacheprovider test_mode_change.py"""
from test_studio import H, c, create, events, wait  # noqa: F401


def tasks(sid):
    return c.get(f"/api/sessions/{sid}", headers=H).json()["tasks"]


def test_a_chat_becomes_hermes_led_work_from_the_next_message():
    sid = create(mode="group", request="ايه رأيكم في خطة إطلاق المنتج الجديد")
    wait(sid)
    before = {t["id"] for t in tasks(sid)}
    r = c.post(f"/api/sessions/{sid}/mode", json={"mode": "team", "coordinator": "hermes"}, headers=H)
    assert r.status_code == 200, r.text
    assert r.json()["pattern"] == "team" and r.json()["coordinator"] == "hermes"
    s = c.get(f"/api/sessions/{sid}", headers=H).json()
    assert s["settings"]["mode_next"] == {"mode": "team", "coordinator": "hermes"}
    assert {t["id"] for t in tasks(sid)} == before                 # nothing starts by itself
    assert any(e["type"] == "mode.changed" for e in events(sid))
    c.post(f"/api/sessions/{sid}/messages", json={"text": "ابنوا الخطة كاملة بالمسؤوليات والمواعيد", "target": "all",
                                                   "kind": "message"}, headers=H)
    s = wait(sid, timeout=40)
    new = [t for t in tasks(sid) if t["id"] not in before]
    assert any(t["agent"] == "hermes" and "planning" in (t.get("role") or "") for t in new), [(t["agent"], t.get("role")) for t in new]
    assert any(t["agent"] == "hermes" and "integration" in (t.get("role") or "") for t in new)
    assert "mode_next" not in (s["settings"] or {})                # applied once, then gone
    ev = events(sid)
    assert any(e["type"] == "mode.applied" and e["meta"]["coordinator"] == "hermes" for e in ev)
    b = [e for e in ev if e["type"] == "brief.updated" and "request" in e["meta"].get("changed", [])]
    assert b, "the message became the task of the new round"


def test_back_to_chat_continues_as_chat_without_a_plan():
    sid = create(mode="team", coordinator="claude")
    wait(sid, timeout=40)
    before = {t["id"] for t in tasks(sid)}
    assert c.post(f"/api/sessions/{sid}/mode", json={"mode": "group"}, headers=H).status_code == 200
    c.post(f"/api/sessions/{sid}/messages", json={"text": "تمام، رأيكم بسرعة؟", "target": "all", "kind": "message"}, headers=H)
    wait(sid, timeout=40)
    new = [t for t in tasks(sid) if t["id"] not in before]
    assert new and not any("planning" in (t.get("role") or "") for t in new)
    assert c.get(f"/api/sessions/{sid}", headers=H).json()["routing"]["pattern"] == "group"


def test_refused_while_a_reply_runs_and_for_bad_input():
    sid = create(mode="review", coordinator="claude", request="[fixture:slowstart] analyse the units")
    r = c.post(f"/api/sessions/{sid}/mode", json={"mode": "team", "coordinator": "hermes"}, headers=H)
    assert r.status_code == 409 and r.json()["detail"].startswith("busy")
    assert c.post(f"/api/sessions/{sid}/mode", json={"mode": "nonsense"}, headers=H).status_code == 400
    assert c.post(f"/api/sessions/{sid}/mode", json={"mode": "team", "coordinator": "nobody"}, headers=H).status_code == 400
    c.post(f"/api/sessions/{sid}/control", json={"action": "cancel"}, headers=H)
    wait(sid, timeout=40)
