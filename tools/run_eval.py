"""Run Agent Studio evaluation trials from the command line.

Examples:
  python tools/run_eval.py --list
  python tools/run_eval.py --fixture --task code-fix-top-words                 # all four modes, fixture agents
  python tools/run_eval.py --fixture --task email-supplier-delay --modes direct,review --repeat 3
  python tools/run_eval.py --live --task excel-regional-sales --modes direct,review          # prints the plan, stops
  python tools/run_eval.py --live --task excel-regional-sales --modes direct,review --yes    # real agents, real usage
  python tools/run_eval.py --summary --data C:/path/to/eval-data

Data: an in-process Manager on its own data folder. --fixture defaults to a new temporary folder; --live defaults to
%LOCALAPPDATA%\\AgentStudioEval (kept, so trials add up to the n needed for a recommendation). The app's real data
folder is refused. Results go to <data>/eval/results.jsonl unless --results names another file.
"""
import argparse
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODES = ("direct", "review", "discussion", "team")


def real_data_dirs():
    out = [ROOT / "data"]
    if os.environ.get("LOCALAPPDATA"):
        out.append(Path(os.environ["LOCALAPPDATA"]) / "AgentStudio")
    return [p.resolve() for p in out]


def pick_data_dir(args):
    if args.data:
        d = Path(args.data)
    elif args.live or args.summary:
        d = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "AgentStudioEval"
    else:
        d = Path(tempfile.mkdtemp(prefix="studio-eval-"))
    d = d.resolve()
    if d in real_data_dirs():
        sys.exit(f"refused: {d} is the app's real data folder; evaluation trials use their own folder (--data)")
    d.mkdir(parents=True, exist_ok=True)
    return d


def main(argv=None):
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Agent Studio evaluation trials")
    ap.add_argument("--list", action="store_true", help="list the evaluation tasks")
    ap.add_argument("--summary", action="store_true", help="print the summary of recorded trials")
    ap.add_argument("--task", action="append", default=[], help="task id (repeatable); default: the first task")
    ap.add_argument("--all-tasks", action="store_true", help="run every task")
    ap.add_argument("--modes", default=",".join(MODES), help="comma-separated: direct,review,discussion,team")
    ap.add_argument("--coordinator", default="auto", help="claude, codex, agy or auto")
    ap.add_argument("--repeat", type=int, default=1, help="trials per task x mode")
    ap.add_argument("--timeout", type=float, default=None, help="seconds per trial (default 60 fixture, 1800 live)")
    ap.add_argument("--fixture", action="store_true", help="fixture agents: no real agents, no usage")
    ap.add_argument("--live", action="store_true", help="REAL agents: costs real usage; needs --yes")
    ap.add_argument("--yes", action="store_true", help="confirm a live run")
    ap.add_argument("--data", help="data folder for the in-process Manager")
    ap.add_argument("--results", help="results file (default <data>/eval/results.jsonl)")
    ap.add_argument("--min-trials", type=int, default=3)
    ap.add_argument("--include-fixture", action="store_true", help="include fixture trials in --summary")
    args = ap.parse_args(argv)

    if args.fixture and args.live:
        sys.exit("choose --fixture or --live, not both")
    running = not (args.list or args.summary)
    if running and not (args.fixture or args.live):
        sys.exit("choose --fixture (no real agents) or --live (real agents, real usage)")

    data = pick_data_dir(args)
    os.environ["STUDIO_DATA"] = str(data)          # before any studio import: config reads it once
    if args.fixture:
        os.environ["STUDIO_TEST_FIXTURES"] = "1"
    else:
        os.environ.pop("STUDIO_TEST_FIXTURES", None)
    if args.results:
        os.environ["STUDIO_EVAL_RESULTS"] = str(Path(args.results).resolve())
    sys.path.insert(0, str(ROOT))
    from studio import config, evaluation, router

    tasks = evaluation.load_tasks()
    if args.list:
        print(f"{'id':28} {'task_type':18} title")
        for t in tasks:
            print(f"{t['id']:28} {t['task_type']:18} {t.get('title', '')}")
        return 0
    if args.summary:
        print_summary(evaluation.summary(min_trials=args.min_trials, include_fixture=args.include_fixture))
        print(f"\nresults file: {evaluation.results_path()}")
        return 0

    chosen = tasks if args.all_tasks else [evaluation.get_task(i) for i in args.task] if args.task else [tasks[0]]
    modes = [m.strip() for m in args.modes.split(",") if m.strip()]
    bad = [m for m in modes if m not in MODES]
    if bad:
        sys.exit(f"unknown mode(s): {', '.join(bad)}")
    if args.coordinator != "auto" and args.coordinator not in config.AGENTS:
        sys.exit("coordinator must be claude, codex, agy or auto")
    plan = []
    for t in chosen:
        for m in modes:
            st = {**config.DEFAULT_SETTINGS, **evaluation.TRIAL_SETTINGS}
            route = router.decide(t["request"], t.get("attachments") or [], m, args.coordinator, "", t.get("acceptance", ""),
                                  auto_join=False)
            plan.append((t, m, router.planned_calls(route, st)))
    total = sum(n for _, _, n in plan) * max(1, args.repeat)
    if args.live:
        print("WARNING: live trials run the real Claude, Codex and agy CLIs and use real quota or money.")
        for t, m, n in plan:
            print(f"  {t['id']:28} {m:11} about {n} agent calls x {args.repeat}")
        print(f"  planned agent calls in all: about {total} (a planned call count, not a cost estimate)")
        print(f"  data folder: {data}")
        if not args.yes:
            print("Nothing was run. Add --yes to run these trials.")
            return 2

    from studio.adapters import load_adapter
    from studio.orchestrator import Manager
    from studio.store import Store
    mgr = Manager(Store(), load_adapter())
    timeout = args.timeout or (60 if args.fixture else 1800)
    rows = []
    for t, m, _ in plan:
        for _ in range(max(1, args.repeat)):
            rec = evaluation.run_trial(mgr, t, {"mode": m, "coordinator": args.coordinator}, timeout_s=timeout)
            rows.append(rec)
            print_row(rec)
    print(f"\n{len(rows)} trial(s) recorded in {evaluation.results_path()}")
    if args.fixture:
        print("fixture agents: outputs are placeholders, so content checks are expected to fail; usage is unavailable")
    return 0


HEAD = f"{'trial':30} {'task':28} {'mode':11} {'status':21} {'time s':>7} {'calls':>5} {'checks':>7} {'catches':>7} {'tokens':>8}"


def print_row(rec, _state={"head": False}):
    if not _state["head"]:
        print(HEAD)
        _state["head"] = True
    m = rec["metrics"]
    dc = m["deterministic_checks"]
    tok = m["usage"]["tokens"]
    print(f"{rec['trial_id']:30} {rec['task_id']:28} {rec['config']['mode']:11} {m['final_status']['value']:21} "
          f"{m['wall_time_s']['value']:>7} {m['agent_calls']['value']:>5} {str(dc['passed']) + '/' + str(dc['total']):>7} "
          f"{m['reviewer_catches']['value']:>7} {tok['value'] if tok['value'] is not None else 'n/a':>8}")


def print_summary(s):
    print(f"min trials per mode for a recommendation: {s['min_trials']} (fixture trials "
          f"{'included' if s['include_fixture'] else 'excluded'})")
    if not s["task_types"]:
        print("no trials recorded")
    for tt, v in s["task_types"].items():
        print(f"\n{tt}: {v['recommendation']} ({v['basis']})")
        print(f"  {'mode':11} {'n':>3} {'median s':>9} {'checks':>7} {'score':>6} {'catches':>8} {'fail':>6}")
        for m, a in v["modes"].items():
            rate = f"{a['check_pass_rate']:.0%}" if a["check_pass_rate"] is not None else "n/a"
            score = a["mean_manual_score"] if a["mean_manual_score"] is not None else "n/a"
            print(f"  {m:11} {a['n']:>3} {str(a['median_time_s']):>9} {rate:>7} {score!s:>6} {a['mean_catches']!s:>8} "
                  f"{a['failure_rate']:>6.0%}")


if __name__ == "__main__":
    sys.exit(main())
