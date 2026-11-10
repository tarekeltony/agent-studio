"""Old failed attempts leave "Waiting on you" (10-Nov-2026, Tarek: "عايزها تتشال"): by themselves once the conversation
moved on, or by hand. The conversation itself keeps the call.
Run: cd tests && python -m pytest -q -p no:cacheprovider test_inbox_clean.py"""
from test_studio import H, c, create, wait  # noqa: F401


def failed_ids(sid):
    return [f["task_id"] for f in c.get("/api/inbox", headers=H).json()["failed"] if f["session_id"] == sid]


def test_removed_by_hand_but_the_conversation_keeps_the_call():
    sid = create(mode="direct", coordinator="codex", request="[fixture:fail] count the units")
    wait(sid)
    ids = failed_ids(sid)
    assert ids, "a failed call waits on Tarek"
    r = c.post("/api/inbox/dismiss", json={"task_id": ids[0]}, headers=H)
    assert r.status_code == 200 and r.json()["removed"] == 1
    assert ids[0] not in failed_ids(sid)
    tasks = c.get(f"/api/sessions/{sid}", headers=H).json()["tasks"]
    assert any(t["id"] == ids[0] and t["status"] == "failed" for t in tasks)      # nothing deleted
    assert c.post("/api/inbox/dismiss", json={"task_id": "no-such-task"}, headers=H).status_code == 404


def test_leaves_by_itself_once_tarek_writes_again_there():
    sid = create(mode="direct", coordinator="codex", request="[fixture:fail] count the units")
    wait(sid)
    first = failed_ids(sid)
    assert first
    c.post(f"/api/sessions/{sid}/messages", json={"text": "never mind, try something else", "target": "codex",
                                                   "kind": "message"}, headers=H)
    wait(sid)
    assert not set(first) & set(failed_ids(sid))


def test_clear_all_removes_every_listed_attempt():
    for _ in range(2):
        wait(create(mode="direct", coordinator="codex", request="[fixture:fail] count the units"))
    assert c.get("/api/inbox", headers=H).json()["failed"]
    assert c.post("/api/inbox/dismiss", json={"all": True}, headers=H).json()["removed"] >= 2
    assert c.get("/api/inbox", headers=H).json()["failed"] == []
