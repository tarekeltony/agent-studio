"""HTTP routes for studio/insights.py (09-Nov-2026). Auth is applied to every /api route by server.py middleware.

  GET  /api/search?q=&limit=40[&project=][&include_fixture=1]
       -> {q, results: [{kind, session_id, session_title, project, snippet, seq | artifact_id, ts}], searched, truncated}
  GET  /api/usage/week?days=7                        (1..90) per day / per project / totals, every number labelled
  POST /api/projects/{project}/handover              -> {download, files, decisions, references, excluded, ...}
  GET  /api/handover/{name}                          the zip (safe name, inside DATA/exports only)
  GET  /api/projects/{project}/outside-report        scope.outside events per agent and folder
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse

from . import insights


def make_router(store, mgr=None) -> APIRouter:
    r = APIRouter()

    @r.get("/api/search")
    async def search(q: str = "", limit: int = 40, project: str | None = None, include_fixture: int = 0):
        if len(q) > 200:
            raise HTTPException(400, "the search text is limited to 200 characters")
        return await run_in_threadpool(insights.search, store, q, max(1, min(limit, 200)), bool(include_fixture), project)

    @r.get("/api/usage/week")
    def usage_week(days: int = 7):
        if not 1 <= days <= 90:
            raise HTTPException(400, "days must be between 1 and 90")
        return insights.usage_week(store, days)

    @r.post("/api/projects/{project}/handover")
    async def handover(project: str):
        try:
            res = await run_in_threadpool(insights.build_handover, store, project, insights.data_dir(store) / "exports")
        except ValueError as e:
            raise HTTPException(400, str(e))
        except KeyError:
            raise HTTPException(404, "no conversations in this project")
        return res

    @r.get("/api/handover/{name}")
    def handover_file(name: str):
        p = insights.handover_path(store, name)
        if p is None:
            raise HTTPException(404, "not found")
        return FileResponse(p, filename=name, media_type="application/zip", headers={"X-Content-Type-Options": "nosniff"})

    @r.get("/api/timing")
    def timing():
        return insights.task_timing(store)

    @r.get("/api/projects/{project}/outside-report")
    def outside_report(project: str):
        return insights.outside_report(store, project)

    return r
