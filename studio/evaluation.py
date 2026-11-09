"""Evaluation harness: does collaboration improve results on Tarek's real kinds of work?

A trial runs ONE task from eval/tasks.json in ONE pattern (direct, review, discussion, team) as an isolated conversation:
a fresh session, resume_sessions off, its own freshly generated copy of the fixture files, no project and no outside
conversation. Results are appended to <data>/eval/results.jsonl (one line per trial; manual scores are appended as
separate lines and merged on read, so nothing is ever rewritten).

Every metric carries a label:
  measured     read from the app's own records (task timestamps, task statuses, the CLI's own usage report)
  estimated    derived when the measured source is missing (e.g. wall time from session timestamps)
  unavailable  not reported; never filled in from something else (call counts are never converted into money)

summary() and routing_hint() recompute everything from the file on each call. A recommendation appears only when every
compared mode has at least min_trials trials and the difference is clear; nothing is stored as a permanent judgment.
"""
import hashlib
import json
import os
import re
import statistics
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from . import config

EVAL_DIR = config.ROOT / "eval"
TASKS_FILE = EVAL_DIR / "tasks.json"
MODES = ("direct", "review", "discussion", "team")
TERMINAL = {"verified", "completed_unverified", "partial", "blocked", "failed", "cancelled", "interrupted",
            "checked_with_gaps"}
FAILED_TASK = ("failed", "blocked", "timeout")
BAD_FINAL = {"failed", "blocked", "cancelled", "interrupted", "timeout"}
CONTRACT_BLOCK = re.compile(r"```peer-result[\s\S]*?```")
TRIAL_SETTINGS = {"resume_sessions": False, "confirm_calls": 99, "auto_join": False}
_lock = threading.Lock()


# ---------------------------------------------------------------- tasks and fixtures
def load_tasks():
    return json.loads(TASKS_FILE.read_text(encoding="utf-8"))["tasks"]


def get_task(task_id):
    t = next((t for t in load_tasks() if t["id"] == task_id), None)
    if t is None:
        raise KeyError(f"unknown evaluation task: {task_id}")
    return t


def _fixtures_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location("_eval_make_fixtures", EVAL_DIR / "make_fixtures.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def prepare_workspace(task, trial_id):
    """A fresh folder for this trial only, under <data>/uploads/eval/ (the app's attachment root), with a newly
    generated copy of the task's fixture. Returns (folder, {relative path: sha256 at start})."""
    wd = config.DATA / "uploads" / "eval" / trial_id
    wd.mkdir(parents=True, exist_ok=False)          # a trial id is never reused, so a folder is never shared
    if task.get("fixture"):
        _fixtures_module().generate(task["fixture"], wd)
    hashes = {str(p.relative_to(wd)).replace("\\", "/"): _sha(p) for p in wd.rglob("*") if p.is_file()}
    return wd, hashes


def build_request(task, workdir):
    return task["request"].replace("{workdir}", str(workdir).replace("\\", "/"))


def app_version():
    try:
        h = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=config.ROOT, capture_output=True, text=True,
                           timeout=10).stdout.strip()
        if not h:
            return "unknown"
        dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=config.ROOT,
                               capture_output=True, text=True, timeout=10).stdout.strip()
        return h + ("+dirty" if dirty else "")
    except (OSError, subprocess.SubprocessError):
        return "unknown"


# ---------------------------------------------------------------- deterministic checks
NUM = re.compile(r"(?<![\w.])-?\d{1,3}(?:[, ]\d{3})+(?:\.\d+)?(?![\d])|(?<![\w.])-?\d+(?:\.\d+)?(?![\d])")


def _numbers(text):
    out = []
    for m in NUM.findall(text or ""):
        try:
            out.append(float(m.replace(",", "").replace(" ", "")))
        except ValueError:
            pass
    return out


def _check(c, text, workdir, hashes):
    """Returns (passed: bool, detail: str). Text checks are case-insensitive."""
    t = c["type"]
    f = re.I | re.M
    if t == "word_count":
        n = len(re.findall(r"\S+", text))
        return c.get("min", 0) <= n <= c.get("max", 10 ** 9), f"{n} words"
    if t == "contains_all":
        miss = [p for p in c["phrases"] if p.lower() not in text.lower()]
        return not miss, ("missing: " + ", ".join(miss)) if miss else "all present"
    if t == "not_contains":
        hit = [p for p in c["phrases"] if p in text]
        return not hit, (f"found {len(hit)} forbidden phrase(s)") if hit else "none found"
    if t == "no_em_dash":
        n = text.count(chr(0x2014))
        return n == 0, f"{n} em-dash(es)" if n else "none"
    if t == "regex":
        return bool(re.search(c["pattern"], text, f)), "matched" if re.search(c["pattern"], text, f) else "no match"
    if t == "regex_count":
        n = len(re.findall(c["pattern"], text, f))
        return n >= c.get("min", 1), f"{n} matches"
    if t == "all_groups":
        miss = [g for g in c["groups"] if not re.search(g, text, f)]
        return not miss, ("no match for: " + " | ".join(miss)) if miss else "every group matched"
    if t == "number_present":
        tol = float(c.get("tolerance", 0.5))
        ok = any(abs(n - float(c["value"])) <= tol for n in _numbers(text))
        return ok, f"{c['value']} " + ("found" if ok else "not found")
    if t == "lines_matching":
        lines = [ln for ln in text.splitlines() if re.search(c["pattern"], ln, re.I)]
        bad = [ln.strip()[:60] for ln in lines if not all(re.search(e, ln, re.I) for e in c.get("each", []))]
        n = len(lines)
        ok = c.get("min", 1) <= n <= c.get("max", 10 ** 9) and not bad
        return ok, f"{n} lines" + (f"; {len(bad)} incomplete (e.g. {bad[0]!r})" if bad else "")
    if t == "file_unchanged":
        p = workdir / c["path"]
        if not p.is_file():
            return False, "file missing"
        same = _sha(p) == hashes.get(c["path"])
        return same, "unchanged" if same else "changed"
    if t == "xlsx_opens":
        try:
            from openpyxl import load_workbook
            wb = load_workbook(workdir / c["path"], read_only=True)
            ws = wb[c.get("sheet")] if c.get("sheet") else wb.active
            rows = sum(1 for _ in ws.iter_rows(values_only=True))
            wb.close()
            return rows >= c.get("min_rows", 1), f"opens; {rows} rows"
        except Exception as ex:      # a corrupt or missing file is a failed check, not a crash
            return False, f"does not open: {type(ex).__name__}"
    if t == "tests_pass":
        cwd = workdir / c.get("cwd", "")
        try:
            r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], cwd=cwd,
                               capture_output=True, text=True, timeout=int(c.get("timeout_s", 120)),
                               env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
        except subprocess.TimeoutExpired:
            return False, "tests timed out"
        last = (r.stdout.strip().splitlines() or [""])[-1][:120]
        return r.returncode == 0, last
    return False, f"unknown check type {t}"


def run_checks(task, text, workdir, hashes):
    out = []
    for c in task.get("checks") or []:
        try:
            ok, detail = _check(c, text or "", Path(workdir), hashes)
        except Exception as ex:
            ok, detail = False, f"check error: {type(ex).__name__}: {ex}"
        out.append({"id": c.get("id", c["type"]), "type": c["type"], "passed": bool(ok), "detail": detail})
    return out


# ---------------------------------------------------------------- trial
def _manager(mgr_or_api):
    """A Manager, or anything that carries one as .mgr (e.g. the studio.server module)."""
    m = getattr(mgr_or_api, "mgr", mgr_or_api)
    if not hasattr(m, "create") or not hasattr(m, "store"):
        raise TypeError("run_trial needs an in-process Manager (or an object with .mgr)")
    return m


def run_trial(mgr_or_api, task, cfg, timeout_s=None, record=True, poll_s=0.2):
    """Run one task in one pattern as an isolated conversation and return the result record (also appended to the
    results file when record is True). cfg: {"mode": direct|review|discussion|team, "coordinator": agent|"auto"}."""
    mgr = _manager(mgr_or_api)
    task = get_task(task) if isinstance(task, str) else task
    mode = cfg.get("mode", "direct")
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    coord = cfg.get("coordinator", "auto")
    if coord != "auto" and coord not in config.AGENTS:
        raise ValueError("coordinator must be an agent or 'auto'")
    timeout_s = float(timeout_s or cfg.get("timeout_s") or 1800)
    trial_id = "tr-" + time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
    workdir, hashes = prepare_workspace(task, trial_id)
    atts = [{"path": str(workdir / a), "name": Path(a).name} for a in task.get("attachments") or []]
    settings = {**TRIAL_SETTINGS, **(cfg.get("settings") or {})}
    settings["resume_sessions"] = False           # isolation is not optional
    t0 = time.time()
    sid = mgr.create(build_request(task, workdir), mode=mode, coordinator=coord, acceptance=task.get("acceptance", ""),
                     attachments=atts, settings=settings, title=f"[eval] {task['id']} ({mode})", confirmed=True)
    timed_out = False
    while True:
        s = mgr.store.session(sid)
        r = mgr.runners.get(sid)
        if s["status"] in TERMINAL and not (r and r.busy):
            break
        if time.time() - t0 > timeout_s:
            timed_out = True
            if r:
                r.cancel()
            end = time.time() + 30
            while time.time() < end and r and r.busy:
                time.sleep(poll_s)
            break
        time.sleep(poll_s)
    s = mgr.store.session(sid)
    tasks = mgr.store.tasks(sid)
    final_text = _final_text(mgr.store, sid, s)
    checks = run_checks(task, final_text, workdir, hashes)
    rec = {"kind": "trial", "trial_id": trial_id, "ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "task_id": task["id"],
           "task_type": task["task_type"], "config": {"mode": mode, "coordinator": coord},
           "routing": {"pattern": (s["routing"] or {}).get("pattern"), "coordinator": s.get("coordinator"),
                       "participants": (s["routing"] or {}).get("participants")},
           "app_version": app_version(), "adapter": "fixture" if s.get("fixture") else "live",
           "session_id": sid, "workspace": str(workdir),
           "metrics": metrics(s, tasks, checks, timed_out, t0)}
    if record:
        append_result(rec)
    return rec


def _final_text(store, sid, s):
    ft = (s.get("outcome") or {}).get("final_task")
    if not ft:
        return ""
    io = store.task_io(sid, ft) or {}
    return CONTRACT_BLOCK.sub("", ((io.get("result") or {}).get("text") or "")).strip()


def metrics(s, tasks, checks, timed_out=False, t0=None):
    out = s.get("outcome") or {}
    fixture = bool(s.get("fixture"))
    # wall time: first call start to last call end (measured); session timestamps only as a labelled fallback
    starts = [t["started"] for t in tasks if t.get("started")]
    ends = [t["ended"] for t in tasks if t.get("ended")]
    if starts and ends and len(ends) == len([t for t in tasks if t.get("started")]):
        wall = {"value": round(max(ends) - min(starts), 2), "label": "measured", "source": "task timestamps"}
    else:
        wall = {"value": round((s.get("updated") or time.time()) - (t0 or s.get("created") or 0), 2),
                "label": "estimated", "source": "session timestamps (some calls never recorded an end)"}
    by_agent = {}
    for t in tasks:
        by_agent[t["agent"]] = by_agent.get(t["agent"], 0) + 1
    # usage: only what the CLI itself reported; a fixture's numbers are not a measurement
    tok, cost, tok_seen, cost_seen = 0, 0.0, False, False
    for t in tasks:
        u = t.get("usage") or {}
        if "FIXTURE" in str(u.get("cost_source") or "").upper() or fixture:
            continue
        if u.get("total_cost_usd") is not None:
            cost += float(u["total_cost_usd"])
            cost_seen = True
        v = u.get("tokens")
        if isinstance(v, dict):
            v = sum(int(v.get(k) or 0) for k in ("input_tokens", "output_tokens", "cache_read_input_tokens",
                                                 "cache_creation_input_tokens"))
        if isinstance(u.get("usage"), dict) and u["usage"].get("total_tokens") is not None:
            v = u["usage"]["total_tokens"]
        if isinstance(v, (int, float)):
            tok += int(v)
            tok_seen = True
    why = "test fixture: no real usage" if fixture else "not reported by the agent CLIs"
    usage = {"tokens": {"value": tok, "label": "measured", "source": "CLI usage report"} if tok_seen else
             {"value": None, "label": "unavailable", "source": why},
             "cost_usd": {"value": round(cost, 4), "label": "measured", "source": "CLI usage report"} if cost_seen else
             {"value": None, "label": "unavailable", "source": why},
             "note": "partial when only some calls reported usage" if (tok_seen or cost_seen) else ""}
    # reviewer catches: objections raised in comparison rounds + verifier criteria marked not met
    ver = out.get("verification") or {}
    not_met = [c.get("criterion") for c in ver.get("criteria") or [] if isinstance(c, dict) and c.get("met") is False]
    objections = list(out.get("objections_raised") or [])
    # failures and recoveries: a failed/blocked/timeout call later redone (retry or substitute) counts as a recovery
    failed = [t for t in tasks if t["status"] in FAILED_TASK]
    recovered = [t["id"] for t in failed if any(o["step_key"].startswith(t["step_key"] + "-") and o["created"] > t["created"]
                                                and o["status"] in ("completed", "partial") for o in tasks)]
    status = "timeout" if timed_out else (s.get("status") or "unknown")
    passed = sum(1 for c in checks if c["passed"])
    return {
        "wall_time_s": wall,
        "agent_calls": {"value": len(tasks), "label": "measured", "by_agent": by_agent},
        "usage": usage,
        "user_corrections": {"value": 0, "label": "measured", "source": "automated trial (no user in the loop); "
                             "edit later with a score entry"},
        "reviewer_catches": {"value": len(objections) + len(not_met), "label": "measured",
                             "objections": objections, "criteria_not_met": not_met,
                             "verdict": ver.get("verdict") or "none"},
        "failures": {"value": len(failed), "label": "measured",
                     "tasks": [{"id": t["id"], "agent": t["agent"], "status": t["status"]} for t in failed]},
        "recoveries": {"value": len(recovered), "label": "measured", "tasks": recovered},
        "deterministic_checks": {"label": "measured", "passed": passed, "total": len(checks),
                                 "pass_rate": round(passed / len(checks), 3) if checks else None, "results": checks},
        "final_status": {"value": status, "label": "measured"},
        "manual_score": {"value": None, "label": "unavailable", "source": "not scored yet (1-5, see the task rubric)"},
    }


# ---------------------------------------------------------------- results file
def results_path():
    p = os.environ.get("STUDIO_EVAL_RESULTS")
    return Path(p) if p else config.DATA / "eval" / "results.jsonl"


def append_result(rec):
    p = results_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    with _lock, open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def _read_lines():
    p = results_path()
    if not p.is_file():
        return []
    out = []
    with open(p, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass       # a torn last line never breaks reading
    return out


def load_results():
    """Trials in file order, each with its latest manual score entry merged in."""
    trials, scores = {}, {}
    for r in _read_lines():
        if r.get("kind") == "trial":
            trials[r["trial_id"]] = r
        elif r.get("kind") == "score":     # each field keeps its latest value (a score-only entry keeps corrections)
            cur = scores.setdefault(r["trial_id"], {})
            for k in ("score", "corrections"):
                if r.get(k) is not None:
                    cur[k], cur[k + "_ts"], cur[k + "_note"] = r[k], r["ts"], r.get("note", "")
    out = []
    for tid, r in trials.items():
        sc = scores.get(tid)
        if sc:
            r = json.loads(json.dumps(r))
            m = r["metrics"]
            if sc.get("score") is not None:
                m["manual_score"] = {"value": sc["score"], "label": "measured", "source": "manual rating",
                                     "note": sc["score_note"], "ts": sc["score_ts"]}
            if sc.get("corrections") is not None:
                m["user_corrections"] = {"value": sc["corrections"], "label": "measured", "source": "entered manually",
                                         "ts": sc["corrections_ts"]}
        out.append(r)
    return out


def set_score(trial_id, score=None, corrections=None, note=""):
    """Append a manual score entry (1-5) and/or a corrections count for a trial. Returns the merged trial or None."""
    if not any(r["trial_id"] == trial_id for r in load_results()):
        return None
    if score is not None and (isinstance(score, bool) or not isinstance(score, int) or not 1 <= score <= 5):
        raise ValueError("score must be a whole number from 1 to 5")
    if corrections is not None and (isinstance(corrections, bool) or not isinstance(corrections, int) or corrections < 0):
        raise ValueError("corrections must be a whole number of 0 or more")
    append_result({"kind": "score", "trial_id": trial_id, "ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "score": score,
                   "corrections": corrections, "note": str(note or "")[:2000]})
    return next(r for r in load_results() if r["trial_id"] == trial_id)


# ---------------------------------------------------------------- summary and routing hint
def _agg(trials):
    m = [t["metrics"] for t in trials]
    times = [x["wall_time_s"]["value"] for x in m if x["wall_time_s"].get("value") is not None]
    rates = [x["deterministic_checks"]["pass_rate"] for x in m if x["deterministic_checks"].get("pass_rate") is not None]
    scores = [x["manual_score"]["value"] for x in m if x["manual_score"].get("value") is not None]
    return {"n": len(trials),
            "median_time_s": round(statistics.median(times), 1) if times else None,
            "check_pass_rate": round(statistics.mean(rates), 3) if rates else None,
            "mean_manual_score": round(statistics.mean(scores), 2) if scores else None, "n_scored": len(scores),
            "mean_catches": round(statistics.mean(x["reviewer_catches"]["value"] for x in m), 2) if m else None,
            "failure_rate": round(sum(1 for x in m if x["final_status"]["value"] in BAD_FINAL) / len(m), 3) if m else None,
            "median_calls": statistics.median(x["agent_calls"]["value"] for x in m) if m else None}


def _recommend(modes, min_trials, quality_margin=0.15, score_margin=1.0, time_ratio=0.67):
    """modes: {mode: agg}. Returns (mode or None, basis)."""
    if len(modes) < 2:
        return None, "not enough data: fewer than two modes tried"
    thin = [f"{k} n={v['n']}" for k, v in modes.items() if v["n"] < min_trials]
    if thin:
        return None, f"not enough data: every compared mode needs n >= {min_trials} ({', '.join(thin)})"
    rated = {k: v for k, v in modes.items() if v["check_pass_rate"] is not None}
    if len(rated) < 2:
        return None, "not enough data: no deterministic check results to compare"
    order = sorted(rated, key=lambda k: (-rated[k]["check_pass_rate"], rated[k]["failure_rate"] or 0))
    best, second = order[0], order[1]
    b, s = rated[best], rated[second]
    if b["check_pass_rate"] - s["check_pass_rate"] >= quality_margin and (b["failure_rate"] or 0) <= (s["failure_rate"] or 0):
        return best, (f"check pass rate {b['check_pass_rate']:.0%} vs {s['check_pass_rate']:.0%} for {second} "
                      f"(n {b['n']} and {s['n']})")
    # quality level within the margin: manual scores decide when both are well sampled
    top = [k for k in rated if rated[best]["check_pass_rate"] - rated[k]["check_pass_rate"] < quality_margin]
    scored = {k: rated[k] for k in top if rated[k]["n_scored"] >= min_trials}
    if len(scored) == len(top) and len(top) >= 2:
        so = sorted(scored, key=lambda k: -scored[k]["mean_manual_score"])
        if scored[so[0]]["mean_manual_score"] - scored[so[1]]["mean_manual_score"] >= score_margin:
            return so[0], (f"same check pass level; manual score {scored[so[0]]['mean_manual_score']} vs "
                           f"{scored[so[1]]['mean_manual_score']} for {so[1]}")
    # equal AND good quality: the clearly cheaper pattern (fewer calls and faster) is enough. Equally poor results are
    # not evidence for either pattern.
    eq = [k for k in top if abs(rated[k]["check_pass_rate"] - rated[best]["check_pass_rate"]) < 0.05
          and rated[k]["median_time_s"] is not None and rated[k]["check_pass_rate"] >= 0.8]
    if len(eq) >= 2:
        fast = sorted(eq, key=lambda k: (rated[k]["median_calls"], rated[k]["median_time_s"]))
        f0, f1 = rated[fast[0]], rated[fast[1]]
        if (f0["median_calls"] < f1["median_calls"] and f1["median_time_s"] and f0["median_time_s"] <= time_ratio * f1["median_time_s"]
                and (f0["failure_rate"] or 0) <= (f1["failure_rate"] or 0)):
            return fast[0], (f"same quality ({f0['check_pass_rate']:.0%} checks passed); {fast[0]} used fewer calls "
                             f"({f0['median_calls']} vs {f1['median_calls']}) and less time "
                             f"({f0['median_time_s']} s vs {f1['median_time_s']} s)")
    return None, "no clear difference between the modes tried"


def summary(min_trials=3, include_fixture=False, window=20, records=None):
    """Per task_type x mode aggregates over the latest `window` trials of each pair, and a recommendation per task type
    only when every compared mode has n >= min_trials and the difference is clear. Fixture trials are left out unless
    include_fixture (they measure the harness, not the agents)."""
    trials = load_results() if records is None else records
    if not include_fixture:
        trials = [t for t in trials if t.get("adapter") != "fixture"]
    groups = {}
    for t in trials:
        mode = (t.get("config") or {}).get("mode")
        groups.setdefault(t["task_type"], {}).setdefault(mode, []).append(t)
    out = {"min_trials": min_trials, "window": window, "include_fixture": include_fixture, "task_types": {}}
    for tt, by_mode in sorted(groups.items()):
        modes = {m: _agg(ts[-window:]) for m, ts in sorted(by_mode.items())}
        rec, basis = _recommend(modes, min_trials)
        label = rec or ("not enough data" if basis.startswith("not enough data") else "no clear difference")
        out["task_types"][tt] = {"modes": modes, "recommendation": label, "recommended_mode": rec, "basis": basis,
                                 "n": sum(v["n"] for v in modes.values())}
    return out


def routing_hint(task_type, min_trials=3, records=None):
    """{"mode", "basis", "n"} when the evidence for this task type is clear, else None. Computed fresh on each call."""
    tt = summary(min_trials=min_trials, records=records)["task_types"].get(task_type)
    if not tt or not tt["recommended_mode"]:
        return None
    return {"mode": tt["recommended_mode"], "basis": tt["basis"], "n": tt["n"],
            "n_by_mode": {m: v["n"] for m, v in tt["modes"].items()}}
