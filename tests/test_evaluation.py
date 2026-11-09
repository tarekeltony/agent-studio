"""Evaluation harness tests against TEST FIXTURE adapters (no real agents). Run: python -m pytest tests/test_evaluation.py -q"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

DATA = Path(tempfile.mkdtemp(prefix="studio-evaltest-"))
os.environ["STUDIO_DATA"] = str(DATA)          # no effect if another test module imported studio first (that is fine)
os.environ["STUDIO_TEST_FIXTURES"] = "1"
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from studio import config, evaluation as ev, evaluation_api  # noqa: E402
from studio.adapters import load_adapter  # noqa: E402
from studio.orchestrator import Manager  # noqa: E402
from studio.store import Store  # noqa: E402

FIXED_STATS = '''import re


def top_words(text, n=3):
    counts = {}
    for w in re.findall(r"[a-z0-9']+", text.lower()):
        counts[w] = counts.get(w, 0) + 1
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:n]
'''

GOOD = {
    "email-supplier-delay": "Subject: Re: Order PO-4471 delay\n\nHello Dana,\n\nThank you for letting us know. Thursday 19 "
        "November works for us, so please go ahead with the new delivery date for order PO-4471.\n\nPlease send a revised "
        "invoice that applies the 5% late-delivery discount. Once the cartons ship, could you also share the tracking "
        "number so our receiving team can plan for the delivery?\n\nThanks again for the early notice.\n\nBest regards,\nSam",
    "policy-remote-work-review": "1. Sections 3 and 5 contradict each other: 2 days per week versus 3 days per week.\n"
        "2. Section 6 refers to Section 9, which does not exist.\n3. Section 4 makes the employee's direct report the "
        "approver; it should be the line manager.",
    "excel-regional-sales": "Grand total: 354,834 CU. Northland 77,077; Eastmere 141,518; Southport 95,031; Westvale "
        "41,208. Outlier: Eastmere, April 2026 (94,960), about ten times its other months.",
    "okr-ops-team": "Objective 1: Dispatch every order on time\nKR1.1 Raise on-time dispatch from 91% to 97% by Q4 2027\n"
        "KR1.2 Cut late trucks from 30 to 10 per month by Q2 2027\nKR1.3 Reach 99% same-day dispatch for priority orders by "
        "Q3 2027\nObjective 2: Get it right at lower cost\nKR2.1 Cut pick error rate from 0.8% to 0.3% by Q3 2027\nKR2.2 "
        "Reduce cost per order from 3.40 CU to 3.00 CU by Q4 2027\nKR2.3 Lower overtime from 12% to 6% of paid hours by Q2 2027",
}


@pytest.fixture(scope="module")
def mgr():
    adapter = load_adapter()
    assert getattr(adapter, "is_fixture", False), "tests must never run real agents"
    return Manager(Store(), adapter)


@pytest.fixture(autouse=True)
def results_file(tmp_path, monkeypatch):
    p = tmp_path / "results.jsonl"
    monkeypatch.setenv("STUDIO_EVAL_RESULTS", str(p))
    return p


def specs_for(mgr, sid):
    return [s for s in mgr.adapter.specs if s["task_id"].startswith(sid[-6:])]


# ---------------------------------------------------------------- tasks and deterministic checks
def test_tasks_file_is_complete_and_synthetic():
    tasks = ev.load_tasks()
    assert len(tasks) == 5 and len({t["id"] for t in tasks}) == 5
    assert {t["task_type"] for t in tasks} == {"email_draft", "policy_review", "excel_analysis", "okr_development", "code_change"}
    for t in tasks:
        assert t["checks"] and t["rubric"] and t["acceptance"]
        text = json.dumps({k: t[k] for k in ("title", "request", "acceptance", "rubric")}, ensure_ascii=False)
        assert chr(0x2014) not in text, f"em-dash in user-facing text of {t['id']}"
    assert chr(0x2014) not in (ROOT / "eval" / "tasks.json").read_text(encoding="utf-8")
    exp = ev._fixtures_module().sales_expected()
    nums = {c["value"] for c in ev.get_task("excel-regional-sales")["checks"] if c["type"] == "number_present"}
    assert nums == {exp["grand_total"], *exp["country_totals"].values()}


@pytest.mark.parametrize("tid", sorted(GOOD) + ["code-fix-top-words"])
def test_checks_pass_on_a_correct_answer_and_fail_on_a_wrong_one(tid, tmp_path):
    task = ev.get_task(tid)
    wd, hashes = ev.prepare_workspace(task, "chk-" + os.urandom(4).hex())
    bad = ev.run_checks(task, "I could not do this.", wd, hashes)
    assert not all(c["passed"] for c in bad)
    if tid == "code-fix-top-words":
        assert [c["passed"] for c in bad] == [False, True]          # the planted bug really fails its tests
        (wd / "textkit_pkg" / "textkit" / "stats.py").write_text(FIXED_STATS, encoding="utf-8")
        good = ev.run_checks(task, "Fixed top_words.", wd, hashes)
    else:
        good = ev.run_checks(task, GOOD[tid], wd, hashes)
    assert all(c["passed"] for c in good), [c for c in good if not c["passed"]]
    if tid == "code-fix-top-words":   # editing the tests is caught
        (wd / "textkit_pkg" / "tests" / "test_stats.py").write_text("def test_x():\n    pass\n", encoding="utf-8")
        assert [c["passed"] for c in ev.run_checks(task, "", wd, hashes)] == [True, False]


# ---------------------------------------------------------------- isolation
def test_trials_are_isolated(mgr):
    task = ev.get_task("excel-regional-sales")
    a = ev.run_trial(mgr, task, {"mode": "review", "coordinator": "claude"}, timeout_s=60)
    wa = Path(a["workspace"])
    xl = wa / "regional_sales_h1_2026.xlsx"
    xl.write_bytes(b"trial A overwrote this")              # trial A's outputs must not reach trial B
    (wa / "trial_a_output.md").write_text("A", encoding="utf-8")
    b = ev.run_trial(mgr, task, {"mode": "review", "coordinator": "claude"}, timeout_s=60)
    wb = Path(b["workspace"])
    assert a["session_id"] != b["session_id"] and wa != wb
    assert not (wb / "trial_a_output.md").exists()
    from openpyxl import load_workbook                     # a fresh copy (xlsx bytes carry a save time: compare cells)
    book = load_workbook(wb / "regional_sales_h1_2026.xlsx", read_only=True)
    cells = [tuple(r) for r in book["Sales"].iter_rows(min_row=2, values_only=True)]
    book.close()
    assert cells == ev._fixtures_module().sales_rows()
    sa, sb = specs_for(mgr, a["session_id"]), specs_for(mgr, b["session_id"])
    assert sa and sb
    assert not {s["workspace"] for s in sa} & {s["workspace"] for s in sb}
    assert all(not s["resume"] for s in sa + sb)              # no native session continued, in or across trials
    ids_a = {s["new_id"] for s in sa if s["new_id"]}
    ids_b = {s["new_id"] for s in sb if s["new_id"]}
    assert ids_a and ids_b and not ids_a & ids_b
    for r in (a, b):
        s = mgr.store.session(r["session_id"])
        assert s["settings"]["resume_sessions"] is False
        assert not s.get("project") and not s["settings"].get("continue_native")
        brief = mgr.store.brief(r["session_id"])
        assert str(Path(r["workspace"])).replace("\\", "/") in brief["request"]
        assert [Path(x["path"]).parent for x in brief["attachments"]] == [Path(r["workspace"])]


# ---------------------------------------------------------------- metrics
def test_metric_labels_for_a_fixture_trial(mgr, results_file):
    rec = ev.run_trial(mgr, "email-supplier-delay", {"mode": "direct", "coordinator": "codex"}, timeout_s=60)
    m = rec["metrics"]
    assert rec["adapter"] == "fixture" and rec["config"] == {"mode": "direct", "coordinator": "codex"}
    assert m["wall_time_s"]["label"] == "measured" and m["wall_time_s"]["value"] >= 0
    assert m["agent_calls"] == {"value": 1, "label": "measured", "by_agent": {"codex": 1}}
    assert m["usage"]["tokens"]["label"] == "unavailable" and m["usage"]["tokens"]["value"] is None
    assert m["usage"]["cost_usd"]["label"] == "unavailable" and m["usage"]["cost_usd"]["value"] is None
    assert m["user_corrections"]["value"] == 0
    assert m["manual_score"] == {"value": None, "label": "unavailable", "source": m["manual_score"]["source"]}
    assert m["final_status"] == {"value": "completed_unverified", "label": "measured"}
    assert m["deterministic_checks"]["total"] == 7 and m["deterministic_checks"]["passed"] < 7   # placeholder output
    assert m["failures"]["value"] == 0 and m["recoveries"]["value"] == 0
    assert rec["app_version"]
    for k, v in m.items():
        if isinstance(v, dict) and "label" in v:
            assert v["label"] in ("measured", "estimated", "unavailable"), k


def test_usage_is_measured_only_when_reported():
    s = {"fixture": 0, "outcome": {}, "status": "completed_unverified"}
    t = {"agent": "claude", "status": "completed", "started": 1.0, "ended": 3.0, "step_key": "direct", "created": 1.0, "id": "x"}
    m = ev.metrics(s, [{**t, "usage": {"total_cost_usd": 0.12, "tokens": 900}}], [])
    assert m["usage"]["cost_usd"] == {"value": 0.12, "label": "measured", "source": "CLI usage report"}
    assert m["usage"]["tokens"]["value"] == 900
    m = ev.metrics(s, [{**t, "usage": {}}], [])                 # nothing reported: never derived from call counts
    assert m["usage"]["cost_usd"]["label"] == "unavailable" and m["usage"]["tokens"]["label"] == "unavailable"
    m = ev.metrics({**s, "updated": 10.0, "created": 0.0}, [{**t, "ended": None, "usage": {}}], [], t0=0.0)
    assert m["wall_time_s"]["label"] == "estimated"


def test_reviewer_catches_failures_and_recoveries(mgr):
    task = dict(ev.get_task("policy-remote-work-review"))
    task["request"] += " [fixture:object] [fixture:verify-fail] [fixture:fail-agy]"
    rec = ev.run_trial(mgr, task, {"mode": "review", "coordinator": "claude"}, timeout_s=60)
    m = rec["metrics"]
    assert m["reviewer_catches"]["value"] >= 1
    assert m["reviewer_catches"]["criteria_not_met"] == ["fixture criterion"]
    assert m["failures"]["value"] >= 1 and all(t["agent"] == "agy" for t in m["failures"]["tasks"])
    assert m["recoveries"]["value"] == 0
    tasks = [{"id": "a", "agent": "agy", "status": "failed", "step_key": "r1-agy", "created": 1, "started": 1, "ended": 2},
             {"id": "b", "agent": "claude", "status": "completed", "step_key": "r1-agy-retry-1a2b", "created": 3,
              "started": 3, "ended": 4}]
    m2 = ev.metrics({"fixture": 1, "outcome": {}, "status": "partial"}, tasks, [])
    assert m2["failures"]["value"] == 1 and m2["recoveries"] == {"value": 1, "label": "measured", "tasks": ["a"]}


# ---------------------------------------------------------------- results file and summary
def test_results_file_appends(mgr, results_file):
    ev.run_trial(mgr, "okr-ops-team", {"mode": "direct", "coordinator": "claude"}, timeout_s=60)
    assert len(results_file.read_text(encoding="utf-8").splitlines()) == 1
    ev.run_trial(mgr, "okr-ops-team", {"mode": "team", "coordinator": "auto"}, timeout_s=60)
    lines = [json.loads(x) for x in results_file.read_text(encoding="utf-8").splitlines()]
    assert len(lines) == 2 and lines[0]["trial_id"] != lines[1]["trial_id"]
    for r in lines:
        assert {"trial_id", "ts", "task_id", "task_type", "config", "app_version", "metrics"} <= set(r)
    assert [r["config"]["mode"] for r in ev.load_results()] == ["direct", "team"]


def fake(task_type, mode, rate, t=10.0, calls=1, n=1, adapter="live", score=None):
    out = []
    for _ in range(n):
        out.append({"kind": "trial", "trial_id": os.urandom(4).hex(), "task_type": task_type, "adapter": adapter,
                    "config": {"mode": mode},
                    "metrics": {"wall_time_s": {"value": t, "label": "measured"},
                                "agent_calls": {"value": calls, "label": "measured"},
                                "reviewer_catches": {"value": 0, "label": "measured"},
                                "deterministic_checks": {"pass_rate": rate, "label": "measured"},
                                "manual_score": {"value": score, "label": "measured" if score else "unavailable"},
                                "final_status": {"value": "verified", "label": "measured"}}})
    return out


def test_summary_withholds_a_recommendation_below_min_trials():
    recs = fake("excel_analysis", "direct", 0.4, n=2) + fake("excel_analysis", "review", 1.0, calls=8, n=2)
    s = ev.summary(min_trials=3, records=recs)["task_types"]["excel_analysis"]
    assert s["recommendation"] == "not enough data" and s["recommended_mode"] is None
    assert s["modes"]["direct"]["n"] == 2 and "n >= 3" in s["basis"]
    assert ev.routing_hint("excel_analysis", records=recs) is None
    one_mode = fake("code_change", "review", 1.0, n=10)          # a single mode is never a comparison
    assert ev.routing_hint("code_change", records=one_mode) is None


def test_summary_recommends_when_data_are_clear():
    recs = fake("excel_analysis", "direct", 0.4, n=3) + fake("excel_analysis", "review", 1.0, t=60, calls=8, n=3)
    s = ev.summary(min_trials=3, records=recs)["task_types"]["excel_analysis"]
    assert s["recommended_mode"] == "review" and s["modes"]["review"]["check_pass_rate"] == 1.0
    hint = ev.routing_hint("excel_analysis", records=recs)
    assert hint["mode"] == "review" and hint["n"] == 6 and "pass rate" in hint["basis"]
    # same quality: the clearly cheaper pattern wins
    eq = fake("email_draft", "direct", 1.0, t=20, calls=1, n=3) + fake("email_draft", "review", 1.0, t=90, calls=8, n=3)
    assert ev.routing_hint("email_draft", records=eq)["mode"] == "direct"
    poor = fake("email_draft", "direct", 0.2, t=20, calls=1, n=3) + fake("email_draft", "review", 0.2, t=90, calls=8, n=3)
    assert ev.routing_hint("email_draft", records=poor) is None     # equally poor results favour neither
    # close results: no judgment
    close = fake("okr_development", "direct", 0.8, t=20, calls=1, n=3) + fake("okr_development", "team", 0.85, t=25, calls=5, n=3)
    s = ev.summary(records=close)["task_types"]["okr_development"]
    assert s["recommended_mode"] is None and s["recommendation"] == "no clear difference"
    # fixture trials never count toward a recommendation
    fx = fake("policy_review", "direct", 0.0, n=5, adapter="fixture") + fake("policy_review", "review", 1.0, n=5, adapter="fixture")
    assert ev.routing_hint("policy_review", records=fx) is None
    assert ev.summary(records=fx, include_fixture=True)["task_types"]["policy_review"]["recommended_mode"] == "review"


# ---------------------------------------------------------------- HTTP routes
def test_eval_routes_and_scoring(mgr):
    app = FastAPI()
    app.include_router(evaluation_api.make_router(mgr.store, mgr))
    c = TestClient(app)
    assert {(r.path, tuple(sorted(r.methods))) for r in app.routes if r.path.startswith("/api/eval")} == {
        ("/api/eval/tasks", ("GET",)), ("/api/eval/summary", ("GET",)), ("/api/eval/results", ("GET",)),
        ("/api/eval/results/{trial_id}/score", ("POST",))}          # no route can start a trial
    assert len(c.get("/api/eval/tasks").json()) == 5
    rec = ev.run_trial(mgr, "code-fix-top-words", {"mode": "direct", "coordinator": "claude"}, timeout_s=60)
    tid = rec["trial_id"]
    r = c.post(f"/api/eval/results/{tid}/score", json={"score": 4, "corrections": 2, "note": "clear fix"})
    assert r.status_code == 200, r.text
    m = r.json()["metrics"]
    assert m["manual_score"]["value"] == 4 and m["manual_score"]["label"] == "measured"
    assert m["user_corrections"]["value"] == 2
    assert c.post(f"/api/eval/results/{tid}/score", json={"score": 7}).status_code == 400
    assert c.post(f"/api/eval/results/{tid}/score", json={"score": "4"}).status_code == 400
    assert c.post(f"/api/eval/results/{tid}/score", json={"corrections": -1}).status_code == 400
    assert c.post(f"/api/eval/results/{tid}/score", json={}).status_code == 400
    assert c.post("/api/eval/results/nope/score", json={"score": 3}).status_code == 404
    c.post(f"/api/eval/results/{tid}/score", json={"score": 5})        # a later score wins; history is kept
    got = c.get("/api/eval/results?task_type=code_change").json()
    assert len(got) == 1 and got[0]["metrics"]["manual_score"]["value"] == 5
    assert got[0]["metrics"]["user_corrections"]["value"] == 2           # untouched by a score-only entry
    s = c.get("/api/eval/summary?include_fixture=true").json()
    assert s["task_types"]["code_change"]["modes"]["direct"]["mean_manual_score"] == 5
    assert c.get("/api/eval/summary").json()["task_types"] == {}        # fixture trials excluded by default


# ---------------------------------------------------------------- CLI
def run_cli(*args, data):
    env = {k: v for k, v in os.environ.items() if k not in ("STUDIO_DATA", "STUDIO_TEST_FIXTURES", "STUDIO_EVAL_RESULTS")}
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run([sys.executable, str(ROOT / "tools" / "run_eval.py"), *args, "--data", str(data)],
                          capture_output=True, text=True, encoding="utf-8", env=env, timeout=300)


def test_cli_live_needs_yes_and_fixture_runs(tmp_path):
    r = run_cli("--live", "--task", "excel-regional-sales", "--modes", "direct,review", data=tmp_path / "live")
    assert r.returncode == 2, r.stdout + r.stderr
    assert "WARNING" in r.stdout and "Nothing was run" in r.stdout and "planned agent calls in all" in r.stdout
    assert not (tmp_path / "live" / "eval" / "results.jsonl").exists()
    r = run_cli("--fixture", "--task", "email-supplier-delay", "--modes", "direct", data=tmp_path / "fx")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "email-supplier-delay" in r.stdout and "1 trial(s) recorded" in r.stdout
    assert len((tmp_path / "fx" / "eval" / "results.jsonl").read_text(encoding="utf-8").splitlines()) == 1
    r = run_cli("--summary", "--include-fixture", data=tmp_path / "fx")
    assert r.returncode == 0 and "email_draft: not enough data" in r.stdout
    r = run_cli("--fixture", data=ROOT / "data")
    assert r.returncode != 0 and "refused" in (r.stdout + r.stderr)


def test_mode_suggestion_only_from_clear_measured_results():
    """09-Nov: the composer suggests a mode only when the trials for that kind of request show a clear difference."""
    from studio import modehint
    assert modehint.classify("Reply to the supplier email about the delay") == "email_draft"
    assert modehint.classify("راجع سياسة العمل عن بعد") == "policy_review"
    assert modehint.classify("ارسم هيكل قسم المالية") is None and modehint.suggest("ارسم هيكل قسم المالية") is None
    recs = fake("excel_analysis", "direct", 0.4, n=3) + fake("excel_analysis", "review", 1.0, t=60, calls=8, n=3)
    s = modehint.suggest("Totals from the sales workbook", records=recs)
    assert s["mode"] == "review" and s["n"] == 6 and "pass rate" in s["basis"]
    thin = fake("excel_analysis", "direct", 0.4, n=2) + fake("excel_analysis", "review", 1.0, n=2)
    s2 = modehint.suggest("Totals from the sales workbook", records=thin)
    assert s2["mode"] is None and "not enough data" in s2["basis"]
