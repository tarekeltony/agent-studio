"""HTTP routes for native artifact structure, comparison and targeted-edit checks (see studio/artifact_diff.py).

  GET  /api/artifacts/{aid}/outline[?limit=N]
  GET  /api/artifacts/{aid}/diff[?against=aid2]          default: previous version of the same name, same session
  POST /api/artifacts/{aid}/check-edit {against?, locator, tolerance?}
  POST /api/artifacts/{aid}/locate {locator}
  POST /api/artifacts/{aid}/edit-instructions {locator, request}

For diff and check-edit, {aid} is the NEW version and `against` the OLD one; a locator addresses the OLD file.
Auth is applied to /api routes by server.py middleware. Paths are re-checked to lie inside the deliverables area of
config.DATA (defense in depth; the store is the only source of paths).
"""
from __future__ import annotations

import os
from pathlib import Path

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import JSONResponse

from . import artifact_diff, config


def _inside(p: Path, root: Path) -> bool:
    try:
        p = Path(os.path.normcase(str(p.resolve())))
        root = Path(os.path.normcase(str(root.resolve())))
    except OSError:
        return False
    return p == root or root in p.parents


def make_router(store) -> APIRouter:
    r = APIRouter()

    def resolve(aid):
        a = store.artifact(aid) if aid else None
        if not a:
            raise HTTPException(404, "artifact not found")
        p = Path(a["path"])
        if not _inside(p, config.DATA / "deliverables") or not p.resolve().is_file():
            raise HTTPException(404, "artifact file not available")
        return a, p.resolve()

    def previous(a):
        rows = [x for x in store.artifacts(a["session_id"])
                if x["name"] == a["name"] and (x["version"] or 0) < (a["version"] or 0)]
        if not rows:
            raise HTTPException(404, "no earlier version of this file in this conversation")
        return max(rows, key=lambda x: x["version"] or 0)["id"]

    def pair(aid, against):
        new, pn = resolve(aid)
        old_id = against or previous(new)
        old, po = resolve(old_id)
        if old["session_id"] != new["session_id"]:
            raise HTTPException(400, "both files must belong to the same conversation")
        return (old, po), (new, pn)

    def reply(result, **extra):
        body = {**result, **extra}
        return JSONResponse(body, status_code=422 if "error" in result else 200)

    def meta(a):
        return {"id": a["id"], "name": a["name"], "version": a["version"]}

    @r.get("/api/artifacts/{aid}/outline")
    def artifact_outline(aid: str, limit: int | None = None):
        a, p = resolve(aid)
        if limit is not None and not (1 <= limit <= 100_000):
            raise HTTPException(400, "limit must be between 1 and 100000")
        return reply(artifact_diff.outline(p, limit=limit), artifact=meta(a))

    @r.get("/api/artifacts/{aid}/diff")
    def artifact_diff_route(aid: str, against: str | None = None):
        (old, po), (new, pn) = pair(aid, against)
        return reply(artifact_diff.diff(po, pn), old=meta(old), new=meta(new))

    @r.post("/api/artifacts/{aid}/check-edit")
    def artifact_check_edit(aid: str, payload: dict = Body(...)):
        if not isinstance(payload.get("locator"), dict):
            raise HTTPException(400, "locator is required")
        (old, po), (new, pn) = pair(aid, payload.get("against"))
        res = artifact_diff.check_targeted_edit(po, pn, payload["locator"], tolerance=payload.get("tolerance"))
        return reply(res, old=meta(old), new=meta(new))

    @r.post("/api/artifacts/{aid}/locate")
    def artifact_locate(aid: str, payload: dict = Body(...)):
        a, p = resolve(aid)
        if not isinstance(payload.get("locator"), dict):
            raise HTTPException(400, "locator is required")
        return reply(artifact_diff.locate(p, payload["locator"]), artifact=meta(a))

    @r.post("/api/artifacts/{aid}/edit-instructions")
    def artifact_edit_instructions(aid: str, payload: dict = Body(...)):
        a, p = resolve(aid)
        if not isinstance(payload.get("locator"), dict):
            raise HTTPException(400, "locator is required")
        text = artifact_diff.edit_instructions(p, payload["locator"], str(payload.get("request") or ""))
        return {"artifact": meta(a), "instructions": text}

    return r
