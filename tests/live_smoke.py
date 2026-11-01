"""LIVE integration smoke test against the running studio (real Claude, Codex and agy). Synthetic data only.

  python tests/live_smoke.py [--base http://127.0.0.1:8765]

Writes data/live_smoke_<stamp>.json with every measurement. Expected answer for the unit task: 6 unique active units,
capacity 6,500 (closed U04 and the duplicate U05 row excluded).
"""
import argparse
import hashlib
import json
import re
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx

sys.stdout.reconfigure(encoding="utf-8")
ROOT = Path(__file__).resolve().parent.parent
ap = argparse.ArgumentParser()
ap.add_argument("--base", default="http://127.0.0.1:8765")
ap.add_argument("--only", default="")
args = ap.parse_args()
html = httpx.get(args.base + "/").text
TOKEN = re.search(r'name="studio-token" content="([^"]+)"', html).group(1)
H = {"X-Studio-Token": TOKEN}
cl = httpx.Client(base_url=args.base, headers=H, timeout=60)
REPORT = {"started": time.strftime("%Y-%m-%d %H:%M:%S"), "checks": [], "sessions": {}}
UNITS = "Unit,Country,Status,MonthlyCapacity\nU01,KSA,Active,1000\nU02,KSA,Active,1200\nU03,Egypt,Active,800\n" \
        "U04,Egypt,Closed,700\nU05,UAE,Active,1500\nU05,UAE,Active,1500\nU06,Oman,Active,900\nU07,Oman,Active,1100\n"
ACCEPT = ("States the number of unique active units and their total monthly capacity, names what was excluded and why, "
          "and shows the calculation. Correct answer must be checked against units.csv.")


def check(name, ok, detail=""):
    REPORT["checks"].append({"check": name, "pass": bool(ok), "detail": detail})
    print(f"{'PASS' if ok else 'FAIL'} {name} {detail}", flush=True)


def upload():
    r = cl.post("/api/uploads", files={"file": ("units.csv", UNITS.encode())})
    r.raise_for_status()
    return r.json()


def create(**body):
    r = cl.post("/api/sessions", json=body)
    r.raise_for_status()
    return r.json()["id"]


def wait(sid, timeout=1800):
    t0 = time.time()
    while time.time() - t0 < timeout:
        s = cl.get(f"/api/sessions/{sid}").json()
        if s["status"] in ("verified", "completed_unverified", "partial", "blocked", "failed", "cancelled", "interrupted") and not s["live"]["busy"]:
            return s
        time.sleep(3)
    return cl.get(f"/api/sessions/{sid}").json()


def has_answer(text):
    t = (text or "").replace(",", "")
    return bool(re.search(r"\b6\b", t)) and "6500" in t


def review_session(coord, att, out):
    t0 = time.time()
    sid = create(request="Using the attached units.csv, count the unique active units and their total monthly capacity. "
                         "Exclude closed units and count duplicate rows once.", mode="review", coordinator=coord,
                 acceptance=ACCEPT, attachments=[att], settings={"confirm_calls": 99, "max_parallel": 3, "timeout_s": 600})
    s = wait(sid)
    out[coord] = {"sid": sid, "session": s, "wall_s": round(time.time() - t0)}


def main():
    only = set(filter(None, args.only.split(",")))
    att = upload()
    h0 = hashlib.sha256(Path(att["path"]).read_bytes()).hexdigest()

    # --- auto routing (no calls) + one real direct rewrite
    if not only or "route" in only:
        r1 = cl.post("/api/route-preview", json={"request": "Rewrite this sentence to sound more formal: thanks for sorting the units list so fast."}).json()
        r2 = cl.post("/api/route-preview", json={"request": "Analyse the attached unit list, reconcile duplicates and closed units, and "
                                                            "recommend the capacity figure for the planning decision.", "attachments": [att]}).json()
        check("auto routing: simple rewrite -> direct", r1["pattern"] == "direct" and len(r1["participants"]) == 1, f"{r1['pattern']} {r1['participants']}")
        check("auto routing: substantial analysis -> review", r2["pattern"] == "review" and len(r2["participants"]) >= 2, f"{r2['pattern']} {r2['participants']}")
        REPORT["routing"] = {"simple": r1, "analysis": r2}

    # --- three coordinators, each with real calls to the other two (concurrently)
    res = {}
    if not only or "review" in only:
        ths = [threading.Thread(target=review_session, args=(c, att, res)) for c in ("claude", "codex", "agy")]
        for t in ths:
            t.start()

    # --- boundary and tool checks through the UI path (refused before any process starts)
    if not only or "boundary" in only:
        sal = cl.post("/api/uploads", files={"file": ("synthetic_comp.csv", b"EmpID,Basic Salary\nX1,1000\nX2,2000\n")}).json()
        sid = create(request="Count the rows in the attached file.", mode="direct", coordinator="codex", attachments=[sal],
                     sensitive=True, sensitive_authorization="LIVE TEST: synthetic file, no real data",
                     settings={"modes": {"codex": "work"}, "confirm_calls": 99}, unenforced_ack=True)
        s = wait(sid, 300)
        t = s["tasks"][0]
        check("sensitive data: authorized but unenforced mode is refused (blocked_boundary)",
              t["status"] == "blocked" and "blocked_boundary" == t["outcome"].get("task_status"), t["outcome"].get("task_status"))
        check("sensitive session defaults to ephemeral content", s["retention"] == "ephemeral", s["retention"])
        sid = create(request="Search the web for tomllib docs.", mode="direct", coordinator="agy",
                     settings={"allow_mcp": {"agy": ["brave-search"]}, "confirm_calls": 99})
        s = wait(sid, 300)
        t = s["tasks"][0]
        check("tool narrowness: single tool for agy refused (blocked_tools)", t["outcome"].get("task_status") == "blocked_tools",
              t["outcome"].get("task_status"))

    # --- live cancel: process tree terminated
    if not only or "cancel" in only:
        sid = create(request="Write a 1500-word essay on unit capacity planning. Take your time.", mode="direct", coordinator="codex",
                     settings={"confirm_calls": 99})
        pid = None
        for _ in range(60):
            s = cl.get(f"/api/sessions/{sid}").json()
            if s["tasks"] and (s["tasks"][0]["outcome"] or {}).get("pid"):
                pid = s["tasks"][0]["outcome"]["pid"]
                break
            time.sleep(1)
        time.sleep(4)
        cl.post(f"/api/sessions/{sid}/control", json={"action": "cancel"})
        s = wait(sid, 120)
        time.sleep(2)
        alive = subprocess.run(["tasklist", "/FI", f"PID eq {pid}"], capture_output=True, text=True).stdout
        tid = s["tasks"][0]["id"]
        cmdl = subprocess.run(["powershell", "-NoProfile", "-Command",
                               f"(Get-CimInstance Win32_Process | Where-Object {{ $_.ProcessId -ne $PID -and $_.Name -notmatch '^(powershell|pwsh)' -and $_.CommandLine -like '*{tid}*' }}).ProcessId"],
                              capture_output=True, text=True).stdout.strip()
        check("cancel: session cancelled and task cancelled", s["status"] == "cancelled" and s["tasks"][0]["status"] == "cancelled",
              f"{s['status']} / {s['tasks'][0]['status']}")
        check("cancel: no process of the task remains", str(pid) not in alive and not cmdl, f"pid {pid}; remaining: {cmdl or 'none'}")

    # --- direct auto rewrite (1 real call)
    if not only or "direct" in only:
        sid = create(request="Rewrite this sentence to sound more formal: thanks for sorting the units list so fast.", mode="auto",
                     settings={"confirm_calls": 99})
        s = wait(sid, 600)
        check("auto rewrite ran as direct with one real call", s["mode"] == "direct" and len(s["tasks"]) == 1 and s["tasks"][0]["status"] == "completed",
              f"{s['mode']} {[(t['agent'], t['status']) for t in s['tasks']]}")
        REPORT["sessions"]["auto_rewrite"] = summarize(s)

    if not only or "review" in only:
        for t in ths:
            t.join()
        db = sqlite3.connect(str(ROOT / "data" / "content.sqlite"))
        for coord, x in res.items():
            s = x["session"]
            sid = s["id"]
            agents = {t["agent"] for t in s["tasks"]}
            check(f"[{coord} coordinates] real calls reached the other two", {"claude", "codex", "agy"} <= agents,
                  f"agents called: {sorted(agents)}")
            syn = [t for t in s["tasks"] if t["step_key"] == "synthesis"]
            check(f"[{coord} coordinates] synthesis by the coordinator", bool(syn) and syn[0]["agent"] == coord,
                  syn[0]["status"] if syn else "no synthesis")
            evs = cl.get(f"/api/sessions/{sid}/events").json()
            fin = [e for e in evs if e["type"] == "final.result"]
            ftxt = (fin[-1]["body"] or {}).get("text", "") if fin else ""
            check(f"[{coord} coordinates] final answer 6 units / 6,500", has_answer(ftxt), s["status"])
            check(f"[{coord} coordinates] session outcome", s["status"] in ("verified", "partial"), s["status"] + " verdict " + str((s["outcome"].get("verification") or {}).get("verdict")))
            # blind inputs: no round-1 brief contains another agent's round-1 answer
            r1 = [t for t in s["tasks"] if t["step_key"].startswith("r1-")]
            leaks = []
            for t in r1:
                brief = db.execute("SELECT brief FROM task_io WHERE task_id=?", (t["id"],)).fetchone()[0]
                for o in r1:
                    if o["id"] == t["id"]:
                        continue
                    res_o = db.execute("SELECT result FROM task_io WHERE task_id=?", (o["id"],)).fetchone()[0]
                    txt = (json.loads(res_o) or {}).get("text", "")
                    snip = re.sub(r"\s+", " ", txt)[100:180]
                    if snip and snip in re.sub(r"\s+", " ", json.loads(brief).get("objective", "")):
                        leaks.append((t["agent"], o["agent"]))
            r2 = [t for t in s["tasks"] if t["step_key"].startswith("r2-")]
            check(f"[{coord} coordinates] blind round-1 inputs contain no other agent's answer", not leaks and len(r1) == 3,
                  f"leaks {leaks}; round-2 comparison calls: {len(r2)}")
            # reconnect: fetching from a midpoint returns the tail exactly; no new tasks appear
            mid = evs[len(evs) // 2]["seq"]
            tail = cl.get(f"/api/sessions/{sid}/events?after={mid}").json()
            n_tasks = len(cl.get(f"/api/sessions/{sid}").json()["tasks"])
            check(f"[{coord} coordinates] reconnect returns no duplicates and dispatches nothing",
                  [e["seq"] for e in tail] == [e["seq"] for e in evs if e["seq"] > mid] and n_tasks == len(s["tasks"]))
            msgs = [e for e in evs if e["type"] == "agent.message"]
            tmap = {t["id"]: t["agent"] for t in s["tasks"]}
            check(f"[{coord} coordinates] every agent message comes from that agent's own call",
                  all(tmap.get(m["task_id"]) == m["sender"] for m in msgs), f"{len(msgs)} messages")
            for a in s["artifacts"]:
                if a["name"] == "final_result.md":
                    b = cl.get(f"/api/artifacts/{a['id']}/download").content
                    check(f"[{coord} coordinates] final deliverable downloads intact", hashlib.sha256(b).hexdigest() == a["sha256"])
            REPORT["sessions"][f"review_{coord}"] = summarize(s) | {"wall_s": x["wall_s"]}
    check("original input file unchanged", hashlib.sha256(Path(att["path"]).read_bytes()).hexdigest() == h0)
    out = ROOT / "data" / f"live_smoke_{time.strftime('%Y%m%d-%H%M%S')}.json"
    out.write_text(json.dumps(REPORT, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"\n{sum(c['pass'] for c in REPORT['checks'])}/{len(REPORT['checks'])} passed. Report: {out}")


def summarize(s):
    per = {}
    for t in s["tasks"]:
        u = t["usage"] or {}
        p = per.setdefault(t["agent"], {"calls": 0, "seconds": 0, "cost_usd_reported": 0.0, "tokens_reported": 0, "statuses": []})
        p["calls"] += 1
        p["seconds"] += round((t["ended"] or 0) - (t["started"] or 0)) if t["ended"] and t["started"] else 0
        p["statuses"].append(f"{t['step_key']}:{t['status']}")
        if u.get("total_cost_usd") is not None:
            p["cost_usd_reported"] = round(p["cost_usd_reported"] + float(u["total_cost_usd"]), 4)
        tok = u.get("tokens")
        if isinstance(tok, dict):
            tok = sum(v for k, v in tok.items() if isinstance(v, int) and k in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
        if isinstance(u.get("usage"), dict):
            tok = u["usage"].get("total_tokens") or tok
        if isinstance(tok, int):
            p["tokens_reported"] += tok
        if t.get("model"):
            p["model"] = f"{t['model']} ({t['model_source']})"
    return {"id": s["id"], "status": s["status"], "pattern": s["mode"], "coordinator": s["coordinator"],
            "verdict": (s["outcome"].get("verification") or {}).get("verdict"), "per_agent": per,
            "unresolved": s["outcome"].get("unresolved")}


if __name__ == "__main__":
    main()
