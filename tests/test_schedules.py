"""Scheduled tasks: next-run times, the guards (disabled, pause, no overlap, missed not caught up, per-check and daily
totals, usage limits), run-now and team schedules (09-Nov-2026). Fixture adapters and a temp data folder only; the
scheduler's tick() is driven with a fake clock, the background thread is never started.
Run: cd tests && python -m pytest -q -p no:cacheprovider test_schedules.py"""
import datetime as dt
import sys
import time

from test_studio import H, c, server, wait  # noqa: F401  (same app, same temp data, same token)

from studio import config, schedules, schedules_api  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
assert "AgentStudio" not in str(config.DATA), "tests must run on a temp data folder"

if not any(getattr(rt, "path", "") == "/api/schedules" for rt in server.app.routes):
    _router = schedules_api.make_router(server.store, server.mgr, server.mgr.teams_registry)
    server.app.include_router(_router)
API = getattr(server, "_sched_router", None) or globals().get("_router")


def ok(r, code=200):
    assert r.status_code == code, (r.status_code, r.text)
    return r.json()


def at(y, mo, d, h=0, mi=0, s=0):
    return dt.datetime(y, mo, d, h, mi, s).timestamp()


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


def clean():
    with server.store.lock:
        server.store.meta.execute("DELETE FROM schedules")
        server.store.meta.execute("DELETE FROM schedule_starts")
        server.store.meta.commit()
    schedules.Schedules(server.store).set_paused(False)


class FakeStarts:
    """start_fn that records the call and creates a bare conversation row (no agent call)."""
    def __init__(self, status="created"):
        self.calls, self.status = [], status

    def __call__(self, s, settings, title):
        sid = server.store.create_session(title, "direct", "claude", "persist", False, settings, fixture=True)
        if self.status != "created":
            server.store.update_session(sid, status=self.status)
        self.calls.append((s["id"], settings, title, sid))
        return sid


def body(**kw):
    d = {"name": "Morning digest", "request": "Rewrite this sentence more formally: thanks a lot.", "kind": "conversation",
         "mode": "direct", "coordinator": "claude", "when": {"kind": "daily", "time": "09:00"}, "max_calls": 5}
    d.update(kw)
    return d


def scheduler(t, start_fn=None):
    return schedules.Scheduler(server.store, server.mgr, start_fn, clock=Clock(t),
                               team_registry=server.mgr.teams_registry)


# ---------------------------------------------------------------- next-run computation
def test_next_run_daily_across_midnight():
    w = {"kind": "daily", "time": "00:15"}
    assert schedules.next_run(w, at(2026, 11, 9, 23, 30)) == at(2026, 11, 10, 0, 15)
    w = {"kind": "daily", "time": "23:45"}
    assert schedules.next_run(w, at(2026, 11, 9, 23, 30)) == at(2026, 11, 9, 23, 45)
    assert schedules.next_run(w, at(2026, 11, 9, 23, 45)) == at(2026, 11, 10, 23, 45)     # strictly after
    assert schedules.next_run(w, at(2026, 12, 31, 23, 50)) == at(2027, 1, 1, 23, 45)       # year end


def test_next_run_weekly_across_week_end():
    sunday = dt.date(2026, 11, 15)
    assert sunday.weekday() == 6
    late_sun = at(2026, 11, 15, 23, 30)
    assert schedules.next_run({"kind": "weekly", "weekday": 0, "time": "00:30"}, late_sun) == at(2026, 11, 16, 0, 30)
    assert schedules.next_run({"kind": "weekly", "weekday": 6, "time": "23:00"}, late_sun) == at(2026, 11, 22, 23, 0)
    assert schedules.next_run({"kind": "weekly", "weekday": 6, "time": "23:45"}, late_sun) == at(2026, 11, 15, 23, 45)
    wed = at(2026, 11, 11, 12, 0)
    assert schedules.next_run({"kind": "weekly", "weekday": 1, "time": "08:00"}, wed) == at(2026, 11, 17, 8, 0)


def test_next_run_interval_across_midnight_keeps_cadence():
    w = {"kind": "interval", "hours": 5}
    t = at(2026, 11, 9, 22, 0)
    assert schedules.next_run(w, t) == at(2026, 11, 10, 3, 0)
    # anchored on the previous due time: a run 10 s late keeps the cadence; a long gap lands on the next slot
    assert schedules.next_run(w, t + 10, anchor=t) == at(2026, 11, 10, 3, 0)
    assert schedules.next_run(w, t + 11 * 3600, anchor=t) == t + 15 * 3600


# ---------------------------------------------------------------- validation and routes
def test_validation_errors_are_400_with_a_clear_message():
    clean()
    cases = [({"max_calls": None}, "max_calls is required"), ({"max_calls": 41}, "max_calls must be from 1 to 40"),
             ({"max_calls": 0}, "max_calls must be from 1 to 40"), ({"when": {"kind": "daily", "time": "25:00"}}, "HH:MM"),
             ({"when": {"kind": "weekly", "weekday": 7, "time": "09:00"}}, "weekday"),
             ({"when": {"kind": "interval", "hours": 0}}, "hours must be from 1 to 168"),
             ({"when": {"kind": "monthly"}}, "daily, weekly or interval"), ({"mode": "chaos"}, "mode must be one of"),
             ({"coordinator": "gemini"}, "coordinator must be"), ({"name": ""}, "name"), ({"request": "  "}, "request"),
             ({"kind": "team", "team_id": "t_missing"}, "no team t_missing"), ({"kind": "team"}, "needs team_id")]
    for extra, msg in cases:
        b = body(**extra)
        if extra.get("max_calls", 1) is None:
            b.pop("max_calls")
        r = c.post("/api/schedules", json=b, headers=H)
        assert r.status_code == 400, (extra, r.text)
        assert msg in r.json()["detail"]["message"], (extra, r.json())


def test_routes_create_disabled_list_edit_history_delete():
    clean()
    s = ok(c.post("/api/schedules", json=body(enabled=True), headers=H))
    assert s["enabled"] is False and s["next_run"] is None and s["max_calls"] == 5 and s["history"] == []
    lst = ok(c.get("/api/schedules", headers=H))
    assert lst["paused"] is False and lst["next_runs"] == [] and [x["id"] for x in lst["schedules"]] == [s["id"]]
    e = ok(c.put(f"/api/schedules/{s['id']}", json={"enabled": True, "when": {"kind": "interval", "hours": 2}}, headers=H))
    assert e["enabled"] is True and e["when"] == {"kind": "interval", "hours": 2} and e["next_run"] > time.time() + 7000
    assert e["name"] == "Morning digest" and e["mode"] == "direct"          # untouched fields kept
    lst = ok(c.get("/api/schedules", headers=H))
    assert lst["next_runs"][0]["id"] == s["id"] and lst["next_runs"][0]["at_local"]
    assert c.put(f"/api/schedules/{s['id']}", json={"max_calls": 99}, headers=H).status_code == 400
    assert c.put(f"/api/schedules/{s['id']}", json={"enabled": "yes"}, headers=H).status_code == 400
    off = ok(c.put(f"/api/schedules/{s['id']}", json={"enabled": False}, headers=H))
    assert off["next_run"] is None
    assert ok(c.get(f"/api/schedules/{s['id']}/history", headers=H))["history"] == []
    assert ok(c.post("/api/schedules/pause", json={"paused": True}, headers=H)) == {"paused": True}
    assert ok(c.get("/api/schedules", headers=H))["paused"] is True
    assert c.post("/api/schedules/pause", json={"paused": "no"}, headers=H).status_code == 400
    ok(c.post("/api/schedules/pause", json={"paused": False}, headers=H))
    ok(c.delete(f"/api/schedules/{s['id']}", headers=H))
    assert c.delete(f"/api/schedules/{s['id']}", headers=H).status_code == 404
    assert c.get(f"/api/schedules/{s['id']}/history", headers=H).status_code == 404
    assert c.put("/api/schedules/sch_nope", json={"name": "x"}, headers=H).status_code == 404
    assert c.get("/api/schedules").status_code == 401                     # the app's auth covers these routes


# ---------------------------------------------------------------- guards on the scheduled path
def test_disabled_and_paused_schedules_never_start():
    clean()
    t0 = at(2026, 11, 9, 8, 0)
    fake = FakeStarts()
    sc = scheduler(t0, fake)
    s = sc.create(body())
    sc.clock.t = at(2026, 11, 9, 9, 0, 5)
    assert sc.tick() == [] and fake.calls == []                            # disabled: nothing, not even history
    sc.clock.t = t0
    sc.edit(s["id"], {"enabled": True})
    assert sc.db.get(s["id"])["next_run"] == at(2026, 11, 9, 9, 0)
    sc.set_paused(True)
    sc.clock.t = at(2026, 11, 9, 9, 0, 5)
    out = sc.tick()
    assert [e["outcome"] for e in out] == ["skipped: all schedules are paused"] and fake.calls == []
    assert sc.db.get(s["id"])["next_run"] == at(2026, 11, 10, 9, 0)
    sc.set_paused(False)
    sc.clock.t += 60
    assert sc.tick() == [] and fake.calls == []                            # the paused slot is not caught up later


def test_due_schedule_starts_exactly_one_conversation_with_the_cap():
    clean()
    sc = scheduler(at(2026, 11, 9, 8, 0))
    s = sc.create(body(max_calls=3, project="Digest"))
    sc.edit(s["id"], {"enabled": True})
    sc.clock.t = at(2026, 11, 9, 9, 0, 10)
    out = sc.tick()
    assert [e["outcome"] for e in out] == ["started"]
    sid = out[0]["session_id"]
    assert sc.tick() == []                                                 # same check again: no second start
    ses = wait(sid)
    assert ses["settings"]["max_calls_hard"] == 3 and ses["settings"]["confirm_calls"] == 3
    assert ses["sensitive"] in (0, False) and ses["retention"] == "persist" and ses["project"] == "Digest"
    assert ses["title"] == "Morning digest (scheduled 2026-11-09 09:00 AM)"   # 11-Nov: 12-hour (Tarek)
    assert ses["settings"]["scheduled"]["schedule_id"] == s["id"]
    row = sc.db.get(s["id"])
    assert row["last_session"] == sid and row["last_status"] == "started" and row["next_run"] == at(2026, 11, 10, 9, 0)
    titles = [x for x in server.store.sessions(limit=1000) if x["title"].startswith("Morning digest (scheduled")]
    assert len(titles) == 1


def test_no_overlap_while_the_previous_run_still_works():
    clean()
    fake = FakeStarts()
    sc = scheduler(at(2026, 11, 9, 8, 0), fake)
    s = sc.create(body(when={"kind": "interval", "hours": 1}))
    sc.edit(s["id"], {"enabled": True})                                    # next: 09:00
    sc.clock.t = at(2026, 11, 9, 9, 0, 1)
    assert [e["outcome"] for e in sc.tick()] == ["started"]
    first = fake.calls[0][3]
    sc.clock.t = at(2026, 11, 9, 10, 0, 1)
    assert [e["outcome"] for e in sc.tick()] == ["skipped: previous run still working"]
    server.store.update_session(first, status="verified")
    server.mgr.runner(first).busy = True                                   # the runner still busy finishing up
    sc.clock.t = at(2026, 11, 9, 11, 0, 1)
    assert [e["outcome"] for e in sc.tick()] == ["skipped: previous run still working"]
    server.mgr.runner(first).busy = False
    sc.clock.t = at(2026, 11, 9, 12, 0, 1)
    assert [e["outcome"] for e in sc.tick()] == ["started"] and len(fake.calls) == 2
    h = ok(c.get(f"/api/schedules/{s['id']}/history", headers=H))["history"]
    assert [x["outcome"] for x in h][:2] == ["started", "skipped: previous run still working"]


def test_missed_runs_are_not_caught_up():
    clean()
    fake = FakeStarts()
    sc = scheduler(at(2026, 11, 9, 8, 0), fake)
    s = sc.create(body())
    sc.edit(s["id"], {"enabled": True})                                    # due 09-Nov 09:00
    sc.clock.t = at(2026, 11, 11, 10, 0)                                   # the app was closed for two days
    out = sc.tick()
    assert [e["outcome"] for e in out] == ["missed"] and fake.calls == []
    assert out[0]["due"] == at(2026, 11, 9, 9, 0)
    assert sc.db.get(s["id"])["next_run"] == at(2026, 11, 12, 9, 0)       # the next normal time, not today's 09:00
    sc.clock.t += 30
    assert sc.tick() == []
    sc.clock.t = at(2026, 11, 12, 9, 0, 20)
    assert [e["outcome"] for e in sc.tick()] == ["started"]


def test_at_most_three_starts_per_check_and_24_per_day():
    clean()
    fake = FakeStarts(status="verified")
    sc = scheduler(at(2026, 11, 9, 8, 0), fake)
    ids = []
    for i in range(4):
        s = sc.create(body(name=f"Job {i}", when={"kind": "daily", "time": "09:00"}))
        sc.edit(s["id"], {"enabled": True})
        ids.append(s["id"])
    sc.clock.t = at(2026, 11, 9, 9, 0, 1)
    out = sc.tick()
    assert [e["outcome"] for e in out].count("started") == 3
    assert sum(e["outcome"].startswith("waiting") for e in out) == 1
    sc.clock.t += 30
    out = sc.tick()
    assert [e["outcome"] for e in out] == ["started"] and len(fake.calls) == 4
    # daily total: 24 starts today, the 25th is skipped and recorded; the next day counts afresh
    for _ in range(20):
        sc.db.add_start(at(2026, 11, 9, 9, 30), "sch_other", "x")
    late = sc.create(body(name="Late job", when={"kind": "daily", "time": "21:00"}))
    sc.edit(late["id"], {"enabled": True})
    sc.clock.t = at(2026, 11, 9, 21, 0, 1)
    assert [e["outcome"] for e in sc.tick()] == ["skipped: the daily limit of 24 scheduled starts is reached"]
    assert ok(c.get("/api/schedules", headers=H))["limits"]["per_day"] == 24
    for i in ids:
        sc.edit(i, {"enabled": False})
    sc.clock.t = at(2026, 11, 10, 21, 0, 1)
    assert [e["outcome"] for e in sc.tick()] == ["started"]


def test_agent_at_usage_limit_is_skipped_and_recorded():
    clean()
    fake = FakeStarts()
    sc = scheduler(at(2026, 11, 9, 8, 0), fake)
    s = sc.create(body(coordinator="codex"))
    sc.edit(s["id"], {"enabled": True})
    server.mgr.set_limit("codex", {"until": time.time() + 3600, "note": "test"})
    try:
        sc.clock.t = at(2026, 11, 9, 9, 0, 1)
        assert [e["outcome"] for e in sc.tick()] == ["skipped: codex at its usage limit"] and fake.calls == []
    finally:
        server.mgr.clear_limit("codex")


# ---------------------------------------------------------------- run-now
def test_run_now_ignores_pause_but_keeps_no_overlap():
    clean()
    s = ok(c.post("/api/schedules", json=body(request="[fixture:slow-claude] Rewrite this sentence: thanks a lot."),
                  headers=H))
    ok(c.post("/api/schedules/pause", json={"paused": True}, headers=H))
    try:
        r = ok(c.post(f"/api/schedules/{s['id']}/run-now", headers=H))     # disabled and paused: Tarek's own click
        sid = r["session_id"]
        assert r["started"] is True
        again = c.post(f"/api/schedules/{s['id']}/run-now", headers=H)
        assert again.status_code == 409 and again.json()["detail"]["message"] == "skipped: previous run still working"
        ses = wait(sid)
        assert ses["settings"]["max_calls_hard"] == 5 and ses["settings"]["scheduled"]["trigger"] == "run_now"
        r2 = ok(c.post(f"/api/schedules/{s['id']}/run-now", headers=H))
        wait(r2["session_id"])
        h = ok(c.get(f"/api/schedules/{s['id']}/history", headers=H))["history"]
        assert [x["outcome"] for x in h] == ["started", "skipped: previous run still working", "started"]
        assert ok(c.get("/api/schedules", headers=H))["schedules"][0]["next_run"] is None    # still disabled
    finally:
        ok(c.post("/api/schedules/pause", json={"paused": False}, headers=H))
    assert c.post("/api/schedules/sch_nope/run-now", headers=H).status_code == 404


# ---------------------------------------------------------------- team schedules
def test_team_schedule_starts_a_team_run():
    clean()
    pid = ok(c.post("/api/profiles", json={"name": "Sched Writer", "provider": "claude",
                                           "instructions": "Write it up."}, headers=H))["id"]
    t = ok(c.post("/api/teams", json={"data": {"name": "Sched team", "members": [{"id": "lead", "profile_id": pid,
                                                                                    "role": "writer"}],
                                               "leader": "lead"}, "note": "test"}, headers=H))
    tid = t["id"]
    assert c.post("/api/schedules", json=body(kind="team", team_id=tid, version=99), headers=H).status_code == 400
    s = ok(c.post("/api/schedules", json=body(name="Weekly team", kind="team", team_id=tid, version=t["version"],
                                              when={"kind": "weekly", "weekday": 0, "time": "07:30"}, max_calls=4),
                  headers=H))
    assert s["mode"] is None and s["team_id"] == tid
    sc = scheduler(at(2026, 11, 8, 12, 0))                                 # a Sunday
    sc.edit(s["id"], {"enabled": True})
    assert sc.db.get(s["id"])["next_run"] == at(2026, 11, 9, 7, 30)
    sc.clock.t = at(2026, 11, 9, 7, 30, 15)
    out = sc.tick()
    assert [e["outcome"] for e in out] == ["started"], out
    ses = wait(out[0]["session_id"], timeout=40)
    assert ses["settings"]["team_run"]["team_id"] == tid and ses["settings"]["max_calls_hard"] == 4
    assert ses["routing"]["team"]["id"] == tid and ses["title"] == "Weekly team (scheduled 2026-11-09 07:30 AM)"
    assert sc.db.get(s["id"])["next_run"] == at(2026, 11, 16, 7, 30)


def test_background_thread_refused_under_fixtures():
    sc = scheduler(time.time())
    assert sc.start() is False and sc._thread is None
    sc.stop()


def test_reopening_the_app_minutes_after_the_slot_does_not_run_it():
    """09-Nov (Codex review): a slot found more than two minutes late is missed, not caught up."""
    clean()
    fake = FakeStarts()
    sc = scheduler(at(2026, 11, 9, 8, 0), fake)
    s = sc.create(body())
    sc.edit(s["id"], {"enabled": True})
    sc.clock.t = at(2026, 11, 9, 9, 5)
    assert [e["outcome"] for e in sc.tick()] == ["missed"] and fake.calls == []


def test_a_resumed_scheduled_run_keeps_counting_its_calls():
    """09-Nov (Codex review): after a restart the runner starts from the calls the run already made, not from zero."""
    from studio.orchestrator import SessionRunner
    sid = server.store.create_session("cap resume", "direct", "claude", "persist", False,
                                      {"max_calls_hard": 3, "scheduled": {"schedule_id": "x"}}, fixture=True)
    for i in range(2):
        server.store.create_task(sid, f"{sid}-t{i}", "claude", "executor", 1, f"s{i}", "full", 1)
    assert SessionRunner(server.mgr, sid).call_count == 2
    plain = server.store.create_session("normal", "direct", "claude", "persist", False, {"max_calls_hard": 3}, fixture=True)
    server.store.create_task(plain, f"{plain}-t0", "claude", "executor", 1, "s0", "full", 1)
    assert SessionRunner(server.mgr, plain).call_count == 0
