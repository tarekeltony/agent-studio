"""Read and score evaluation results over HTTP. Auth (token, host, origin) is applied by server.py's middleware.

There is deliberately no route that starts a trial: live trials cost real usage and run only from tools/run_eval.py
with an explicit --live --yes.
"""
from fastapi import APIRouter, HTTPException, Request

from . import evaluation


def make_router(store=None, mgr=None):
    """store and mgr are accepted for symmetry with the other modules; results live in the eval results file."""
    r = APIRouter()

    @r.get("/api/eval/tasks")
    def eval_tasks():
        return [{"id": t["id"], "task_type": t["task_type"], "title": t.get("title", ""),
                 "acceptance": t.get("acceptance", ""), "checks": [c.get("id", c["type"]) for c in t.get("checks") or []],
                 "rubric": t.get("rubric") or []} for t in evaluation.load_tasks()]

    @r.get("/api/eval/summary")
    def eval_summary(min_trials: int = 3, include_fixture: bool = False, window: int = 20):
        if not 1 <= min_trials <= 100 or not 1 <= window <= 1000:
            raise HTTPException(400, "min_trials must be 1 to 100 and window 1 to 1000")
        return evaluation.summary(min_trials=min_trials, include_fixture=include_fixture, window=window)

    @r.get("/api/eval/results")
    def eval_results(task_type: str = "", mode: str = "", limit: int = 200):
        out = evaluation.load_results()
        if task_type:
            out = [t for t in out if t["task_type"] == task_type]
        if mode:
            out = [t for t in out if (t.get("config") or {}).get("mode") == mode]
        return out[-max(1, min(limit, 5000)):]

    @r.post("/api/eval/results/{trial_id}/score")
    async def eval_score(trial_id: str, request: Request):
        try:
            d = await request.json()
        except ValueError:
            raise HTTPException(400, "body must be JSON") from None
        if not isinstance(d, dict):
            raise HTTPException(400, "body must be a JSON object")
        score, corr, note = d.get("score"), d.get("corrections"), d.get("note") or ""
        if score is None and corr is None:
            raise HTTPException(400, "give a score (1-5), a corrections count, or both")
        if not isinstance(note, str):
            raise HTTPException(400, "note must be text")
        try:
            rec = evaluation.set_score(trial_id, score=score, corrections=corr, note=note)
        except ValueError as ex:
            raise HTTPException(400, str(ex)) from None
        if rec is None:
            raise HTTPException(404, "unknown trial")
        return rec

    return r
