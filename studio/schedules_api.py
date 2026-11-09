"""HTTP routes for scheduled tasks (09-Nov-2026). Auth (token, host, origin) is applied by server.py's middleware.

Only run-now (and the background scheduler) makes agent calls; everything else here edits schedules.
"""
from fastapi import APIRouter, HTTPException, Request

from . import schedules as S


def make_router(store, mgr, team_registry, settings_fn=None, start_fn=None, clock=None):
    """Routes plus r.scheduler (not started: call r.scheduler.start() once the app is up; it refuses under the test
    fixture adapter). settings_fn() optionally returns the app's saved settings that a scheduled run starts from."""
    r = APIRouter()
    kw = {"clock": clock} if clock else {}
    sched = S.Scheduler(store, mgr, start_fn or S.default_starter(mgr, team_registry, settings_fn), team_registry=team_registry,
                        **kw)
    r.scheduler = sched

    def run(fn, *a):
        try:
            return fn(*a)
        except S.ScheduleError as ex:
            raise HTTPException(ex.http, ex.detail()) from None

    async def body(request):
        try:
            d = await request.json()
        except ValueError:
            raise HTTPException(400, {"code": "invalid_body", "message": "body must be JSON"}) from None
        if not isinstance(d, dict):
            raise HTTPException(400, {"code": "invalid_body", "message": "body must be a JSON object"})
        return d

    @r.get("/api/schedules")
    def list_schedules():
        return sched.listing()

    @r.post("/api/schedules")
    async def create_schedule(request: Request):
        return run(sched.create, await body(request))

    # registered before the {sid} routes so "pause" is never read as a schedule id
    @r.post("/api/schedules/pause")
    async def pause(request: Request):
        d = await body(request)
        if not isinstance(d.get("paused"), bool):
            raise HTTPException(400, {"code": "invalid_body", "message": "paused must be true or false"})
        return {"paused": sched.set_paused(d["paused"])}

    @r.put("/api/schedules/{sid}")
    async def edit_schedule(sid: str, request: Request):
        return run(sched.edit, sid, await body(request))

    @r.delete("/api/schedules/{sid}")
    def delete_schedule(sid: str):
        run(sched.delete, sid)
        return {"deleted": sid}

    @r.post("/api/schedules/{sid}/run-now")
    def run_now(sid: str):
        entry = run(sched.run_now, sid)
        if entry["outcome"] != "started":
            raise HTTPException(409, {"code": "not_started", "message": entry["outcome"], "entry": entry})
        return {"started": True, "session_id": entry["session_id"], "entry": entry}

    @r.get("/api/schedules/{sid}/history")
    def history(sid: str):
        s = run(sched.db.get, sid)
        return {"id": sid, "name": s["name"], "history": list(reversed(s["history"]))}

    return r
