"""HTTP routes for running teams, the live team view, saved workflows, programs and the arena (09-Nov-2026).

Auth (token, host, origin) is applied by server.py's middleware to every /api route. Starting a run, a program or an
arena makes real agent calls; nothing else here does.
"""
from fastapi import APIRouter, HTTPException, Request

from . import programs as P
from . import teamrun
from . import teams as T


def make_router(store, mgr, reg):
    r = APIRouter()
    wfs = P.Workflows(store)
    progs = P.Programs(store, mgr, reg)
    arenas = P.Arenas(store, mgr, reg)

    def run(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except T.TeamError as ex:
            raise HTTPException(ex.http, ex.detail()) from None

    async def body(request):
        try:
            d = await request.json()
        except ValueError:
            raise HTTPException(400, {"code": "invalid_body", "message": "body must be JSON"}) from None
        if not isinstance(d, dict):
            raise HTTPException(400, {"code": "invalid_body", "message": "body must be a JSON object"})
        return d

    def live(sid):
        s = store.session(sid)
        if not s:
            raise HTTPException(404, {"code": "unknown_session", "message": "no such conversation"})
        snap = (s.get("settings") or {}).get("team_run")
        if not snap:
            raise HTTPException(404, {"code": "not_a_team_run", "message": "this conversation is not a team run"})
        return s, snap, mgr.team_runs.get(sid)

    def running(sid):
        _, _, tr = live(sid)
        if not tr or tr.status != "running":
            raise HTTPException(409, {"code": "not_running", "message": "the team is not running now"})
        return tr

    # ---------------------------------------------------------------- run a team
    @r.post("/api/teams/{tid}/run")
    async def run_team(tid: str, request: Request):
        d = await body(request)
        atts = [a for a in d.get("attachments") or [] if isinstance(a, (str, dict))][:20]
        ver = d.get("version")
        if ver is not None and (isinstance(ver, bool) or not isinstance(ver, int)):
            raise HTTPException(400, {"code": "invalid_body", "message": "version must be a whole number"})
        sid, warnings = run(P.start_team_run, mgr, reg, tid, ver, str(d.get("request") or ""), attachments=atts,
                            sensitive=bool(d.get("sensitive")), project=d.get("project") or None,
                            confirmed=bool(d.get("confirmed")))
        return {"id": sid, "warnings": warnings}

    @r.get("/api/sessions/{sid}/team")
    def team_view(sid: str):
        _, snap, tr = live(sid)
        return tr.view() if tr else teamrun.stored_view(store, sid, snap)

    @r.post("/api/sessions/{sid}/team/decision")
    async def team_decision(sid: str, request: Request):
        d = await body(request)
        tr = running(sid)
        got, err = tr.choose(str(d.get("step") or d.get("decision_id") or ""), str(d.get("choice") or ""))
        if err:
            raise HTTPException(400, {"code": "invalid_choice", "message": err})
        return {"ok": True, "step": got["step"], "choice": got["choice"]}

    @r.post("/api/sessions/{sid}/team/specialists")
    async def add_specialist(sid: str, request: Request):
        d = await body(request)
        tr = running(sid)
        rec = tr.request_specialist(str(d.get("requested_by") or tr.leader()),
                                    {"profile_id": d.get("profile_id"), "assignment": d.get("assignment"),
                                     "reason": d.get("reason") or "added by Tarek"}, from_tarek=True)
        if rec["state"] == "refused":
            raise HTTPException(400, {"code": "refused", "message": rec.get("why")})
        return {k: v for k, v in rec.items() if k != "full_profile"}

    @r.post("/api/sessions/{sid}/team/specialists/{spid}")
    async def decide_specialist(sid: str, spid: str, request: Request):
        d = await body(request)
        if not isinstance(d.get("approve"), bool):
            raise HTTPException(400, {"code": "invalid_body", "message": "approve must be true or false"})
        tr = running(sid)
        rec, err = tr.approve_specialist(spid, d["approve"])
        if err:
            raise HTTPException(409 if rec is None else 400, {"code": "refused", "message": err})
        return {k: v for k, v in rec.items() if k != "full_profile"}

    @r.post("/api/sessions/{sid}/team/replace")
    async def replace_member(sid: str, request: Request):
        d = await body(request)
        tr = running(sid)
        reason = str(d.get("reason") or "").strip()
        if not reason:
            raise HTTPException(400, {"code": "invalid_body", "message": "give the reason for the replacement"})
        prof = run(reg.get_profile, str(d.get("profile_id") or ""))
        new, err = tr.replace(str(d.get("member_id") or ""), prof, reason[:1000], prof["id"])
        if err:
            raise HTTPException(400, {"code": "refused", "message": err})
        return {"ok": True, "new_member": new}

    @r.post("/api/sessions/{sid}/team/message")
    async def message_member(sid: str, request: Request):
        d = await body(request)
        tr = running(sid)
        text = str(d.get("text") or "").strip()
        if not text or not tr.engine:
            raise HTTPException(400, {"code": "invalid_body", "message": "write the message"})
        tr.engine.send(teamrun.commpolicy.TAREK, str(d.get("to") or ""), str(d.get("type") or "question"), text[:4000])
        return {"ok": True, "note": "delivered with that member's next step"}

    # ---------------------------------------------------------------- saved workflows
    @r.get("/api/workflows")
    def list_workflows():
        return wfs.list()

    @r.post("/api/workflows/validate")
    async def validate_workflow(request: Request):
        d = await body(request)
        team = d.get("team") if isinstance(d.get("team"), dict) else {}
        data = team.get("data") if isinstance(team.get("data"), dict) else None
        if data is None and team.get("id"):
            data = run(reg.get_team, str(team["id"]))["data"]
        return P.validate_workflow(d.get("spec"), data or {})

    @r.post("/api/workflows")
    async def save_workflow(request: Request):
        return run(wfs.save, await body(request))

    @r.get("/api/workflows/{wid}")
    def get_workflow(wid: str):
        return run(wfs.get, wid)

    @r.put("/api/workflows/{wid}")
    async def update_workflow(wid: str, request: Request):
        return run(wfs.save, await body(request), wid)

    @r.delete("/api/workflows/{wid}")
    def delete_workflow(wid: str):
        return run(wfs.delete, wid)

    # ---------------------------------------------------------------- programs
    @r.get("/api/programs")
    def list_programs():
        return progs.list()

    @r.post("/api/programs")
    async def create_program(request: Request):
        return run(progs.create, await body(request))

    @r.get("/api/programs/{pid}")
    def get_program(pid: str):
        return run(progs.get, pid)

    @r.post("/api/programs/{pid}/escalations/{n}")
    async def resolve_escalation(pid: str, n: int, request: Request):
        d = await body(request)
        return run(progs.resolve, pid, n, str(d.get("choice") or ""))

    # ---------------------------------------------------------------- arena
    @r.get("/api/arena")
    def list_arenas():
        return arenas.list()

    @r.post("/api/arena")
    async def create_arena(request: Request):
        return run(arenas.create, await body(request))

    @r.get("/api/arena/{aid}")
    def get_arena(aid: str):
        return run(arenas.get, aid)

    @r.post("/api/arena/{aid}/rate")
    async def rate_arena(aid: str, request: Request):
        d = await body(request)
        return run(arenas.rate, aid, str(d.get("entry") or ""), d.get("scores") if isinstance(d.get("scores"), dict) else {},
                   d.get("note") or "")

    @r.post("/api/arena/{aid}/prefer")
    async def prefer_arena(aid: str, request: Request):
        d = await body(request)
        return run(arenas.prefer, aid, str(d.get("entry") or ""), d.get("task_type") or "")

    r.programs, r.arenas, r.workflows = progs, arenas, wfs
    return r
