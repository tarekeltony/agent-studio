"""Verified Stop and Steer (07-Nov-2026, Tarek: "الإيقاف يمنع أي جولة جديدة حتى تنتهي العمليات الجارية فعليًا").
TEST FIXTURES only. Run: python -m pytest tests -q"""
import time

from test_studio import H, c, calls_for, create, events, wait  # noqa: F401
from test_v2 import wait_any, wait_idle


def until(fn, timeout=25, step=0.1):
    t0 = time.time()
    while time.time() - t0 < timeout:
        v = fn()
        if v:
            return v
        time.sleep(step)
    raise AssertionError("condition not reached")


def ev_of(sid, typ):
    return [e for e in events(sid) if e["type"] == typ]


def sess(sid):
    return c.get(f"/api/sessions/{sid}", headers=H).json()


def work_tasks(s):
    return sorted([t for t in s["tasks"] if "-work" in t["step_key"]], key=lambda t: t["created"])


def test_stop_is_confirmed_only_after_the_process_really_ended():
    sid = create(mode="direct", coordinator="codex", request="[fixture:timeout] [fixture:slowstop] long job")
    until(lambda: any(t["status"] == "running" for t in sess(sid)["tasks"]))
    t0 = time.time()
    c.post(f"/api/sessions/{sid}/control", json={"action": "cancel"}, headers=H)
    s = sess(sid)
    assert s["live"]["stop"]["state"] == "stopping" and s["live"]["stop"]["waiting"]
    assert not ev_of(sid, "control.stopped"), "the stop was confirmed before the process ended"
    done = until(lambda: ev_of(sid, "control.stopped"))[0]
    assert time.time() - t0 >= 1.2, "confirmed before the slow process had ended"
    assert done["meta"]["verified"] is True and done["meta"]["ended"] == s["live"]["stop"]["waiting"]
    s = wait(sid)
    assert s["status"] == "cancelled" and s["live"]["stop"]["state"] == "stopped"
    assert any(t["status"] == "cancelled" for t in s["tasks"])


def test_a_message_sent_while_stopping_waits_for_the_processes_to_end():
    sid = create(mode="direct", coordinator="codex", request="[fixture:timeout] [fixture:slowstop] long job")
    until(lambda: any(t["status"] == "running" for t in sess(sid)["tasks"]))
    c.post(f"/api/sessions/{sid}/control", json={"action": "cancel"}, headers=H)
    c.post(f"/api/sessions/{sid}/messages", json={"text": "ok, now a short answer please", "target": "all"}, headers=H)
    n0 = len(sess(sid)["tasks"])
    stopped = until(lambda: ev_of(sid, "control.stopped"))[0]
    s = until(lambda: (lambda x: x if len(x["tasks"]) > n0 else None)(sess(sid)))
    new = [t for t in s["tasks"]][n0:]
    assert all(t["created"] >= stopped["ts"] for t in new), "a new call started before the stop was confirmed"
    # the follow-up carries the same [fixture:timeout] brief, so stop it too: a second Stop is verified the same way
    until(lambda: any(t["status"] == "running" for t in sess(sid)["tasks"][n0:]))
    c.post(f"/api/sessions/{sid}/control", json={"action": "cancel"}, headers=H)
    until(lambda: len(ev_of(sid, "control.stopped")) == 2)
    wait_idle(sid)


def test_stop_mandate_prevents_the_next_round_until_running_work_ends():
    sid = create(request="كملوا [fixture:partial] [fixture:keep-codex] [fixture:slow-codex]",
                 settings={"confirm_calls": 99, "mandate_max_rounds": 4})
    until(lambda: ev_of(sid, "mandate.round"))
    c.post(f"/api/sessions/{sid}/control", json={"action": "stop_mandate"}, headers=H)
    s = wait_idle(sid, timeout=40)
    work = work_tasks(s)
    assert work and all("-work1-" in t["step_key"] for t in work), "a new work round started after Stop mandate"
    assert all(t["status"] != "running" for t in work)
    end = ev_of(sid, "mandate.ended")[-1]
    assert end["meta"]["reason"] == "stopped" and end["meta"]["processes_ended"] is True
    # default=0: when Stop mandate lands before any work call started, every work call is refused at launch (no task
    # event exists to compare with); the check above already proved none ran and no second round started
    last_task_end = max((e["seq"] for e in events(sid) if e["type"].startswith("task.") and "-work" in (e["task_id"] or "")),
                        default=0)
    assert end["seq"] > last_task_end, "the mandate was reported ended while a work call was still running"
    assert ev_of(sid, "mandate.stopping")[0]["seq"] < end["seq"]


def test_full_stop_during_a_mandate_round_is_verified_and_starts_nothing_new():
    sid = create(request="كملوا [fixture:partial] [fixture:hold-codex]",
                 settings={"confirm_calls": 99, "mandate_max_rounds": 4})
    until(lambda: any("-work" in t["step_key"] and t["agent"] == "codex" and t["status"] == "running"
                      for t in sess(sid)["tasks"]))
    c.post(f"/api/sessions/{sid}/control", json={"action": "cancel"}, headers=H)
    stopped = until(lambda: ev_of(sid, "control.stopped"))[0]
    assert stopped["meta"]["verified"] is True
    s = wait_idle(sid)
    assert s["status"] == "cancelled"
    assert all(t["status"] != "running" for t in s["tasks"])
    assert not [t for t in s["tasks"] if t["created"] > stopped["ts"]], "a call started after the stop"
    assert not [t for t in work_tasks(s) if "-work2-" in t["step_key"]]
    assert ev_of(sid, "mandate.ended")[-1]["meta"]["reason"] == "stopped"


def test_steer_redirects_the_running_mandate_without_ending_it():
    sid = create(request="كملوا [fixture:partial] [fixture:hold-codex]",
                 settings={"confirm_calls": 99, "mandate_max_rounds": 4})
    until(lambda: any("-work1-" in t["step_key"] and t["agent"] == "codex" and t["status"] == "running"
                      for t in sess(sid)["tasks"]))
    until(lambda: all(t["status"] != "running" for t in sess(sid)["tasks"] if t["agent"] != "codex"))
    assert sess(sid)["live"]["mandate"]["agents"]["codex"]["task_status"] == "running"
    r = c.post(f"/api/sessions/{sid}/steer", json={"text": "ركزوا على زرار الإيقاف الأول", "target": "all"}, headers=H)
    assert r.status_code == 200, r.text
    s = wait_idle(sid, timeout=40)
    st = ev_of(sid, "mandate.steered")[0]
    held = [t for t in work_tasks(s) if "-work1-codex" in t["step_key"]][0]
    assert st["meta"]["interrupted"] == [held["id"]] and held["status"] == "cancelled"
    round2 = [t for t in work_tasks(s) if "-work2-" in t["step_key"]]
    assert {t["agent"] for t in round2} == {"claude", "codex", "agy", "hermes", "kimi"}, "a steer gives everyone the new direction"
    briefs = {tid: b["objective"] for _, tid, b in calls_for(sid)}
    assert all("STEER from Tarek" in briefs[t["id"]] and "زرار الإيقاف" in briefs[t["id"]] for t in round2)
    end = ev_of(sid, "mandate.ended")[-1]
    assert end["meta"]["reason"] == "all_finished" and s["status"] != "cancelled"
    assert s["live"]["mandate"] is None and not s["live"]["queued_messages"]


def test_steer_needs_a_running_mandate_and_comes_only_from_tarek():
    sid = create(request="صباح الخير [fixture:partial]")
    wait_any(sid)
    wait_idle(sid)
    r = c.post(f"/api/sessions/{sid}/steer", json={"text": "change direction"}, headers=H)
    assert r.status_code == 409 and "mandate" in r.text
    assert c.post(f"/api/sessions/{sid}/steer", json={"text": "x", "target": "nobody"}, headers=H).status_code == 400
    assert c.post(f"/api/sessions/{sid}/steer", json={"text": "x"}).status_code in (401, 403), "steer needs the app token"
