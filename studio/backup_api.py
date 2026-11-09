"""HTTP routes for backups, restoration and storage. server.py adds them with
    app.include_router(backup_api.make_router(store, mgr))
Auth (token, host, origin) is applied by server.py's middleware to every /api route."""
import re
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from . import backup

SID_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")


async def _body(request):
    try:
        d = await request.json()
    except Exception:
        return {}
    return d if isinstance(d, dict) else {}


def _err(e):
    return JSONResponse({"error": e.code, "detail": str(e)}, status_code=e.http)


def make_router(store, mgr, backups_root=None):
    r = APIRouter()
    root = Path(backups_root) if backups_root else backup.default_root(store)

    def running(sid):
        x = (getattr(mgr, "runners", None) or {}).get(sid)
        return bool(x and (getattr(x, "busy", False) or getattr(x, "active", False)))

    @r.get("/api/backups")
    def list_backups():
        return {"root": str(root), "backups": backup.list_backups(root)}

    @r.post("/api/backups")
    async def create(request: Request):
        d = await _body(request)
        label = str(d.get("label") or "")[:40]
        try:
            from starlette.concurrency import run_in_threadpool
            m = await run_in_threadpool(backup.create_backup, store, root, label, bool(d.get("include_native")))
        except backup.BackupError as e:
            return _err(e)
        return {"name": m["name"], "path": m["path"], "created": m["created"], "sessions": m["sessions"],
                "sensitive_sessions_excluded": m["sensitive_sessions_excluded"], "totals": m["totals"],
                "excluded": m["excluded"], "pruned": m["pruned"]}

    @r.post("/api/backups/{name}/verify")
    def verify(name: str):
        try:
            p = backup.resolve_backup(root, name)
        except backup.BackupError as e:
            return _err(e)
        return backup.verify_backup(p)

    @r.post("/api/backups/{name}/restore-session/{sid}")
    def restore_session(name: str, sid: str):
        if not SID_RE.match(sid):
            raise HTTPException(400, "not a conversation id")
        try:
            p = backup.resolve_backup(root, name)
            return backup.restore_session(p, sid, store)
        except backup.BackupError as e:
            return _err(e)

    @r.get("/api/storage")
    def storage():
        return backup.storage_usage(store)

    @r.post("/api/sessions/{sid}/delete-files")
    async def delete_files(sid: str, request: Request):
        if not SID_RE.match(sid):
            raise HTTPException(400, "not a conversation id")
        d = await _body(request)
        if running(sid):
            return _err(backup.BackupError(409, "running", "the conversation is running; stop it before deleting its files"))
        try:
            return backup.delete_session_files(store, sid, deliverables=bool(d.get("deliverables", True)),
                                               uploads=bool(d.get("uploads", False)), mgr=mgr)
        except backup.BackupError as e:
            return _err(e)

    return r
