"""HTTP routes for providers, agent profiles, versioned teams and team packages (09-Nov-2026).

Auth (token, host, origin) is applied by server.py's middleware to every /api route; nothing here adds its own.
Nothing here starts an agent call: importing a package only creates profiles and a team version.
Errors answer {"detail": {"code", "message", "errors"?, "report"?}} with 400 (bad input), 404 (unknown id) or
409 (a package that cannot be imported as it is).
"""
from fastapi import APIRouter, HTTPException, Request

from . import teams as T, teamtemplates


def make_router(store, mgr=None):
    """store: the app's Store (tables live in its META database). mgr is accepted for symmetry with the other modules."""
    r = APIRouter()
    reg = T.Teams(store)

    def run(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except T.TeamError as ex:
            raise HTTPException(ex.http, ex.detail()) from None

    async def body(request, required=True):
        try:
            d = await request.json()
        except ValueError:
            if not required:
                return {}
            raise HTTPException(400, {"code": "invalid_body", "message": "body must be JSON"}) from None
        if not isinstance(d, dict):
            raise HTTPException(400, {"code": "invalid_body", "message": "body must be a JSON object"})
        return d

    # ---------------------------------------------------------------- providers
    @r.get("/api/providers")
    def get_providers():
        return T.providers()

    # ---------------------------------------------------------------- profiles
    @r.get("/api/profiles")
    def list_profiles(include_archived: bool = False):
        return reg.list_profiles(include_archived)

    @r.post("/api/profiles")
    async def create_profile(request: Request):
        return run(reg.create_profile, await body(request))

    @r.get("/api/profiles/{pid}")
    def get_profile(pid: str):
        return run(reg._need_profile, pid)

    @r.put("/api/profiles/{pid}")
    async def update_profile(pid: str, request: Request):
        return run(reg.update_profile, pid, await body(request))

    @r.post("/api/profiles/{pid}/duplicate")
    async def duplicate_profile(pid: str, request: Request):
        d = await body(request, required=False)
        return run(reg.duplicate_profile, pid, d.get("name") if isinstance(d.get("name"), str) else None)

    @r.post("/api/profiles/{pid}/archive")
    async def archive_profile(pid: str, request: Request):
        d = await body(request, required=False)
        return run(reg.set_profile_archived, pid, bool(d.get("archived", True)))

    # ---------------------------------------------------------------- teams
    @r.get("/api/teams")
    def list_teams(include_archived: bool = False):
        return reg.list_teams(include_archived)

    @r.post("/api/teams")
    async def create_team(request: Request):
        d = await body(request)
        data = d.get("data") if isinstance(d.get("data"), dict) else d       # {data, note} or the data itself
        return run(reg.create_team, data, note=str(d.get("note") or "created")[:500])

    @r.get("/api/teams/templates")
    def list_templates():
        return teamtemplates.listing()

    @r.post("/api/teams/templates/{key}")
    def create_from_template(key: str):
        return run(teamtemplates.create_from_template, reg, key)

    @r.post("/api/teams/validate")
    async def validate_draft(request: Request):
        d = await body(request)
        return run(reg.validate, data=d.get("data") if isinstance(d.get("data"), dict) else d)

    @r.post("/api/teams/import")
    async def import_team(request: Request):
        d = await body(request)
        pkg = d.get("package")
        if not isinstance(pkg, dict):
            raise HTTPException(400, {"code": "invalid_package", "message": "give the package as an object in \"package\""})
        dry = d.get("dry_run", True)
        if not isinstance(dry, bool):
            raise HTTPException(400, {"code": "invalid_body", "message": "dry_run must be true or false"})
        return run(reg.import_package, pkg, dry_run=dry, model_map=d.get("model_map") or {})

    @r.get("/api/teams/{tid}")
    def get_team(tid: str):
        return run(reg.get_team, tid)

    @r.put("/api/teams/{tid}")
    async def save_version(tid: str, request: Request):
        d = await body(request)
        if not isinstance(d.get("data"), dict):
            raise HTTPException(400, {"code": "invalid_body", "message": "give the team as {data, note}"})
        note = d.get("note") or ""
        if not isinstance(note, str):
            raise HTTPException(400, {"code": "invalid_body", "message": "note must be text"})
        return run(reg.save_version, tid, d["data"], note)

    @r.post("/api/teams/{tid}/duplicate")
    async def duplicate_team(tid: str, request: Request):
        d = await body(request, required=False)
        return run(reg.duplicate_team, tid, d.get("name") if isinstance(d.get("name"), str) else None)

    @r.post("/api/teams/{tid}/archive")
    async def archive_team(tid: str, request: Request):
        d = await body(request, required=False)
        return run(reg.set_team_archived, tid, bool(d.get("archived", True)))

    @r.get("/api/teams/{tid}/versions/{v}")
    def get_version(tid: str, v: int):
        return run(reg.get_version, tid, v)

    @r.get("/api/teams/{tid}/compare")
    def compare(tid: str, a: int, b: int):
        return run(reg.compare, tid, a, b)

    @r.post("/api/teams/{tid}/restore/{v}")
    def restore(tid: str, v: int):
        return run(reg.restore, tid, v)

    @r.post("/api/teams/{tid}/validate")
    async def validate(tid: str, request: Request):
        d = await body(request, required=False)
        data = d.get("data") if isinstance(d.get("data"), dict) else None
        run(reg._team_row, tid)
        return run(reg.validate, tid, data)

    @r.get("/api/teams/{tid}/export")
    def export(tid: str, version: int = None, include_refs: int = 0):
        return run(reg.export_package, tid, version, bool(include_refs))

    r.teams = reg          # the lead's runtime can reach the same registry
    return r
