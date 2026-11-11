"""Conversations name and file themselves (11-Nov-2026, Tarek: "نفذ - عايزه تلقائى بالكامل").
Run: cd tests && python -m pytest -q -p no:cacheprovider test_autoname.py"""
import json
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("STUDIO_DATA", tempfile.mkdtemp(prefix="as_autoname_"))
os.environ.setdefault("STUDIO_TOKEN_OVERRIDE", "test-token")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fastapi.testclient import TestClient  # noqa: E402

from studio import autoname, server  # noqa: E402

H = {"X-Studio-Token": "test-token"}
store = server.store


class Fake:
    """Stands in for the agent call: returns a fixed reply and remembers the prompts it was given."""
    def __init__(self, reply, transport="ok"):
        self.reply, self.transport, self.prompts = reply, transport, []

    def start(self, spec, on_event):
        self.prompts.append(spec.brief["objective"])
        assert spec.model == "haiku" and spec.agent == "claude" and spec.no_native_history
        env = {"transport": self.transport, "result_text": self.reply}
        return type("H", (), {"wait": lambda _s: env})()


def convo(first='"D:\\Consultant Projects\\Floward\\Ops" اريد العمل على هيكلة قسم العمليات', sensitive=False, n_user=1, fixture=False):
    sid = store.create_session(first[:60], "direct", "claude", "persist", sensitive, {}, fixture=fixture)
    sid = sid if isinstance(sid, str) else sid["id"]
    for i in range(n_user):
        store.add_event(sid, "user.message", sender="you", body={"text": first if i == 0 else f"follow up {i}"})
    store.add_event(sid, "agent.message", sender="claude", body={"text": "Proposed structure for Operations: 5 units."})
    return sid


def settings(projects=()):
    return {"projects": [{"name": p} for p in projects]}


def run(fake, projects=(), added=None):
    added = [] if added is None else added
    return autoname.run_once(store, fake, lambda: settings(projects), added.append, set()), added


def test_parse_keeps_existing_spelling_and_rejects_bad_titles():
    P = ["Org Design", "Home Devices"]
    assert autoname.parse('ok {"title": "هيكلة قسم العمليات: الحالي والمقترح.", "project": "org design"}', P) == ("هيكلة قسم العمليات: الحالي والمقترح", "Org Design")
    assert autoname.parse('{"title": "Phone as a home server", "project": "Personal Tech"}', P) == ("Phone as a home server", "Personal Tech")
    assert autoname.parse('{"title": "Phone as a home server", "project": "Personal Tech"}', P, allow_new=False) == ("Phone as a home server", "")
    assert autoname.parse('{"title": "D:\\\\Consultant Projects\\\\x", "project": "A"}', P) is None      # a path is not a name
    assert autoname.parse("no json here", P) is None
    assert "\u2014" not in autoname.parse('{"title": "A \u2014 B plan", "project": ""}', P)[0]            # house rule


def test_a_new_conversation_gets_a_title_and_a_project_and_is_not_reordered():
    sid = convo()
    before = store.session(sid)["updated"]
    fake = Fake('{"title": "هيكلة قسم العمليات: الحالي والمقترح", "project": "Org Design"}')
    done, added = run(fake)
    assert done == sid and added == ["Org Design"]
    s = store.session(sid)
    assert (s["title"], s["project"], s["updated"]) == ("هيكلة قسم العمليات: الحالي والمقترح", "Org Design", before)
    assert "Existing folders: (none yet)" in fake.prompts[0] and "هيكلة قسم العمليات" in fake.prompts[0]
    assert run(fake)[0] != sid                                           # not asked again straight away


def test_his_own_name_and_project_are_never_changed():
    c = TestClient(server.app)
    sid = convo()
    assert c.patch(f"/api/sessions/{sid}", json={"title": "اسمي أنا"}, headers=H).status_code == 200
    run(Fake('{"title": "Something else", "project": "Org Design"}'), ["Org Design"])
    s = store.session(sid)
    assert s["title"] == "اسمي أنا" and s["project"] == "Org Design"      # project was free, so it was filed
    sid2 = convo()
    c.patch(f"/api/sessions/{sid2}", json={"project": "Mine"}, headers=H)
    run(Fake('{"title": "A clear new title here", "project": "Org Design"}'), ["Org Design", "Mine"])
    s2 = store.session(sid2)
    assert s2["project"] == "Mine" and s2["title"] == "A clear new title here"


def test_sensitive_test_and_running_conversations_are_never_sent():
    fake = Fake('{"title": "Should not be used", "project": "X"}')
    for sid in (convo(sensitive=True), convo(fixture=True)):
        assert not autoname.due(store.session(sid), store.events(sid), set())
    live = convo()
    assert not autoname.due(store.session(live), store.events(live), {live})
    assert autoname.run_once(store, fake, lambda: {"auto_organize": False}, lambda n: None, set()) is None and not fake.prompts


def test_a_failed_call_changes_nothing_and_stops_after_three_tries():
    sid = convo(first="plain request about something")
    title = store.session(sid)["title"]
    bad = Fake("sorry", transport="ok")
    for _ in range(4):
        autoname.run_once(store, bad, lambda: settings(), lambda n: None, set())
    s = store.session(sid)
    assert s["title"] == title and not s.get("project") and autoname.marker(s)["fails"] == 3
    assert not autoname.due(s, store.events(sid), set())


def test_the_title_is_refreshed_only_after_the_conversation_grows():
    sid = convo(first="short question about leave policy")
    run(Fake('{"title": "Leave policy question answered", "project": "Policies"}'))
    s, evs = store.session(sid), store.events(sid)
    assert not autoname.due(s, evs, set())
    for i in range(3):
        store.add_event(sid, "user.message", sender="you", body={"text": f"now about travel {i}"})
    assert autoname.due(store.session(sid), store.events(sid), set())
    run(Fake('{"title": "Leave and travel policy review", "project": "Other"}'), ["Policies"])
    s = store.session(sid)
    assert s["title"] == "Leave and travel policy review" and s["project"] == "Policies"   # the project is set once


def test_the_switch_and_the_backfill_route():
    c = TestClient(server.app)
    assert c.put("/api/settings", json={"auto_organize": False}, headers=H).json()["auto_organize"] is False
    assert c.get("/api/organize", headers=H).json()["enabled"] is False
    assert c.put("/api/settings", json={"auto_organize": True}, headers=H).json()["auto_organize"] is True
    assert c.post("/api/organize/backfill", headers=H).json()["backfill"] is True
    autoname.state["backfill"] = False
    js = (Path(__file__).resolve().parents[1] / "web" / "v3.js").read_text(encoding="utf-8")
    assert "sw('auto_organize', d.auto_organize !== false" in js


def test_the_folder_is_chosen_by_subject_not_because_it_is_the_only_one():
    # 11-Nov first real run: with one folder, a phone question and two chats about the agents were filed into it
    p = autoname.prompt("request", [], "result", ["Operations Design"])
    assert "decided by its SUBJECT only" in p and "is NOT a reason" in p and "a wrong folder is worse than a new one" in p
